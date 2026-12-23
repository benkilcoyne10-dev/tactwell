package app.tactwell;

import android.content.Context;
import android.content.res.AssetManager;

import com.sun.jna.Library;
import com.sun.jna.Native;
import com.sun.jna.Pointer;

import org.json.JSONObject;
import org.vosk.LibVosk;
import org.vosk.LogLevel;
import org.vosk.Model;
import org.vosk.Recognizer;

import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.util.List;

/** Stage two: the small English speech model from the app itself, allowed to hear nothing but the wake words. */
final class Spotter implements Ear.Model, AutoCloseable {
    /** The one call of the library its Java side leaves out. */
    private interface Dictionary extends Library {
        int vosk_model_find_word(Pointer model, String word);
    }

    private static final String ASSET = "model-en-us";

    private final Model model;
    private final Recognizer recognizer;

    /** Throws with a sentence for the user when the model can't be used or doesn't know the name. */
    Spotter(Context c, List<String> names, String name) throws IOException {
        LibVosk.setLogLevel(LogLevel.WARNINGS);
        model = new Model(unpacked(c).getAbsolutePath());
        try {
            Dictionary known = Native.load("vosk", Dictionary.class);
            for (String word : Words.each(names)) {
                if (known.vosk_model_find_word(model.getPointer(), word) < 0) {
                    throw new IOException("This phone's word list doesn't know \"" + name + "\", so it can't listen for it. "
                            + "Choose another name on your PC, or hold the microphone button to talk.");
                }
            }
            recognizer = new Recognizer(model, Gate.RATE, Words.grammar(names));
        } catch (IOException | RuntimeException e) {
            model.close();
            throw e;
        }
    }

    @Override
    public void reset() {
        recognizer.reset();
    }

    @Override
    public String hear(short[] pcm, int n) {
        try {
            return recognizer.acceptWaveForm(pcm, n) ? new JSONObject(recognizer.getResult()).optString("text", "")
                    : new JSONObject(recognizer.getPartialResult()).optString("partial", "");
        } catch (org.json.JSONException e) {
            return "";
        }
    }

    @Override
    public void close() {
        recognizer.close();
        model.close();
    }

    /** The library reads plain files, so the model is copied out of the app once per version. */
    private static File unpacked(Context c) throws IOException {
        File dir = new File(c.getNoBackupFilesDir(), ASSET);
        File done = new File(dir, "copied-0.15");
        if (!done.exists()) {
            copy(c.getAssets(), ASSET, dir);
            if (!done.createNewFile()) throw new IOException("The phone has no room for the speech model (70 MB).");
        }
        return dir;
    }

    private static void copy(AssetManager from, String path, File to) throws IOException {
        String[] inside = from.list(path);
        if (inside == null || inside.length == 0) {
            try (InputStream in = from.open(path); OutputStream out = new FileOutputStream(to)) {
                byte[] buf = new byte[65536];
                for (int n; (n = in.read(buf)) > 0; ) out.write(buf, 0, n);
            }
            return;
        }
        if (!to.isDirectory() && !to.mkdirs()) throw new IOException("The phone has no room for the speech model (70 MB).");
        for (String name : inside) copy(from, path + "/" + name, new File(to, name));
    }
}
