import { useEffect, useState } from "react";
import { isTextEntry } from "./phoneInput";

/** True while a touch screen is typing (a text box has focus, so the on-screen keyboard is up). The phone hides its
 *  floating tab bar then, so the chat's composer and Send button sit right above the keyboard. */
export function usePhoneTyping(): boolean {
  const [typing, setTyping] = useState(false);
  useEffect(() => {
    if (typeof window === "undefined" || typeof document === "undefined") return;
    const touch = () => window.matchMedia?.("(pointer: coarse)").matches ?? false;
    let tick = 0;
    const check = () => {
      window.clearTimeout(tick);
      // focus moving from one box to the next fires focusout first: look once the move has settled
      tick = window.setTimeout(() => setTyping(touch() && isTextEntry(document.activeElement as HTMLInputElement | null)), 0);
    };
    document.addEventListener("focusin", check);
    document.addEventListener("focusout", check);
    return () => { window.clearTimeout(tick); document.removeEventListener("focusin", check); document.removeEventListener("focusout", check); };
  }, []);
  return typing;
}
