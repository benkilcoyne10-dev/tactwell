import { NAME } from "../brand";
import { useEffect, useState } from "react";
import { post } from "../api";
import { guestFace } from "../guest";
import { STATION, type Basil } from "../useBasil";
import HoldButton from "./HoldButton";
import { useFlags } from "./FlagSwitch";
import { toast } from "./Toasts";
import { useData } from "./useData";
import { useModalFocus } from "./useModalFocus";

const FLAG = "23-guest-protocol";
const setGuest = (on: boolean) => post("/api/guest", { on }).then(() => window.dispatchEvent(new Event("basil:guest")))
  .catch(() => { toast(on ? "Guest mode didn't turn on: private pages still show" : "Guest mode didn't turn off", { tone: "warn" }); });

/** Guest mode over the whole app: the time and the weather, nothing about the user (an allow list, so a new card can't
 * leak). The pages stay mounted underneath, so hands-free talk keeps running. A phone gets a chip instead. */
export default function GuestCurtain({ basil }: { basil: Basil }) {
  const flags = useFlags(basil.version);
  const { data, reload } = useData<{ on: boolean }>("/api/guest", basil.version, 15000);
  const weather = useData<{ now?: { temp_f: number; label: string } }>("/api/weather", 0, 900000).data?.now;
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const onGuest = () => void reload();
    window.addEventListener("basil:guest", onGuest);
    const id = window.setInterval(() => setNow(new Date()), 1000);
    return () => { window.removeEventListener("basil:guest", onGuest); window.clearInterval(id); };
  }, [reload]);
  const face = flags.on(FLAG) ? guestFace(!!data?.on, STATION, window.innerWidth) : "off";
  const end = () => void setGuest(false);
  const box = useModalFocus(face !== "off" && face !== "chip"); // no Escape: ending guest mode takes the hold
  if (face === "off") return null;
  if (face === "chip") {
    return (
      <button className="btn-ghost fixed right-3 top-3 z-[90] bg-raised" onClick={end}>Guest mode on · End</button>
    );
  }
  return (
    <div ref={box} tabIndex={-1} className="fixed inset-0 z-[90] flex flex-col items-center justify-center gap-5 bg-ink px-8 text-center outline-none"
      role="dialog" aria-modal="true" aria-label="Guest mode">
      <div className="deck-eyebrow">Welcome</div>
      <div className="deck-display text-[clamp(80px,14vw,196px)] leading-none">
        {now.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })}
      </div>
      <div className="text-xl text-dim">
        {now.toLocaleDateString([], { weekday: "long", month: "long", day: "numeric" })}
        {weather && ` · ${Math.round(weather.temp_f)}° ${weather.label}`}
      </div>
      <p className="text-dim">Ask {NAME} for music, lights or the weather.</p>
      <p className="mt-8 text-xs text-faint">Private pages are hidden here. Spoken answers and alerts aren't filtered.</p>
      <HoldButton onConfirm={end} ms={2000} className="btn-ghost">Hold to end guest mode</HoldButton>
    </div>
  );
}

/** "We have company", as a button. Hidden when the feature is switched off. */
export function GuestButton({ basil, className, children, onDone }: {
  basil: Basil; className: string; children: React.ReactNode; onDone?: () => void;
}) {
  if (!useFlags(basil.version).on(FLAG)) return null;
  return (
    <button className={className} onClick={() => { onDone?.(); void setGuest(true); }}>
      {children}
    </button>
  );
}
