package app.tactwell;

import android.content.Context;
import android.os.Build;
import android.util.Base64;
import android.util.Log;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.BufferedReader;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.util.ArrayList;
import java.util.List;

/** Everything the app itself asks the user's own PC. The screens talk to it on their own, in the web view. */
final class Pc {
    static final String TAG = "tactwell";

    /** Spoken pieces of an answer, in order, as they arrive. */
    interface Clips {
        void clip(byte[] audio, float volume);
    }

    static final class Answer {
        boolean meant;            // the PC found the wake words in it and answered
        String error = "";
    }

    static final String UNREACHABLE = "Can't reach your PC. Is it on, and does this phone have Tailscale on?";

    /** The PC answered, and it wasn't yes. The message is for the user. */
    private static final class Refused extends IOException {
        Refused(int code) {
            super(code == 401 ? "Your PC doesn't know this phone. Press Connect a phone there and scan the new code."
                    : code == 429 ? "Your PC is ignoring this phone for 15 minutes: too many wrong keys."
                    : "Your PC answered " + code + ". Try again in a minute.");
        }
    }

    private Pc() {}

    private static HttpURLConnection open(Context c, String path, String method, String key) throws IOException {
        HttpURLConnection http = (HttpURLConnection) new URL(Prefs.url(c) + path).openConnection();
        http.setInstanceFollowRedirects(false);   // the key goes to the paired address and nowhere else
        http.setRequestMethod(method);
        http.setConnectTimeout(8000);
        http.setReadTimeout(15000);
        http.setRequestProperty("X-Basil-Token", key);
        return http;
    }

    private static JSONObject json(Context c, String path, String method, String key, JSONObject body) throws Exception {
        HttpURLConnection http = open(c, path, method, key);
        try {
            if (body != null) {
                http.setDoOutput(true);
                http.setRequestProperty("Content-Type", "application/json");
                try (OutputStream out = http.getOutputStream()) {
                    out.write(body.toString().getBytes("UTF-8"));
                }
            }
            int code = http.getResponseCode();
            if (code != 200) throw new Refused(code);
            ByteArrayOutputStream all = new ByteArrayOutputStream();
            try (InputStream in = http.getInputStream()) {
                byte[] buf = new byte[4096];
                for (int n; (n = in.read(buf)) > 0; ) all.write(buf, 0, n);
            }
            return new JSONObject(all.toString("UTF-8"));
        } finally {
            http.disconnect();
        }
    }

    /** Just paired: does the PC know this key? "" or why not, in plain words. A key all devices share is traded for one
     *  of this phone's own, so "Remove" on the PC cuts off this phone only. Off the main thread. */
    static String greet(Context c) {
        String key = Prefs.key(c);
        try {
            if (!key.startsWith("bdk_")) {        // basil/devicekeys.py: what a device's own key starts with
                String own = json(c, "/api/devices/self", "POST", key,
                        new JSONObject().put("name", Build.MODEL + " app")).optString("key", "");
                if (!own.isEmpty()) Prefs.ownKey(c, key, own);
            }
            refreshName(c);
            json(c, "/api/assistant", "GET", Prefs.key(c), null);
            return "";
        } catch (Refused e) {
            return e.getMessage();
        } catch (Exception e) {
            Log.w(TAG, "the PC can't be reached", e);
            return UNREACHABLE;
        }
    }

    /** The assistant's name, for the wake words. True when it changed. Off the main thread. */
    static boolean refreshName(Context c) {
        try {
            JSONObject a = json(c, "/api/assistant", "GET", Prefs.key(c), null);
            String name = a.optString("name", "");
            JSONArray forms = a.optJSONArray("wake_words");
            List<String> names = new ArrayList<>();
            for (int i = 0; forms != null && i < forms.length(); i++) {
                if (!Words.clean(forms.getString(i)).isEmpty()) names.add(Words.clean(forms.getString(i)));
            }
            if (name.isEmpty()) return false;
            if (names.isEmpty()) names.add(Words.clean(name));
            boolean changed = !names.equals(Prefs.names(c));
            Prefs.names(c, name, names);
            return changed;
        } catch (Exception e) {
            Log.i(TAG, "couldn't ask for the name: " + e.getMessage());
            return false;
        }
    }

    /** Send a finished sentence. {@code how}: "heard" makes the PC look for the wake words itself before it answers,
     *  "follow" makes it judge whether a sentence without them was meant for the assistant. */
    static Answer ask(Context c, short[] pcm, String how, Clips clips, Call call) {
        Answer a = new Answer();
        HttpURLConnection http = null;
        try {
            byte[] body = wav(pcm);
            http = open(c, "/api/voice/phone/stream?wake=" + how + "&client=" + Prefs.client(c), "POST", Prefs.key(c));
            http.setReadTimeout(90000);
            call.on(http);
            http.setDoOutput(true);
            http.setRequestProperty("Content-Type", "audio/wav");
            http.setFixedLengthStreamingMode(body.length);
            try (OutputStream out = http.getOutputStream()) {
                out.write(body);
            }
            int code = http.getResponseCode();
            if (code != 200) {
                a.error = new Refused(code).getMessage();
                return a;
            }
            BufferedReader lines = new BufferedReader(new InputStreamReader(http.getInputStream(), "UTF-8"));
            for (String line; !call.stopped() && (line = lines.readLine()) != null; ) {
                if (line.isEmpty()) continue;
                JSONObject o = new JSONObject(line);
                String type = o.optString("type", "");
                if ("heard".equals(type)) {
                    a.meant = true;
                } else if ("clip".equals(type)) {
                    clips.clip(Base64.decode(o.optString("audio_b64", ""), Base64.DEFAULT), (float) o.optDouble("volume", 1));
                } else if ("done".equals(type) && "error".equals(o.optString("handled_by", ""))) {
                    a.error = "Your PC couldn't answer that one. Try again.";
                }
            }
        } catch (IOException e) {
            if (call.stopped()) return a;      // the user stopped it: nothing went wrong
            Log.w(TAG, "the PC can't be reached", e);
            a.error = UNREACHABLE;
        } catch (Exception e) {
            if (call.stopped()) return a;
            Log.w(TAG, "asking failed", e);
            a.error = "That didn't work. Try again.";
        } finally {
            if (http != null) http.disconnect();
        }
        return a;
    }

    static byte[] wav(short[] pcm) {
        ByteBuffer b = ByteBuffer.allocate(44 + pcm.length * 2).order(ByteOrder.LITTLE_ENDIAN);
        b.put("RIFF".getBytes()).putInt(36 + pcm.length * 2).put("WAVEfmt ".getBytes());
        b.putInt(16).putShort((short) 1).putShort((short) 1).putInt(Gate.RATE).putInt(Gate.RATE * 2);
        b.putShort((short) 2).putShort((short) 16).put("data".getBytes()).putInt(pcm.length * 2);
        for (short s : pcm) b.putShort(s);
        return b.array();
    }
}
