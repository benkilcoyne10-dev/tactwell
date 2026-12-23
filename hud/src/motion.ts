// The motion kit (DESIGN.md "Motion 3.0"): the movements' timings and math, shared by every screen.
import { flushSync } from "react-dom";

/** A change the browser animates from the old screen to the new one (native View Transitions). Plain where
 * the browser has none, or when the user asked for less motion. */
export function transit(apply: () => void, leaf = false): void {
  const doc = typeof document === "undefined" ? undefined
    : (document as { startViewTransition?: (cb: () => void) => unknown });
  if (doc?.startViewTransition && !window.matchMedia?.("(prefers-reduced-motion: reduce)").matches) {
    if (leaf) nameLeaf();
    doc.startViewTransition(() => {
      flushSync(apply);
      if (leaf) nameLeaf();
    });
  } else apply();
}

/** Names one leaf, so he travels to his place on the next page instead of vanishing: the page's own leaf first,
 * else the biggest on screen (the chat's). Every other loses the name: two would cancel the transition. */
function nameLeaf(): void {
  let best: HTMLElement | undefined, top = 0;
  for (const el of document.querySelectorAll<HTMLElement>("[data-leaf]")) {
    el.style.viewTransitionName = "";
    const r = el.getBoundingClientRect();
    const rank = r.width && r.bottom > 0 && r.top < window.innerHeight ? r.width + (el.closest("[data-page]") ? 1e4 : 0) : 0;
    if (rank > top) { best = el; top = rank; }
  }
  if (best) best.style.viewTransitionName = "leaf";
}

export const SETTLE_SEC = 0.9;

/** A finished turn's last wobble, in radians, `sec` after Basil went quiet: exactly 0 once he has settled. */
export function settleSway(sec: number): number {
  return sec >= 0 && sec < SETTLE_SEC ? Math.sin(sec * 11) * 0.09 * (1 - sec / SETTLE_SEC) ** 2 : 0;
}

/** One frame of a state fading in (`on`) or out: 0..1, eased, and exactly 0 or 1 once it's close. */
export function approach(now: number, on: boolean, k = 0.12): number {
  const to = on ? 1 : 0;
  const next = now + (to - now) * k;
  return Math.abs(to - next) < 0.01 ? to : next;
}

export const COUNT_MS = 600;

/** The number shown `ms` after a change from `from` to `to`: ease-out, whole numbers, exactly `to` at the end. */
export function countFrame(from: number, to: number, ms: number): number {
  const t = Math.min(1, Math.max(0, ms / COUNT_MS));
  return t === 1 ? to : Math.round(from + (to - from) * (1 - (1 - t) ** 3));
}

/** A swiped card follows the finger, with a little give so it feels held. */
export const swipeX = (dx: number): number => dx * 0.92;

/** Let go: does the card fly off? A third of a phone's width, or a quick flick. */
export const swipeEnd = (dx: number, ms: number): boolean => Math.abs(dx) > 120 || (Math.abs(dx) > 36 && Math.abs(dx) / Math.max(1, ms) > 0.6);
