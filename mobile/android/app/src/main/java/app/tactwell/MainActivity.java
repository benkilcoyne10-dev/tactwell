package app.tactwell;

import android.Manifest;
import android.app.Activity;
import android.app.AlertDialog;
import android.content.ActivityNotFoundException;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.graphics.Bitmap;
import android.graphics.Color;
import android.graphics.ImageDecoder;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.SystemClock;
import android.util.Base64;
import android.util.Log;
import android.view.Gravity;
import android.view.View;
import android.view.WindowInsets;
import android.webkit.PermissionRequest;
import android.webkit.RenderProcessGoneDetail;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.util.Set;

/**
 * The phone app's screens: the ones the user's own PC serves, in a web view that opens that one address and nothing
 * else. What a web page can't do lives next to it: listening with the screen off, sharing into the assistant, and
 * pairing by link. The page itself is kept by its service worker, so it opens at once, also with the PC off.
 */
public final class MainActivity extends Activity {
    private static final int MIC = 1;
    private static final int FILES = 2;
    /** The only page openings another app or a home-screen shortcut can ask for. */
    private static final Set<String> OPENINGS = Set.of("talk", "capture", "chat=1");

    private FrameLayout all;
    private WebView web;
    private long gone;                  // when the page's process last ended
    private LinearLayout cover;
    private ScrollView scroll;   // holds the cover: with large text or the phone sideways it is taller than the screen
    private PermissionRequest asking;
    private ValueCallback<Uri[]> choosing;
    private String sharing;             // a script that hands the page what was shared, once it is there

    @Override
    protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        all = new FrameLayout(this);
        web = page();
        all.addView(web, new FrameLayout.LayoutParams(-1, -1));
        cover = new LinearLayout(this);
        cover.setOrientation(LinearLayout.VERTICAL);
        cover.setGravity(Gravity.CENTER_VERTICAL);
        cover.setPadding(dp(28), dp(28), dp(28), dp(28));
        scroll = new ScrollView(this);
        scroll.setFillViewport(true);
        scroll.setBackgroundColor(getColor(R.color.ink));
        scroll.addView(cover, new FrameLayout.LayoutParams(-1, -2));
        all.addView(scroll, new FrameLayout.LayoutParams(-1, -1));
        all.setOnApplyWindowInsetsListener((v, in) -> {
            if (Build.VERSION.SDK_INT >= 30) {
                android.graphics.Insets b = in.getInsets(WindowInsets.Type.systemBars() | WindowInsets.Type.displayCutout() | WindowInsets.Type.ime());
                v.setPadding(b.left, b.top, b.right, b.bottom);
                return WindowInsets.CONSUMED;
            }
            v.setPadding(0, in.getSystemWindowInsetTop(), 0, in.getSystemWindowInsetBottom());
            return in.consumeSystemWindowInsets();
        });
        setContentView(all);
        if (Build.VERSION.SDK_INT >= 33) {
            getOnBackInvokedDispatcher().registerOnBackInvokedCallback(android.window.OnBackInvokedDispatcher.PRIORITY_DEFAULT, this::back);
        }
        Prefs.settle(this);   // killed while a new PC was being asked: the old one is back
        // Android hands the same intent back when it makes the activity again: a share or a connect link must not run twice
        take(saved == null ? getIntent() : new Intent(Intent.ACTION_MAIN), true);
    }

    private WebView page() {
        WebView web = new WebView(this);
        web.setBackgroundColor(getColor(R.color.ink));
        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setAllowFileAccess(false);
        s.setAllowContentAccess(false);
        s.setMediaPlaybackRequiresUserGesture(false);       // the assistant answers out loud
        // "; wv" tells the page that an app around it owns the microphone; here the page has its own talk button
        s.setUserAgentString(s.getUserAgentString().replace("; wv", "") + " TactwellApp/" + version());
        web.setWebViewClient(new Pages());
        web.setWebChromeClient(new Asks());
        return web;
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        take(intent, false);
    }

    @Override
    protected void onDestroy() {
        web.destroy();
        super.onDestroy();
    }

    @Override
    public void onBackPressed() {      // Android 12 and older
        back();
    }

    private void back() {
        if (scroll.getVisibility() != View.VISIBLE && web.canGoBack()) web.goBack();
        else moveTaskToBack(true);
    }

    // ---------------------------------------------------------------- opening

    /** A tap on the icon, a pairing link, a shortcut or something shared. */
    private void take(Intent intent, boolean fresh) {
        Uri link = intent.getData();
        if (Intent.ACTION_VIEW.equals(intent.getAction()) && link != null && "pair".equals(link.getHost())) {
            if (fresh) show("");
            pair(link.getQueryParameter("url"), link.getQueryParameter("token"));
            return;
        }
        if (!Prefs.paired(this)) {
            welcome("");
            return;
        }
        if (Intent.ACTION_SEND.equals(intent.getAction())) {
            sharing = shared(intent);
            if (fresh) show("");
            else share();
            return;
        }
        String opening = link != null && "open".equals(link.getHost()) ? link.getQuery() : null;
        if (opening != null && OPENINGS.contains(opening)) show("?" + opening);
        else if (fresh) show("");
    }

    private void show(String opening) {
        if (!Prefs.paired(this)) {
            welcome("");
            return;
        }
        scroll.setVisibility(View.GONE);
        String to = Prefs.url(this) + "/" + opening;
        // the first time, the page gets the key; it takes it out of the address at once and keeps it itself
        if (!Prefs.handed(this)) to += (opening.isEmpty() ? "?" : "&") + "token=" + Uri.encode(Prefs.key(this));
        web.loadUrl(to);
    }

    private final class Pages extends WebViewClient {
        private boolean failed;

        @Override
        public boolean shouldOverrideUrlLoading(WebView v, WebResourceRequest r) {
            Uri to = r.getUrl();
            if (ours(to)) return false;
            if ("tactwell".equals(to.getScheme()) && "listen".equals(to.getHost())) {
                startActivity(new Intent(MainActivity.this, ListenSettings.class));
            } else if (r.hasGesture() && Set.of("https", "http", "mailto", "tel").contains(String.valueOf(to.getScheme()))) {
                try {
                    startActivity(new Intent(Intent.ACTION_VIEW, to).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
                } catch (ActivityNotFoundException e) {
                    Log.i(Pc.TAG, "no app opens " + to.getScheme());
                }
            }
            return true;
        }

        /** Android ended the page's own process, to free memory or after a crash. Left alone, that ends the whole
         *  app and listening with it. The dead view can't be used again: a new one takes its place. */
        @Override
        public boolean onRenderProcessGone(WebView v, RenderProcessGoneDetail how) {
            Log.w(Pc.TAG, "the page's process ended" + (how.didCrash() ? " in a crash" : ""));
            all.removeView(v);
            v.destroy();
            if (v != web) return true;
            asking = null;
            choosing = null;
            web = page();
            all.addView(web, 0, new FrameLayout.LayoutParams(-1, -1));
            long now = SystemClock.elapsedRealtime();
            boolean twice = gone != 0 && now - gone < 10_000;      // a page that ends it every time must not loop
            gone = now;
            if (twice) cover("The page stopped", "It stopped twice in a row.", "Try again", x -> show(""), null, null);
            else if (scroll.getVisibility() != View.VISIBLE) show("");
            return true;
        }

        @Override
        public void onPageStarted(WebView v, String url, Bitmap icon) {
            failed = false;
        }

        @Override
        public void onReceivedError(WebView v, WebResourceRequest r, WebResourceError e) {
            if (r.isForMainFrame()) fail(Pc.UNREACHABLE);     // the page shows its own "your PC is off" when it was open before
        }

        @Override
        public void onReceivedHttpError(WebView v, WebResourceRequest r, WebResourceResponse e) {
            if (r.isForMainFrame() && e.getStatusCode() >= 500) fail("The PC answers, but the assistant isn't running on it.");
        }

        private void fail(String why) {
            failed = true;
            cover("Your PC can't be reached", why, "Try again", x -> show(""), "Connect to another PC", x -> welcome(""));
        }

        @Override
        public void onPageFinished(WebView v, String url) {
            if (failed || !ours(Uri.parse(url))) return;
            Prefs.setHanded(MainActivity.this);
            share();
        }
    }

    private boolean ours(Uri u) {
        return !Prefs.url(this).isEmpty() && Prefs.url(this).equals(Prefs.address(String.valueOf(u)));
    }

    private final class Asks extends WebChromeClient {
        @Override
        public void onPermissionRequest(PermissionRequest r) {
            boolean mic = r.getResources().length == 1 && PermissionRequest.RESOURCE_AUDIO_CAPTURE.equals(r.getResources()[0]);
            if (!mic || !ours(r.getOrigin())) {
                r.deny();
            } else if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED) {
                r.grant(r.getResources());
            } else {
                asking = r;
                requestPermissions(new String[]{Manifest.permission.RECORD_AUDIO}, MIC);
            }
        }

        @Override
        public boolean onShowFileChooser(WebView v, ValueCallback<Uri[]> done, FileChooserParams how) {
            if (choosing != null) choosing.onReceiveValue(null);
            choosing = done;
            try {
                startActivityForResult(how.createIntent(), FILES);
                return true;
            } catch (ActivityNotFoundException e) {
                choosing = null;
                return false;
            }
        }
    }

    @Override
    public void onRequestPermissionsResult(int code, String[] asked, int[] got) {
        if (code != MIC || asking == null) return;
        if (got.length > 0 && got[0] == PackageManager.PERMISSION_GRANTED) asking.grant(asking.getResources());
        else asking.deny();
        asking = null;
    }

    @Override
    protected void onActivityResult(int code, int result, Intent data) {
        super.onActivityResult(code, result, data);
        if (code != FILES || choosing == null) return;
        choosing.onReceiveValue(WebChromeClient.FileChooserParams.parseResult(result, data));
        choosing = null;
    }

    // ---------------------------------------------------------------- sharing

    /** What was shared, as a script that posts it to the page's own share target, the way Android does for the web app. */
    private String shared(Intent intent) {
        try {
            JSONObject o = new JSONObject();
            o.put("title", String.valueOf(intent.getStringExtra(Intent.EXTRA_SUBJECT) == null ? "" : intent.getStringExtra(Intent.EXTRA_SUBJECT)));
            CharSequence text = intent.getCharSequenceExtra(Intent.EXTRA_TEXT);
            o.put("text", text == null ? "" : text.toString());
            Uri photo = intent.getParcelableExtra(Intent.EXTRA_STREAM);
            if (photo != null && "content".equals(photo.getScheme())) o.put("image", jpeg(photo));
            return "navigator.serviceWorker.ready.then(()=>{const s=" + o + ",f=document.createElement('form');"
                    + "f.method='post';f.action='/share-target';f.enctype='multipart/form-data';"
                    + "for(const k of ['title','text']){const i=document.createElement('input');i.name=k;i.value=s[k];f.append(i)}"
                    + "if(s.image){const b=Uint8Array.from(atob(s.image),c=>c.charCodeAt(0)),d=new DataTransfer(),i=document.createElement('input');"
                    + "d.items.add(new File([b],'photo.jpg',{type:'image/jpeg'}));i.type='file';i.name='image';i.files=d.files;f.append(i)}"
                    + "f.hidden=true;document.body.append(f);f.submit()})";
        } catch (Exception e) {
            Log.w(Pc.TAG, "couldn't read what was shared", e);
            return null;
        }
    }

    /** At most 1600 pixels a side: enough to read a receipt, small enough for a phone connection. */
    private String jpeg(Uri photo) throws java.io.IOException {
        Bitmap b = ImageDecoder.decodeBitmap(ImageDecoder.createSource(getContentResolver(), photo), (d, info, src) -> {
            int big = Math.max(info.getSize().getWidth(), info.getSize().getHeight());
            if (big > 1600) d.setTargetSize(Math.max(1, info.getSize().getWidth() * 1600 / big), Math.max(1, info.getSize().getHeight() * 1600 / big));
            d.setAllocator(ImageDecoder.ALLOCATOR_SOFTWARE);
        });
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        b.compress(Bitmap.CompressFormat.JPEG, 85, out);
        return Base64.encodeToString(out.toByteArray(), Base64.NO_WRAP);
    }

    private void share() {
        if (sharing == null || web.getUrl() == null || !ours(Uri.parse(web.getUrl()))) return;
        web.evaluateJavascript(sharing, null);
        sharing = null;
    }

    // ---------------------------------------------------------------- pairing

    /** A link can come from any page or app, so nothing is saved until the user has seen the address and said yes. */
    private void pair(String link, String key) {
        String url = Prefs.address(link);
        if (url.isEmpty() || key == null || key.trim().isEmpty() || key.length() > 200) {
            welcome("That isn't a connect link from your PC. It starts with https and has a key in it.");
            return;
        }
        new AlertDialog.Builder(this).setTitle("Connect this phone?")
                .setMessage("To " + Uri.parse(url).getHost() + "\n\nSay yes only if this is your own PC and you just asked it to connect a phone.")
                .setPositiveButton("Connect", (d, w) -> connect(url, key.trim()))
                .setNegativeButton("Not now", null).show();
    }

    private void connect(String url, String key) {
        String[] was = Prefs.pairing(this);
        Prefs.pair(this, url, key);
        cover("Connecting", "Asking your PC.", null, null, null, null);
        new Thread(() -> {
            String problem = Pc.greet(this);
            runOnUiThread(() -> {
                if (isDestroyed()) return;
                if (problem.isEmpty()) {
                    Prefs.proven(this);
                    web.clearHistory();
                    show("");
                    return;
                }
                Prefs.pairing(this, was);      // a bad link never replaces a connection that works, or the name it listens for
                welcome(problem);
            });
        }).start();
    }

    private void welcome(String problem) {
        cover("Connect to your PC", (problem.isEmpty() ? "" : problem + "\n\n")
                        + "1. Turn on Tailscale on this phone, with the same account as your PC.\n"
                        + "2. On the PC, open Settings and press Connect a phone.\n"
                        + "3. Scan the code with this phone's camera. In the page that opens, go to Settings and tap Connect it.\n\n"
                        + "Or copy the link and paste it here.",
                "Paste the link", x -> paste(), Prefs.paired(this) ? "Back" : null, x -> show(""));
    }

    private void paste() {
        EditText box = new EditText(this);
        box.setHint("https://your-pc/?token=");
        box.setSingleLine(true);
        new AlertDialog.Builder(this).setTitle("The link from your PC").setView(box)
                .setPositiveButton("Next", (d, w) -> {
                    Uri u = Uri.parse(box.getText().toString().trim());
                    pair(u.toString(), u.isHierarchical() ? u.getQueryParameter("token") : null);
                }).setNegativeButton("Cancel", null).show();
    }

    // ---------------------------------------------------------------- the app's own page, for when there is no other

    private void cover(String title, String text, String yes, View.OnClickListener onYes, String other, View.OnClickListener onOther) {
        cover.removeAllViews();
        TextView t = new TextView(this);
        t.setText(title);
        t.setTextSize(26);
        t.setTextColor(Color.rgb(238, 241, 242));
        if (Build.VERSION.SDK_INT >= 28) t.setAccessibilityHeading(true);
        cover.addView(t);
        TextView b = new TextView(this);
        b.setText(text);
        b.setTextSize(16);
        b.setLineSpacing(0, 1.25f);
        b.setTextColor(Color.rgb(168, 178, 184));
        b.setPadding(0, dp(12), 0, dp(20));
        cover.addView(b);
        for (Object[] one : new Object[][]{{yes, onYes}, {other, onOther}}) {
            if (one[0] == null) continue;
            Button button = new Button(this);
            button.setText((String) one[0]);
            Look.pill(button, one[0] == yes);
            button.setMinHeight(dp(52));
            button.setOnClickListener((View.OnClickListener) one[1]);
            LinearLayout.LayoutParams at = new LinearLayout.LayoutParams(-1, -2);
            at.topMargin = one[0] == yes ? 0 : dp(10);
            cover.addView(button, at);
        }
        scroll.setVisibility(View.VISIBLE);
    }

    private String version() {
        try {
            return getPackageManager().getPackageInfo(getPackageName(), 0).versionName;
        } catch (PackageManager.NameNotFoundException e) {
            return "0";
        }
    }

    private int dp(int v) {
        return Math.round(v * getResources().getDisplayMetrics().density);
    }
}
