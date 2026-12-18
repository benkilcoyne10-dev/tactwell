import { useEffect, useState } from "react";
import { post } from "../api";
import type { useBasil } from "../useBasil";

// First run only: asks "What should I call you?" once. An answer or "Skip" is stored, so it never comes back.
// With `wait`, it opens only once the welcome and the house step are over (one question at a time).
export default function NamePrompt({ basil, wait = false }: { basil: ReturnType<typeof useBasil>; wait?: boolean }) {
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [why, setWhy] = useState("");
  const [ready, setReady] = useState(() => !wait || document.documentElement.dataset.firstRun === "done");
  useEffect(() => {
    if (ready) return;
    const go = () => setReady(true);
    addEventListener("tactwell:first-run-done", go);
    return () => removeEventListener("tactwell:first-run-done", go);
  }, [ready]);
  if (!basil.state?.needs_name || !ready) return null;

  async function save(skip: boolean) {
    setBusy(true);
    setWhy("");
    try {
      await post("/api/user-name", skip ? { skip: true } : { name });
      await basil.refresh();
    } catch (e) {
      // said here, not left to the console: the window stays open so it can be tried again
      setWhy(e instanceof Error && e.message ? e.message : "That wasn't saved. Try again.");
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
        {why && <p role="alert" className="mt-2 text-[12px] text-bad">{why}</p>}
        <div className="mt-4 flex justify-end gap-2">
          <button type="button" className="btn btn-ghost" disabled={busy} onClick={() => void save(true)}>Skip</button>
          <button type="submit" className="btn btn-primary" disabled={busy || !name.trim()}>Save</button>
        </div>
      </form>
    </div>
  );
}
