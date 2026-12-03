import { useState } from "react";
import { post } from "../api";
import type { useBasil } from "../useBasil";

// First run only: asks "What should I call you?" once. An answer or "Skip" is stored, so it never comes back.
export default function NamePrompt({ basil }: { basil: ReturnType<typeof useBasil> }) {
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  if (!basil.state?.needs_name) return null;

  async function save(skip: boolean) {
    setBusy(true);
    try {
      await post("/api/user-name", skip ? { skip: true } : { name });
      await basil.refresh();
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="fixed inset-0 z-[80] flex items-center justify-center bg-black/60 px-4 animate-rise"
      role="dialog" aria-modal="true" aria-label="What should I call you?">
      <form className="panel w-[min(380px,92vw)] p-6" onSubmit={(e) => { e.preventDefault(); if (name.trim()) void save(false); }}>
        <div className="text-[18px] font-semibold">What should I call you?</div>
        <p className="mt-1 text-[13px] text-dim">Just a first name. You can change it later.</p>
        <input autoFocus value={name} onChange={(e) => setName(e.target.value)} maxLength={60}
          aria-label="Your name" placeholder="Your name"
          className="mt-4 w-full rounded-lg border border-white/10 bg-ink/60 px-3 py-2 text-[15px] outline-none focus:border-glow/50" />
        <div className="mt-4 flex justify-end gap-2">
          <button type="button" className="btn btn-ghost" disabled={busy} onClick={() => void save(true)}>Skip</button>
          <button type="submit" className="btn btn-primary" disabled={busy || !name.trim()}>Save</button>
        </div>
      </form>
    </div>
  );
}
