// The `move` movement for lists: a row that changed place slides from where it was (DESIGN.md "Motion 3.0").
// Its own file so only the pages that use it load it.
import { useLayoutEffect, useRef } from "react";

/** Slides each `data-glide` child of `box` from its last place in `tops` (skipped when `still`), then
 * remembers where they all are. A new row just appears. */
export function glide(box: HTMLElement, tops: Map<string, number>, still: boolean): void {
  const seen = new Map<string, number>();
  for (const el of box.querySelectorAll<HTMLElement>(":scope > [data-glide]")) {
    const id = el.dataset.glide!, top = el.offsetTop - box.offsetTop, was = tops.get(id);
    seen.set(id, top);
    if (still || was === undefined || was === top) continue;
    const css = getComputedStyle(el);
    el.animate([{ transform: `translateY(${was - top}px)` }, { transform: "none" }],
      { duration: parseFloat(css.getPropertyValue("--dur-move")) || 0, easing: css.getPropertyValue("--ease-in-out").trim() || "ease-in-out" });
  }
  tops.clear();
  seen.forEach((top, id) => tops.set(id, top));
}

/** Put the ref on a list whose rows carry `data-glide={id}`. */
export function useGlide<T extends HTMLElement>() {
  const ref = useRef<T>(null);
  const tops = useRef(new Map<string, number>());
  useLayoutEffect(() => {
    if (ref.current) glide(ref.current, tops.current, document.hidden || matchMedia("(prefers-reduced-motion: reduce)").matches);
  });
  return ref;
}
