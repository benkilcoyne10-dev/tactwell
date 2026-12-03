import { NAME } from "../brand";
import { useState } from "react";
import { post, setToken } from "../api";
import { deviceLabel } from "../lib";
import Icon from "./Icon";
import { toast } from "./Toasts";
import { useData } from "./useData";

type Dev = { id: string; name: string; created: number; last_seen: number; revoked: number | null };
type Resp = { devices: Dev[]; me: string };

const ago = (ts: number) => {
  const s = Date.now() / 1000 - ts;
  return s < 120 ? "just now" : s < 3600 ? `${Math.round(s / 60)} min ago` : s < 86400 ? `${Math.round(s / 3600)} h ago`
    : `${Math.round(s / 86400)} d ago`;
};

/** Device keys (SECURITY.md T6): each phone or tablet signs in with its own revocable key instead of the master
 *  token, so a lost phone means revoking one key. Nothing changes until a device swaps; the master token keeps
 *  working until the user changes it in .env himself. */
export default function DeviceKeysCard({ version }: { version: number }) {
  const { data, reload } = useData<Resp>("/api/devices", version, 60000);
  const [busy, setBusy] = useState(false);
  if (!data) return null;
  const live = data.devices.filter((d) => !d.revoked);
  const mine = data.me.startsWith("device:") ? data.me.slice("device:".length) : "";
  const canRevoke = data.me === "local" || data.me === "master";
  const inApp = "BasilApp" in globalThis; // the Android app's own web view
  const swap = async () => {
    setBusy(true);
    try {
      const r = await post<{ id: string; key: string }>("/api/devices/self", { name: deviceLabel(navigator.userAgent) });
      setToken(r.key);
      toast(/Android/.test(navigator.userAgent) ? `This browser has its own key now. Connect the ${NAME} app again so it uses it`
        : "This device signs in with its own key now", { tone: "done" });
    } catch (e) {
      toast((e as Error).message || "Couldn't make a key", { tone: "warn" });
    } finally {
      setBusy(false);
      await reload();
    }
  };
  const revoke = async (d: Dev) => {
    if (!window.confirm(`Revoke the key for ${d.name}? It stops working at once.`)) return;
    setBusy(true);
    try {
      await post(`/api/devices/${d.id}/revoke`, {});
      toast(`${d.name} revoked. Lost it? Change the master key in .env too.`, { tone: "done" });
    } catch (e) {
      toast((e as Error).message || "Couldn't revoke it", { tone: "warn" });
    } finally {
      setBusy(false);
      await reload();
    }
  };
  return (
    <div className="mt-5 border-t border-white/[0.06] pt-4">
      <div className="flex items-center gap-2">
        <span className="deck-eyebrow">Device keys</span>
        <span className="ml-auto text-[11.5px] text-faint">{live.length ? `${live.length} device${live.length === 1 ? "" : "s"}` : "none yet"}</span>
      </div>
      <p className="mt-1.5 text-[12px] leading-snug text-faint">
        Each phone or tablet can sign in with its own key instead of the master one, so a lost phone means revoking
        one key. Once every device has its own, the master key in .env can be changed.
      </p>
      {data.me === "master" && inApp && (
        // the app signs in with the key it was connected with, so a swap made on this page would not stick
        <p className="mt-2 text-[12px] leading-snug text-warn">
          The app keeps the key it was connected with. Make this device's key in its browser, then connect the app again.
        </p>
      )}
      {data.me === "master" && !inApp && (
        <button className="btn-primary mt-3 py-2 text-[13px]" disabled={busy} onClick={() => void swap()}>
          Give this device its own key
        </button>
      )}
      {live.length > 0 && (
        <ul className="mt-3 flex flex-col gap-1.5">
          {live.map((d) => (
            <li key={d.id} className="flex min-w-0 items-center gap-2 text-[12.5px]">
              <Icon name={/pc/i.test(d.name) ? "expand" : "phone"} size={14} className="shrink-0 text-dim" />
              <span className="truncate">{d.name}</span>
              {mine === d.id && <span className="chip chip-glow shrink-0 py-0.5 text-[11px]">this device</span>}
              <span className="ml-auto shrink-0 text-faint">{ago(d.last_seen)}</span>
              {canRevoke && (
                <button className="btn-ghost shrink-0 text-[12px]" disabled={busy} onClick={() => void revoke(d)}>Revoke</button>
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
