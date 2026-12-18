import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { createRoot } from "react-dom/client";
import "./index.css";
import { api, post } from "./api";
import { CHAT_WHY, LABEL, lines, meant, offered, pickedUp, type Action, type EventDraft, type Look, type Page, type TaskDraft } from "./besideWords";
import Icon from "./components/Icon";
import Markdown from "./components/Markdown";
import Orb, { type OrbState } from "./components/Orb";
import { encodeWav, rms, toMono16k } from "./lib";

// The hotkey's small window (basil/companion/window.py hosts it). What was picked up from the screen lives only in this
// page's memory, is shown before anything uses it, and is gone when the window closes.

type Host = { postMessage(data: unknown): void; addEventListener(type: "message", fn: (e: { data: Told }) => void): void };
type Told = { type: "open"; room: number; look: Look | null; reading: boolean } | { type: "look"; look: Look } | { type: "reading" } | { type: "closed" };
const host = (window as { chrome?: { webview?: Host } }).chrome?.webview;
const tell = (type: string, more: object = {}) => host?.postMessage({ type, ...more });

type Result =
  | { kind: "text"; text: string; note?: string; copy: boolean }
  | { kind: "task"; draft: TaskDraft } | { kind: "event"; draft: EventDraft }
  | { kind: "done"; text: string } | { kind: "problem"; text: string };
type Reply = { text?: string; note?: string; draft?: TaskDraft & EventDraft; done?: string };

/** A written answer as the model writes it: ``part`` gets the text so far, the reply comes at the end. */
async function streamed(json: object, part: (text: string) => void): Promise<Reply> {
  const res = await fetch("/api/beside/do", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ ...json, stream: true }) });
  if (!res.ok || !res.body) {
    const why = await res.json().catch(() => null) as { error?: string } | null;
    throw new Error(why?.error || `${res.status} ${res.statusText}`);
  }
  const reader = res.body.getReader();
  const words = new TextDecoder();
  let rest = "";
  for (;;) {
    const { done, value } = await reader.read();
    const [got, left] = lines(rest + words.decode(value, { stream: !done }) + (done ? "\n" : ""));
    rest = left;
    for (const item of got as (Reply & { part?: string; error?: string })[]) {
      if (item.error) throw new Error(item.error);
      if (item.part !== undefined) part(item.part);
      else return item;
    }
    if (done) throw new Error("The answer stopped part way.");
  }
}

/** Who's here. The one place to change when the person has chosen an avatar. */
const Presence = ({ state, level }: { state: OrbState; level: React.RefObject<number> }) => <Orb state={state} level={level} size={48} />;

function Field({ label, children }: { label: string; children: ReactNode }) {
  return <label className="flex min-w-0 flex-1 flex-col gap-1 text-[12px] text-faint">{label}{children}</label>;
}

function Beside() {
  const [page, setPage] = useState<Page | null>(null);
  const [look, setLook] = useState<Look | null>(null);
  const [reading, setReading] = useState(false);
  const [room, setRoom] = useState(700);
  const [words, setWords] = useState("");
  const [all, setAll] = useState(false);
  const [rule, setRule] = useState(false);
  const [busy, setBusy] = useState("");
  const [result, setResult] = useState<Result | null>(null);
  const [copied, setCopied] = useState(false);
  const [mic, setMic] = useState(false);
  const level = useRef(0);
  const turn = useRef(0); // an answer for a window that has closed since is dropped
  const stopMic = useRef<((use: boolean) => void) | null>(null);
  const box = useRef<HTMLInputElement>(null);
  const body = useRef<HTMLDivElement>(null);

  const clear = useCallback(() => {
    turn.current += 1;
    stopMic.current?.(false);
    setLook(null); setWords(""); setReading(false); setAll(false); setRule(false); setBusy(""); setResult(null); setCopied(false);
  }, []);

  useEffect(() => {
    const load = () => { api<Page>("/api/beside").then(setPage).catch(() => setResult({ kind: "problem", text: "The app isn't answering right now." })); };
    load();
    host?.addEventListener("message", ({ data }) => {
      if (data.type === "look") { setLook(data.look); setReading(false); return; }
      if (data.type === "reading") { setReading(true); return; }
      clear();
      if (data.type === "closed") return;
      setRoom(data.room); setLook(data.look); setReading(data.reading);
      box.current?.focus();
      load();
      requestAnimationFrame(() => requestAnimationFrame(() => tell("painted")));
    });
    const size = new ResizeObserver(([entry]) => tell("size", { height: Math.ceil(entry.borderBoxSize[0].blockSize) }));
    size.observe(body.current!);
    tell("ready");
    return () => size.disconnect();
  }, [clear]);

  const hold = Boolean(busy || result || mic || words.trim());
  useEffect(() => { tell("hold", { on: hold }); }, [hold]);

  async function run(label: string, work: (mine: number) => Promise<Result>) {
    const mine = ++turn.current;
    setBusy(label); setResult(null); setCopied(false);
    let out: Result;
    try { out = await work(mine); } catch (e) { out = { kind: "problem", text: e instanceof Error ? e.message : "That didn't work." }; }
    if (mine !== turn.current) return;
    setBusy(""); setResult(out);
  }

  const act = (action: Action | "ask", said = words) => run(action === "document" ? "Reading" : "Thinking", async (mine) => {
    const body = { action, words: said, look: action === "rule" ? null : look };
    const writes = action === "ask" || action === "explain" || action === "reply";
    const r = writes
      ? await streamed(body, (text) => { if (mine === turn.current) setResult({ kind: "text", text, copy: action === "reply" }); })
      : await post<Reply>("/api/beside/do", body);
    setWords("");
    if (r.done) { setRule(false); return { kind: "done", text: r.done }; }
    if (action === "task") return { kind: "task", draft: r.draft! };
    if (action === "event") return { kind: "event", draft: r.draft! };
    return { kind: "text", text: r.text ?? "", note: r.note, copy: action === "reply" };
  });

  function send(said = words) {
    if (!said.trim() || busy) return;
    if (rule) { void act("rule", said); return; }
    if (look?.text) { void act(meant(said, page?.actions ?? []), said); return; }
    void run("Thinking", async () => {
      const r = await post<{ text?: string }>("/api/chat", { text: said, session: "beside", client: "beside" });
      setWords("");
      return { kind: "text", text: r.text ?? "", copy: false };
    });
  }

  const press = (action: Action) => {
    if (action !== "rule") { void act(action); return; }
    setRule(true); setResult(null); box.current?.focus();
  };
  const add = (action: "add_task" | "add_event", draft: object) => run("Adding", async () => {
    const r = await post<Reply>("/api/beside/do", { action, ...draft });
    return { kind: "done", text: r.done ?? "" };
  });

  async function talk() {
    if (mic) { stopMic.current?.(true); return; }
    const ctx = new AudioContext();
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true } });
      const node = ctx.createScriptProcessor(4096, 1, 1);
      const chunks: Float32Array[] = [];
      node.onaudioprocess = (e) => {
        const d = new Float32Array(e.inputBuffer.getChannelData(0));
        chunks.push(d); level.current = Math.min(1, rms(d) * 6);
      };
      ctx.createMediaStreamSource(stream).connect(node); node.connect(ctx.destination);
      const limit = setTimeout(() => stopMic.current?.(true), 60_000);
      stopMic.current = (use) => {
        stopMic.current = null; clearTimeout(limit); level.current = 0; setMic(false);
        node.disconnect(); stream.getTracks().forEach((t) => t.stop());
        const samples = toMono16k(chunks, ctx.sampleRate);
        void ctx.close();
        if (use) void hear(encodeWav(samples, 16000));
      };
      setMic(true);
    } catch {
      void ctx.close();
      setResult({ kind: "problem", text: "The microphone isn't available. Type it instead." });
    }
  }

  async function hear(wav: Uint8Array) {
    let heard = "";
    await run("Listening back", async () => {
      heard = (await api<{ heard: string }>("/api/beside/hear", { method: "POST", body: new Blob([wav.buffer as ArrayBuffer], { type: "audio/wav" }) })).heard;
      return { kind: "problem", text: heard ? "" : "No words came through. Try again, or type it." };
    });
    if (heard) { setResult(null); setWords(heard); box.current?.focus(); } // shown first: Enter sends it
  }

  const onKey = (e: React.KeyboardEvent) => {
    if (e.key === "Escape") { e.preventDefault(); tell("close"); }
    if (e.key === "Backspace" && e.target === box.current && !words && (look || rule)) { e.preventDefault(); rule ? setRule(false) : setLook(null); }
  };
  const never = async () => {
    const exe = look!.exe;
    setLook({ ...look!, kind: "none", text: "", title: "", why: `${look!.app} won't be read from now on.` });
    await post("/api/beside", { block: exe }).catch((e: Error) => setResult({ kind: "problem", text: e.message }));
  };
  const buttons = busy || reading || rule ? [] : offered(page?.actions ?? [], look);
  const state: OrbState = mic ? "listening" : busy ? "thinking" : "idle";

  return (
    <div ref={body} onKeyDown={onKey} className="flex flex-col gap-3 overflow-y-auto p-4" style={{ maxHeight: room }}>
      <div className="flex items-center gap-2.5">
        <Presence state={state} level={level} />
        <input ref={box} className="input min-w-0 flex-1" style={{ outline: "none" }} value={words} onChange={(e) => setWords(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter") send(); }} aria-label={`Ask ${page?.name ?? ""}`} autoComplete="off" spellCheck={false}
          placeholder={mic ? "Listening" : rule ? "At sunset, turn on the porch light" : look?.text ? "Ask about this" : `Ask ${page?.name ?? ""}`} />
        <button className={`btn h-10 w-10 shrink-0 px-0 ${mic ? "text-bad" : ""}`} aria-pressed={mic} aria-label={mic ? "Stop listening" : "Talk"} onClick={() => void talk()}>
          <Icon name="mic" size={17} />
        </button>
        {words.trim() && (
          <button className="btn-primary h-10 w-10 shrink-0 px-0" aria-label="Send" disabled={Boolean(busy)} onClick={() => send()}><Icon name="send" size={17} /></button>
        )}
      </div>

      {reading && <p className="text-[12.5px] text-faint">Looking at the window in front</p>}
      {look?.text && (
        <section className="panel-flat" aria-label="What was picked up">
          <div className="flex items-start gap-2">
            <div className="min-w-0 flex-1">
              <p className="text-[12px] text-dim">{pickedUp(look)}</p>
              {look.title && <p className="truncate text-[13.5px] font-medium" title={look.title}>{look.title}</p>}
            </div>
            <button className="btn-ghost shrink-0 text-[12.5px]" title="Backspace in an empty box does this too" onClick={() => { setLook(null); box.current?.focus(); }}>Drop it</button>
          </div>
          <p className={`mt-1.5 whitespace-pre-wrap break-words text-[12.5px] leading-relaxed text-dim ${all ? "max-h-56 overflow-y-auto" : "line-clamp-3"}`}>{look.text}</p>
          <div className="mt-2 flex justify-between text-[12px] text-faint">
            <button className="hover:text-text" aria-expanded={all} onClick={() => setAll(!all)}>{all ? "Show less" : "Show all of it"}</button>
            {look.exe && <button className="hover:text-text" onClick={() => void never()}>Never read {look.app}</button>}
          </div>
        </section>
      )}
      {look && !look.text && look.why && !reading && (
        <p className="text-[12.5px] text-dim">{look.why}
          {look.why === CHAT_WHY && <button className="ml-1.5 text-text underline decoration-edge-strong underline-offset-2" onClick={() => tell("once")}>Read it this once</button>}
        </p>
      )}

      {buttons.length > 0 && (
        <div className="flex flex-wrap gap-1.5">
          {buttons.map((a) => <button key={a} className="btn text-[13px]" onClick={() => press(a)}>{LABEL[a]}</button>)}
        </div>
      )}
      {rule && !busy && <p className="text-[12.5px] text-dim">Say when it should happen and what to do. It's saved switched off. Nothing from the screen is used.</p>}

      <div aria-live="polite" className="contents">
        {busy && result?.kind !== "text" && <p className="text-[13px] text-dim">{busy}</p>}
        {result?.kind === "problem" && <p className="text-[13px] text-warn">{result.text}</p>}
        {result?.kind === "done" && <p className="flex items-start gap-2 text-[13.5px]"><span className="dot mt-1.5 shrink-0 bg-glow" />{result.text}</p>}
        {result?.kind === "text" && (
          <div className="border-t border-white/[0.06] pt-3">
            <div className="break-words text-[14px] leading-relaxed">{look?.text ? <p className="whitespace-pre-wrap">{result.text}</p> : <Markdown text={result.text} />}</div>
            {result.note && <p className="mt-2 text-[12px] text-faint">{result.note}</p>}
            {!busy && <button className={`mt-3 text-[13px] ${result.copy ? "btn-primary" : "btn"}`} onClick={() => void navigator.clipboard.writeText(result.text).then(() => setCopied(true))}>{copied ? "Copied" : "Copy"}</button>}
          </div>
        )}
      </div>
      {result?.kind === "task" && <TaskForm draft={result.draft} onAdd={(d) => void add("add_task", d)} />}
      {result?.kind === "event" && <EventForm draft={result.draft} onAdd={(d) => void add("add_event", d)} />}

      <div className="flex items-center gap-3 text-[11.5px] text-faint">
        <p className="min-w-0 flex-1 leading-snug">{look?.text ? page?.where : "Esc closes this"}</p>
        <button className="shrink-0 hover:text-text" title="Off until you turn it on again in Systems" onClick={() => void post("/api/beside", { on: false }).catch(() => {})}>Turn off</button>
        <button className="shrink-0 hover:text-text" aria-label="Close" onClick={() => tell("close")}><Icon name="close" size={14} /></button>
      </div>
    </div>
  );
}

function TaskForm({ draft, onAdd }: { draft: TaskDraft; onAdd: (d: TaskDraft) => void }) {
  const [d, setD] = useState(draft);
  return (
    <form className="flex flex-col gap-2.5 border-t border-white/[0.06] pt-3" onSubmit={(e) => { e.preventDefault(); onAdd(d); }}>
      <Field label="Task"><input className="input" value={d.title} onChange={(e) => setD({ ...d, title: e.target.value })} /></Field>
      <Field label="Due, if it has a day"><input type="date" className="input" value={d.due} onChange={(e) => setD({ ...d, due: e.target.value })} /></Field>
      <button className="btn-primary self-start text-[13px]" disabled={!d.title.trim()}>Add the task</button>
    </form>
  );
}

function EventForm({ draft, onAdd }: { draft: EventDraft; onAdd: (d: EventDraft) => void }) {
  const [d, setD] = useState(draft);
  const set = (more: Partial<EventDraft>) => setD({ ...d, ...more });
  return (
    <form className="flex flex-col gap-2.5 border-t border-white/[0.06] pt-3" onSubmit={(e) => { e.preventDefault(); onAdd(d); }}>
      <Field label="Event"><input className="input" value={d.title} onChange={(e) => set({ title: e.target.value })} /></Field>
      <Field label="Starts"><input type="datetime-local" className="input" value={d.start} onChange={(e) => set({ start: e.target.value })} /></Field>
      <Field label="Ends"><input type="datetime-local" className="input" value={d.end} onChange={(e) => set({ end: e.target.value })} /></Field>
      <Field label="Where"><input className="input" value={d.where} onChange={(e) => set({ where: e.target.value })} /></Field>
      <p className="text-[12px] text-faint">{d.start ? "It still waits for your yes before it goes on the calendar." : "No start time was found. Pick one."}</p>
      <button className="btn-primary self-start text-[13px]" disabled={!d.title.trim() || !d.start}>Add to calendar</button>
    </form>
  );
}

createRoot(document.getElementById("root")!).render(<Beside />);
