import { useEffect, useRef } from "react";
import { escapeStack } from "../lib";

const views = escapeStack();
let listening = false;

/** Escape closes this full-screen view while it is the top one. */
export function useEscape(onClose: () => void) {
  const latest = useRef(onClose);
  latest.current = onClose;
  useEffect(() => {
    if (!listening) {
      listening = true;
      window.addEventListener("keydown", (e) => { if (e.key === "Escape") views.press(); });
    }
    return views.add(() => latest.current());
  }, []);
}
