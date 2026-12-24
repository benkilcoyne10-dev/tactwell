package app.tactwell;

import java.util.ArrayList;
import java.util.List;

/** A simulated house for SurroundTiming: Basil's PC capturing the desk speaker's sound in 10 ms packets, a network, the
 *  tablet's clock (running a little fast), and its speaker path (an 80 ms queue, 60 ms of Android, 45 ms of
 *  Bluetooth) on a clock of its own. "err" is how much later than the desk speaker the tablet's desk mic sounds, in ms. */
public class SurroundCheck {
    static final int RATE = 48000, BLOCK = 480;
    static final double PC0 = 5.0e11, TAB0 = 7.0e14;  // each clock's own count at the start

    interface Fn {
        double at(double t);
    }

    static void yes(boolean b, String what) {
        if (!b) throw new AssertionError(what);
    }

    static double sound(double p) {  // the desk speaker's sound at timeline position p
        return 8000 * Math.sin(2 * Math.PI * 440 * p / RATE) + 6000 * Math.sin(2 * Math.PI * 1333 * p / RATE + 1);
    }

    static final class World {
        final SurroundTiming tm = new SurroundTiming();
        double tabPpm = 30, devPpm = -60, lagMs = 340, delayMs = 0, halS = 0.060, btS = 0.045;
        Fn net = t -> 0.012, playing = t -> 1, duck = t -> 1, badPing = t -> 0;
        double now, consumed, lastArrival, nextPing;
        long written, packets;
        final List<double[]> wire = new ArrayList<>();   // [arrival, packet index], in order (one TCP stream)
        final List<double[]> heard = new ArrayList<>();  // per block: [time heard, err ms, peak, extra ms, late frames]

        World(double lagMs) {
            this.lagMs = lagMs;
            tm.hello(RATE);
            tm.setLag(lagMs);
        }

        long local(double t) {
            return (long) (TAB0 + t * 1e9 * (1 + tabPpm * 1e-6));
        }

        void run(double until) {
            double devRate = RATE * (1 + devPpm * 1e-6);
            while (now < until) {
                now += 0.001;
                while ((packets + 1) * 0.01 <= now + 1e-9) {  // the PC: each finished packet goes onto the wire
                    double tCap = packets * 0.01, tSend = tCap + 0.01;
                    if (playing.at(tCap) > 0) {
                        lastArrival = Math.max(lastArrival, tSend + net.at(tSend));
                        wire.add(new double[] {lastArrival, packets});
                    }
                    packets++;
                }
                while (!wire.isEmpty() && wire.get(0)[0] <= now) {  // the network: what has arrived
                    long k = (long) wire.remove(0)[1];
                    short[] pcm = new short[BLOCK];
                    for (int i = 0; i < BLOCK; i++) pcm[i] = (short) Math.round(sound(k * BLOCK + i));
                    tm.audio(k * BLOCK, (long) (PC0 + k * 0.01 * 1e7), pcm, BLOCK, local(now));
                }
                if (now >= nextPing) {  // the clock: 4 ms up, 6 ms back; now and then a slow, lopsided one
                    nextPing = now + (tm.clockCount() < 5 ? 0.1 : 1.0);
                    if (badPing.at(now) > 0) tm.ping(local(now - 0.300), local(now), (long) (PC0 + (now - 0.020) * 1e7));
                    else tm.ping(local(now - 0.010), local(now), (long) (PC0 + (now - 0.006) * 1e7));
                }
                consumed = Math.min(written, consumed + 0.001 * devRate);  // the speaker drains its queue
                while (written - consumed <= 0.080 * RATE - BLOCK) block(devRate);
            }
        }

        void block(double devRate) {
            short[] out = new short[BLOCK];
            long tsFrame = (long) Math.floor(consumed - halS * devRate);  // AudioTrack.getTimestamp, as of now
            if (tsFrame > 0) {
                long presentNs = local(now) + (long) ((written - tsFrame) * 1e9 / RATE) + (long) (btS * 1e9);
                if (tm.render(local(now), presentNs, out, BLOCK, RATE, duck.at(now))) {
                    double at = now + (written - consumed) / devRate + halS + btS;  // when this block is really heard
                    double err = (at - tm.blockStart() / RATE - (lagMs + delayMs) / 1000) * 1000;
                    heard.add(new double[] {at, err, tm.peak(), tm.extraMs(), tm.lateFrames(), tm.blockStart(), out[0],
                                            out[5], out[17]});
                }
            }
            written += BLOCK;
        }

        double worst(double from, double to, double expect) {  // the furthest err strays from `expect`, in ms
            double w = 0;
            int n = 0;
            for (double[] h : heard) {
                if (h[0] < from || h[0] >= to) continue;
                w = Math.max(w, Math.abs(h[1] - expect));
                n++;
            }
            yes(n > 10, "nothing heard between " + from + " and " + to);
            return w;
        }

        double meanPeak(double from, double to) {
            double s = 0;
            int n = 0;
            for (double[] h : heard) {
                if (h[0] < from || h[0] >= to) continue;
                s += h[2];
                n++;
            }
            return n == 0 ? -1 : s / n;
        }

        double[] last() {
            return heard.get(heard.size() - 1);
        }
    }

    public static void main(String[] args) {
        // in line with the desk speaker, clocks drifting apart, a lopsided ping now and then
        World a = new World(340);
        a.badPing = t -> ((int) t) % 5 == 3 ? 1 : 0;
        a.run(15);
        yes(a.worst(4, 15, 0) < 1.5, "in line within 1.5 ms: " + a.worst(4, 15, 0));
        yes(a.tm.snaps() == 0 && a.tm.lateFrames() == 0 && a.tm.extraMs() == 0, "no jumps, nothing late");
        yes(a.tm.spareMs() > 100 && a.tm.spareMs() < 160, "about 130 ms in hand: " + a.tm.spareMs());
        yes(Math.abs(a.tm.rttMs() - 10) < 0.5, "the fastest round trip: " + a.tm.rttMs());
        double[] ages = a.tm.ages();  // each packet came 12 ms after its capture
        yes(ages != null && ages[0] > 9 && ages[2] < 15 && a.tm.ages() == null, "packets' age: " + (ages == null ? "none" : ages[0] + ".." + ages[2]));
        double gain = Math.pow(10, -6 / 20.0);  // the desk mic plays 6 dB under full scale by default
        for (int i = a.heard.size() - 200; i < a.heard.size(); i++) {  // and it's the desk speaker's own sound
            double[] h = a.heard.get(i);
            yes(Math.abs(h[6] - gain * sound(h[5])) < 60, "sample 0 of a block: " + h[6] + " vs " + gain * sound(h[5]));
            yes(Math.abs(h[7] - gain * sound(h[5] + 5)) < 60, "sample 5");
            yes(Math.abs(h[8] - gain * sound(h[5] + 17)) < 80, "sample 17");
        }

        // a speaker whose clock runs fast: followed, never drifting off
        World b = new World(340);
        b.devPpm = 150;
        b.tabPpm = -40;
        b.run(40);
        yes(b.worst(5, 40, 0) < 1.5, "a fast speaker clock stays in line: " + b.worst(5, 40, 0));
        yes(b.tm.snaps() == 0, "by bending, not jumping");

        // one stall on its own (packets held for half a second): a gap in the music and nothing more. It stays in
        // line with the desk speaker, and the sound comes back in over 50 ms, not with a click
        World c = new World(340);
        c.net = t -> t >= 5.0 && t < 5.3 ? 0.400 : 0.012;
        c.run(5.3);
        double before = c.meanPeak(4, 5.2);
        c.run(12);
        int late = c.tm.lateFrames();
        yes(late > 10 && c.tm.stalls() == 1 && c.tm.extraMs() == 0, "one stall, and no playing later for it: late "
            + late + ", stalls " + c.tm.stalls() + ", extra " + c.tm.extraMs());
        yes(c.worst(4, 12, 0) < 1.5 && c.tm.snaps() == 0, "in line all the way through: " + c.worst(4, 12, 0));
        yes(c.meanPeak(5.62, 5.78) == 0, "the gap is silence: " + c.meanPeak(5.62, 5.78));
        yes(Math.abs(c.meanPeak(6.2, 8) / before - 1) < 0.05, "and the music is back after it: " + c.meanPeak(6.2, 8) / before);

        // stalls that keep coming (a second one must not leave it playing half a second late): each is only a gap, and it never
        // leaves the desk speaker's line
        World c2 = new World(340);
        c2.net = t -> (t >= 5.0 && t < 5.3) || (t >= 8.0 && t < 8.3) || (t >= 15.0 && t < 15.7) ? 0.700 : 0.012;
        c2.run(20);
        yes(c2.tm.stalls() == 3 && c2.tm.extraMs() == 0, "three stalls, no playing later: " + c2.tm.stalls()
            + ", extra " + c2.tm.extraMs());
        yes(c2.worst(4, 20, 0) < 1.5 && c2.tm.snaps() == 0, "in line through all three: " + c2.worst(4, 20, 0));

        // late for seconds on end with little in hand (hi-fi): it plays later while that lasts, then comes all the
        // way back, not stopping 30 ms short
        World c3 = new World(280);
        c3.net = t -> t >= 5.0 && t < 12.0 ? 0.200 : 0.012;
        c3.run(11);
        double extra = c3.tm.extraMs();
        yes(extra > 80 && extra < 250, "seconds of late sound: it plays later, " + extra);
        c3.run(60);
        yes(c3.tm.extraMs() == 0 && c3.worst(50, 60, 0) < 1.5,
            "all the way back in line: " + c3.tm.extraMs() + " / " + c3.worst(50, 60, 0));

        // the same with hardly anything in hand to begin with (it must not stay 13-35 ms late after a hiccup)
        World c4 = new World(235);
        c4.net = t -> t >= 5.0 && t < 12.0 ? 0.100 : 0.012;
        c4.run(11);
        yes(c4.tm.extraMs() > 30, "late sound: it plays later, " + c4.tm.extraMs());
        c4.run(90);
        yes(c4.tm.extraMs() < 10 && c4.worst(80, 90, c4.tm.extraMs()) < 1.5,
            "back to within 10 ms of the line: " + c4.tm.extraMs());

        // a speaker path slower than the desk speaker's: it can't be early enough, so it plays as soon as it can, steadily
        World d = new World(120);
        d.run(3);
        late = d.tm.lateFrames();
        extra = d.tm.extraMs();
        yes(extra > 95 && extra < 150, "about 117 ms behind: " + extra);
        d.run(60);
        double settled = d.tm.extraMs();  // it may ease a few ms back off, down to the 20 ms it keeps in hand
        yes(d.tm.lateFrames() == late && settled <= extra && extra - settled < 35,
            "and stays there without stuttering: late " + (d.tm.lateFrames() - late) + ", " + extra + " to " + settled);
        yes(d.worst(55, 60, settled) < 2, "steady: " + d.worst(55, 60, settled));

        // a pause between songs: silence, then the next song lands in line, not early and not "late"
        World e = new World(340);
        e.playing = t -> t < 4 || t >= 7.5 ? 1 : 0;
        e.run(12);
        yes(e.meanPeak(4.6, 7.7) == 0, "silence in the pause: " + e.meanPeak(4.6, 7.7));
        yes(e.meanPeak(8.1, 12) > 2500, "the next song plays: " + e.meanPeak(8.1, 12));
        yes(e.worst(8.1, 12, 0) < 1.5 && e.tm.lateFrames() == 0 && e.tm.extraMs() == 0 && e.tm.snaps() == 0,
            "and lands in line: " + e.worst(8.1, 12, 0));
        yes(e.tm.flowing(e.local(12), 20_000_000_000L) && !e.tm.flowing(e.local(40), 20_000_000_000L),
            "20 s after the last packet there's nothing to keep a speaker open for");
        yes(!new SurroundTiming().flowing(e.local(12), 20_000_000_000L), "nor before the first");
        // hi-fi takes the speaker only while something is audible, and gives it back 4 s after
        yes(e.tm.heard(e.local(12), 4_000_000_000L), "a song counts");
        SurroundTiming q = new SurroundTiming();
        q.audio(0, 500_000_000L, new short[BLOCK], BLOCK, 1_000_000_000L);
        q.silence(BLOCK, 500_100_000L, BLOCK, 1_010_000_000L);
        yes(!q.heard(1_020_000_000L, 4_000_000_000L), "silence and a paused song don't");
        short[] loud = new short[BLOCK];
        loud[7] = 900;
        q.audio(2 * BLOCK, 500_200_000L, loud, BLOCK, 1_030_000_000L);
        yes(q.heard(4_000_000_000L, 4_000_000_000L) && !q.heard(5_100_000_000L, 4_000_000_000L), "gone after 4 s");
        yes(SurroundTiming.duckFor("Music downstairs: not listening") == 1, "hi-fi music is never dipped");

        // The user's trim, a re-measured desk speaker, talking to Basil at the station, and "surround off"
        World f = new World(340);
        f.duck = t -> t >= 9 && t < 12 ? 0.15 : 1;
        f.run(6);
        f.tm.setDelay(50);  // "the tablet's a touch early": 50 ms later
        f.delayMs = 50;
        f.run(8);
        yes(f.worst(6.6, 8, 0) < 1.5, "50 ms later, at once: " + f.worst(6.6, 8, 0));
        yes(f.tm.snaps() == 0, "a trim is a quick dip, not a fault");
        f.tm.setLag(300);  // lined up again upstairs: the desk speaker is 40 ms quicker than thought
        f.lagMs = 300;
        f.run(9);
        yes(f.worst(8.6, 9, 0) < 1.5, "it follows the desk speaker's new delay: " + f.worst(8.6, 9, 0));
        double full = f.meanPeak(8.7, 9);
        f.run(16);
        double ducked = f.meanPeak(10.2, 12.1), back = f.meanPeak(14.5, 16);
        yes(Math.abs(ducked / full - 0.15) < 0.03, "down under Basil's voice: " + ducked / full);
        yes(Math.abs(back / full - 1) < 0.05, "and back up after: " + back / full);
        f.tm.setMaster(0.5);  // the desk speaker turned down
        f.run(17);
        yes(Math.abs(f.meanPeak(16.3, 17) / full - 0.5) < 0.05, "it follows the desk speaker's volume");
        f.tm.fadeTo(0);  // "surround off"
        f.run(17.6);
        yes(f.tm.silent() && f.last()[2] == 0, "faded out in 0.3 s");

        // the clock: three round trips before it's trusted, and a PC that restarted starts it over
        SurroundTiming g = new SurroundTiming();
        g.ping(1_000_000_000L, 1_010_000_000L, 500_000_000L);
        g.ping(1_100_000_000L, 1_112_000_000L, 501_000_000L);
        yes(!g.clockReady(), "two round trips: not yet");
        short[] out = new short[BLOCK];
        g.audio(0, 500_000_000L, new short[BLOCK], BLOCK, 1_100_000_000L);
        yes(!g.render(1_200_000_000L, 1_300_000_000L, out, BLOCK, RATE, 1), "nothing plays before the clock is known");
        g.ping(1_200_000_000L, 1_209_000_000L, 502_000_000L);
        yes(g.clockReady() && g.clockCount() == 3, "three: ready");
        yes(g.render(1_300_000_000L, 1_400_000_000L, out, BLOCK, RATE, 1), "now it plays");
        g.ping(1_300_000_000L, 1_310_000_000L, 20_000_000L);  // the PC's clock began again
        yes(g.clockCount() == 1 && !g.clockReady(), "a restarted PC: the clock starts over");
        g.hello(44100);
        yes(g.rate() == 44100 && Double.isNaN(g.blockStart()) && g.extraMs() == 0, "a new stream starts clean");

        // the music's level for what the station is doing, from ListenService's own status lines
        yes(SurroundTiming.duckFor("Listening for \"Hey Basil\" · desk mic OfficeCore Luna") == 1, "idle: full");
        yes(SurroundTiming.duckFor("Waiting for the desk mic (Bluetooth)…") == 1, "no desk mic: nothing to dip for");
        yes(SurroundTiming.duckFor("Off") == 1 && SurroundTiming.duckFor(null) == 1, "not listening");
        yes(SurroundTiming.duckFor("Listening…") == SurroundTiming.LISTEN_DUCK, "the user is asking");
        yes(SurroundTiming.duckFor("Thinking… (heard \"what time is it\")") == SurroundTiming.LISTEN_DUCK, "thinking");
        yes(SurroundTiming.duckFor("Speaking…") == SurroundTiming.SPEAK_DUCK, "under Basil's voice");
        yes(SurroundTiming.duckFor("Go ahead…") == SurroundTiming.SPEAK_DUCK, "the follow-up window");
        System.out.println("ok");
    }
}
