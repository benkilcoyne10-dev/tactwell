package app.tactwell;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Context;
import android.content.Intent;
import android.content.pm.ServiceInfo;
import android.media.AudioFormat;
import android.media.AudioManager;
import android.media.AudioRecord;
import android.media.MediaRecorder;
import android.os.Build;
import android.os.IBinder;
import android.os.PowerManager;
import android.os.SystemClock;
import android.os.VibrationEffect;
import android.os.Vibrator;
import android.util.Log;

import java.util.List;

/**
 * Listens for the assistant's name with the screen off. Started only by the user, from the open app, and visible the
 * whole time in a notification with a Stop button: Android's rules for the microphone, and the right thing anyway.
 *
 * How it stays cheap: the thread sleeps and takes half a second of sound at a time; {@link Gate} decides with plain
 * arithmetic whether anyone is speaking; only then does the speech model run; and the microphone is closed whenever
 * {@link Rules} says so. It takes no wake lock while listening. Android itself keeps the processor from deep sleep
 * while any app has the microphone open, and that, not the arithmetic, is most of what listening costs.
 */
public final class EarService extends Service {
    static final String STOP = "app.tactwell.STOP";
    private static final String CHANNEL = "listening";
    private static final int NOTE = 1;
    static final int NOTE_AGAIN = 2;
    private static final int FOLLOW_SECONDS = 6;

    /** For the settings screen: what it is doing, or why it couldn't start. */
    static volatile String status = "";
    static volatile boolean on;

    private final Object change = new Object();
    private boolean changed;
    private volatile boolean running;
    private Thread thread;
    private Surroundings around;
    private AudioRecord mic;
    private Spotter spotter;
    private Ear ear;
    private final Rules rules = Rules.fresh();
    private Diary diary;
    private int wrong;
    /** The question on its way and the voice answering it, so that Stop ends both at once. */
    private volatile Call call;
    private volatile Speaker speaker;

    static void start(Context c) {
        Prefs.listen(c, true);
        c.startForegroundService(new Intent(c, EarService.class));
    }

    static void stop(Context c) {
        Prefs.listen(c, false);
        c.stopService(new Intent(c, EarService.class));
    }

    @Override
    public IBinder onBind(Intent intent) {
        return null;
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int id) {
        if (intent != null && STOP.equals(intent.getAction())) {
            Prefs.listen(this, false);
            stopSelf();
            return START_NOT_STICKY;
        }
        try {
            // Android 10 has no microphone type yet; there the plain call is the whole rule
            if (Build.VERSION.SDK_INT >= 30) startForeground(NOTE, note("Starting"), ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE);
            else startForeground(NOTE, note("Starting"));
        } catch (RuntimeException e) {   // Android refuses the microphone to an app that isn't open
            Log.w(Pc.TAG, "listening couldn't start", e);
            status = "Open the app to start listening.";
            again(this);
            stopSelf();
            return START_NOT_STICKY;
        }
        getSystemService(NotificationManager.class).cancel(NOTE_AGAIN);
        if (thread == null) {
            running = on = true;
            diary = new Diary();
            around = new Surroundings(this, this::poke);
            thread = new Thread(this::run, "tactwell-ear");
            thread.start();
        } else {
            poke();                      // a setting changed
        }
        // not "sticky": Android would restart it without the app open, and the microphone isn't allowed then
        return START_NOT_STICKY;
    }

    @Override
    public void onDestroy() {
        if (on) status = "";   // stopped, not failed: the settings screen must not go on saying "Listening"
        running = on = false;
        poke();
        // in the middle of an answer the thread waits for the PC or for the voice: end both now, and it closes the microphone
        Speaker talking = speaker;
        if (talking != null) talking.stop();
        Call asked = call;
        // shortcut: a question still connecting can't be ended, so the microphone may stay open for the 8 s connect timeout; upgrade if that is ever seen
        if (asked != null) new Thread(asked::stop, "tactwell-stop").start();   // closing a connection isn't for the main thread
        if (around != null) around.close();
        if (Prefs.listen(this) && thread != null) again(this);   // ended by Android, not by the user
        super.onDestroy();
    }

    private void poke() {
        synchronized (change) {
            changed = true;
            change.notifyAll();
        }
    }

    /** True when something changed since the last call; waits up to {@code ms} for it. */
    private boolean waitForChange(long ms) {
        synchronized (change) {
            try {
                if (!changed && ms > 0) change.wait(ms);
            } catch (InterruptedException e) {
                Thread.currentThread().interrupt();
            }
            boolean was = changed;
            changed = false;
            return was;
        }
    }

    private void run() {
        try {
            Pc.refreshName(this);
            String why = "";
            boolean look = true;
            short[] batch = new short[Ear.BATCH * 2];
            int batches = 0;
            boolean silenced = false;
            while (running) {
                if (look | waitForChange(0)) {
                    look = false;
                    why = Rules.pause(Prefs.when(this), Prefs.pauseDriving(this), around.now());
                    if (!why.isEmpty()) {
                        closeMic();
                        say(why);
                    }
                }
                if (!why.isEmpty()) {
                    // Android announces everything but the end of a call
                    waitForChange(around.now().call ? 10_000 : 3_600_000);
                    look = true;
                    continue;
                }
                if (mic == null) {
                    openMic();
                    say("Listening for \"Hey " + Prefs.name(this) + "\"");
                }
                SystemClock.sleep(Ear.BATCH * 1000L / Gate.RATE);
                int n = mic.read(batch, 0, batch.length, AudioRecord.READ_NON_BLOCKING);
                if (n < 0) throw new IllegalStateException("the microphone stopped: " + n);
                if (++batches % 4 == 0) {          // every two seconds
                    if (Surroundings.call(this)) look = true;
                    boolean now = mic.getActiveRecordingConfiguration() != null && mic.getActiveRecordingConfiguration().isClientSilenced();
                    if (now != silenced) {
                        silenced = now;
                        say(now ? "Another app is using the microphone" : "Listening for \"Hey " + Prefs.name(this) + "\"");
                    }
                }
                if (batches % 625 == 0) keep();    // every five minutes
                ear.gate.lift(rules.lift(SystemClock.elapsedRealtime()));
                boolean was = ear.taking();
                short[] sentence = ear.feed(batch, n);
                if (!was && ear.taking()) buzz();
                if (sentence != null) answer(sentence);
            }
        } catch (java.io.IOException | RuntimeException e) {
            Log.w(Pc.TAG, "listening stopped", e);
            status = e.getMessage() == null ? "Listening stopped." : e.getMessage();
            fail(status);
            Prefs.listen(this, false);
        } finally {
            closeMic();
            on = false;
            stopSelf();
        }
    }

    /** From here until the answer has played the processor must stay awake; listening itself never asks for that. */
    private void answer(short[] sentence) {
        PowerManager.WakeLock lock = getSystemService(PowerManager.class)
                .newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "tactwell:answer");
        lock.acquire(150_000);
        try {
            say("Asking your PC");
            Speaker speaker = this.speaker = new Speaker(getSystemService(AudioManager.class));
            Call call = this.call = new Call();
            if (!running) return;         // stopped before the two above could be seen
            Pc.Answer a = Pc.ask(this, sentence, ear.following() ? "follow" : "heard", speaker, call);
            speaker.finish();
            if (!running) return;         // stopped meanwhile: no verdict on the name, and the loop closes the microphone
            if (!ear.following() && a.error.isEmpty()) {
                rules.outcome(a.meant, SystemClock.elapsedRealtime());
                if (!a.meant) wrong++;
            }
            if (mic != null) while (mic.read(new short[Ear.BATCH], 0, Ear.BATCH, AudioRecord.READ_NON_BLOCKING) > 0) { /* its own voice */ }
            if (speaker.spoke) ear.answered(FOLLOW_SECONDS);
            else ear.reset();
            say(a.error.isEmpty() ? "Listening for \"Hey " + Prefs.name(this) + "\"" : a.error);
        } finally {
            Speaker over = speaker;
            if (over != null && !running) over.stop();
            speaker = null;
            call = null;
            if (lock.isHeld()) lock.release();
        }
    }

    private void openMic() throws java.io.IOException {
        List<String> names = Prefs.names(this);
        if (spotter == null) {
            spotter = new Spotter(this, names, Prefs.name(this));
            ear = new Ear(spotter, names);
        }
        int bytes = Math.max(Ear.BATCH * 2 * 5, AudioRecord.getMinBufferSize(Gate.RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT));
        try {
            mic = new AudioRecord(MediaRecorder.AudioSource.VOICE_RECOGNITION, Gate.RATE, AudioFormat.CHANNEL_IN_MONO,
                    AudioFormat.ENCODING_PCM_16BIT, bytes);
            mic.startRecording();
            opened = SystemClock.elapsedRealtime();
        } catch (SecurityException | IllegalStateException | IllegalArgumentException e) {
            throw new IllegalStateException("The microphone isn't available. Allow it for this app in Android's settings.", e);
        }
    }

    private void closeMic() {
        keep();
        if (mic != null) {
            mic.release();
            mic = null;
        }
        if (spotter != null) {          // 100 MB of memory given back while it waits
            spotter.close();
            spotter = null;
            ear = null;
        }
    }

    private long opened;

    private void keep() {
        long now = SystemClock.elapsedRealtime();
        double open = mic == null || opened == 0 ? 0 : (now - opened) / 1000.0;
        opened = now;
        diary.add(this, open, ear == null ? 0 : ear.modelSamples / (double) Gate.RATE, ear == null ? 0 : ear.wakes, wrong);
        wrong = 0;
        if (ear != null) {
            ear.modelSamples = 0;
            ear.wakes = 0;
        }
    }

    private void buzz() {
        Vibrator v = getSystemService(Vibrator.class);
        if (v != null) v.vibrate(VibrationEffect.createPredefined(VibrationEffect.EFFECT_CLICK));
    }

    // ---------------------------------------------------------------- notifications

    private void say(String text) {
        if (text.equals(status) || !running) return;
        status = text;
        getSystemService(NotificationManager.class).notify(NOTE, note(text));
    }

    private static void channel(Context c) {
        NotificationChannel ch = new NotificationChannel(CHANNEL, "Always listening", NotificationManager.IMPORTANCE_LOW);
        ch.setDescription("Shown the whole time the microphone is in use.");
        c.getSystemService(NotificationManager.class).createNotificationChannel(ch);
    }

    private Notification note(String text) {
        channel(this);
        PendingIntent open = PendingIntent.getActivity(this, 0, new Intent(this, ListenSettings.class), PendingIntent.FLAG_IMMUTABLE);
        PendingIntent stop = PendingIntent.getService(this, 1, new Intent(this, EarService.class).setAction(STOP), PendingIntent.FLAG_IMMUTABLE);
        Notification.Builder note = new Notification.Builder(this, CHANNEL).setSmallIcon(R.drawable.ic_ear).setContentTitle(text)
                .setContentText("Nothing leaves this phone until it hears the name.").setContentIntent(open).setOngoing(true)
                .setShowWhen(false).setCategory(Notification.CATEGORY_SERVICE)
                .addAction(new Notification.Action.Builder(null, "Stop listening", stop).build());
        if (Build.VERSION.SDK_INT >= 31) note.setForegroundServiceBehavior(Notification.FOREGROUND_SERVICE_IMMEDIATE);
        return note.build();
    }

    private void fail(String why) {
        channel(this);
        PendingIntent open = PendingIntent.getActivity(this, 2, new Intent(this, ListenSettings.class), PendingIntent.FLAG_IMMUTABLE);
        getSystemService(NotificationManager.class).notify(NOTE_AGAIN, new Notification.Builder(this, CHANNEL).setSmallIcon(R.drawable.ic_ear)
                .setContentTitle("Not listening").setContentText(why).setStyle(new Notification.BigTextStyle().bigText(why))
                .setContentIntent(open).setAutoCancel(true).build());
    }

    /** After a restart or when Android ended it: only the user can open the microphone again, with one tap. */
    static void again(Context c) {
        channel(c);
        PendingIntent open = PendingIntent.getActivity(c, 3, new Intent(c, ListenSettings.class).putExtra("listen", true)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK), PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT);
        c.getSystemService(NotificationManager.class).notify(NOTE_AGAIN, new Notification.Builder(c, CHANNEL)
                .setSmallIcon(R.drawable.ic_ear).setContentTitle("Tap to listen again")
                .setContentText("Android stopped it. It needs one tap from you.").setContentIntent(open).setAutoCancel(true).build());
    }
}
