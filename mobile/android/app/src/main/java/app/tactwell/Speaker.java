package app.tactwell;

import android.media.AudioAttributes;
import android.media.AudioFocusRequest;
import android.media.AudioManager;
import android.media.MediaDataSource;
import android.media.MediaPlayer;
import android.util.Log;

import java.util.concurrent.BlockingQueue;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.LinkedBlockingQueue;
import java.util.concurrent.TimeUnit;

/** Plays the pieces of an answer one after the other while music steps back. One per answer. */
final class Speaker implements Pc.Clips {
    private static final byte[] END = new byte[0];

    private final AudioAttributes voice = new AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_ASSISTANT)
            .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH).build();
    private final BlockingQueue<Object[]> waiting = new LinkedBlockingQueue<>();
    private final AudioManager audio;
    private final AudioFocusRequest focus;
    private final Thread thread;
    private volatile boolean stopped;
    boolean spoke;

    Speaker(AudioManager audio) {
        this.audio = audio;
        focus = new AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN_TRANSIENT_MAY_DUCK).setAudioAttributes(voice).build();
        thread = new Thread(this::run, "tactwell-speaker");
        thread.start();
    }

    @Override
    public void clip(byte[] sound, float volume) {
        if (sound.length > 0) waiting.add(new Object[]{sound, volume});
    }

    /** No more pieces are coming: wait until the last one has played. */
    void finish() {
        waiting.add(new Object[]{END, 0f});
        try {
            thread.join(120_000);
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
        }
        stopped = true;
    }

    /** "Stop listening" while it talks: silent at once, and {@link #finish} returns. From any thread. */
    void stop() {
        stopped = true;
        waiting.clear();
        thread.interrupt();
    }

    private void run() {
        try {
            while (!stopped) {
                Object[] next = waiting.take();
                if (next[0] == END) break;
                if (!spoke) audio.requestAudioFocus(focus);
                spoke = true;
                play((byte[]) next[0], (float) next[1]);
            }
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
        } finally {
            audio.abandonAudioFocusRequest(focus);
        }
    }

    private void play(byte[] sound, float volume) throws InterruptedException {
        MediaPlayer p = new MediaPlayer();
        try {
            CountDownLatch over = new CountDownLatch(1);
            p.setAudioAttributes(voice);
            p.setDataSource(new MediaDataSource() {
                @Override
                public int readAt(long at, byte[] into, int from, int size) {
                    if (at >= sound.length) return -1;
                    int n = (int) Math.min(size, sound.length - at);
                    System.arraycopy(sound, (int) at, into, from, n);
                    return n;
                }

                @Override
                public long getSize() {
                    return sound.length;
                }

                @Override
                public void close() {}
            });
            p.setOnCompletionListener(x -> over.countDown());
            p.setOnErrorListener((x, what, extra) -> { over.countDown(); return true; });
            p.setVolume(volume, volume);
            p.prepare();
            p.start();
            over.await(p.getDuration() + 3000L, TimeUnit.MILLISECONDS);
        } catch (java.io.IOException | IllegalStateException e) {
            Log.w(Pc.TAG, "a piece of the answer didn't play", e);
        } finally {
            p.release();
        }
    }
}
