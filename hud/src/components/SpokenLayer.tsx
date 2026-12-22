import { lazy, Suspense, useEffect, useState } from "react";
import { captionText, type OrbMode } from "../lib";
import { SPOKEN_HOLD_MS, sentenceAt, spokenOn } from "../spoken";
import { areasInFlight, headline, workLine } from "../core/shapes";
import type { Basil } from "../useBasil";
import HudRings from "./HudRings";
import Orb from "./Orb";

const MindCore = lazy(() => import("./MindCore")); // only a screen being talked to needs it

const CORE = "98,226,255"; // --color-arc, as the rings take it

/** The sentence of `reply` the voice has reached, from the moment its first words came. */
function usePaced(reply: string): string {
  const [start, setStart] = useState(0);
  const [now, setNow] = useState(0);
  const on = reply !== "";
  useEffect(() => {
    if (!on) return;
    setStart(Date.now()); setNow(Date.now());
    const id = window.setInterval(() => setNow(Date.now()), 250);
    return () => window.clearInterval(id);
  }, [on]);
  return on && start ? sentenceAt(reply, (now - start) / 1000) : "";
}

/** The spoken-to layer: a solid surface, the cyan core and line-art rings in place of the calm screen while Basil is
 *  being talked to. Nothing of the page reads through it: the page under it is hidden while it's up (index.css,
 *  `html[data-spoken]`), so a tap can't land on a button nobody can see. It never takes a tap itself, and on a phone
 *  it stops short of the bottom so the tab bar and the talk button stay in view. */
export default function SpokenLayer({ basil, state: heard = basil.orb }: { basil: Basil; state?: OrbMode }) {
  // the desk speaker isn't this browser: its reply is read from the chat, sentence by sentence as it's said
  const last = basil.messages.at(-1);
  const reply = basil.voiceHere && !basil.caption && last?.role === "basil" && last.session?.startsWith("voice:") ? captionText(last.text) : "";
  const said = usePaced(reply);
  const caption = basil.caption || said;
  // words on their way, or idle during a voice turn, means it's talking
  const state: OrbMode = basil.voiceHere && (heard === "idle" || (heard === "thinking" && said)) ? "speaking" : heard;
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
  // the drawn face stands in where the screen can't run the living core, or the user asked for less motion
  const [drawn, setDrawn] = useState(() => matchMedia("(prefers-reduced-motion: reduce)").matches);
  if (!up) return null;
  const size = Math.min(520, Math.round(Math.min(window.innerWidth, window.innerHeight) * 0.62));
  const areas = state === "thinking" ? areasInFlight(basil.events, Date.now() / 1000) : [];
  const words = caption || (state === "listening" ? "Listening…" : workLine(areas));
  const reach = Math.round(Math.min(window.innerWidth * 0.3, window.innerHeight * 0.23)); // the core's half height
  return (
    <div className="pointer-events-none fixed inset-x-0 bottom-28 top-0 z-[60] flex flex-col items-center justify-center gap-6 bg-ink px-6 lg:bottom-0 text-center">
      {drawn ? (
        <div className="rounded-full bg-[radial-gradient(circle,color-mix(in_srgb,var(--color-arc)_22%,transparent),transparent_68%)]">
          <HudRings state={state} color={CORE} size={size}>
            <Orb state={state} level={basil.micLevel} speech={basil.speechLevel} tools={basil.tools} size={Math.round(size * 0.58)} />
          </HudRings>
        </div>
      ) : (
        <Suspense fallback={null}><MindCore state={state} areas={areas} say={headline(caption)} leaving={!want} mic={basil.micLevel} speech={basil.speechLevel}
          size={reach} lift={Math.round(reach * 0.35)} onFail={() => setDrawn(true)} /></Suspense>
      )}
      <p key={words} className={`line-clamp-3 max-w-3xl animate-rise text-[22px] leading-snug text-text motion-reduce:animate-none ${drawn ? "" : "absolute inset-x-6 top-[84%] mx-auto"}`}>
        {want && words}
      </p>
    </div>
  );
}
