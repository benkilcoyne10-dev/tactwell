import { useCallback, useEffect, useRef, useState, type PointerEvent } from "react";
import { api } from "./api";
import { CLIENT_ID } from "./useBasil";
import type { Basil } from "./useBasil";
import { encodeWav } from "./lib";
import { describeMicError, openMic, type Mic } from "./recorder";
import { appBridge, inAppStation } from "./station";
import { HEARD0, hear, onRelease, slidOff, verdict } from "./talk";

export const TALK_EVENT = "basil:talk";
/** Start talking from anywhere on the phone (the home screen's orb). Call it inside the tap. */
export const startTalk = () => window.dispatchEvent(new Event(TALK_EVENT));

type Phase = "off" | "listening" | "sending" | "answer" | "trouble" | "down";
type Reply = { heard: string; reply: string; handled_by: string };
const IN_APP = typeof navigator !== "undefined" && inAppStation(navigator.userAgent);
const wavBody = (s: Float32Array) => ({ method: "POST", body: new Blob([encodeWav(s, 16000).buffer as ArrayBuffer], { type: "audio/wav" }),
  headers: { "Content-Type": "audio/wav" } });
const buzz = (ms: number) => { navigator.vibrate?.(ms); };

/** The phone's talk button. Hold it and let go to send, or tap it and stop talking. The words so far come from the
 *  user's own PC while the mic is open; nothing goes to a speech service. */
export function useTalk(basil: Basil) {
  const [phase, setPhase] = useState<Phase>("off");
  const [held, setHeld] = useState(false);
  const [cancel, setCancel] = useState(false); // the finger slid off: letting go sends nothing
  const [mute, setMute] = useState(false); // open, but the phone gives no sound until a tap
  const [words, setWords] = useState("");
  const [note, setNote] = useState(""); // the answer, or what went wrong
  const run = useRef(0); // each talk has a number; answers to an older one are dropped
  const mic = useRef<Mic | null>(null);
  const phaseRef = useRef(phase);
  phaseRef.current = phase;
  const heldRef = useRef(false);
  const finger = useRef<{ at: number; x: number; y: number; fresh: boolean; off: boolean } | null>(null);
  const live = useRef(basil);
  live.current = basil;

  const hold = (on: boolean) => { heldRef.current = on; setHeld(on); };
  const shut = useCallback(() => {
    const m = mic.current;
    mic.current = null;
    live.current.micLevel.current = 0;
    live.current.setListening(false);
    return m?.stop();
  }, []);

  const close = useCallback(() => {
    run.current++;
    void shut();
    setPhase("off"); setCancel(false); setMute(false);
  }, [shut]);

  const finish = useCallback(async () => {
    if (!mic.current) return;
    const mine = run.current;
    buzz(20);
    setPhase("sending");
    const clip = await shut();
    const say = (p: Phase, text: string) => { if (mine === run.current) { setPhase(p); setNote(text); } };
    if (!clip || clip.length < 16000 * 0.3) return say("trouble", "That was too short. Hold the button while you talk, or tap it and pause when you're done.");
    try {
      const r = await api<Reply>(`/api/voice?room=living_room&client=${CLIENT_ID}&pressed=1`, wavBody(clip));
      if (mine === run.current && r.heard) setWords(r.heard);
      if (r.handled_by === "error") say("trouble", r.reply || "Something went wrong on the PC.");
      else if (!r.heard) say("trouble", "I didn't catch that. Try again a little closer to the phone.");
      else say("answer", r.reply);
    } catch (e) {
      say("trouble", (e as Error).message);
    }
  }, [shut]);

  const start = useCallback((byHold: boolean) => {
    const b = live.current;
    if (mic.current) return;
    if (IN_APP) { appBridge()?.talk(); return; }
    if (b.micOpen) { window.dispatchEvent(new CustomEvent("basil:prefill", { detail: "" })); return; } // hands-free is already listening
    const mine = ++run.current;
    setWords(""); setNote(""); setCancel(false); setMute(false);
    if (!b.connected) { setPhase("down"); return; }
    b.stopSpeaking();
    hold(byHold);
    buzz(12);
    let heard = HEARD0;
    let m: Mic;
    try {
      m = openMic((level, ms) => {
        if (mic.current !== m) return;
        live.current.micLevel.current = level;
        setMute(false);
        heard = hear(heard, level, ms);
        const end = verdict(heard, heldRef.current);
        if (end === "send") void finish();
        else if (end === "close") close();
      });
    } catch (e) { setPhase("trouble"); setNote(describeMicError(e)); return; }
    mic.current = m;
    setPhase("listening");
    b.setListening(true);
    m.ready.then(() => window.setTimeout(() => { if (mic.current === m && !m.got()) setMute(true); }, 1200),
      (e) => { if (mine !== run.current) return; void shut(); setPhase("trouble"); setNote(describeMicError(e)); });
    // the words so far, one small ask at a time; an older PC without this route simply shows none
    const listen = async () => {
      if (mic.current !== m) return;
      if (heard.speechMs > 300) {
        // shortcut: only the last 25 s are read again each time, so a longer talk shows its latest part
        const r = await api<{ text: string }>("/api/voice/partial", wavBody(m.soFar(25))).catch(() => null);
        if (mic.current !== m || !r) return;
        if (r.text) setWords(r.text);
      }
      window.setTimeout(() => void listen(), 600);
    };
    void listen();
  }, [close, finish, shut]);

  useEffect(() => {
    const on = () => (mic.current ? void finish() : start(false));
    window.addEventListener(TALK_EVENT, on);
    return () => window.removeEventListener(TALK_EVENT, on);
  }, [start, finish]);
  useEffect(() => {
    // leaving the app mid-sentence never leaves the mic open behind the user's back; Escape and Back close it too
    const away = () => { if (document.hidden && mic.current) close(); };
    const key = (e: KeyboardEvent) => { if (e.key === "Escape" && phaseRef.current !== "off") close(); };
    document.addEventListener("visibilitychange", away);
    window.addEventListener("keydown", key);
    return () => { document.removeEventListener("visibilitychange", away); window.removeEventListener("keydown", key); void shut(); };
  }, [shut, close]);

  /** Spread on the button. */
  const press = {
    onPointerDown: (e: PointerEvent<HTMLElement>) => {
      if (e.button) return;
      e.currentTarget.setPointerCapture?.(e.pointerId); // sliding off still ends the press here
      finger.current = { at: Date.now(), x: e.clientX, y: e.clientY, fresh: !mic.current, off: false };
      if (!mic.current) start(true);
    },
    onPointerMove: (e: PointerEvent<HTMLElement>) => {
      const f = finger.current;
      if (!f || !mic.current) return;
      const off = slidOff(e.clientX - f.x, e.clientY - f.y);
      if (off !== f.off) { f.off = off; setCancel(off); if (off) buzz(8); }
    },
    onPointerUp: () => {
      const f = finger.current, m = mic.current;
      finger.current = null;
      if (!f || !m) return;
      if (f.off) close();
      else if (!m.got()) { m.wake(); hold(false); }
      else if (!f.fresh || onRelease(Date.now() - f.at, true) === "send") void finish();
      else hold(false);
    },
    onPointerCancel: () => { finger.current = null; setCancel(false); if (mic.current) hold(false); },
    // a keyboard or a screen reader presses without a pointer
    onClick: (e: React.MouseEvent) => { if (e.detail === 0) startTalk(); },
    onContextMenu: (e: React.MouseEvent) => e.preventDefault(),
  };
  return { phase, open: phase !== "off", held, cancel, mute, words, note, press, close, again: () => start(false) };
}
export type Talk = ReturnType<typeof useTalk>;
