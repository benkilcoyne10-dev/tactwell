package app.tactwell;

/**
 * Stage one of listening: is anyone speaking at all? A few additions and multiplications per sample, run on a batch
 * twice a second, so the speech model (a hundred times the work) stays idle in a quiet room, in a pocket and at night.
 *
 * It follows the room's own noise level, so a fan or a road becomes "quiet" after a few seconds, and counts sound
 * well above that level as speech only when it lasts and isn't hiss. It is meant to say yes too often, never too
 * rarely: the speech model and then the PC decide. No Android in here, so it is tested on a PC.
 */
final class Gate {
    static final int RATE = 16000;
    static final int FRAME = RATE / 50;              // 20 ms
    static final int HOLD_FRAMES = 45;               // stays open 0.9 s after the last loud frame: a pause inside a phrase
    static final int NEED_FRAMES = 3;                // 60 ms of it: a click or a tap on the table is shorter
    static final double QUIETEST = 90;               // 16-bit level; under this nothing across a room is speech
    static final double ABOVE_ROOM = 2.0;

    private double room = 300;
    private double lift = 1;
    private int run;
    private int hold;
    private double level;

    /** Takes {@code n} samples; true when there may be speech in them, or was a moment ago. */
    boolean feed(short[] pcm, int n) {
        boolean open = hold > 0;
        for (int at = 0; at + FRAME <= n; at += FRAME) open |= frame(pcm, at);
        return open;
    }

    private boolean frame(short[] pcm, int at) {
        long sum = 0;
        long square = 0;
        int crossings = 0;
        for (int i = at; i < at + FRAME; i++) {
            sum += pcm[i];
            square += (long) pcm[i] * pcm[i];
            if (i > at && (pcm[i] ^ pcm[i - 1]) < 0) crossings++;
        }
        double mean = (double) sum / FRAME;          // some microphones sit off centre
        level = Math.sqrt(Math.max(0, (double) square / FRAME - mean * mean));
        boolean loud = level > Math.max(QUIETEST, room * ABOVE_ROOM) * lift;
        boolean hiss = crossings > FRAME * 2 / 5;    // water, wind, "sss": no voice crosses zero that often for long
        if (loud && !hiss) {
            if (++run >= NEED_FRAMES) hold = HOLD_FRAMES;
        } else {
            run = 0;
            if (hold > 0) hold--;
        }
        room += (level - room) * (level < room ? 0.1 : 0.002);   // down at once, up over about ten seconds
        return hold > 0;
    }

    /** Someone was speaking within the last {@code frames} frames. */
    boolean heardWithin(int frames) {
        return hold > HOLD_FRAMES - frames;
    }

    /** After false alarms a television, say, has to be louder before the speech model looks at it again. */
    void lift(double times) {
        lift = times;
    }

    double room() {
        return room;
    }
}
