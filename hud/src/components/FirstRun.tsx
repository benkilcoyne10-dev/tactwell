import { useEffect, useRef, useState } from "react";
import { post } from "../api";
import { type FirstRunStep, type LocalFirst, type PacksState, firstRunSteps, hardwareLine, onlineRows, pickLine, restartLine, setupStep, togglePack } from "../packs";
import PackSamples from "./PackSamples";
import { modelSetup } from "./Sections";
import { Card, TileHead } from "./Tile";
import { toast } from "./Toasts";
import { REFRESH_EVENT, useData } from "./useData";

// the app-wide first run (name, avatar, home) is release's AssistantCard; Today's pack card is FirstRunCard below
export { FirstRun as default } from "./AssistantCard";

/** The three packs as tick boxes: pick any. Saving applies at once: each chosen pack's pages and tools are on; a
 * feature only a restart can finish switching is named in the restart line the server sends (basil/packs.py). */
export function PackPicker({ state, saveLabel, onSaved }: { state: PacksState; saveLabel: string; onSaved: (s: PacksState) => void }) {
  const [ids, setIds] = useState(() => state.packs.filter((p) => p.on).map((p) => p.id));
  const [busy, setBusy] = useState(false);
  const save = async () => {
    setBusy(true);
    try {
      onSaved(await post<PacksState>("/api/packs", { packs: ids }));
      window.dispatchEvent(new Event(REFRESH_EVENT));  // the pages and cards follow the pick now, not on the next bus beat
    } catch (e) {
      toast((e as Error).message || "The pick wasn't saved", { tone: "warn" });
    } finally {
      setBusy(false);
    }
  };
  return (
    <div>
      <ul className="divide-y divide-white/[0.06]">
        {state.packs.map((p) => (
          <li key={p.id}>
            <label className="flex cursor-pointer items-start gap-3 py-3">
              <input type="checkbox" className="mt-1" checked={ids.includes(p.id)} onChange={() => setIds(togglePack(ids, p.id))} />
              <span className="min-w-0">
                <span className="block text-[14px] font-medium text-text">{p.title}</span>
                <span className="block text-[12.5px] text-dim">{p.blurb}</span>
                <span className="mt-1 block text-[11.5px] leading-snug text-faint">{p.includes.join(" · ")}</span>
              </span>
            </label>
          </li>
        ))}
      </ul>
      <div className="mt-2 flex flex-wrap items-center gap-3">
        <button className="btn btn-primary text-[13px]" disabled={busy} onClick={() => void save()}>{saveLabel}</button>
        <span className="text-[11.5px] text-faint">
          {ids.length ? "Each one switches its own features on." : "Pick none and you get just the basics."}
        </span>
      </div>
    </div>
  );
}

/** Local-first: check the model on this PC (on a click), say how it went, and list what still goes online. When
 * Ollama or a model is missing it offers the one button that gets it; nothing downloads before that click. */
export function LocalFirstPanel({ version }: { version: number }) {
  const [fast, setFast] = useState(false); // a download is running: ask how far it is every second or so
  const { data: r, reload } = useData<LocalFirst>("/api/local-first", version, fast ? 1500 : 5 * 60000);
  const [busy, setBusy] = useState(false);
  const send = async (ask: () => Promise<unknown>, failed = "The check didn't run") => {
    setBusy(true);
    try {
      await ask();
      await reload();
    } catch (e) {
      toast((e as Error).message || failed, { tone: "warn" });
    } finally {
      setBusy(false);
    }
  };
  const run = () => send(() => post("/api/local-first"));
  const step = r ? setupStep(r) : null;
  const finished = step?.kind === "none" && (r?.install?.status === "done" || r?.pull?.status === "success");
  const was = useRef(false);
  useEffect(() => {
    setFast(!!step?.working);
    if (was.current && finished) void run(); // the install or the download just ended: test what's there now
    was.current = !!step?.working;
    if (r && modelSetup.asked) {
      modelSetup.asked = false;
      if (!r.at) void run();
    }
  });
  if (!r || !step) return null;
  const online = onlineRows(r.online);
  const pc = hardwareLine(r.hardware);
  const next = step.kind === "install" || step.kind === "download";
  return (
    <div className="py-3">
      <div className="flex flex-wrap items-center gap-3">
        <p className={`min-w-0 flex-1 basis-56 text-[13px] ${r.ok ? "text-text" : r.at ? "text-warn" : "text-dim"}`} role="status">
          {busy && !next ? "Checking the model on this PC. A first load can take a minute." : r.say || "The model on this PC hasn't been checked yet."}
          {!busy && r.how && <span className="mt-0.5 block text-[12px] text-dim">{r.how}</span>}
        </p>
        <button className={`btn shrink-0 text-[13px] ${r.ok || next ? "btn-ghost" : "btn-primary"}`} disabled={busy || step.working} onClick={() => void run()}>
          {r.at ? "Check again" : "Check now"}
        </button>
      </div>
      {step.kind !== "none" && (
        <div className="mt-3 flex flex-wrap items-center gap-3">
          <p className="min-w-0 flex-1 basis-56 text-[12.5px] text-dim" role="status">
            {step.line}
            {step.warn && <span className="block text-warn">{step.warn}</span>}
          </p>
          {step.kind === "install" && (
            <button className="btn btn-primary shrink-0 text-[13px]" disabled={busy}
              onClick={() => void send(() => post("/api/local-first/install", { agree: true }), "The install didn't start")}>
              Install Ollama
            </button>
          )}
          {step.kind === "download" && r.recommend && (
            <button className="btn btn-primary shrink-0 text-[13px]" disabled={busy || !!r.pull_block}
              onClick={() => void send(() => post("/api/brain/local/pull", { model: r.recommend?.model }), "The download didn't start")}>
              Download {r.recommend.model}
            </button>
          )}
        </div>
      )}
      {r.warn && <p className="mt-2 text-[12px] text-warn">{r.warn}</p>}
      {r.ok && r.short_memory && <p className="mt-2 text-[12px] text-dim">Shorter memory on this PC so it stays fast.</p>}
      {pc && <p className="mt-2 text-[12px] text-faint">This PC: {pc}</p>}
      {r.hardware?.notes?.map((n) => <p key={n} className="mt-1 text-[12px] text-warn">{n}</p>)}
      <p className="mt-3 text-[12px] text-dim">{online.line}</p>
      <ul className="mt-1.5 space-y-1.5 text-[12px]">
        {online.rows.map((o) => (
          <li key={o.name} className="flex items-start gap-2">
            <span className={`chip shrink-0 py-0.5 text-[11px] ${o.on ? "chip-glow" : ""}`}>{o.on ? "set up" : "off"}</span>
            <span className="min-w-0"><span className="text-text">{o.name}.</span> <span className="text-faint">{o.what}</span></span>
          </li>
        ))}
      </ul>
      <p className="mt-3 text-[11.5px] leading-snug text-faint">
        Claude is an optional upgrade for harder questions and photos. To add it, paste a key in Settings, under
        API key, on this PC; then pick Claude under Systems.
      </p>
    </div>
  );
}

/** Settings: change the packs later. */
export function PacksSetting({ version }: { version: number }) {
  const { data, reload } = useData<PacksState>("/api/packs", version, 5 * 60000);
  if (!data) return null;
  return (
    <div className="py-1">
      <PackPicker key={data.packs.map((p) => Number(p.on)).join("")} state={data} saveLabel="Save"
        onSaved={(s) => { toast(`${pickLine(s.packs)}. ${restartLine(s.restart)}`.trim(), { tone: "done" }); void reload(); }} />
      {!data.picked && <p className="mt-2 text-[11.5px] text-faint">Nothing is picked yet, so every page shows.</p>}
      {restartLine(data.restart) && <p className="mt-2 text-[11.5px] text-warn">{restartLine(data.restart)}</p>}
    </div>
  );
}

const STEP_TITLE: Record<FirstRunStep, string> = { packs: "What do you want it for?", try: "Try it now", local: "Runs on this PC" };

/** Today, first run only: set up the model on this PC, pick the packs, then try one sample for each. Shows nothing
 * once a pick is saved (the sample step after the pick finishes first). */
export function FirstRunCard({ version }: { version: number }) {
  const { data, reload } = useData<PacksState>("/api/packs", version, 5 * 60000);
  const [step, setStep] = useState<FirstRunStep | "done">("local");
  const [saved, setSaved] = useState<PacksState | null>(null);  // the pick as it was saved, before the reload lands
  const top = useRef<HTMLDivElement>(null);
  const open = !!data && step !== "done" && (data.show_picker || step === "try");
  // each new step starts at its top: step 1 is long, and on a phone its Continue sits a screen down
  useEffect(() => { if (step !== "local") top.current?.scrollIntoView({ block: "start" }); }, [step]);
  // the guide's tour waits for this card's Done: one guide at a time (Guide.tsx)
  useEffect(() => {
    const root = document.documentElement.dataset;
    if (open) root.setupCard = "open";
    else if (root.setupCard === "open") { delete root.setupCard; dispatchEvent(new Event("tactwell:tour")); }
  }, [open]);
  if (!open) return null;
  const picked = (saved ?? data).packs.filter((p) => p.on);
  const steps = firstRunSteps(step === "try" ? picked.length : 1);
  return (
    <div ref={top} className="scroll-mt-16">
    <Card glow className="p-5">
      <TileHead icon="spark" hue="basil" title={STEP_TITLE[step]}>
        <span className="chip py-0.5 text-[11px]">Step {steps.indexOf(step) + 1} of {steps.length}</span>
      </TileHead>
      {step === "packs" ? (
        <>
          <p className="mt-1 text-[12.5px] text-dim">
            Pick any of the three. A pack you skip adds nothing to the screen, and you can change this later in Settings.
          </p>
          <PackPicker state={data} saveLabel="Continue"
            onSaved={(s) => { setSaved(s); setStep(firstRunSteps(s.packs.filter((p) => p.on).length)[2] ?? "done"); void reload(); }} />
        </>
      ) : step === "try" ? (
        <>
          <p className="mt-1 text-[12.5px] text-dim">
            {restartLine(saved?.restart)  /* the server names what only a restart can finish, e.g. House rules */
              ? `Your pick is saved. ${restartLine(saved?.restart)} The other samples run now, with nothing to set up.`
              : "Your pick is on: no restart. Each one has a sample you can run now, with nothing to set up."}
          </p>
          <PackSamples packs={picked} />
          <button className="btn btn-primary mt-2 text-[13px]" onClick={() => setStep("done")}>Done</button>
        </>
      ) : (
        <>
          <p className="mt-1 text-[12.5px] text-dim">No account and no key: a model on this PC does the thinking.</p>
          <LocalFirstPanel version={version} />
          <button className="btn btn-ghost text-[13px]" onClick={() => setStep("packs")}>Continue</button>
        </>
      )}
    </Card>
    </div>
  );
}
