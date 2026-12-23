package app.tactwell;

import java.net.HttpURLConnection;

/** One question on its way to the PC, so that "Stop listening" can end it from another thread, at once. */
final class Call {
    private HttpURLConnection http;
    private boolean stopped;

    /** The connection the question travels on; ended at once when the stop came first. */
    synchronized void on(HttpURLConnection h) {
        http = h;
        if (stopped) h.disconnect();
    }

    synchronized boolean stopped() {
        return stopped;
    }

    /** Closes the connection, so a thread that waits for the answer stops waiting. Not for the main thread. */
    void stop() {
        HttpURLConnection h;
        synchronized (this) {
            stopped = true;
            h = http;
        }
        if (h != null) h.disconnect();
    }
}
