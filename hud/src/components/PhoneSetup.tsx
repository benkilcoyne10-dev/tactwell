import { useState } from "react";
import { post } from "../api";
import { NAME } from "../brand";
import type { Basil } from "../useBasil";
import { Card, TileHead } from "./Tile";
import { useData } from "./useData";

type Phone = {
  tailscale: { installed: boolean; running: boolean; state?: string; dns_name?: string; https_url?: string; serving?: boolean; error?: string };
  token_set: boolean;
};
type Connect = { state: "install" | "signin" | "https" | "error" | "ready"; link?: string; step?: string; detail?: string; qr?: string };

const ext = "text-glow underline underline-offset-2";

/** "Connect a phone": one press does what the app can do itself, then says the one thing left for the user. */
function ConnectPhone() {
  const [busy, setBusy] = useState(false);
  const [res, setRes] = useState<Connect | null>(null);
  const [err, setErr] = useState("");
  const go = async () => {
    setBusy(true); setErr("");
    try { setRes(await post<Connect>("/api/phone/connect")); } catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  };
  const again = res && res.state !== "ready" ? "Connect again" : "Connect another phone";
  return (
    <div className="mt-4 space-y-3">
      <button type="button" onClick={go} disabled={busy}
        className="rounded-lg bg-glow px-4 py-2 text-sm font-semibold text-ink disabled:opacity-60">
        {busy ? "Connecting…" : res ? again : "Connect a phone"}
      </button>
      <div aria-live="polite" className="text-sm">
        {err && <p className="text-warn">{err}</p>}
        {res?.state === "install" && (
          <p className="text-text">Install Tailscale on this PC: <a className={ext} href={res.link} target="_blank" rel="noreferrer">tailscale.com/download</a>. Then sign in and press Connect again.</p>
        )}
        {res?.state === "signin" && <p className="text-text">Open Tailscale and sign in, then press Connect again.</p>}
        {res?.state === "https" && (
          <p className="text-text">{res.step} <a className={ext} href={res.link} target="_blank" rel="noreferrer">Open the Tailscale DNS page</a></p>
        )}
        {res?.state === "error" && <p className="text-warn">Tailscale said: {res.detail}</p>}
        {res?.state === "ready" && res.qr && (
          <div className="flex flex-col items-center gap-2 sm:items-start">
            <img src={`data:image/svg+xml;charset=utf-8,${encodeURIComponent(res.qr)}`} alt={`QR code to open ${NAME} on your phone`}
              className="h-44 w-44 rounded-xl bg-white p-2" />
            <span className="max-w-60 text-[11px] leading-snug text-faint">Scan with your phone's camera. Don't share this code.
              The phone also needs Tailscale, signed in with the same account.</span>
          </div>
        )}
      </div>
    </div>
  );
}

/** Put Basil on your phone over Tailscale: the button that makes a phone its own key and QR code, and the steps by hand. */
export default function PhoneSetup({ basil }: { basil: Basil }) {
  const data = useData<Phone>("/api/phone", basil.version, 8000);
  if (data.error) return null; // not on the PC running Basil: phones are only connected from there
  const p = data.data;
  const ts = p?.tailscale;
  const steps: { done: boolean; title: string; how: string }[] = [
    { done: !!ts?.installed, title: "Install Tailscale on this PC", how: "tailscale.com/download, or in a terminal: winget install tailscale.tailscale" },
    { done: !!ts?.running, title: "Sign in to Tailscale on this PC", how: "Click the Tailscale icon in the taskbar and sign in. Free for personal use." },
    { done: !!ts?.running, title: "Install Tailscale on your phone and sign in with the same account", how: "App Store or Google Play: Tailscale. Turn it on." },
    { done: !!ts?.serving, title: `${NAME} served over private HTTPS`, how: `Ask ${NAME}'s setup helper (Claude) to run it, or: tailscale serve --bg 8765` },
  ];
  const ready = !!(ts?.serving && ts?.https_url);

  return (
    <Card className="p-5">
      <TileHead icon="phone" hue="sky" title={`${NAME} on your phone`}>
        <span className={`text-[12px] ${ready ? "text-glow" : "text-faint"}`}>{ready ? "Ready" : `${steps.filter((s) => s.done).length} of ${steps.length} steps`}</span>
      </TileHead>
      <div className="mt-1.5 text-xs text-faint">Private HTTPS through Tailscale: only your signed-in devices can reach it.</div>
      <ConnectPhone />
      <div className="mt-4 text-xs text-faint">Or step by step:</div>

      <ol className="mt-4 space-y-2">
        {steps.map((s, i) => (
          <li key={i} className="flex items-start gap-3">
            <span className={`mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-full text-[11px] font-semibold ${s.done ? "bg-glow text-ink" : "border border-edge-strong text-faint"}`}>
              {s.done ? "✓" : i + 1}
            </span>
            <span>
              <span className={`block text-sm ${s.done ? "text-dim" : "text-text"}`}>{s.title}</span>
              {!s.done && <span className="block text-xs text-faint">{s.how}</span>}
            </span>
          </li>
        ))}
        {ts?.https_url && <li className="pl-8 text-xs text-dim">Address: <span className="font-mono text-text">{ts.https_url}</span></li>}
        {!p?.token_set && <li className="pl-8 text-xs text-warn">Press Connect a phone, or set BASIL_API_TOKEN in .env, so only your devices can open {NAME}.</li>}
        {ready && <li className="pl-8 text-xs text-dim">Now press Connect a phone above: it shows a QR code with a key for that phone only.</li>}
      </ol>
    </Card>
  );
}
