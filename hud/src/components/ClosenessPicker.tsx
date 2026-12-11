import { useEffect, useState } from "react";
import { api, post } from "../api";
import { toast } from "./Toasts";

export type Closeness = "reserved" | "warm" | "close";
export const CLOSENESS: Closeness[] = ["reserved", "warm", "close"];
export const CLOSENESS_HELP: Record<Closeness, string> = {
  reserved: "Strictly the work. Nothing personal, no check-ins, no questions about your life.",
  warm: "Knows you, and it shows: remembers what matters, names a win, notices a rough week.",
  close: "Knows you best: honest opinions, a push on goals you set yourself, and one question a day in typed chat.",
};

/** How close the assistant is with you: your choice at first run and in Settings, saved the moment it's picked. */
export default function ClosenessPicker() {
  const [level, setLevel] = useState<Closeness>("warm");
  useEffect(() => {
    api<{ closeness?: Closeness }>("/api/persona").then((p) => { if (p.closeness) setLevel(p.closeness); }).catch(() => {});
  }, []);
  const pick = (c: Closeness) => {
    const was = level;
    setLevel(c);
    void post("/api/persona", { closeness: c })
      .then(() => toast(`Closeness: ${c}`))
      .catch(() => { setLevel(was); toast("Couldn't change the closeness setting", { tone: "warn" }); });
  };
  return (
    <div className="flex flex-col gap-2">
      <div className="text-[13px] text-text">Closeness</div>
      <div className="flex flex-wrap gap-2" role="radiogroup" aria-label="How close your assistant is with you">
        {CLOSENESS.map((c) => (
          <button key={c} type="button" role="radio" aria-checked={level === c}
            className={`chip py-1 capitalize ${level === c ? "chip-glow" : ""}`} onClick={() => pick(c)}>{c}</button>
        ))}
      </div>
      <p className="text-[12px] text-faint">{CLOSENESS_HELP[level]}</p>
      <p className="text-[11.5px] text-faint">
        Personal remarks stay in private chat. A shared speaker gets the answer and nothing else, unless the house is
        sure you're home alone. What it knows about you stays on this computer, and you can read, edit or erase it in
        Memory.
      </p>
    </div>
  );
}
