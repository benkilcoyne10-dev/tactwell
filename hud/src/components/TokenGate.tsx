import { useState } from "react";
import { NAME } from "../brand";
import { REFUSED, setToken, signInNeeded, tryKey } from "../api";
import { tokenFrom } from "../tokengate";

// Shown on a phone or tablet that has no sign-in token yet. Nothing is sent to Basil until it has one, so a bare
// link or a cleared browser can't trip the lockout.
export default function TokenGate() {
  const [text, setText] = useState("");
  const [bad, setBad] = useState("");
  const [busy, setBusy] = useState(false);
  const [refused] = useState(() => { try { return sessionStorage.getItem(REFUSED) ?? ""; } catch { return ""; } });
  if (!signInNeeded()) return null;

  async function save(from = text) {
    const t = tokenFrom(from);
    if (!t) { setBad(from.trim() ? "That doesn't look like a sign-in link. Copy it again on your PC." : "There is nothing copied yet. Copy the link first."); return; }
    setBusy(true);
    const wrong = await tryKey(t);
    setBusy(false);
    if (wrong) { setText(t); setBad(wrong); return; } // a pasted key is already off the clipboard: keep it here to try again
    try { sessionStorage.removeItem(REFUSED); } catch { /* private mode */ }
    setToken(t);
    location.replace(location.pathname); // start clean with the token stored
  }

  /** iPhone's Home Screen app has a sign-in of its own: the link was copied in Safari a moment ago. */
  async function paste() {
    try {
      const copied = await navigator.clipboard.readText();
      if (tokenFrom(copied)) void navigator.clipboard.writeText("").catch(() => {}); // the key doesn't stay on the clipboard
      await save(copied);
    } catch { setBad("This phone didn't allow the paste. Press and hold in the box below, then choose Paste."); }
  }

  return (
    <div className="fixed inset-0 z-[90] flex items-center justify-center bg-ink px-4"
      role="dialog" aria-modal="true" aria-label={`Sign in to ${NAME}`}>
      <form className="deck-card w-[min(420px,92vw)] p-6" onSubmit={(e) => { e.preventDefault(); void save(); }}>
        <h1 className="text-[21px] font-semibold tracking-[-0.025em]">{refused ? "This phone was signed out" : `Sign in to ${NAME}`}</h1>
        <p className="mt-2 text-[14.5px] leading-relaxed text-dim">
          {refused === "wait" ? "Too many wrong keys were tried, so your PC is ignoring this phone for 15 minutes. Then scan a new code."
            : refused ? "Your PC no longer accepts this phone's key. It was removed there, or the link came from another PC."
            : `${NAME} runs on your PC, so this phone needs its key once.`}
        </p>
        <ol className="mt-3 space-y-1.5 text-[14.5px] leading-snug text-dim">
          <li>1. On the PC, open {NAME}, then Settings, then <b className="font-medium text-text">Connect a phone</b>.</li>
          <li>2. Scan the code with this phone's camera.</li>
        </ol>
        <button type="button" className="btn-primary mt-4 h-12 w-full text-[15px]" disabled={busy} onClick={() => void paste()}>Paste and sign in</button>
        <p className="mt-1.5 text-center text-[12.5px] text-faint">If you already copied the link</p>
        <div className="mt-4 flex gap-2"><input value={text} onChange={(e) => { setText(e.target.value); setBad(""); }}
          aria-label="Link or token" placeholder="Or type it here" autoCapitalize="off" autoCorrect="off" spellCheck={false}
          className="h-12 min-w-0 flex-1 rounded-lg border border-edge bg-raised px-3 text-[16px] outline-none focus:border-glow/50" />
          <button type="submit" className="btn h-12 px-4" disabled={busy || !text.trim()}>Sign in</button></div>
        {bad && <p className="mt-2 text-[13.5px] text-warn" role="alert">{bad}</p>}
      </form>
    </div>
  );
}
