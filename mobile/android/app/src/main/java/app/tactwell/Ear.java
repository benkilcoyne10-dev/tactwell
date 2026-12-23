package app.tactwell;

import java.util.List;

/**
 * From microphone batches to "the wake words were said, and here is the sentence". Nothing leaves the phone in here.
 * The speech model sees sound only while the {@link Gate} is open, plus the second before it opened, so the start of
 * "hey" isn't lost. No Android in here: tested on a PC with a stand-in for the model.
 */
final class Ear {
    /** The small speech model, limited to the wake words. */
    interface Model {
        void reset();

        /** Hear {@code n} samples; what it makes of the phrase so far. */
        String hear(short[] pcm, int n);
    }

    static final int BATCH = Gate.RATE * 48 / 100;          // the phone looks twice a second
    static final int KEEP = Gate.RATE * 2;                  // two seconds from before the wake go along with the sentence
    static final int BEFORE = Gate.RATE;                    // of which the model hears the last one
    static final int LONGEST = Gate.RATE * 15;
    static final int END_FRAMES = 40;                       // 0.8 s without speech ends a sentence
    static final int WAIT = Gate.RATE * 7 / 2;              // "Hey …" and then thinking: 3.5 s before it goes as it is

    private final Model model;
    private final List<String> names;
    final Gate gate = new Gate();

    private final short[] kept = new short[KEEP];
    private int keptAt;
    private int keptN;
    private boolean modelOn;
    private short[] sentence;
    private int sentenceN;
    private int wakeAt;
    private boolean spoke;
    private int follow;                                     // samples left in which a reply needs no wake words
    private boolean following;

    long modelSamples;                                      // how much sound the model had to look at, for the log
    int wakes;

    Ear(Model model, List<String> names) {
        this.model = model;
        this.names = names;
    }

    /** Between the wake words and the end of the sentence. */
    boolean taking() {
        return sentence != null;
    }

    /** The sentence needed no wake words: it came right after an answer. */
    boolean following() {
        return following;
    }

    /** After an answer, for {@code seconds}, the next sentence counts without the wake words. */
    void answered(int seconds) {
        reset();
        follow = seconds * Gate.RATE;
    }

    void reset() {
        sentence = null;
        modelOn = false;
        keptN = 0;
        follow = 0;
    }

    /** Takes a batch. Null, or a finished sentence with the wake words in it, for the PC. */
    short[] feed(short[] pcm, int n) {
        boolean open = gate.feed(pcm, n);
        if (sentence != null) return take(pcm, n);
        if (follow > 0) {
            follow -= n;
            if (open && gate.heardWithin(END_FRAMES)) {
                following = true;
                begin();
                return take(pcm, n);
            }
            keep(pcm, n);
            return null;
        }
        if (!open) {
            modelOn = false;
            keep(pcm, n);
            return null;
        }
        String heard;
        if (!modelOn) {
            modelOn = true;
            model.reset();
            short[] before = last(BEFORE);
            if (before.length > 0) hear(before, before.length);
        }
        heard = hear(pcm, n);
        if (!Words.said(heard, names)) {
            keep(pcm, n);
            return null;
        }
        wakes++;
        following = false;
        begin();
        return take(pcm, n);
    }

    private String hear(short[] pcm, int n) {
        modelSamples += n;
        return model.hear(pcm, n);
    }

    private void begin() {
        short[] before = last(KEEP);
        sentence = new short[KEEP + LONGEST];
        System.arraycopy(before, 0, sentence, 0, before.length);
        sentenceN = before.length;
        wakeAt = -1;
        spoke = following;
        modelOn = false;
        keptN = 0;
        follow = 0;
    }

    private short[] take(short[] pcm, int n) {
        int room = Math.min(n, sentence.length - sentenceN);
        System.arraycopy(pcm, 0, sentence, sentenceN, room);
        sentenceN += room;
        if (wakeAt < 0) wakeAt = sentenceN;                 // the batch with the wake words themselves
        else if (gate.heardWithin(BATCH / Gate.FRAME)) spoke = true;
        boolean quiet = !gate.heardWithin(END_FRAMES);
        boolean over = quiet && (spoke || sentenceN - wakeAt >= WAIT);
        if (!over && sentenceN < sentence.length) return null;
        short[] done = java.util.Arrays.copyOf(sentence, sentenceN);
        sentence = null;
        return done;
    }

    private void keep(short[] pcm, int n) {
        for (int i = Math.max(0, n - KEEP); i < n; i++) {
            kept[keptAt] = pcm[i];
            keptAt = (keptAt + 1) % KEEP;
        }
        keptN = Math.min(KEEP, keptN + n);
    }

    private short[] last(int samples) {
        int n = Math.min(samples, keptN);
        short[] out = new short[n];
        for (int i = 0; i < n; i++) out[i] = kept[(keptAt - n + i + KEEP) % KEEP];
        return out;
    }
}
