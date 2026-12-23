package app.tactwell;

import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;
import java.util.Random;

/** The listening rules, checked without a phone: run by tests/test_mobile_android.py with a plain JDK. */
public final class EarCheck {
    private static final List<String> NAME = List.of("tact well");
    private static final Random R = new Random(7);

    /** A stand-in for the speech model: "hears" the name when the loud 300 Hz tone is in what it was given. */
    private static final class Fake implements Ear.Model {
        int resets;
        long heard;
        boolean name;

        @Override
        public void reset() {
            resets++;
            name = false;
        }

        @Override
        public String hear(short[] pcm, int n) {
            heard += n;
            for (int i = 0; i < n; i++) if (pcm[i] > 9000) name = true;
            return name ? "hey tact well" : "[unk]";
        }
    }

    public static void main(String[] a) {
        gate();
        words();
        rules();
        sentence();
        follow();
        longest();
        System.out.println("ok");
    }

    private static void gate() {
        Gate g = new Gate();
        is(!open(g, noise(5, 40)), "a quiet room keeps it shut");
        is(open(g, tone(0.4, 220, 1500)), "a voice opens it");
        is(!open(new Gate(), noise(5, 40), tone(0.03, 220, 6000)), "a click doesn't");
        Gate fan = new Gate();
        feed(fan, noise(20, 900));
        is(!feed(fan, noise(1, 900)), "a steady fan becomes quiet");
        is(open(fan, tone(0.4, 220, 5000)), "and a voice over the fan opens it");
        Gate dc = new Gate();
        short[] off = noise(3, 20);
        for (int i = 0; i < off.length; i++) off[i] += 3000;
        is(!feed(dc, off), "a microphone that sits off centre is still quiet");
        Gate tv = new Gate();
        tv.lift(2);
        feed(tv, noise(3, 40));
        is(!feed(tv, tone(0.4, 220, 200)), "after false alarms it wants more");
    }

    private static void words() {
        is(Words.grammar(NAME).equals("[\"hey tact well\", \"okay tact well\", \"[unk]\"]"), Words.grammar(NAME));
        is(Words.said("[unk] hey tact well", NAME) && Words.said("Okay, Tact Well!", NAME), "both openings count");
        is(!Words.said("tact well", NAME) && !Words.said("hey tact wellness", NAME) && !Words.said("they tact well", NAME)
                && !Words.said("hey", NAME) && !Words.said("", NAME) && !Words.said(null, NAME), "nothing less counts");
        is(!Words.said("hey ", List.of("")), "an empty name matches nothing");
        is(Words.each(List.of("Tact-Well")).equals(List.of("tact", "well")), "word by word");
        is(Words.grammar(List.of("a\"], [\"x")).equals("[\"hey a x\", \"okay a x\", \"[unk]\"]"), "a name can't break out of the list");
    }

    private static void rules() {
        Rules.Now n = new Rules.Now();
        is(Rules.pause(Rules.ALWAYS, true, n).isEmpty(), "always");
        is(!Rules.pause(Rules.CHARGING, true, n).isEmpty() && !Rules.pause(Rules.HOME, true, n).isEmpty(), "waits");
        n.charging = n.home = true;
        is(Rules.pause(Rules.CHARGING, true, n).isEmpty() && Rules.pause(Rules.HOME, true, n).isEmpty(), "goes on");
        n.driving = true;
        is(!Rules.pause(Rules.ALWAYS, true, n).isEmpty() && Rules.pause(Rules.ALWAYS, false, n).isEmpty(), "driving is a choice");
        n.driving = false;
        n.call = true;
        is(!Rules.pause(Rules.ALWAYS, false, n).isEmpty(), "never during a call");
        n.call = false;
        n.saver = true;
        is(Rules.pause(Rules.ALWAYS, true, n).isEmpty(), "Battery Saver on a charger is fine");
        n.charging = false;
        is(!Rules.pause(Rules.ALWAYS, true, n).isEmpty(), "and off a charger it isn't");
        Rules r = Rules.fresh();
        r.outcome(false, 0);
        is(r.lift(1) == 1, "one false alarm changes nothing");
        r.outcome(false, 1);
        is(r.lift(2) == 2 && r.lift(1 + Rules.QUIET_MS) == 1, "two do, for ten minutes");
        r.outcome(false, 5);
        r.outcome(false, 6);
        r.outcome(true, 7);
        is(r.lift(8) == 1, "a real one ends that");
    }

    private static void sentence() {
        Fake m = new Fake();
        Ear e = new Ear(m, NAME);
        is(run(e, noise(30, 40)).isEmpty() && m.heard == 0, "the speech model never runs in a quiet room");
        List<short[]> other = run(e, tone(2, 220, 3000), noise(3, 40));
        is(other.isEmpty() && m.heard > 0 && e.wakes == 0, "talk without the name stays on the phone");
        List<short[]> got = run(e, tone(0.8, 300, 12000), tone(1.5, 220, 3000), noise(3, 40));
        is(got.size() == 1 && e.wakes == 1, "one sentence");
        double s = got.get(0).length / (double) Gate.RATE;
        is(s > 2.3 && s < 5.5, "with the name, the words and little else: " + s);
        int loud = 0;
        for (short v : got.get(0)) if (v > 9000) loud++;
        is(loud > 0, "the name itself goes along, so the PC can check it");
        is(!e.taking(), "and it listens again");
        got = run(e, noise(2, 40), tone(0.8, 300, 12000), noise(1.5, 40), tone(1, 220, 3000), noise(3, 40));
        is(got.size() == 1 && got.get(0).length > Gate.RATE * 3, "a pause after the name is waited for");
        got = run(e, noise(2, 40), tone(0.8, 300, 12000), noise(6, 40));
        is(got.size() == 1, "the name alone goes too");
    }

    private static void follow() {
        Fake m = new Fake();
        Ear e = new Ear(m, NAME);
        run(e, noise(2, 40));
        e.answered(6);
        List<short[]> got = run(e, noise(1, 40), tone(1, 220, 3000), noise(2, 40));
        is(got.size() == 1 && e.following() && m.heard == 0, "right after an answer no name is needed");
        e.answered(6);
        run(e, noise(7, 40));
        is(run(e, tone(1, 220, 3000), noise(2, 40)).isEmpty(), "six seconds later it is");
    }

    private static void longest() {
        Ear e = new Ear(new Fake(), NAME);
        run(e, noise(2, 40));
        List<short[]> got = run(e, tone(0.8, 300, 12000), speechLike(16));
        is(!got.isEmpty() && got.get(0).length <= Ear.KEEP + Ear.LONGEST, "a radio can't hold it open for ever");
    }

    // ---------------------------------------------------------------- sounds

    private static List<short[]> run(Ear e, short[]... sounds) {
        List<short[]> out = new ArrayList<>();
        for (short[] s : sounds) {
            for (int at = 0; at < s.length; at += Ear.BATCH) {
                short[] batch = Arrays.copyOfRange(s, at, Math.min(s.length, at + Ear.BATCH));
                short[] done = e.feed(batch, batch.length);
                if (done != null) out.add(done);
            }
        }
        return out;
    }

    private static boolean open(Gate g, short[]... sounds) {
        boolean open = false;
        for (short[] s : sounds) open = feed(g, s);
        return open;
    }

    private static boolean feed(Gate g, short[] s) {
        return g.feed(s, s.length);
    }

    private static short[] noise(double seconds, int level) {
        short[] out = new short[(int) (seconds * Gate.RATE)];
        for (int i = 0; i < out.length; i++) out[i] = (short) (R.nextGaussian() * level);
        return out;
    }

    private static short[] tone(double seconds, int hz, int level) {
        short[] out = new short[(int) (seconds * Gate.RATE)];
        for (int i = 0; i < out.length; i++) out[i] = (short) (level * Math.sin(2 * Math.PI * hz * i / Gate.RATE));
        return out;
    }

    private static short[] speechLike(double seconds) {
        short[] out = tone(seconds, 220, 4000);
        for (int i = 0; i < out.length; i++) out[i] *= i / (Gate.RATE / 4) % 2;
        return out;
    }

    private static void is(boolean ok, String what) {
        if (!ok) throw new AssertionError(what);
    }
}
