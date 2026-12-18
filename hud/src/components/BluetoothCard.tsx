import { NAME } from "../brand";
import { useState } from "react";
import { api, post } from "../api";
import Icon from "./Icon";
import CountUp from "./CountUp";
import { useGlide } from "../glide";
import Ring from "./Ring";
import { TileHead } from "./Tile";
import { toast } from "./Toasts";
import { useData } from "./useData";

type Dev = { name: string; kind: string; connected: boolean; battery: number | null; last_seen: string; low: boolean };
type BT = {
  available: boolean; radio: string; error: string; audio: string[]; summary: string;
  phone: { name: string; near: boolean } | null; devices: Dev[];
};

const KIND_ICON: Record<string, [string, string]> = {
  phone: ["phone", "hue-sky"], audio: ["speaker", "hue-violet"], input: ["mouse", "hue-gray"], wearable: ["activity", "hue-rose"],
  car: ["car", "hue-sky"], computer: ["expand", "hue-gray"], health: ["health", "hue-rose"], other: ["bluetooth", "hue-gray"],
};
const KIND_WORD: Record<string, string> = {
  phone: "Phone", audio: "Speaker or headset", input: "Mouse, keyboard or controller", wearable: "Wearable", car: "Car",
  computer: "Computer", health: "Health device", other: "Device",
};

/** The PC's Bluetooth (HUD 2.0 tile): the radio switch (the user's tap), whether his phone is in range (that counts as
 *  home), and each paired device with its battery as a ring. */
export default function BluetoothCard({ version }: { version: number }) {
  const { data, reload } = useData<BT>("/api/bluetooth", version, 120000);
  const [busy, setBusy] = useState(false);
  const rows = useGlide<HTMLUListElement>(); // a device that connects or drops moves to its new place
  if (!data) return null;
  if (!data.available) {
    return <div className="panel text-[13px] text-dim">Bluetooth is read on the Windows PC; this one can't.</div>;
  }
  const on = data.radio === "on" || data.radio === "unknown";
  const live = data.devices.filter((d) => d.connected);
  const shown = data.devices.filter((d) => d.connected || d.low); // a low battery is worth a glance either way
  const rest = data.devices.filter((d) => !d.connected && !d.low);
  const flip = async () => {
    setBusy(true);
    try {
      const r = await post<{ ok: boolean; reason?: string }>("/api/bluetooth/radio", { on: !on });
      if (!r.ok) toast(r.reason ?? "Windows didn't switch it", { tone: "warn" });
      await reload();
    } catch { toast(`Couldn't reach ${NAME}`, { tone: "warn" }); }
    finally { setBusy(false); }
  };
  const row = (d: Dev) => {
    const [icon, hue] = KIND_ICON[d.kind] ?? KIND_ICON.other;
    return (
      <li key={d.name} data-glide={d.name} className="flex items-center gap-3 border-t border-white/[0.05] py-2.5 first:border-t-0">
        <span className={`icon-tile ${d.connected ? hue : "hue-gray"}`}><Icon name={icon} size={16} /></span>
        <span className="min-w-0 flex-1">
          <span className={`block truncate text-[14.5px] ${d.connected ? "" : "text-dim"}`}>{d.name}</span>
          <span className="block truncate text-[12px] text-faint">
            {KIND_WORD[d.kind] ?? "Device"} · {d.connected ? <span className="text-glow">connected</span> : d.last_seen ? `last on ${d.last_seen}` : "not connected"}
          </span>
        </span>
        {d.battery !== null && (
          <Ring value={d.battery} max={100} size={34} stroke={3.5} color={d.low ? "var(--color-warn)" : "var(--color-glow)"}
            label={`${d.name} battery ${d.battery}%`}>
            <span className="num text-[10.5px]">{d.battery}</span>
          </Ring>
        )}
      </li>
    );
  };
  return (
    <section className="panel" aria-label="Bluetooth">
      <TileHead icon="bluetooth" hue="sky" title="Bluetooth">
        <button className="switch" role="switch" aria-checked={on} data-on={on} disabled={busy} onClick={() => void flip()}
          aria-label={on ? "Turn Bluetooth off" : "Turn Bluetooth on"} title={on ? "On: tap to turn off" : "Off: tap to turn on"} />
      </TileHead>
      {data.error && <p className="mt-2 text-[12.5px] text-warn">{data.error}</p>}
      <div className="mt-3 flex items-baseline gap-2">
        <span className="num text-[28px] leading-none"><CountUp value={on ? live.length : "Off"} /></span>
        {on && <span className="text-[13px] text-dim">connected</span>}
      </div>
      {data.phone && (
        <div className="mt-3 flex items-center gap-3 rounded-2xl bg-white/[0.04] p-3">
          <span className="icon-tile hue-sky"><Icon name="phone" size={16} /></span>
          <span className="min-w-0 flex-1 text-[13.5px] leading-snug">
            <span className="font-semibold">{data.phone.name}</span>
            <span className="text-dim">{data.phone.near ? " · you're home" : " · not in range"}</span>
          </span>
          <span className={`dot shrink-0 ${data.phone.near ? "bg-glow" : "bg-white/25"}`} />
        </div>
      )}
      {data.audio.length > 0 && (
        <p className="mt-2 flex items-center gap-2 text-[13px] text-dim"><Icon name="speaker" size={14} className="text-glow" />
          Sound plays through {data.audio[0]}</p>
      )}
      {shown.length > 0 && <ul ref={rows} className="mt-2">{shown.map(row)}</ul>}
      {rest.length > 0 && (
        <details className="mt-2">
          <summary className="btn-ghost inline-block cursor-pointer list-none text-[12.5px]">{rest.length} not connected</summary>
          <ul className="mt-1">{rest.map(row)}</ul>
          <p className="mt-1 text-[12px] text-faint">Say "{NAME}, what's on Bluetooth?"</p>
        </details>
      )}
      <div className="mt-2 flex items-center gap-2">
        <button className="btn-ghost text-[12.5px]" disabled={busy}
          onClick={async () => { setBusy(true); try { await api("/api/bluetooth?fresh=1"); await reload(); } catch { toast("Couldn't scan", { tone: "warn" }); } finally { setBusy(false); } }}>
          Scan now
        </button>
      </div>
    </section>
  );
}
