import { useEffect, useState } from "react";
import { api, post } from "../api";
import { continuityOn, deskMode, handoffLabel, pocketCards, pocketMode, type ContinuityStatus } from "../continuity";
import { onBasilsPc } from "../lib";
import type { Basil } from "../useBasil";
import { toast } from "./Toasts";

const phoneScreen = () => typeof matchMedia === "function" && !matchMedia("(min-width: 1024px)").matches && !onBasilsPc();

/** One-tap phone ↔ desk handoff. Hidden until the user turns Walk-in continuity on in Settings. */
export default function Continuity({ basil }: { basil: Basil }) {
  const [status, setStatus] = useState<ContinuityStatus | null>(null);
  const phone = phoneScreen();

  const load = () => {
    void api<ContinuityStatus>("/api/continuity").then(setStatus).catch(() => setStatus(null));
  };

  useEffect(() => { load(); }, [basil.version]);

  if (!continuityOn(status)) return null;

  const go = async (path: "/api/continuity/desk" | "/api/continuity/phone") => {
    try {
      const out = await post<ContinuityStatus & { ok?: boolean; line?: string; reason?: string }>(path, { how: "tap" });
      if (out.ok === false) {
        toast(out.reason === "off" ? "Turn on walk-in continuity in Settings first." : "Handoff didn't run.");
        return;
      }
      setStatus(out);
      basil.refresh();
      if (out.line) toast(out.line);
    } catch {
      toast("Handoff didn't run.");
    }
  };

  const cards = pocketCards(status?.context);
  const showPocket = phone && pocketMode(status);
  const showDesk = !phone && deskMode(status);

  return (
    <section aria-label="Walk-in continuity" className="deck-card flex flex-col gap-3 p-3">
      <div className="flex flex-wrap items-center gap-2">
        <p className="min-w-0 flex-1 text-[13px] text-dim">
          {status?.mode === "pocket" ? "Pocket mode: the desk speaker stays quiet for anything that can wait."
            : status?.mode === "desk" ? (status.catch_up || "Desk has the current thread.")
            : "Hand the current thread between your phone and the desk."}
        </p>
        {phone ? (
          <button className="btn h-10 px-4" onClick={() => void go("/api/continuity/desk")}>
            {handoffLabel(true, status?.mode)}
          </button>
        ) : (
          <button className="btn h-10 px-4" onClick={() => void go("/api/continuity/phone")}>
            {handoffLabel(false, status?.mode)}
          </button>
        )}
        {phone && status?.mode !== "pocket" && (
          <button className="btn h-10 px-4" onClick={() => void go("/api/continuity/phone")}>Take to phone</button>
        )}
        {!phone && status?.mode !== "desk" && (
          <button className="btn h-10 px-4" onClick={() => void go("/api/continuity/desk")}>Hand off to desk</button>
        )}
      </div>
      {showPocket && (
        <div className="flex flex-col gap-2" aria-label="Pocket context">
          {!!cards.pending.length && (
            <PocketList title="Waiting for your yes" items={cards.pending.map((p) => p.description || p.kind || "Approval")} />
          )}
          {!!cards.tasks.length && (
            <PocketList title="Checklist" items={cards.tasks.map((t) => t.title || "Task")} />
          )}
          {!!cards.loops.length && (
            <PocketList title="Open loops" items={cards.loops.map((l) => l.what || "Loop")} />
          )}
        </div>
      )}
      {showDesk && status?.context && (
        <div className="flex flex-col gap-2" aria-label="Desk context">
          {status.context.topic && <p className="text-[15px] leading-snug">{status.context.topic}</p>}
          {!!(status.context.notes ?? []).length && (
            <PocketList title="Notes" items={(status.context.notes ?? []).map((n) => n.title || "Note")} />
          )}
          {!!cards.pending.length && (
            <PocketList title="Waiting for your yes" items={cards.pending.map((p) => p.description || "Approval")} />
          )}
        </div>
      )}
    </section>
  );
}

function PocketList({ title, items }: { title: string; items: string[] }) {
  return (
    <div>
      <p className="text-[12px] font-semibold uppercase tracking-wide text-faint">{title}</p>
      <ul className="mt-1 space-y-1">
        {items.map((item, i) => <li key={`${title}-${i}`} className="text-[14px] leading-snug">{item}</li>)}
      </ul>
    </div>
  );
}
