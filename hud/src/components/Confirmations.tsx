import { useEffect, useRef, useState } from "react";
import { post } from "../api";
import { smooth } from "../a11y";
import type { Basil } from "../useBasil";
import HoldButton from "./HoldButton";
import { toast } from "./Toasts";
import { useAction } from "./useData";

let wanted = ""; // a request a "Confirm?" push asked to open, kept until the sheet is on screen

/** Open the confirm sheet on one pending request (from a phone notification's Confirm button). */
export function focusConfirm(id: string) {
  wanted = id;
  window.dispatchEvent(new CustomEvent("basil:confirm", { detail: id }));
}

/** Pending unlock / open / MCP-write actions. Nothing here happens until you press Confirm. */
export default function Confirmations({ basil }: { basil: Basil }) {
  const pending = basil.state?.pending ?? [];
  const [pins, setPins] = useState<Record<string, string>>({});
  const [focus, setFocus] = useState(wanted);
  const act = useAction();
  const box = useRef<HTMLDivElement | null>(null);
  const pinRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    const on = (e: Event) => setFocus(String((e as CustomEvent).detail ?? ""));
    window.addEventListener("basil:confirm", on);
    return () => window.removeEventListener("basil:confirm", on);
  }, []);
  // Arriving from the push: bring the sheet up, put the cursor in the PIN box. If the request already ran
  // out (2 minutes) or was handled, say so instead of showing nothing.
  const has = pending.some((p) => p.id === focus);
  useEffect(() => {
    if (!focus || !basil.state) return;
    if (has) {
      box.current?.scrollIntoView({ behavior: smooth(), block: "start" });
      pinRef.current?.focus();
      return;
    }
    const id = window.setTimeout(() => {
      toast("That request already ran out or was handled. Ask again if you still want it.", { tone: "warn" });
      wanted = ""; setFocus("");
    }, 2500);
    return () => window.clearTimeout(id);
  }, [focus, basil.state, has]);

  if (!pending.length) return null;
  const done = () => { wanted = ""; setFocus(""); basil.refresh(); };
  return (
    <div ref={box} className={`panel border-warn ${focus ? "ring-2 ring-warn/50" : ""}`}>
      {/* the hidden description changes with each new request, so a screen reader hears that one too */}
      <span role="alert" className="label text-warn">
        Waiting for your confirmation<span className="sr-only">: {pending[pending.length - 1].description}</span>
      </span>
      <div className="mt-2 space-y-2">
        {pending.map((p) => (
          <div key={p.id} className={`flex flex-wrap items-center gap-2 text-sm ${focus === p.id ? "rounded-lg bg-warn/[0.06] p-1.5" : ""}`}>
            <span className="flex-1">{p.description}</span>
            {basil.state?.pin_required && (
              <input
                aria-label="PIN"
                ref={focus === p.id ? pinRef : undefined}
                className="input w-28"
                type="password"
                inputMode="numeric"
                pattern="[0-9]*"
                autoComplete="off"
                placeholder="PIN"
                value={pins[p.id] ?? ""}
                onChange={(e) => setPins({ ...pins, [p.id]: e.target.value.replace(/\D/g, "") })}
              />
            )}
            <HoldButton className="btn-primary" disabled={act.busy}
              onConfirm={() => void (navigator.vibrate?.(30), act.run(() => post(`/api/confirmations/${p.id}/confirm`, { pin: pins[p.id] }).then(done)))}>
              Hold to confirm
            </HoldButton>
            <button className="btn" onClick={() => void act.run(() => post(`/api/confirmations/${p.id}/cancel`).then(done))}>
              Cancel
            </button>
          </div>
        ))}
      </div>
      {act.error && <p role="alert" className="mt-2 text-xs text-bad">{act.error}</p>}
    </div>
  );
}
