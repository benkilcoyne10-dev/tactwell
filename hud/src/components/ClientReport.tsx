import { NAME } from "../brand";
import { useEffect, useState } from "react";
import { api, post } from "../api";
import Sheet from "./Sheet";

type Report = { month: string; title: string; prev_month: string; next_month: string; words: string; line: string;
  gaps: string[]; page: string; private: { unread: { day: string; text: string }[]; unsure_names: string[] } };

/** A client's month, opened as its own page to save as a PDF from the print dialog. Basil builds the page
 * (basil/cos/clientreport.py); sending it stays the user's act. */
export default function ClientReport({ cid, name, onClose }: { cid: number; name: string; onClose: () => void }) {
  const [month, setMonth] = useState("");
  const [r, setReport] = useState<Report | null>(null);
  const [words, setWords] = useState("");
  const [error, setError] = useState("");
  const url = `/api/client-report/${cid}`;
  const load = (req: Promise<Report>) => req
    .then((out) => { setReport(out); setWords(out.words); setError(""); return out; })
    .catch((e: Error) => { setError(e.message); return null; });
  useEffect(() => { void load(api<Report>(`${url}?month=${month}`)); }, [url, month]);
  const preview = (m: string) => {
    const tab = window.open(""); // opened inside the tap, or the browser blocks it
    void load(post<Report>(url, { month: m, words })).then((out) => {
      if (!tab) return setError(`Allow pop-ups for ${NAME} to open the page.`);
      if (!out) return tab.close();
      tab.document.write(out.page);
      tab.document.close();
      tab.print();
    });
  };
  return (
    <Sheet open onClose={onClose} eyebrow="Progress report" title={name}>
      {error && <div className="text-[13px] text-warn">{error}</div>}
      {r && (
        <div className="space-y-2.5">
          <div className="flex items-center justify-between text-[13px]">
            <button className="btn" onClick={() => setMonth(r.prev_month)} aria-label="Month before">‹</button>
            {r.title}
            <button className="btn" disabled={!r.next_month} onClick={() => setMonth(r.next_month)} aria-label="Month after">›</button>
          </div>
          <div className="text-[14px] leading-snug">{r.line}</div>
          {r.gaps.map((g) => <div key={g} className="text-[12.5px] text-dim">{g}</div>)}
          <textarea className="input w-full" rows={2} maxLength={400} value={words} onChange={(e) => setWords(e.target.value)}
            onBlur={() => words !== r.words && void load(post<Report>(url, { month: r.month, words }))}
            placeholder="Your two sentences (printed on the page)" aria-label="Your note on the page" />
          <button className="btn w-full" onClick={() => preview(r.month)}>Preview PDF</button>
          {r.private.unsure_names.map((n) => <div key={n} className="text-[12px] text-faint">“{n}” fits more than one client: not counted.</div>)}
          {r.private.unread.slice(0, 6).map((u, i) => <div key={i} className="text-[12px] text-faint">Not on the page, {u.day}: {u.text}</div>)}
        </div>
      )}
    </Sheet>
  );
}
