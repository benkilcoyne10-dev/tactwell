import { useEffect, useState } from "react";
import { api, del, post } from "../api";
import { toast } from "./Toasts";

type Status = { set: boolean; editable: boolean; why: string; mode?: string };

/** The Anthropic API key box (first run and Settings). The key only goes to the PC; the page never gets it back. */
export default function KeyCard({ firstRun }: { firstRun?: boolean }) {
  const [now, setNow] = useState<Status | null>(null);
  const [key, setKey] = useState("");
  const [busy, setBusy] = useState(false);
  const [why, setWhy] = useState("");
  useEffect(() => { api<Status>("/api/ai-key").then(setNow).catch(() => {}); }, []);
  if (!now || (firstRun && (now.set || !now.editable))) return null;
  const run = async (fn: () => Promise<unknown>, done: string, local = done) => {
    setBusy(true); setWhy("");
    try { const s = (await fn()) as Status; setNow(s); setKey(""); toast(s.mode === "local" ? local : done, { tone: "done" }); }
    catch (e) { setWhy(e instanceof Error ? e.message : "Couldn't save that"); }
    finally { setBusy(false); }
  };
  return (
    <form className="flex flex-col gap-2" onSubmit={(e) => {
      e.preventDefault();
      if (key) void run(() => post("/api/ai-key", { key }), "Key saved. Your first message will try it.",
        "Key saved. The model on this PC still answers; to use Claude, pick it under Systems.");
    }}>
      <label className="flex flex-col gap-1 text-[13px] text-text">
        {firstRun ? "Anthropic API key (optional)" : `Anthropic API key: ${now.set ? "set" : "not set"}`}
        {now.editable && <input type="password" value={key} onChange={(e) => setKey(e.target.value.trim())}
          autoComplete="new-password" spellCheck={false} placeholder={now.set ? "Paste a new key to replace it" : "Paste your key"}
          className="input px-3 py-2 text-[15px]" />}
      </label>
      <p className="text-[11.5px] text-faint">
        For chat with Claude. Paid by use, from console.anthropic.com. Saved in the .env file on this PC.
      </p>
      {now.why && <p className="text-[12px] text-warn">{now.why}</p>}
      {why && <p role="alert" className="text-[12px] text-bad">{why}</p>}
      {now.editable && <div className="flex gap-2">
        <button type="submit" className="btn-primary px-4 py-2 text-[13px]" disabled={busy || !key}>Save key</button>
        {now.set && !firstRun && <button type="button" className="btn py-2" disabled={busy}
          onClick={() => { if (window.confirm("Remove the API key from this PC?")) void run(() => del("/api/ai-key"), "Key removed"); }}>
          Remove
        </button>}
      </div>}
    </form>
  );
}
