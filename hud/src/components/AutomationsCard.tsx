import { useState } from "react";
import { api, del, post } from "../api";
import {
  type Dry, type Item, type Rule, type Run, nextStep, previewRows, runLine, sentenceProblem, when, withDelay, withQuiet, withTime,
  withoutAction, withoutCondition,
} from "../automations";
import { toast } from "./Toasts";
import { useData } from "./useData";

type Data = { rules: Item[]; history: Run[]; sun: string };

/** House rules (AUTOMATIONS.md): a rule typed or said as a sentence, shown back with what the house says right now and
 *  what it would do, tried against the last 14 days and only then switched on. Today shows it only when the server
 *  lists it (BASIL_AUTOMATIONS=on). */
export default function AutomationsCard({ version }: { version: number }) {
  const { data, reload } = useData<Data>("/api/automations", version, 30000);
  const [sentence, setSentence] = useState("");
  const [open, setOpen] = useState<string | null>(null);
  const [dry, setDry] = useState<Record<string, Dry>>({});
  const [busy, setBusy] = useState("");
  const [why, setWhy] = useState("");
  if (!data) return null;
  const run = async (what: string, fn: () => Promise<unknown>) => {
    setBusy(what); setWhy("");
    try { await fn(); await reload(); } catch (e) { setWhy(e instanceof Error ? e.message : "That didn't work"); } finally { setBusy(""); }
  };
  const problem = sentenceProblem(sentence);
  const make = () => run("make", async () => {
    const item = await post<Item>("/api/automations", { sentence: sentence.trim() });
    setSentence(""); setOpen(item.id);
  });
  const save = (id: string, rule: Rule | null) => {
    if (!rule) { setWhy("That edit would leave the rule doing nothing."); return; }
    void run(`edit-${id}`, async () => {
      await api(`/api/automations/${id}`, { method: "PUT", json: { rule } });
      setDry((d) => { const n = { ...d }; delete n[id]; return n; });
    });
  };
  const step = (item: Item) => {
    const next = nextStep(item);
    if (next === "dry-run") {
      return run(`dry-${item.id}`, async () => {
        const result = await post<Dry>(`/api/automations/${item.id}/dry-run`);
        setDry((d) => ({ ...d, [item.id]: result }));
      });
    }
    return run(`${next}-${item.id}`, async () => {
      await post(`/api/automations/${item.id}/${next}`);
      if (next === "on") toast("Switched on. Its runs show here with why.", { tone: "done" });
    });
  };
  const label = { "dry-run": "Dry run", on: "Switch on", off: "Switch off" };
  return (
    <div className="deck-card relative overflow-hidden p-5 xl:col-span-2">
      <span className="deck-eyebrow">House rules</span>
      <div className="mt-3 flex gap-2">
        <input className="input min-w-0 flex-1 text-[13px]" value={sentence} maxLength={320}
          placeholder="If the garage door is open past 10 PM, notify me"
          aria-label="What should happen, and when?" onChange={(e) => setSentence(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter" && !problem && !busy) void make(); }} />
        <button className="btn shrink-0 text-[13px]" disabled={!!problem || !!busy} onClick={() => void make()}>Make rule</button>
      </div>
      {sentence.trim() && problem && <p className="mt-1 text-[12px] text-faint">{problem}</p>}
      {why && <p className="mt-2 text-[12.5px] text-warn">{why}</p>}
      {data.sun && <p className="mt-2 text-[12px] text-faint">{data.sun}</p>}
      <p className="mt-2 text-[12px] text-faint">Rules never change locks, the garage, the alarm or cameras; they can notify you about them. Messages and money only ask you.</p>
      <ul className="mt-4 space-y-3">
        {data.rules.map((item) => {
          const r = item.rule;
          const d = dry[item.id];
          const runs = data.history.filter((h) => h.rule_id === item.id).slice(0, 5);
          return (
            <li key={item.id} className="border-t border-white/[0.06] pt-3">
              <div className="flex items-start gap-2">
                <button className="min-w-0 flex-1 text-left" aria-expanded={open === item.id}
                  onClick={() => setOpen(open === item.id ? null : item.id)}>
                  <div className="text-[14px] font-medium leading-snug">{item.text}</div>
                  <div className="mt-0.5 text-[12.5px] text-dim">{item.on ? "On" : item.checked ? "Off, dry run seen" : "Off, draft"}</div>
                </button>
                <button className={nextStep(item) === "on" ? "btn shrink-0 text-[12px]" : "btn-ghost shrink-0 text-[12px]"}
                  disabled={!!busy} onClick={() => void step(item)}>{label[nextStep(item)]}</button>
              </div>
              {item.note && <p className="mt-1 text-[12px] text-warn">{item.note}</p>}
              {item.preview && !item.on && (
                <div className="mt-2 rounded-xl bg-white/[0.04] p-3">
                  <dl className="space-y-1.5 text-[13px] leading-snug">
                    {previewRows(item.preview).map((row) => (
                      <div key={row.label} className="flex gap-3">
                        <dt className="w-[72px] shrink-0 text-[12px] font-semibold text-faint">{row.label}</dt>
                        <dd className="min-w-0 flex-1">{row.text}</dd>
                      </div>
                    ))}
                  </dl>
                  <p className="mt-2 text-[12px] text-faint">
                    A draft. It is off, and nothing in the house changes until you switch it on.
                    {item.preview.changes_house ? "" : " This rule only notifies you."}
                  </p>
                </div>
              )}
              {d && (
                <div className="mt-2 rounded-xl bg-white/[0.04] p-3">
                  <p className="text-[13px] leading-snug">{d.summary}</p>
                  {d.note && <p className="mt-1 text-[12px] text-faint">{d.note}</p>}
                  <ul className="mt-2 space-y-1 text-[12px] text-dim">
                    {d.rows.slice(0, 8).map((row, i) => (
                      <li key={i}>{row.ran ? "Would run" : "Skipped"} {new Date(row.at).toLocaleString([], { weekday: "short", hour: "numeric", minute: "2-digit" })}: {row.why}</li>
                    ))}
                  </ul>
                </div>
              )}
              {open === item.id && (
                <div className="mt-2 space-y-2 animate-rise text-[12.5px]">
                  {item.sentence && <p className="text-faint">You wrote: {item.sentence}</p>}
                  {r.trigger.type === "time" && (
                    <label className="flex items-center gap-2">At
                      <input className="input w-24 text-[12.5px]" type="time" defaultValue={String(r.trigger.at)}
                        onBlur={(e) => { if (e.target.value !== r.trigger.at) save(item.id, withTime(r, e.target.value)); }} />
                    </label>
                  )}
                  <label className="flex items-center gap-2">Wait first
                    <input className="input w-20 text-[12.5px]" type="number" min={0} max={120} defaultValue={r.delay_min}
                      onBlur={(e) => { const n = Number(e.target.value); if (n !== r.delay_min) save(item.id, withDelay(r, n)); }} />
                    minutes
                  </label>
                  <label className="flex items-center gap-2">
                    <input type="checkbox" checked={r.skip_quiet} onChange={(e) => save(item.id, withQuiet(r, e.target.checked))} />
                    Not during quiet hours
                  </label>
                  {r.conditions.length > 0 && <p className="text-dim">Only if (tap to remove):</p>}
                  <div className="flex flex-wrap gap-1">
                    {r.conditions.map((c, i) => (
                      <button key={i} className="btn-ghost rounded-full text-[12px]" disabled={!!busy}
                        onClick={() => save(item.id, withoutCondition(r, i))}>{String(c.type).replace("_", " ")} ✕</button>
                    ))}
                  </div>
                  <p className="text-dim">Does (tap to remove):</p>
                  <div className="flex flex-wrap gap-1">
                    {r.actions.map((a, i) => (
                      <button key={i} className="btn-ghost rounded-full text-[12px]" disabled={!!busy}
                        onClick={() => save(item.id, withoutAction(r, i))}>{String(a.type).replace("_", " ")} ✕</button>
                    ))}
                  </div>
                  {runs.length > 0 && (
                    <ul className="space-y-1 text-[12px] text-dim">
                      {runs.map((h) => (
                        <li key={h.id} className="flex items-start gap-2">
                          <span className="min-w-0 flex-1">{when(h.at)}: {runLine(h)}</span>
                          {h.undo_id && <button className="btn-ghost shrink-0 text-[11.5px]" disabled={!!busy}
                            onClick={() => void run(`undo-${h.id}`, async () => { toast((await post<{ text: string }>(`/api/automations/runs/${h.id}/undo`)).text); })}>Undo</button>}
                        </li>
                      ))}
                    </ul>
                  )}
                  <button className="btn-ghost text-[12px] text-warn" disabled={!!busy}
                    onClick={() => void run(`del-${item.id}`, () => del(`/api/automations/${item.id}`))}>Remove rule</button>
                </div>
              )}
            </li>
          );
        })}
      </ul>
    </div>
  );
}
