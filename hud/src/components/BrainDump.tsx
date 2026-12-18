import { NAME } from "../brand";
import { useCallback, useEffect, useRef, useState } from "react";
import { api, post } from "../api";
import { encodeWav, rms, toMono16k } from "../lib";
import Icon from "./Icon";
import Sheet from "./Sheet";
import { toast } from "./Toasts";

type Kind = "task" | "reminder" | "note" | "moment";
type Item = { kind: Kind; text: string; when: string; who: string };
type Sorted = { text: string; items: Item[]; sorted_by: string };
const KINDS: { kind: Kind; icon: string; label: string; where: string }[] = [
  { kind: "task", icon: "tasks", label: "Task", where: "Open loops" },
  { kind: "reminder", icon: "moon", label: "Reminder", where: "Reminders" },
  { kind: "note", icon: "memory", label: "Note", where: "Notes" },
  { kind: "moment", icon: "spark", label: "Moment", where: "Us" },
];
const meta = (k: Kind) => KINDS.find((x) => x.kind === k) ?? KINDS[2];

/** Open the brain dump sheet from anywhere (the orb's quick actions, the command palette). */
export const openBrainDump = () => window.dispatchEvent(new CustomEvent("basil:braindump"));

/** Brain dump: hold the mic and ramble (or type), Basil sorts it into tasks, reminders, notes and moments,
 * The user flips a kind or drops a line, then one tap files it all. */
// openNow: mounted by the first ask, whose event has already gone by
export default function BrainDump({ openNow = false }: { openNow?: boolean }) {
  const [open, setOpen] = useState(openNow);
  const [phase, setPhase] = useState<"idle" | "recording" | "sorting" | "review" | "saving">("idle");
  const [typed, setTyped] = useState("");
  const [sorted, setSorted] = useState<Sorted | null>(null);
  const [err, setErr] = useState("");
  const [level, setLevel] = useState(0);
  const rec = useRef<{ ctx: AudioContext; stream: MediaStream; node: ScriptProcessorNode; chunks: Float32Array[] } | null>(null);
  const wantStop = useRef(false);

  useEffect(() => {
    const on = () => { setOpen(true); setErr(""); }; // an accidental close loses nothing: only filing or Redo clears
    window.addEventListener("basil:braindump", on);
    return () => window.removeEventListener("basil:braindump", on);
  }, []);

  const close = useCallback(() => {
    const r = rec.current;
    if (r) { rec.current = null; r.node.disconnect(); r.stream.getTracks().forEach((t) => t.stop()); void r.ctx.close(); }
    setOpen(false); setPhase((p) => (p === "recording" ? "idle" : p));
  }, []);

  async function sortWith(init: RequestInit & { json?: unknown }) {
    setPhase("sorting"); setErr("");
    try {
      const out = await api<Sorted>("/api/braindump/sort", init);
      setSorted(out); setPhase("review");
    } catch (e) {
      setErr((e as Error).message || "Couldn't sort that"); setPhase("idle");
    }
  }

  async function start() {
    if (rec.current || phase === "recording") return;
    setErr(""); wantStop.current = false;
    const ctx = new AudioContext(); // inside the gesture, or Android leaves it suspended
    void ctx.resume();
    setPhase("recording");
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true } });
      await ctx.resume();
      const source = ctx.createMediaStreamSource(stream);
      const node = ctx.createScriptProcessor(4096, 1, 1);
      const chunks: Float32Array[] = [];
      node.onaudioprocess = (e) => { const d = new Float32Array(e.inputBuffer.getChannelData(0)); chunks.push(d); setLevel(rms(d)); };
      source.connect(node); node.connect(ctx.destination);
      rec.current = { ctx, stream, node, chunks };
      if (wantStop.current) void stop();
    } catch (e) {
      void ctx.close(); setPhase("idle");
      const name = (e as DOMException)?.name;
      setErr(!window.isSecureContext ? `The mic needs ${NAME}'s https (Tailscale) address.`
        : name === "NotAllowedError" ? "Microphone permission is blocked for this site." : "Microphone unavailable.");
    }
  }

  async function stop() {
    wantStop.current = true;
    const r = rec.current;
    if (!r) return;
    rec.current = null; setLevel(0);
    r.node.disconnect(); r.stream.getTracks().forEach((t) => t.stop());
    const rate = r.ctx.sampleRate;
    await r.ctx.close();
    const samples = toMono16k(r.chunks, rate);
    if (samples.length < 16000) { setPhase("idle"); setErr("That was too short. Hold the mic while you talk."); return; }
    const wav = encodeWav(samples, 16000);
    await sortWith({ method: "POST", body: new Blob([wav.buffer as ArrayBuffer], { type: "audio/wav" }), headers: { "Content-Type": "audio/wav" } });
  }

  async function save() {
    if (!sorted?.items.length) return;
    setPhase("saving");
    try {
      const out = await post<{ summary: string }>("/api/braindump/save", { items: sorted.items, text: sorted.text });
      toast(out.summary, { icon: "memory", tone: "done" });
      setSorted(null); setTyped(""); setPhase("idle");
      close();
    } catch (e) {
      setErr((e as Error).message || "Couldn't file that"); setPhase("review");
    }
  }

  const update = (i: number, patch: Partial<Item>) =>
    setSorted((s) => (s ? { ...s, items: s.items.map((it, n) => (n === i ? { ...it, ...patch } : it)) } : s));
  const drop = (i: number) => setSorted((s) => (s ? { ...s, items: s.items.filter((_, n) => n !== i) } : s));
  const cycle = (k: Kind): Kind => KINDS[(KINDS.findIndex((x) => x.kind === k) + 1) % KINDS.length].kind;

  return (
    <Sheet open={open} onClose={close} eyebrow="Brain dump" title={phase === "review" ? "Here's how I sorted it" : "Get it out of your head"}>
      {phase !== "review" && phase !== "saving" && (
        <div className="flex flex-col items-center gap-4 py-2">
          <button type="button" aria-label="Hold to talk"
            onPointerDown={(e) => { e.preventDefault(); void start(); }} onPointerUp={() => void stop()}
            onPointerLeave={() => phase === "recording" && void stop()} onPointerCancel={() => void stop()}
            onContextMenu={(e) => e.preventDefault()} disabled={phase === "sorting"}
            className={`relative flex h-24 w-24 select-none items-center justify-center rounded-full border transition-colors [touch-action:none] ${phase === "recording" ? "border-glow bg-glow/15 text-glow" : "border-edge bg-white/[0.03] text-dim hover:text-glow"}`}>
            {phase === "recording" && <span className="absolute inset-0 rounded-full bg-glow/20 motion-reduce:hidden"
              style={{ transform: `scale(${1 + Math.min(0.45, level * 6)})` }} />}
            <Icon name={phase === "sorting" ? "spark" : "mic"} size={30} className={phase === "sorting" ? "animate-pulse" : ""} />
          </button>
          <p className="text-center text-[13px] text-dim">
            {phase === "recording" ? "Listening. Let go when you're done." : phase === "sorting" ? "Sorting it into tasks, reminders, notes and moments…" : "Hold and ramble. Nothing is filed until you say so."}
          </p>
          {phase === "idle" && (
            <div className="flex w-full gap-2">
              <textarea aria-label="Brain dump" value={typed} onChange={(e) => setTyped(e.target.value)} rows={2} placeholder="…or type it"
                className="min-w-0 flex-1 resize-none rounded-xl border border-edge bg-white/[0.02] px-3 py-2 text-[14px] outline-none focus:border-glow/40" />
              <button className="btn self-end px-3 py-2" disabled={!typed.trim()}
                onClick={() => void sortWith({ method: "POST", json: { text: typed } })}>Sort</button>
            </div>
          )}
        </div>
      )}
      {(phase === "review" || phase === "saving") && sorted && (
        <>
          <ul className="flex flex-col gap-2">
            {sorted.items.map((it, i) => {
              const m = meta(it.kind);
              return (
                <li key={i} className="flex items-start gap-2.5 rounded-xl border border-edge bg-white/[0.02] px-3 py-2.5">
                  <button className="chip shrink-0 py-1 text-[11px] hover:text-glow" title="Tap to change what this is"
                    onClick={() => update(i, { kind: cycle(it.kind) })}>
                    <Icon name={m.icon} size={12} /> {m.label}
                  </button>
                  <span className="min-w-0 flex-1">
                    <span className="block text-[14px] leading-snug">{it.text}</span>
                    <span className="block text-[11.5px] text-faint">
                      {it.kind === "reminder" && it.when ? `${it.when} · ` : ""}{it.who ? `${it.who} · ` : ""}to {m.where}
                    </span>
                  </span>
                  <button className="shrink-0 px-1 text-faint hover:text-bad" aria-label="Leave this out" onClick={() => drop(i)}>
                    <Icon name="close" size={14} />
                  </button>
                </li>
              );
            })}
          </ul>
          {sorted.sorted_by === "local" && <p className="mt-2 text-[11.5px] text-faint">Sorted on the PC without Claude: check the kinds.</p>}
          <div className="mt-4 flex items-center gap-2">
            <button className="btn-primary px-5 py-2.5" disabled={phase === "saving" || !sorted.items.length} onClick={() => void save()}>
              File {sorted.items.length} {sorted.items.length === 1 ? "thing" : "things"}
            </button>
            <button className="btn px-4 py-2.5" onClick={() => { setSorted(null); setPhase("idle"); }}>Redo</button>
          </div>
        </>
      )}
      {err && <p className="mt-3 text-[12.5px] text-bad">{err}</p>}
    </Sheet>
  );
}
