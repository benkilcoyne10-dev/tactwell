import { useState } from "react";
import { NAME } from "../brand";
import { setToken, signInNeeded } from "../api";
import { tokenFrom } from "../tokengate";

// Shown on a phone or tablet that has no sign-in token yet. Nothing is sent to Basil until it has one, so a bare
// link or a cleared browser can't trip the lockout.
export default function TokenGate() {
  const [text, setText] = useState("");
  const [bad, setBad] = useState(false);
  if (!signInNeeded()) return null;

  function save() {
    const t = tokenFrom(text);
    if (!t) { setBad(true); return; }
    setToken(t);
    location.replace(location.pathname); // start clean with the token stored
  }

  return (
    <div className="fixed inset-0 z-[90] flex items-center justify-center bg-ink px-4"
      role="dialog" aria-modal="true" aria-label={`Sign in to ${NAME}`}>
      <form className="panel w-[min(420px,92vw)] p-6" onSubmit={(e) => { e.preventDefault(); save(); }}>
        <div className="text-[18px] font-semibold">Sign in to {NAME}</div>
        <p className="mt-1 text-[13px] text-dim">
          Paste the full link from your PC (the one that ends in <code>?token=…</code>), or just the token.
        </p>
        <input autoFocus value={text} onChange={(e) => { setText(e.target.value); setBad(false); }}
          aria-label="Link or token" placeholder="Paste the link or token" autoCapitalize="off" autoCorrect="off" spellCheck={false}
          className="mt-4 w-full rounded-lg border border-white/10 bg-ink/60 px-3 py-2 text-[15px] outline-none focus:border-glow/50" />
        {bad && <p className="mt-2 text-[13px] text-warn" role="alert">That doesn't look like a link or token. Copy it again.</p>}
        <div className="mt-4 flex justify-end">
          <button type="submit" className="btn btn-primary" disabled={!text.trim()}>Sign in</button>
        </div>
      </form>
    </div>
  );
}
