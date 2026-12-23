import { isIosDevice } from "./ios";

// iPhone and iPad play a sound only from an <audio> that was first started inside a tap. A reply arrives seconds after
// the tap, so there one element is started (with silence) on the first tap and every reply plays through it. Other
// browsers get a fresh element per clip.
const SILENCE = "data:audio/wav;base64,UklGRigAAABXQVZFZm10IBAAAAABAAEARKwAAIhYAQACABAAZGF0YQQAAAAAAAAA";
let shared: HTMLAudioElement | null = null;

if (typeof window !== "undefined" && isIosDevice(navigator.userAgent, navigator.maxTouchPoints ?? 0)) {
  const el = new Audio();
  const bless = () => {
    if (shared) return;
    el.src = SILENCE;
    el.play().then(() => { shared = el; window.removeEventListener("click", bless, true); }, () => { /* the next tap tries again */ });
  };
  window.addEventListener("click", bless, true);
}

export const player = (): HTMLAudioElement => shared ?? new Audio();
