import { useState } from "react";
import { api, post } from "../api";
import { fileToPaper, flaggedBillLines, hasPaper, restsOn, tooBig, type BillPage, type PaperIn, type Result } from "../billcheck";
import { useData } from "./useData";

/** Bill checker: the bill beside the insurer's paper. Totals are shown first; flags only when both papers add up.
 * The letter is copied, never sent from here. Shows only while BASIL_BILL_CHECK is on. */
export default function BillCheckCard({ version }: { version: number }) {
  const { data } = useData<BillPage>("/api/bill-check", version, 0);
  const [papers, setPapers] = useState<{ bill: PaperIn | null; eob: PaperIn | null }>({ bill: null, eob: null });
  const [result, setResult] = useState<Result | null>(null);
  const [busy, setBusy] = useState("");
  const [why, setWhy] = useState("");
  const [copied, setCopied] = useState(false);
  if (!data?.on) return null;

  const run = async (name: string, fn: () => Promise<Result>) => {
    setBusy(name); setWhy(""); setCopied(false);
    try { setResult(await fn()); } catch (e) { setWhy(e instanceof Error ? e.message : "That didn't work"); } finally { setBusy(""); }
  };
  const check = (wording = "template") => run(wording === "model" ? "word" : "check",
    () => post<Result>("/api/bill-check", { bill: papers.bill, eob: hasPaper(papers.eob) ? papers.eob : null, wording }));
  const pick = async (slot: "bill" | "eob", file: File | undefined) => {
    if (!file) return;
    const big = tooBig(file.size);
    if (big) { setWhy(big); return; }
    setPapers({ ...papers, [slot]: await fileToPaper(file) });
  };
  const slot = (key: "bill" | "eob", label: string) => {
    const p = papers[key];
    return (
      <div className="min-w-[14rem] flex-1">
        <div className="text-[12px] text-faint">{label}</div>
        <textarea className="input mt-1 h-24 w-full font-mono text-[12px]" aria-label={`${label}: type or paste its lines`}
          placeholder="Type or paste the lines, or choose a file" value={p?.data ? "" : p?.text ?? ""} disabled={!!p?.data}
          onChange={(e) => setPapers({ ...papers, [key]: { name: `${key}.txt`, text: e.target.value } })} />
        <div className="mt-1 flex items-center gap-2 text-[12px]">
          <label className="btn cursor-pointer text-[12px]">Choose a file
            <input type="file" className="hidden" accept=".pdf,.csv,.txt" aria-label={`Choose the ${label} file`}
              onChange={(e) => { void pick(key, e.target.files?.[0]); e.target.value = ""; }} />
          </label>
          {p?.data && <><span className="truncate text-faint">{p.name}</span>
            <button className="btn-ghost text-[12px]" onClick={() => setPapers({ ...papers, [key]: null })}>Remove</button></>}
        </div>
      </div>
    );
  };
  const marked = result ? flaggedBillLines(result.flags) : new Set<number>();

  return (
    <div className="deck-card relative overflow-hidden p-5 xl:col-span-2">
      <span className="deck-eyebrow">Bill checker</span>
      <p className="mt-2 text-[12.5px] text-dim">Put a medical bill beside the insurer's explanation of benefits. Reads {data.reads} {data.keeps}</p>
      <div className="mt-3 flex flex-wrap gap-4">{slot("bill", "The bill")}{slot("eob", "The insurer's paper")}</div>
      <div className="mt-3 flex flex-wrap items-center gap-2">
        <button className="btn-primary text-[13px]" disabled={!!busy || !hasPaper(papers.bill)} onClick={() => void check()}>
          {busy === "check" ? "Checking…" : "Check the bill"}</button>
        <button className="btn text-[13px]" disabled={!!busy} onClick={() => void run("sample", () => api<Result>("/api/bill-check/sample"))}>
          {busy === "sample" ? "Checking…" : "Try the sample"}</button>
        {result?.letter && !result.sample && hasPaper(papers.bill) && (
          <button className="btn-ghost text-[13px]" disabled={!!busy} onClick={() => void check("model")}>
            {busy === "word" ? "Wording…" : "Word the letter with the model"}</button>)}
      </div>
      {why && <p className="mt-2 text-[12.5px] text-warn">{why}</p>}
      <p className="mt-2 text-[12px] text-faint">{data.cant}</p>

      {result && (
        <div className="mt-4 space-y-4">
          {result.sample && <p className="text-[12.5px] text-faint">{result.sample.about}</p>}
          <section aria-label="Do the lines add up to the printed totals?">
            <h3 className="text-[13px] font-medium">First: do the lines read add up to each printed total?</h3>
            <ul className="mt-1 space-y-0.5 text-[12.5px]">
              {result.totals.map((t) => (
                <li key={`${t.paper}-${t.column}`} className={t.adds_up ? "text-dim" : "text-warn"}>
                  {t.paper === "bill" ? "Bill" : "Insurer's paper"}, {t.column}: lines read {t.read_shown}, printed {t.printed_shown}
                  {t.adds_up ? " · adds up" : ` · off by ${t.difference_shown}`}
                </li>
              ))}
            </ul>
            {result.stopped && <p className="mt-1 text-[12.5px] text-warn">{result.stopped}</p>}
          </section>

          <section aria-label="The lines side by side" className="overflow-x-auto">
            <table className="w-full text-left text-[12px]">
              <thead className="text-faint"><tr>
                <th className="pr-2">Bill line</th><th className="pr-2">Date</th><th className="pr-2">Code</th><th className="pr-2">Service</th>
                <th className="pr-2 text-right">Charge</th><th className="pr-2 text-right">Bill says owed</th>
                <th className="pr-2">Insurer line</th><th className="pr-2 text-right">Billed</th><th className="pr-2 text-right">Allowed</th>
                <th className="pr-2 text-right">Plan paid</th><th className="pr-2 text-right">Patient owes</th><th>Note</th>
              </tr></thead>
              <tbody>
                {result.side_by_side.map((r, i) => (
                  <tr key={i} className={`border-t border-white/[0.06] ${r.bill && marked.has(r.bill.no) ? "text-warn" : ""}`}>
                    <td className="pr-2">{r.bill?.no ?? ""}</td><td className="pr-2">{(r.bill ?? r.eob)?.date ?? ""}</td>
                    <td className="pr-2">{(r.bill ?? r.eob)?.code ?? ""}</td><td className="pr-2">{(r.bill ?? r.eob)?.text ?? ""}</td>
                    <td className="pr-2 text-right">{r.bill?.amount_shown ?? ""}</td><td className="pr-2 text-right">{r.bill?.owe_shown ?? ""}</td>
                    <td className="pr-2">{r.eob?.no ?? ""}</td><td className="pr-2 text-right">{r.eob?.amount_shown ?? ""}</td>
                    <td className="pr-2 text-right">{r.eob?.allowed_shown ?? ""}</td><td className="pr-2 text-right">{r.eob?.paid_shown ?? ""}</td>
                    <td className="pr-2 text-right">{r.eob?.owe_shown ?? ""}</td><td className="text-faint">{r.note}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>

          {result.adds_up && (
            <section aria-label="What the papers prove">
              <h3 className="text-[13px] font-medium">What the numbers prove</h3>
              {result.flags.length === 0 && <p className="mt-1 text-[12.5px] text-dim">{result.nothing_found}</p>}
              <ul className="mt-1 space-y-2">
                {result.flags.map((f) => (
                  <li key={f.id} className="text-[12.5px]"><span className="font-medium">{f.title}.</span> {f.says}
                    <div className="text-[12px] text-faint">Rests on {restsOn(f)}</div></li>
                ))}
              </ul>
              {result.not_compared.map((n) => <p key={n} className="mt-1 text-[12px] text-faint">{n}</p>)}
            </section>
          )}

          {result.letter && (
            <section aria-label="A letter to send yourself">
              <h3 className="text-[13px] font-medium">A letter to the billing office</h3>
              {result.wording_note && <p className="text-[12px] text-faint">{result.wording_note}</p>}
              <pre className="mt-1 whitespace-pre-wrap rounded-lg border border-edge p-3 text-[12px]">{result.letter}</pre>
              <button className="btn mt-2 text-[12px]" onClick={() => void navigator.clipboard.writeText(result.letter).then(() => setCopied(true), () => setWhy("Copying didn't work; select the letter and copy it."))}>
                {copied ? "Copied" : "Copy the letter"}</button>
              <span className="ml-2 text-[12px] text-faint">Nothing is sent from here: you send it yourself.</span>
              <h3 className="mt-3 text-[13px] font-medium">Three points for a phone call</h3>
              <ol className="mt-1 list-decimal space-y-1 pl-5 text-[12.5px]">{result.call_points.map((c) => <li key={c}>{c}</li>)}</ol>
            </section>
          )}
          <p className="text-[12px] text-faint">{result.not_advice}</p>
        </div>
      )}
    </div>
  );
}
