import { useEffect } from "react";
import { signInNeeded } from "./api";
import { useData } from "./components/useData";
import { daylightTint, deepOf, rgbHex, skyPhase } from "./ambience";
import { usePref } from "./prefs";

type Sun = { days?: { date: string; sunrise: string; sunset: string }[] };

/** The HUD's accent warms through the day from today's real sunrise and sunset (see daylightTint).
 *  Off for this screen under Basil → Systems → This screen, which puts back the plain basil green. */
export function useDaylight(): void {
  const [daylight] = usePref("daylight"), [arc] = usePref("arc");
  // the arc reactor theme owns the accent (an inline tint would beat it); the sign-in screen keeps the plain one, as the
  // night red reads as an error on its button
  const on = daylight && !arc && !signInNeeded();
  const sun = useData<Sun>("/api/weather", 0, 15 * 60000).data?.days?.[0];
  const rise = sun?.sunrise ?? "";
  const set = sun?.sunset ?? "";
  useEffect(() => {
    const root = document.documentElement;
    const clear = () => {
      root.style.removeProperty("--color-glow");
      root.style.removeProperty("--color-glow-deep");
      delete root.dataset.sky;
    };
    if (!on) {
      clear();
      return;
    }
    const apply = () => {
      const now = new Date(), sr = rise ? new Date(rise) : null, ss = set ? new Date(set) : null;
      const tint = daylightTint(now, sr, ss);
      root.style.setProperty("--color-glow", rgbHex(tint));
      root.style.setProperty("--color-glow-deep", rgbHex(deepOf(tint)));
      root.dataset.sky = skyPhase(now, sr, ss); // the wash at the top of the page (index.css html[data-sky])
    };
    apply();
    const id = window.setInterval(apply, 60000);
    return () => {
      window.clearInterval(id);
      clear();
    };
  }, [on, rise, set]);
}
