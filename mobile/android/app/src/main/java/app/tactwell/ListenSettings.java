package app.tactwell;

import android.Manifest;
import android.app.Activity;
import android.app.NotificationManager;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.graphics.Color;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.view.View;
import android.view.WindowInsets;
import android.widget.Button;
import android.widget.CheckBox;
import android.widget.LinearLayout;
import android.widget.RadioButton;
import android.widget.RadioGroup;
import android.widget.ScrollView;
import android.widget.Switch;
import android.widget.TextView;

/** The one switch for always listening, when it may listen, and what it costs on this phone. */
public final class ListenSettings extends Activity {
    private static final int TEXT = Color.rgb(238, 241, 242);
    private static final int DIM = Color.rgb(168, 178, 184);

    private final Handler ui = new Handler(Looper.getMainLooper());
    private Switch listen;
    private TextView state;
    private TextView test;
    private Button home;
    private boolean filling;
    private final Runnable tick = new Runnable() {
        @Override
        public void run() {
            fill();
            ui.postDelayed(this, 2000);
        }
    };

    @Override
    protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        LinearLayout col = new LinearLayout(this);
        col.setOrientation(LinearLayout.VERTICAL);
        col.setPadding(dp(20), dp(12), dp(20), dp(24));

        listen = new Switch(this);
        listen.setText("Listen for \"Hey " + Prefs.name(this) + "\"");
        listen.setTextSize(20);
        listen.setTextColor(TEXT);
        listen.setMinHeight(dp(56));
        listen.setOnCheckedChangeListener((v, yes) -> { if (!filling) turn(yes); });
        col.addView(listen, wide(0));
        state = text("", 15, DIM);
        col.addView(state);

        col.addView(text("When", 13, DIM), wide(20));
        RadioGroup when = new RadioGroup(this);
        String[][] choices = {{Rules.ALWAYS, "Always"}, {Rules.CHARGING, "Only while charging"}, {Rules.HOME, "Only at home"}};
        for (String[] choice : choices) {
            RadioButton b = new RadioButton(this);
            b.setText(choice[1]);
            b.setTextSize(16);
            b.setTextColor(TEXT);
            b.setMinHeight(dp(48));
            b.setId(View.generateViewId());
            when.addView(b);
            b.setChecked(choice[0].equals(Prefs.when(this)));
            b.setOnClickListener(v -> {
                Prefs.when(this, choice[0]);
                if (Rules.HOME.equals(choice[0]) && Prefs.home(this).isEmpty()) Prefs.home(this, Surroundings.wifiNow(this));
                changed();
            });
        }
        col.addView(when);
        home = button("", v -> {
            Prefs.home(this, Surroundings.wifiNow(this));
            changed();
        });
        col.addView(home, wide(4));
        CheckBox driving = new CheckBox(this);
        driving.setText("Pause while driving");
        driving.setTextSize(16);
        driving.setTextColor(TEXT);
        driving.setMinHeight(dp(48));
        driving.setChecked(Prefs.pauseDriving(this));
        driving.setOnClickListener(v -> {
            Prefs.pauseDriving(this, driving.isChecked());
            changed();
        });
        col.addView(driving);
        col.addView(text("It always pauses during calls and while Battery Saver is on.", 14, DIM));

        col.addView(text("Battery", 13, DIM), wide(20));
        col.addView(text("Listening uses some battery, because Android keeps the phone half awake while a microphone is open. "
                + "To see how much on this phone: unplug it at bedtime, start the test, and look here in the morning.", 14, DIM));
        test = text("", 15, TEXT);
        col.addView(test);
        col.addView(button("Start a battery test", v -> {
            Diary.start(this);
            fill();
        }), wide(8));

        ScrollView all = new ScrollView(this);
        all.addView(col);
        all.setFitsSystemWindows(false);
        all.setOnApplyWindowInsetsListener((v, in) -> {
            if (Build.VERSION.SDK_INT >= 30) {
                android.graphics.Insets bars = in.getInsets(WindowInsets.Type.systemBars() | WindowInsets.Type.displayCutout());
                v.setPadding(bars.left, bars.top, bars.right, bars.bottom);
            } else v.setPadding(0, in.getSystemWindowInsetTop(), 0, in.getSystemWindowInsetBottom());
            return in;
        });
        setContentView(all);
        new Thread(() -> Pc.refreshName(this)).start();
        if (saved == null) again(getIntent());
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        again(intent);
    }

    /** "Tap to listen again" was tapped: the app is open now, so Android allows it. */
    private void again(Intent intent) {
        if (!intent.getBooleanExtra("listen", false)) return;
        intent.removeExtra("listen");
        getSystemService(NotificationManager.class).cancel(EarService.NOTE_AGAIN);
        ui.post(() -> turn(true));
    }

    @Override
    protected void onResume() {
        super.onResume();
        ui.post(tick);
    }

    @Override
    protected void onPause() {
        ui.removeCallbacks(tick);
        super.onPause();
    }

    private void turn(boolean yes) {
        if (!yes) {
            EarService.stop(this);
        } else if (!Prefs.paired(this)) {
            EarService.status = "Connect this phone to your PC first.";
        } else if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(Build.VERSION.SDK_INT >= 33
                    ? new String[]{Manifest.permission.RECORD_AUDIO, Manifest.permission.POST_NOTIFICATIONS}
                    : new String[]{Manifest.permission.RECORD_AUDIO}, 1);
        } else {
            EarService.start(this);
        }
        fill();
    }

    @Override
    public void onRequestPermissionsResult(int code, String[] asked, int[] got) {
        if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED) EarService.start(this);
        else EarService.status = "Android didn't allow the microphone. You can allow it in Settings, Apps, " + getString(R.string.app_name) + ".";
        fill();
    }

    /** A choice changed: the service looks at it at once. */
    private void changed() {
        if (EarService.on) EarService.start(this);
        fill();
    }

    private void fill() {
        filling = true;
        listen.setText("Listen for \"Hey " + Prefs.name(this) + "\"");
        listen.setChecked(EarService.on);
        filling = false;
        state.setText(!EarService.status.isEmpty() ? EarService.status
                : "The phone listens by itself. Nothing is sent until it hears the name, and then only to your PC.");
        boolean atHome = Rules.HOME.equals(Prefs.when(this));
        String wifi = Surroundings.wifiNow(this);
        home.setVisibility(atHome ? View.VISIBLE : View.GONE);
        home.setEnabled(!wifi.isEmpty());
        home.setText(wifi.isEmpty() ? "Join your home Wi-Fi first" : wifi.equals(Prefs.home(this)) ? "Home is this Wi-Fi" : "Make this Wi-Fi home");
        test.setText(Diary.read(this));
    }

    private Button button(String label, View.OnClickListener tap) {
        Button b = new Button(this);
        b.setText(label);
        Look.pill(b, false);
        b.setMinHeight(dp(48));
        b.setOnClickListener(tap);
        return b;
    }

    private TextView text(String s, int sp, int color) {
        TextView t = new TextView(this);
        t.setText(s);
        t.setTextSize(sp);
        t.setTextColor(color);
        t.setLineSpacing(0, 1.15f);
        return t;
    }

    private LinearLayout.LayoutParams wide(int top) {
        LinearLayout.LayoutParams p = new LinearLayout.LayoutParams(-1, -2);
        p.topMargin = dp(top);
        return p;
    }

    private int dp(int v) {
        return Math.round(v * getResources().getDisplayMetrics().density);
    }
}
