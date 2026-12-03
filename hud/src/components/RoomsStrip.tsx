import { useEffect, useState } from "react";
import { post } from "../api";
import type { Basil } from "../useBasil";
import { motionAt } from "../lib";
import Icon from "./Icon";
import Sheet from "./Sheet";

type Room = { name: string; light: { on: boolean; brightness: number; color: string }; motion: boolean; last_motion: unknown };

function ago(v: unknown): string {
  const ts = motionAt(v); // seconds from the simulator, an ISO string from Home Assistant
  if (!ts) return "no motion yet";
  const m = Math.round((Date.now() / 1000 - ts) / 60);
  return m < 1 ? "motion just now" : m < 60 ? `motion ${m}m ago` : `motion ${Math.round(m / 60)}h ago`;
}

/** Hemma-style room chips: every room looks the same, tap for a pop-up with at most four controls. */
export default function RoomsStrip({ basil, onMap }: { basil: Basil; onMap: () => void }) {
  const rooms = basil.state?.house?.rooms as Record<string, Room> | undefined;
  const [open, setOpen] = useState<string | null>(null);
  const [level, setLevel] = useState(80);
  const room = open && rooms ? rooms[open] : undefined;
  useEffect(() => { if (room) setLevel(room.light.brightness); }, [open]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!rooms) return null;
  const device = (json: Record<string, unknown>) => void post("/api/device", json).then(() => basil.refresh());
  const anyOn = Object.values(rooms).some((r) => r.light.on);

  return (
    <div className="flex gap-2 overflow-x-auto pb-1 [scrollbar-width:none]">
      {Object.entries(rooms).map(([key, r]) => (
        <button key={key} onClick={() => setOpen(key)}
          className={`deck-pill shrink-0 gap-2.5 py-2.5 pl-2.5 pr-4 ${r.light.on ? "border-warm/30 bg-warm/[0.07] text-text" : ""}`}>
          <span className={`flex h-7 w-7 items-center justify-center rounded-full ${r.light.on ? "bg-warm/20 text-warm" : "bg-white/[0.05]"}`}>
            <Icon name="bulb" size={14} />
          </span>
          <span className="flex flex-col items-start leading-tight">
            <span className="text-[13px] font-medium">{r.name}</span>
            <span className="text-[11px] text-faint">{r.light.on ? `${r.light.brightness}%` : "off"}{r.motion ? " · motion" : ""}</span>
          </span>
          {r.motion && <span className="dot animate-pulse bg-warn" />}
        </button>
      ))}
      {anyOn && (
        <button className="deck-pill shrink-0 py-2.5" onClick={() => Object.keys(rooms).forEach((k) => rooms[k].light.on && device({ kind: "light", room: k, on: false }))}>
          <Icon name="moon" size={14} /> All off
        </button>
      )}

      <Sheet open={!!room} onClose={() => setOpen(null)} eyebrow={basil.state?.hardware === "simulator" ? "Room · simulated" : "Room"} title={room?.name ?? ""}>
        {room && open && (
          <div className="flex flex-col gap-4">
            <div className="flex items-center gap-3 rounded-xl bg-white/[0.03] p-3">
              <span className={`flex h-10 w-10 items-center justify-center rounded-xl ${room.light.on ? "bg-warm/15 text-warm" : "bg-white/[0.04] text-faint"}`}><Icon name="bulb" size={19} /></span>
              <div className="flex-1">
                <div className="text-sm font-medium">Light</div>
                <div className="text-xs text-dim">{room.light.on ? `${room.light.brightness}% · ${room.light.color}` : "Off"}</div>
              </div>
              <button className="switch switch-warm" role="switch" aria-checked={room.light.on} data-on={room.light.on} aria-label="Light"
                onClick={() => device({ kind: "light", room: open, on: !room.light.on })} />
            </div>
            <label className="block px-1">
              <span className="mb-1.5 flex justify-between text-xs text-dim"><span>Brightness</span><span>{level}%</span></span>
              <input type="range" min={1} max={100} value={level} className="w-full accent-[var(--color-warm)]"
                onChange={(e) => setLevel(Number(e.target.value))}
                onPointerUp={() => device({ kind: "light", room: open, on: true, brightness: level })}
                onKeyUp={() => device({ kind: "light", room: open, on: true, brightness: level })} />
            </label>
            <div className="flex items-center gap-2.5 px-1 text-[13px] text-dim">
              <span className={`dot ${room.motion ? "animate-pulse bg-warn" : "bg-edge-strong"}`} /> {room.motion ? "Motion now" : ago(room.last_motion)}
            </div>
            <button className="btn self-start" onClick={() => { setOpen(null); onMap(); }}>
              <Icon name="home" size={14} /> Open on the house map
            </button>
          </div>
        )}
      </Sheet>
    </div>
  );
}
