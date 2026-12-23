package app.tactwell;

/** When the phone may listen, and how it calms down after false alarms. No Android in here: tested on a PC. */
final class Rules {
    static final String ALWAYS = "always";
    static final String CHARGING = "charging";
    static final String HOME = "home";

    /** The phone right now. */
    static final class Now {
        boolean charging;
        boolean home;
        boolean driving;
        boolean call;
        boolean saver;
    }

    static final int FALSE_BEFORE_QUIET = 2;
    static final long QUIET_MS = 10 * 60_000;

    private int wrong;
    private long quietUntil;

    private Rules() {}

    static Rules fresh() {
        return new Rules();
    }

    /** "" to listen, else why not, in words for the notification. The microphone is closed while there is a reason. */
    static String pause(String when, boolean pauseDriving, Now now) {
        if (now.call) return "Paused during your call";
        if (now.driving && pauseDriving) return "Paused while you drive";
        if (CHARGING.equals(when) && !now.charging) return "Waiting until the phone is charging";
        if (HOME.equals(when) && !now.home) return "Waiting until you are home";
        if (now.saver && !now.charging) return "Paused: Battery Saver is on";
        return "";
    }

    /** What the PC made of a wake: a real one, or words that weren't for the assistant. */
    void outcome(boolean meant, long nowMs) {
        if (meant) {
            wrong = 0;
            quietUntil = 0;
        } else if (++wrong >= FALSE_BEFORE_QUIET) {
            wrong = 0;
            quietUntil = nowMs + QUIET_MS;
        }
    }

    /** How much louder than usual speech must be just now (a television kept waking it). */
    double lift(long nowMs) {
        return nowMs < quietUntil ? 2 : 1;
    }
}
