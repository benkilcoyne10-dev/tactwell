import { NAME } from "../brand";
import type { Basil } from "../useBasil";
import { Card, TileHead } from "./Tile";
import { useData } from "./useData";

type Phone = {
  tailscale: { installed: boolean; running: boolean; state?: string; dns_name?: string; https_url?: string; serving?: boolean; error?: string };
  token_set: boolean; phone_url: string;
};

/** Put Basil on your phone over Tailscale: status, the steps left, and a QR code to scan. */
export default function PhoneSetup({ basil }: { basil: Basil }) {
  const data = useData<Phone>("/api/phone", basil.version, 8000);
  if (data.error) return null; // not on the PC running Basil: the link (with its token) is never shown elsewhere
  const p = data.data;
  const ts = p?.tailscale;
  const steps: { done: boolean; title: string; how: string }[] = [
    { done: !!ts?.installed, title: "Install Tailscale on this PC", how: "tailscale.com/download, or in a terminal: winget install tailscale.tailscale" },
    { done: !!ts?.running, title: "Sign in to Tailscale on this PC", how: "Click the Tailscale icon in the taskbar and sign in. Free for personal use." },
    { done: !!ts?.running, title: "Install Tailscale on your phone and sign in with the same account", how: "App Store or Google Play: Tailscale. Turn it on." },
    { done: !!ts?.serving, title: `${NAME} served over private HTTPS`, how: `Ask ${NAME}'s setup helper (Claude) to run it, or: tailscale serve --bg 8765` },
  ];
  const ready = !!(ts?.serving && p?.phone_url);

  return (
    <Card className="p-5">
      <TileHead icon="phone" hue="sky" title={`${NAME} on your phone`}>
        <span className={`text-[12px] ${ready ? "text-glow" : "text-faint"}`}>{ready ? "Ready" : `${steps.filter((s) => s.done).length} of ${steps.length} steps`}</span>
      </TileHead>
      <div className="mt-1.5 text-xs text-faint">Private HTTPS through Tailscale: only your signed-in devices can reach it.</div>

      <div className="mt-4 grid gap-5 sm:grid-cols-[1fr_auto]">
        <ol className="space-y-2">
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
          {!p?.token_set && <li className="pl-8 text-xs text-warn">Set BASIL_API_TOKEN in .env first so only your devices can open {NAME}.</li>}
        </ol>
        {ready ? (
          <div className="flex flex-col items-center gap-2">
            <img src="/api/phone/qr.svg" alt={`QR code to open ${NAME} on your phone`} className="h-44 w-44 rounded-xl bg-white p-2" />
            <span className="max-w-44 text-center text-[11px] leading-snug text-faint">Scan with your phone's camera. iPhone: Share, Add to Home Screen. Android: Chrome menu, Install app.</span>
          </div>
        ) : (
          <div className="flex h-44 w-44 items-center justify-center rounded-xl border border-dashed border-edge-strong text-center text-xs text-faint">
            The QR code appears here once the steps are done.
          </div>
        )}
      </div>
    </Card>
  );
}
