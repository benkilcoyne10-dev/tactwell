import { useEffect, useRef, useState } from "react";
import { countFrame, COUNT_MS } from "../motion";

/** A number that counts from its old value when it changes. First paint, reduced motion, a hidden screen and
 *  anything that isn't a whole number show the value as it is. */
export default function CountUp({ value }: { value: number | string }) {
  const target = /^\d+$/.test(String(value)) ? Number(value) : null;
  const [shown, setShown] = useState(target);
  const [changes, setChanges] = useState(0); // each real change settles once
  const last = useRef(target);
  useEffect(() => {
    const from = last.current;
    last.current = target;
    if (from === null || target === null || from === target || document.hidden
      || window.matchMedia("(prefers-reduced-motion: reduce)").matches) { setShown(target); return; }
    setChanges((n) => n + 1);
    const start = performance.now();
    let id = requestAnimationFrame(function step(now) {
      setShown(countFrame(from, target, now - start));
      if (now - start < COUNT_MS) id = requestAnimationFrame(step);
    });
    return () => cancelAnimationFrame(id);
  }, [target]);
  return <span key={changes} className={changes ? "settle inline-block" : undefined}>{target === null ? value : shown}</span>;
}
