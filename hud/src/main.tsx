import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "./index.css";
import App from "./App";
import { fillScreenOnFirstClick } from "./install";
import { failedTap } from "./api";
import { installHaptics } from "./haptics";
import { toast } from "./components/Toasts";

fillScreenOnFirstClick();
installHaptics();

// many buttons post and move on: a tap whose request fails still says why
window.addEventListener("unhandledrejection", (event) => {
  const why = failedTap(event.reason);
  if (why) toast(why, { tone: "warn" });
});

// A page's code can be gone when a tab stayed open across builds and old builds were pruned (hud/scripts/prune.mjs keeps
// the current build and the last week). Vite reports that as a preload error: reload once onto the current build instead
// of leaving a blank page. At most once a minute, so a real outage can't loop.
window.addEventListener("vite:preloadError", (event) => {
  try {
    const last = Number(sessionStorage.getItem("basil.buildReload") ?? 0);
    if (Date.now() - last < 60_000) return;
    sessionStorage.setItem("basil.buildReload", String(Date.now()));
  } catch { /* private mode: reload anyway */ }
  event.preventDefault();
  location.reload();
});

// Installable phone app: the service worker only registers on HTTPS or localhost (browsers require it).
if ("serviceWorker" in navigator && window.isSecureContext) {
  window.addEventListener("load", () => { navigator.serviceWorker.register("/sw.js").catch(() => {}); });
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
