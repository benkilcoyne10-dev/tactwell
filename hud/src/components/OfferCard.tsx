import { NAME } from "../brand";
import { useState } from "react";
import { post } from "../api";
import type { Basil } from "../useBasil";
import { toast } from "./Toasts";
import { useData } from "./useData";

type Pkg = { name: string; per_week: number; weeks: number; for: string; price: string };
type Part = { text?: string; items?: (string | Pkg)[]; source: string; edited?: boolean };
type Offer = Record<string, unknown> & {
  order: string[]; titles: Record<string, string>; gaps: string[]; updated?: string;
  evidence?: { clients: number; funnel: { closed: number; joined: number } | null };
};

const SOURCE: Record<string, string> = { "your data": "chip-glow", you: "chip-warm", "starting point": "" };

/** Acme Coaching's offer as one page: drafted from the client board, the trial funnel and the user's own words.
 * Tap a part to edit it in place; "starting point" parts are drafts, prices are only ever his. */
export default function OfferCard({ basil }: { basil: Basil }) {
  const { data, reload } = useData<Offer>("/api/offer", basil.version, 0);
  const [editing, setEditing] = useState<string | null>(null);
  const [draft, setDraft] = useState("");
  if (!data) return null;
  const send = (body: Record<string, unknown>, done: string) => void post("/api/offer", body)
    .then(() => { toast(done, { tone: "done" }); setEditing(null); void reload(); })
    .catch((e: Error) => toast(e.message, { tone: "warn" }));
  const part = (k: string) => (data[k] ?? { source: "starting point" }) as Part;
  const wording = (k: string) => {
    const p = part(k);
    return k === "packages"
      ? (p.items as Pkg[] ?? []).map((x) => `${x.name} | ${x.per_week} | ${x.weeks} | ${x.for} | ${x.price}`).join("\n")
      : k === "included" ? (p.items as string[] ?? []).join("\n") : p.text ?? "";
  };
  const open = (k: string) => {
    setDraft(wording(k));
    setEditing(k);
  };
  const save = (k: string) => {
    const lines = draft.split("\n").map((l) => l.trim()).filter(Boolean);
    const value = k === "packages"
      ? lines.map((l) => { const [name, per_week, weeks, who, price] = l.split("|").map((s) => s.trim());
        return { name, per_week: Number(per_week) || 1, weeks: Number(weeks) || 4, for: who ?? "", price: price ?? "" }; })
      : k === "included" ? lines : draft;
    send({ part: k, value }, `${data.titles[k]} saved`);
  };
  return (
    <div className="deck-card p-4">
      <div className="mb-3 flex items-center gap-2">
        <span className="deck-eyebrow">Coaching offer</span>
        <div className="ml-auto flex gap-1.5">
          <button className="btn-ghost px-2 py-0.5 text-[12px]" onClick={() => send({ redraft: true }, "Redrafted")}
            title="Refresh the parts you haven't edited">Redraft</button>
          <button className="btn px-2 py-0.5 text-[12px]" onClick={() => void post<{ path: string }>("/api/offer", { export: true })
            .then((r) => toast(`Saved to ${r.path} in the workspace`, { tone: "done" }))
            .catch((e: Error) => toast(e.message, { tone: "warn" }))}>Export</button>
        </div>
      </div>
      {data.gaps.length > 0 && (
        <ul className="mb-3 space-y-0.5 text-[12px] text-warn">{data.gaps.map((g) => <li key={g}>· {g}</li>)}</ul>
      )}
      <div className="flex flex-col divide-y divide-white/5">
        {data.order.map((k) => {
          const p = part(k);
          return (
            <section key={k} className="py-2.5 first:pt-0 last:pb-0">
              <div className="mb-1 flex items-center gap-2">
                <span className="text-[13px] font-semibold">{data.titles[k]}</span>
                <span className={`chip py-0 text-[10.5px] ${SOURCE[p.source] ?? ""}`}>{p.source}</span>
                {editing !== k && <button className="ml-auto text-[12px] text-dim hover:text-text" onClick={() => open(k)}>Edit</button>}
                {editing !== k && p.edited && (
                  <button className="text-[12px] text-faint hover:text-text" title={`${NAME} drafts it again`}
                    onClick={() => window.confirm(`Reset ${data.titles[k]}? Your wording is dropped:\n\n${wording(k)}`)
                      && send({ part: k, reset: true }, "Reset")}>Reset</button>
                )}
              </div>
              {editing === k ? (
                <div>
                  <textarea className="w-full rounded-lg border border-edge bg-raised p-2 text-[13px] text-text" rows={k === "packages" || k === "included" ? 5 : 3}
                    value={draft} onChange={(e) => setDraft(e.target.value)} aria-label={`Edit ${data.titles[k]}`} />
                  {k === "packages" && <p className="mt-1 text-[11px] text-faint">name | per week | weeks | who | price</p>}
                  <div className="mt-1.5 flex gap-1.5">
                    <button className="btn-primary px-3 py-1 text-[12px]" onClick={() => save(k)}>Save</button>
                    <button className="btn-ghost px-3 py-1 text-[12px]" onClick={() => setEditing(null)}>Cancel</button>
                  </div>
                </div>
              ) : k === "packages" ? (
                <ul className="grid gap-1.5 sm:grid-cols-3">
                  {(p.items as Pkg[] ?? []).map((x) => (
                    <li key={x.name} className="rounded-lg border border-edge bg-raised/50 p-2 text-[12.5px]">
                      <div className="font-semibold">{x.name}</div>
                      <div className="text-dim">{x.per_week}× a week · {x.weeks} weeks</div>
                      <div className="text-faint">{x.for}</div>
                      <div className={x.price ? "mt-1 text-text" : "mt-1 text-warn"}>{x.price || "price: yours to set"}</div>
                    </li>
                  ))}
                </ul>
              ) : k === "included" ? (
                <ul className="list-disc pl-5 text-[13px] text-dim">{(p.items as string[] ?? []).map((x) => <li key={x}>{x}</li>)}</ul>
              ) : (
                <p className="text-[13px] leading-relaxed text-dim">{p.text}</p>
              )}
            </section>
          );
        })}
      </div>
    </div>
  );
}
