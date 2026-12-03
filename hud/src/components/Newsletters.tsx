import { useState } from "react";
import { post } from "../api";
import { timeAgo } from "../lib";
import { toast } from "./Toasts";
import { useData } from "./useData";

type Sender = {
  addr: string; name: string; total: number; unread: number; open_rate: number; last: string; last_subject: string;
  url: string; mailto: string; one_click: boolean; since_unsubscribe?: number; unsubscribed_on?: string;
};
type Snap = { connected: boolean; scanned_at: number | null; line: string; senders: Sender[]; more: number;
  still_sending: Sender[]; unread_emails: number };

/** Newsletters the user never opens, ranked. Basil never unsubscribes: each tap asks, then opens the sender's own page. */
export default function Newsletters({ version }: { version: number }) {
  const { data, reload } = useData<Snap>("/api/newsletters", version, 30 * 60000);
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState("");
  if (!data?.connected || (!data.senders.length && !data.still_sending.length)) return null;

  const mark = async (s: Sender, status: "kept" | "unsubscribed") => {
    setBusy(s.addr);
    try { await post("/api/newsletters/mark", { addr: s.addr, status }); await reload(); }
    catch (e) { toast((e as Error).message || "Couldn't save that", { tone: "warn" }); }
    finally { setBusy(""); }
  };
  const unsubscribe = (s: Sender) => {
    const how = s.url ? "open their unsubscribe page" : "open a pre-filled unsubscribe email for you to send";
    if (!window.confirm(`Unsubscribe from ${s.name}?\n\nI'll ${how}. You finish it there; I don't click or send anything.`)) return;
    window.open(s.url || s.mailto, "_blank", "noopener,noreferrer");
    void mark(s, "unsubscribed");
    toast(`Marked ${s.name} as unsubscribed. I'll tell you if they keep mailing.`, { tone: "done" });
  };

  return (
    <div className="mt-3 border-t border-edge pt-3">
      <button className="flex w-full items-center gap-2 text-left text-[11px] text-faint hover:text-text" aria-expanded={open}
        onClick={() => setOpen(!open)}>
        <span className="min-w-0 flex-1">
          {data.line || "Newsletters"}
          {data.still_sending.length > 0 && <span className="text-warn"> · {data.still_sending.length} still mailing after you unsubscribed</span>}
        </span>
        <span className="chip py-0.5 text-[10.5px]">{open ? "Hide" : "Clean up"}</span>
      </button>
      {open && (
        <div className="mt-2.5 flex flex-col gap-1.5 animate-rise">
          {data.still_sending.map((s) => (
            <div key={`still-${s.addr}`} className="flex items-center gap-2 rounded-lg border border-warn/30 bg-warn/[0.04] px-2.5 py-2">
              <div className="min-w-0 flex-1">
                <div className="truncate text-xs font-medium">{s.name}</div>
                <div className="truncate text-[10.5px] text-warn">
                  {s.since_unsubscribe} more since you unsubscribed on {s.unsubscribed_on}: the link may not have worked
                </div>
              </div>
              {(s.url || s.mailto) && (
                <button className="chip shrink-0 py-0.5 text-[10.5px]" disabled={busy === s.addr} onClick={() => unsubscribe(s)}>Try again</button>
              )}
            </div>
          ))}
          {data.senders.map((s) => (
            <div key={s.addr} className="flex items-center gap-2 rounded-lg border border-edge bg-ink/40 px-2.5 py-2">
              <div className="min-w-0 flex-1">
                <div className="truncate text-xs font-medium">{s.name}</div>
                <div className="truncate text-[10.5px] text-faint">
                  {s.unread} of {s.total} unopened · last {timeAgo(new Date(s.last).getTime() / 1000)}
                  {s.last_subject ? ` · ${s.last_subject}` : ""}
                </div>
              </div>
              <button className="shrink-0 text-[10.5px] text-faint hover:text-text" disabled={busy === s.addr}
                title="Keep getting these; stop listing them" onClick={() => void mark(s, "kept")}>Keep</button>
              <button className="chip shrink-0 py-0.5 text-[10.5px]" disabled={busy === s.addr} onClick={() => unsubscribe(s)}>Unsubscribe</button>
            </div>
          ))}
          <p className="mt-1 text-[10.5px] text-faint">
            {data.more > 0 ? `${data.more} more below these. ` : ""}From the last 60 days of headers{data.scanned_at ? `, read ${timeAgo(data.scanned_at)}` : ""}.
          </p>
        </div>
      )}
    </div>
  );
}
