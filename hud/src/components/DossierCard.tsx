import { useState } from "react";
import { api } from "../api";
import { useAction } from "./useData";

type Item = Record<string, string | boolean | number | null | undefined | unknown[]>;
type Section = { source: string; items: Item[] };
type Dossier = { subject: string; sections: Section[]; found: number; missing: string };

const LABEL: Record<string, string> = {
  people: "Your notes", memory: "What I remember", "open loops": "Open loops", tasks: "Tasks",
  decisions: "Decisions", "mind map": "Mind map", mail: "Latest mail", calendar: "Calendar",
  "connected to": "Connected to",
};

function line(source: string, i: Item): { main: string; sub?: string } {
  const s = (k: string) => (i[k] == null ? "" : String(i[k]));
  switch (source) {
    case "people": return { main: [s("name"), s("relation")].filter(Boolean).join(" · "), sub: s("notes") && s("notes") !== "[]" ? s("notes") : undefined };
    case "memory": return { main: s("text") };
    case "open loops": return { main: `${s("direction") === "owed_to_me" ? "They owe you: " : "You owe: "}${s("what")}`, sub: s("due") || undefined };
    case "tasks": return { main: s("title"), sub: s("state").replace(/_/g, " ") };
    case "decisions": return { main: s("what"), sub: [s("day"), s("why")].filter(Boolean).join(" · ") || undefined };
    case "mind map": return { main: s("label"), sub: s("notes") || undefined };
    case "mail": return { main: `${s("from")} · ${s("subject")}`, sub: s("gist") || undefined };
    case "calendar": return { main: s("title"), sub: [i.upcoming ? "coming up" : "past", s("start").replace("T", " "), s("where")].filter(Boolean).join(" · ") };
    case "connected to": return { main: s("what"), sub: s("why") };
    default: return { main: JSON.stringify(i) };
  }
}

/** "What do you know about Dana?": everything Basil holds on a person, organization or topic, each part
 *  labeled with where it came from. Reads only. */
export default function DossierCard() {
  const [q, setQ] = useState("");
  const [out, setOut] = useState<Dossier | null>(null);
  const act = useAction();
  const ask = (e: React.FormEvent) => {
    e.preventDefault();
    const subject = q.trim();
    if (!subject) return;
    void act.run(() => api<Dossier>(`/api/dossier?q=${encodeURIComponent(subject)}`).then(setOut));
  };
  return (
    <div className="panel">
      <span className="label">What do I know about…</span>
      <form className="mt-2 flex gap-2" onSubmit={ask}>
        <input className="input flex-1" value={q} onChange={(e) => setQ(e.target.value)}
          placeholder="A person, organization or topic" aria-label="Dossier subject" maxLength={60} />
        <button className="btn-primary" disabled={act.busy || !q.trim()}>{act.busy ? "…" : "Ask"}</button>
      </form>
      {act.error && <p className="mt-2 text-xs text-warn">{act.error}</p>}
      {out && (
        <div className="mt-3 space-y-3 text-sm animate-rise">
          {out.found === 0 && <p className="text-dim">Nothing on {out.subject} yet.</p>}
          {out.sections.map((sec) => (
            <div key={sec.source}>
              <div className="mb-1 flex items-center gap-2">
                <span className="text-[11px] uppercase tracking-wide text-faint">{LABEL[sec.source] ?? sec.source}</span>
                <span className="chip">{sec.items.length}</span>
              </div>
              <ul className="space-y-1">
                {sec.items.map((it, n) => {
                  const l = line(sec.source, it);
                  return (
                    <li key={n} className="leading-snug">{l.main}
                      {l.sub && <span className="block text-xs text-dim">{l.sub}</span>}</li>
                  );
                })}
              </ul>
            </div>
          ))}
          {out.missing && <p className="text-xs text-faint">{out.missing}</p>}
        </div>
      )}
    </div>
  );
}
