import { useEffect, useState } from "react";
import type { OrbMode } from "../lib";
import { SPOKEN_HOLD_MS, spokenOn } from "../spoken";
import type { Basil } from "../useBasil";
import HudRings from "./HudRings";
import Orb from "./Orb";

const CORE = "98,226,255"; // --color-arc, as the rings take it

/** The spoken-to layer: a solid surface, the cyan core and line-art rings in place of the calm screen while Basil is
 *  being talked to. Nothing of the page reads through it: the page under it is hidden while it's up (index.css,
 *  `html[data-spoken]`), so a tap can't land on a button nobody can see. It never takes a tap itself, and on a phone
 *  it stops short of the bottom so the tab bar and the talk button stay in view. */
export default function SpokenLayer({ basil, state: heard = basil.orb }: { basil: Basil; state?: OrbMode }) {
  // the desk speaker isn't this browser: idle during a voice turn means he's still talking
  const state: OrbMode = heard === "idle" && basil.voiceHere ? "speaking" : heard;
  const [up, setUp] = useState(false);
  const want = spokenOn({ state, was: up, voice: basil.voiceHere, quiet: !!basil.state?.quiet_hours?.now, pending: basil.state?.pending?.length ?? 0 });
  useEffect(() => {
    if (want === up) return;
    const id = window.setTimeout(() => setUp(want), want ? 0 : SPOKEN_HOLD_MS);
    return () => window.clearTimeout(id);
  }, [want, up]);
  useEffect(() => {
    if (!up) return;
    document.documentElement.dataset.spoken = "";
    return () => { delete document.documentElement.dataset.spoken; };
  }, [up]);
  if (!up) return null;
  const size = Math.min(520, Math.round(Math.min(window.innerWidth, window.innerHeight) * 0.62));
  return (
    <div className="pointer-events-none fixed inset-x-0 bottom-28 top-0 z-[60] flex animate-rise flex-col items-center justify-center gap-6 bg-ink px-6 lg:bottom-0 text-center motion-reduce:animate-none">
      <div className="rounded-full bg-[radial-gradient(circle,color-mix(in_srgb,var(--color-arc)_22%,transparent),transparent_68%)]">
        <HudRings state={state} color={CORE} size={size}>
          <Orb state={state} level={basil.micLevel} speech={basil.speechLevel} tools={basil.tools} size={Math.round(size * 0.58)} />
        </HudRings>
      </div>
      <p className="line-clamp-3 max-w-3xl text-[22px] leading-snug text-text">
        {basil.caption || (state === "listening" ? "Listening…" : "")}
      </p>
    </div>
  );
}
