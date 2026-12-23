import { NAME } from "../brand";
import { isIosDevice, onHomeScreen } from "../ios";
import { useEffect, useState } from "react";
import { api, post } from "../api";
import { inPhoneApp } from "../station";
import { Card, TileHead } from "./Tile";

function urlB64ToBytes(b64: string): Uint8Array {
  const pad = "=".repeat((4 - (b64.length % 4)) % 4);
  const raw = atob((b64 + pad).replace(/-/g, "+").replace(/_/g, "/"));
  return Uint8Array.from(raw, (c) => c.charCodeAt(0));
}

type State = "unsupported" | "insecure" | "blocked" | "off" | "on" | "working" | "ios";

/** Turn on notifications on this device (alerts, reminders, "when I leave"), even with Basil closed. */
export default function PushToggle({ compact = false }: { compact?: boolean }) {
  const [state, setState] = useState<State>("working");
  const [error, setError] = useState("");

  async function refresh() {
    if (!window.isSecureContext) return setState("insecure");
    if (!("serviceWorker" in navigator) || !("PushManager" in window) || !("Notification" in window)) return setState(isIosDevice(navigator.userAgent, navigator.maxTouchPoints ?? 0) && !onHomeScreen() ? "ios" : "unsupported");
    if (Notification.permission === "denied") return setState("blocked");
    const reg = await navigator.serviceWorker.getRegistration();
    const sub = await reg?.pushManager.getSubscription();
    setState(sub ? "on" : "off");
  }
  useEffect(() => { void refresh(); }, []);

  async function turnOn() {
    setError(""); setState("working");
    try {
      const perm = await Notification.requestPermission();
      if (perm !== "granted") { setState(perm === "denied" ? "blocked" : "off"); return; }
      const reg = (await navigator.serviceWorker.getRegistration()) ?? (await navigator.serviceWorker.register("/sw.js"));
      await navigator.serviceWorker.ready;
      const { public_key } = await api<{ public_key: string }>("/api/push/key");
      const sub = await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: urlB64ToBytes(public_key) as BufferSource });
      const label = /Android/i.test(navigator.userAgent) ? "Android phone" : /iPhone|iPad/i.test(navigator.userAgent) ? "iPhone" : "Browser";
      await post("/api/push/subscribe", { subscription: sub.toJSON(), label });
      await post("/api/push/test");
      setState("on");
    } catch (e) {
      setError((e as Error).message); void refresh();
    }
  }

  async function turnOff() {
    setState("working");
    const reg = await navigator.serviceWorker.getRegistration();
    const sub = await reg?.pushManager.getSubscription();
    if (sub) { await post("/api/push/unsubscribe", { endpoint: sub.endpoint }).catch(() => {}); await sub.unsubscribe(); }
    setState("off");
  }

  const note: Record<State, string> = {
    unsupported: inPhoneApp(navigator.userAgent)
      ? `Notifications come through the browser for now: open ${NAME} there too and turn them on.`
      : "This browser can't receive notifications.",
    ios: `On iPhone and iPad, notifications work only from the home screen: tap Share, Add to Home Screen, then open ${NAME} from there.`,
    insecure: `Notifications need the secure Tailscale address (https). Open ${NAME} from your phone's link.`,
    blocked: `Notifications are blocked for ${NAME}. Allow them in the browser's site settings.`,
    off: `Get alerts and reminders on this device, even with ${NAME} closed.`,
    on: "On. Alerts, reminders and check-ins come here. Quiet hours still apply.",
    working: "…",
  };

  const body = (
    <>
      <TileHead icon="bell" hue="sky" title="Notifications on this device">
        {(state === "on" || state === "off" || state === "working") && (
          <button className="switch" role="switch" aria-checked={state === "on"} data-on={state === "on"} disabled={state === "working"} aria-label="Notifications"
            onClick={() => void (state === "on" ? turnOff() : turnOn())} />
        )}
      </TileHead>
      <div className={`mt-1.5 text-xs ${state === "blocked" || state === "insecure" ? "text-warn" : "text-faint"}`}>{note[state]}</div>
      {error && <p className="mt-2 text-xs text-bad">{error}</p>}
    </>
  );
  return compact ? <div>{body}</div> : <Card className="p-5">{body}</Card>;
}
