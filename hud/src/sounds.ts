import { soundAllowed } from "./ambience";
import { getPref } from "./prefs";

/** UI sounds, synthesized with Web Audio (no files): a soft blip when a message goes, a two-note chime when
 *  something worked, a gentle pair for a heads-up and a low falling note for an error. JARVIS-quiet: short and
 *  low in level. Off per screen in Systems, silent in quiet hours, never on a wall display at night. */
export type Sound = "send" | "confirm" | "headsup" | "error";

type Note = { from: number; to: number; at: number; dur: number; wave: OscillatorType; level: number };
const NOTES: Record<Sound, Note[]> = {
  send: [{ from: 620, to: 880, at: 0, dur: 0.07, wave: "sine", level: 0.03 }],
  confirm: [{ from: 784, to: 784, at: 0, dur: 0.09, wave: "sine", level: 0.035 },
    { from: 1175, to: 1175, at: 0.085, dur: 0.18, wave: "sine", level: 0.03 }],
  headsup: [{ from: 523, to: 523, at: 0, dur: 0.12, wave: "triangle", level: 0.04 },
    { from: 659, to: 659, at: 0.11, dur: 0.2, wave: "triangle", level: 0.035 }],
  error: [{ from: 330, to: 247, at: 0, dur: 0.22, wave: "triangle", level: 0.045 }],
};

let ctx: AudioContext | null = null;
let where = { quiet: false, wall: false };
let last = 0;

/** The app tells the sounds whether it's quiet hours and whether this screen is a wall display. */
export function setSoundContext(c: { quiet: boolean; wall: boolean }): void {
  where = c;
}

export function play(kind: Sound): void {
  if (!soundAllowed({ on: getPref("sounds"), quiet: where.quiet, wall: where.wall, hour: new Date().getHours() })) return;
  // browsers only allow audio after the first tap; before that, stay silent rather than warn
  const activated = (navigator as Navigator & { userActivation?: { hasBeenActive: boolean } }).userActivation?.hasBeenActive;
  if (activated === false) return;
  const now = performance.now();
  if (now - last < 120) return; // two events at once make one sound
  last = now;
  try {
    ctx = ctx ?? new AudioContext();
    if (ctx.state === "suspended") void ctx.resume();
    const t0 = ctx.currentTime + 0.01;
    for (const n of NOTES[kind]) {
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.type = n.wave;
      osc.frequency.setValueAtTime(n.from, t0 + n.at);
      if (n.to !== n.from) osc.frequency.exponentialRampToValueAtTime(n.to, t0 + n.at + n.dur);
      gain.gain.setValueAtTime(0.0001, t0 + n.at);
      gain.gain.exponentialRampToValueAtTime(n.level, t0 + n.at + 0.008);
      gain.gain.exponentialRampToValueAtTime(0.0001, t0 + n.at + n.dur);
      osc.connect(gain).connect(ctx.destination);
      osc.start(t0 + n.at);
      osc.stop(t0 + n.at + n.dur + 0.03);
    }
  } catch {
    /* no audio on this device: silent */
  }
}
