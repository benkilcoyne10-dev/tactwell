/** Installing Basil as an app on this device (Chrome or Edge on the laptop, Chrome on the phone): its own window or
 *  home-screen icon, no browser bars. The browser offers the install once per page load ("beforeinstallprompt");
 *  we hold that offer and show our own "Install Basil" button instead of the browser's small address-bar icon. */
type InstallPrompt = Event & { prompt: () => Promise<void>; userChoice: Promise<{ outcome: "accepted" | "dismissed" }> };

let offer: InstallPrompt | null = null;
export const INSTALL_EVENT = "basil:installable";

if (typeof window !== "undefined") {
  window.addEventListener("beforeinstallprompt", (e) => {
    e.preventDefault(); // our button, not the browser's mini-infobar
    offer = e as InstallPrompt;
    window.dispatchEvent(new Event(INSTALL_EVENT));
  });
  window.addEventListener("appinstalled", () => {
    offer = null;
    window.dispatchEvent(new Event(INSTALL_EVENT));
  });
}

/** Running as the installed app (its own window or home-screen icon), not in a browser tab. */
export function isInstalled(): boolean {
  if (typeof window === "undefined") return false;
  const mode = (m: string) => window.matchMedia?.(`(display-mode: ${m})`).matches ?? false;
  return mode("standalone") || mode("window-controls-overlay") || mode("fullscreen") ||
    Boolean((navigator as Navigator & { standalone?: boolean }).standalone);
}

/** The PC app fills the screen, no Windows taskbar under it, from the first click after it opens (the user, 2026-11-29;
 *  at sign-in basil/appwindow.py does it without a click). Once per load, so leaving with Esc sticks. Never in a
 *  browser tab, on the phone or on the tablet. */
export function fillScreenOnFirstClick(): void {
  if (typeof window === "undefined") return;
  const is = (q: string) => window.matchMedia?.(q).matches ?? false;
  const app = is("(display-mode: standalone)") || is("(display-mode: window-controls-overlay)");
  if (!app || !is("(hover: hover) and (pointer: fine)")) return;
  window.addEventListener("pointerdown", () => {
    document.documentElement.requestFullscreen?.().catch(() => {});
  }, { once: true });
}

export function canInstall(): boolean {
  return offer !== null && !isInstalled();
}

export async function install(): Promise<"accepted" | "dismissed" | "unavailable"> {
  if (!offer) return "unavailable";
  const pending = offer;
  await pending.prompt();
  const { outcome } = await pending.userChoice;
  offer = null;
  window.dispatchEvent(new Event(INSTALL_EVENT));
  return outcome;
}
