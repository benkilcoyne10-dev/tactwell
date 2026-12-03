import { NAME } from "../brand";
import { md } from "../clock";
import { useState } from "react";
import { api, post } from "../api";
import { timeAgo } from "../lib";
import { copyThen } from "../reviewActions";
import { CLIENT_ID, type Basil } from "../useBasil";
import { EMPTY, useWit } from "../voice";
import Icon from "./Icon";
import Newsletters from "./Newsletters";
import { toast } from "./Toasts";
import { TileHead } from "./Tile";
import { useData } from "./useData";
import { cleanSender } from "./Today";

type Proposal = {
  id: number; type: "plan_step" | "complete_step" | "open_loop" | "reminder" | "draft_reply";
  title: string; first_action: string; why: string; due: string; who: string; direction: string; when: string;
  draft: string; step_key: string; status: "pending" | "approved" | "dismissed"; result: Record<string, string> | null;
};
export type Item = {
  msg_id: string; sender: string; subject: string; summary: string; kind: string; received: string;
  status: string; proposals: Proposal[]; replied?: string; who?: string;
};
type Snap = {
  enabled: boolean; connected: boolean; can_send: boolean; provider: string | null; last_scan: number | null; last_error: string;
  counts: Record<string, number>; pending: Item[];
};

const LABEL: Record<Proposal["type"], string> = {
  plan_step: "Add to plan", complete_step: "Mark step done", open_loop: "Track it",
  reminder: "Remind me", draft_reply: "Draft reply",
};
const ICON: Record<Proposal["type"], string> = {
  plan_step: "walk", complete_step: "tasks", open_loop: "activity", reminder: "moon", draft_reply: "send",
};
const KIND: Record<string, string> = {
  action: "needs action", reply_needed: "needs a reply", waiting_on_them: "they owe you", deadline: "deadline",
  fyi: "fyi", noise: "noise", cold_sales: "cold pitch", cold_recruiter: "recruiter",
};

type Cold = { count: number; line: string; filter_recruiters: boolean };

/** Cold outreach kept out of Needs you this week, plus the one switch for recruiter mail. */
function ColdLine({ version }: { version: number }) {
  const { data, reload } = useData<Cold>("/api/inbox/cold", version, 10 * 60000);
  if (!data) return null;
  return (
    <div className="mt-3 flex flex-wrap items-center gap-2 border-t border-edge pt-3 text-[11px] text-faint">
      <span className="min-w-0 flex-1">{data.line || "No cold outreach this week."}</span>
      <button className="chip py-0.5 text-[10.5px] hover:brightness-125" aria-pressed={data.filter_recruiters}
        title={data.filter_recruiters ? "Recruiter mail goes to the weekly digest" : "Recruiter mail stays in Needs you"}
        onClick={async () => { await post("/api/inbox/cold", { filter_recruiters: !data.filter_recruiters }); await reload(); }}>
        Recruiters: {data.filter_recruiters ? "digest" : "shown"}
      </button>
    </div>
  );
}

function detail(p: Proposal): string {
  if (p.type === "plan_step") return `First: ${p.first_action}${p.due ? ` · due ${p.due}` : ""}`;
  if (p.type === "reminder") return p.when ? new Date(p.when).toLocaleString(undefined, { weekday: "short", month: "short", day: "numeric", hour: "numeric", minute: "2-digit" }) : p.due;
  if (p.type === "open_loop") return `${p.direction === "owed_to_me" ? "They owe you" : "You owe"}${p.who ? ` · ${p.who}` : ""}${p.due ? ` · by ${p.due}` : ""}`;
  if (p.type === "complete_step") return p.why || "This email shows it's finished";
  return "";
}

export function ProposalRow({ item, p, onDone, canSend }: { item: Item; p: Proposal; onDone: () => void; canSend: boolean }) {
  const [draft, setDraft] = useState(p.draft);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [copied, setCopied] = useState(false);
  const decide = async (approve: boolean) => {
    setBusy(true); setErr("");
    try {
      await post(`/api/inbox/${encodeURIComponent(item.msg_id)}/${p.id}`,
        { approve, edits: p.type === "draft_reply" && draft !== p.draft ? { draft } : undefined });
      onDone();
      return true;
    } catch (e) { setErr((e as Error).message); return false; } finally { setBusy(false); }
  };
  // "Copy instead" / "Use draft": the item can leave the tile once approved, so the copy happens in this tap
  const copyAndUse = async () => {
    setErr("");
    try {
      await copyThen(draft, (t) => navigator.clipboard.writeText(t), async () => {
        if (await decide(true)) toast("Copied your reply. Paste it into Gmail.", { icon: "send", tone: "done" });
      });
    } catch { setErr("Couldn't copy it. Select the text and copy it, then tap again."); }
  };
  const send = async () => {
    setBusy(true); setErr("");
    try {
      // the exact address, not the sender's name: a mail can ask for replies to go somewhere else
      const base = `/api/inbox/${encodeURIComponent(item.msg_id)}`;
      const { to } = await api<{ to: string }>(`${base}/reply-to`);
      if (!to) throw new Error(`${NAME} couldn't read the reply address`);
      if (!window.confirm(`Send this reply to ${to}?\n\n${draft}`)) return;
      await post(`${base}/${p.id}/send`, { draft, to });
      onDone();
    } catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  };
  if (p.status !== "pending") {
    const r = p.result ?? {};
    if (p.type === "draft_reply" && r.sent) {
      return <div className="text-[11px] text-glow">Reply sent to {item.sender.split("<")[0].trim()}</div>;
    }
    return p.type === "draft_reply" && p.status === "approved" ? (
      <div className="rounded-lg border border-glow/25 bg-glow/[0.05] p-2.5 text-xs">
        <p className="whitespace-pre-wrap leading-relaxed">{r.draft}</p>
        <div className="mt-2 flex gap-3">
          <button className="text-glow" onClick={async () => { await navigator.clipboard.writeText(r.draft ?? ""); setCopied(true); }}>
            {copied ? "Copied" : "Copy"}
          </button>
          <a className="text-glow" href={r.open_in_gmail} target="_blank" rel="noreferrer">Open in Gmail</a>
        </div>
      </div>
    ) : <div className="text-[11px] text-faint">{LABEL[p.type]}: {p.status === "approved" ? "done" : "dismissed"}</div>;
  }
  return (
    <div className="rounded-lg border border-edge bg-ink/50 p-2.5">
      <div className="flex items-start gap-2">
        <Icon name={ICON[p.type]} size={14} className="mt-0.5 shrink-0 text-glow" />
        <div className="min-w-0 flex-1">
          <div className="text-[10px] font-semibold uppercase tracking-wider text-faint">{LABEL[p.type]}</div>
          <div className="text-sm leading-snug">{p.title}</div>
          {detail(p) && <div className="mt-0.5 text-[11px] leading-snug text-dim">{detail(p)}</div>}
          {p.type === "draft_reply" && (
            <textarea aria-label="Reply draft" value={draft} onChange={(e) => setDraft(e.target.value)} rows={Math.min(8, draft.split("\n").length + 1)}
              className="mt-2 w-full rounded-lg border border-edge bg-raised p-2 text-xs leading-relaxed" />
          )}
        </div>
      </div>
      <div className="mt-2 flex gap-2">
        {p.type === "draft_reply" && canSend && (
          <button className="btn-primary px-3 py-1 text-xs" disabled={busy || !draft.trim()} onClick={send}>Send</button>
        )}
        <button className={`${p.type === "draft_reply" && canSend ? "btn" : "btn-primary"} px-3 py-1 text-xs`} disabled={busy}
          onClick={() => void (p.type === "draft_reply" ? copyAndUse() : decide(true))}>
          {p.type === "draft_reply" ? (canSend ? "Copy instead" : "Use draft") : "Yes"}
        </button>
        <button className="btn px-3 py-1 text-xs text-faint" disabled={busy} onClick={() => decide(false)}>No</button>
      </div>
      {err && <p className="mt-1 text-[11px] text-bad">{err}</p>}
    </div>
  );
}

/** Inbox-to-action: new mail turned into steps that wait for your yes. Replies send only on your tap + confirm. */
export default function InboxActions({ basil }: { basil: Basil }) {
  const { data, reload } = useData<Snap>("/api/inbox", basil.version);
  const wit = useWit(basil.version);
  const [scanning, setScanning] = useState(false);
  if (!data) return null;
  const pending = data.pending;
  const steps = data.counts.proposals ?? 0;
  return (
    <div className="panel">
      <TileHead icon="send" hue="sky" title="From your inbox">
        {steps > 0 && <span className="chip chip-glow">{steps} to decide</span>}
        <button className="text-xs text-faint hover:text-text disabled:opacity-50" disabled={scanning || !data.connected}
          title={data.connected ? (data.last_scan ? `Checked ${timeAgo(data.last_scan)}` : "Check mail now") : "Gmail isn't linked"}
          onClick={async () => { setScanning(true); try { await post("/api/inbox/scan"); await reload(); } finally { setScanning(false); } }}>
          {scanning ? "Checking…" : "Check now"}
        </button>
      </TileHead>
      <div className="mt-3 space-y-2">
      {!data.connected && <p className="text-[11px] text-faint">Gmail isn't linked: mail arrives when a Claude session sends it in.</p>}
      {data.last_error && <p className="text-[11px] text-bad">{data.last_error}</p>}
      {pending.length === 0 && <p className="text-xs text-faint">{EMPTY.inbox(wit)}</p>}
      </div>
      <div className="mt-2 flex flex-col gap-3">
        {pending.map((item) => (
          <div key={item.msg_id} className="rounded-xl border border-edge bg-raised/60 p-3 animate-rise">
            <div className="flex items-baseline gap-2">
              <span className="truncate text-sm font-medium">{cleanSender(item.sender)}</span>
              {item.who && <span className="chip chip-glow shrink-0 text-[10px]" title={item.sender}>{item.who}</span>}
              <span className="chip shrink-0 text-[10px]">{KIND[item.kind] ?? item.kind}</span>
              {item.replied && (
                <span className="chip chip-glow shrink-0 text-[10px]" title={`${NAME} found your reply in Sent`}>
                  ✓ You replied {md(item.replied)}
                </span>
              )}
              <button className="ml-auto shrink-0 text-faint hover:text-glow" title="Read it to me" aria-label={`Read the email from ${cleanSender(item.sender)} aloud`}
                onClick={() => void post(`/api/inbox/${encodeURIComponent(item.msg_id)}/read-aloud`, { client: CLIENT_ID })}>
                <Icon name="speaker" size={14} />
              </button>
              <button className="shrink-0 text-[11px] text-faint hover:text-text"
                onClick={async () => { await post(`/api/inbox/${encodeURIComponent(item.msg_id)}/dismiss`); await reload(); }}>
                Dismiss all
              </button>
            </div>
            <div className="truncate text-xs text-faint">{item.subject}</div>
            <p className="mt-1.5 text-xs leading-relaxed text-dim">{item.summary}</p>
            <div className="mt-2.5 flex flex-col gap-2">
              {item.proposals.map((p) => <ProposalRow key={p.id} item={item} p={p} onDone={reload} canSend={data.can_send} />)}
            </div>
          </div>
        ))}
      </div>
      <ColdLine version={basil.version} />
      <Newsletters version={basil.version} />
    </div>
  );
}
