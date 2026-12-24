import { NAME } from "../brand";
import { post } from "../api";
import type { Basil } from "../useBasil";
import HomeMap from "./HomeMap";
import Protocols from "./Protocols";
import LightShows from "./LightShows";
import RoomPulse from "./RoomPulse";
import { photoUrl } from "./homePhotos";
import Icon from "./Icon";
import { useAction, useData } from "./useData";
import { motionAt } from "../lib";
import { houseDownWhy } from "../linkcheck";
import { degrees, hasReading, houseHeadline } from "../truth";

type Scenario = { key: string; title: string; description: string };

const LAYOUT: Record<string, string> = {};

const MODES = [
  { key: "home", icon: "sun" },
  { key: "away", icon: "away" },
  { key: "night", icon: "moon" },
] as const;

/** The house at a glance: rooms with light and motion, security, climate, and simulator scenarios. */
export default function Floorplan({ basil }: { basil: Basil }) {
  const house = basil.state?.house;
  const scenarios = useData<Scenario[]>("/api/scenarios", 0);
  const layout = useData<{ layout: { photos?: Record<string, { file: string }> } | null }>("/api/home/layout", 0);
  const hero = layout.data?.layout?.photos?.front_exterior?.file;
  const act = useAction();
  // a live house that dropped also reads as hardware "off": its note says which
  const down = house?.connected === false ? houseDownWhy(house.note) : null;
  if (down) {
    return (
      <div role="status" className="deck-card space-y-3 p-5">
        <span className="section-title text-[15.5px] text-warn">Can't reach the house</span>
        <p className="text-[12.5px] text-dim">{down}</p>
      </div>
    );
  }
  if (basil.state?.hardware === "off") {
    // No simulated house: nothing here until Home Assistant is live at the new place
    return (
      <div className="deck-card space-y-3 p-5">
        <div className="flex items-center gap-2">
          <span className="section-title text-[15.5px]">House</span>
          <span className="chip ml-auto">Not connected yet</span>
        </div>
        <div className="grid grid-cols-5 gap-2">
          {([["bulb", "Lights"], ["lock", "Locks"], ["garage", "Garage"], ["thermo", "Heat"], ["vision", "Cameras"]] as const).map(([icon, name]) => (
            <div key={name} className="flex flex-col items-center gap-1.5 opacity-50">
              <span className="icon-tile hue-amber"><Icon name={icon} size={16} /></span>
              <span className="text-[11px] text-faint">{name}</span>
            </div>
          ))}
        </div>
        <p className="text-[12.5px] text-dim">Online once Home Assistant is connected.</p>
      </div>
    );
  }
  if (!house) return <div className="panel animate-pulse text-sm text-dim">Connecting to the house…</div>;
  const device = (json: Record<string, unknown>) => act.run(() => post("/api/device", json).then(() => basil.refresh()));
  const sim = basil.state?.hardware === "simulator";

  const rooms = Object.entries(house.rooms);
  const lightsOn = rooms.filter(([, r]) => r.light.on).length;
  const locks = Object.entries(house.locks);
  const headline = houseHeadline(house);
  const { open: garageOpen, available: garageSet = true } = house.garage;
  const t = house.thermostat;

  return (
    <div className="space-y-4">
      {/* summary strip, over the real photo of the house when there is one */}
      <div className="panel relative flex flex-wrap items-center gap-x-6 gap-y-3 overflow-hidden"
        style={hero ? { minHeight: 168, alignItems: "flex-end" } : undefined}>
        {hero && (
          <>
            <div className="absolute inset-0 bg-cover bg-center transition-[filter] duration-700"
              style={{ backgroundImage: `url("${photoUrl(hero)}")`, backgroundPosition: "50% 45%",
                filter: house.mode === "night" ? "brightness(0.35) saturate(0.5) hue-rotate(10deg)" : "brightness(0.8) saturate(0.95)" }} />
            <div className="absolute inset-0 bg-gradient-to-t from-panel via-panel/70 to-transparent" />
          </>
        )}
        <div className="relative z-10 flex w-full flex-wrap items-center gap-x-6 gap-y-3">
        <div className="flex items-center gap-3">
          <span className={`flex h-10 w-10 items-center justify-center rounded-xl ${headline.warn ? "bg-warn/10 text-warn" : "bg-glow/10 text-glow"}`}>
            <Icon name="shield" size={20} />
          </span>
          <div>
            {/* simulator data never passes as real: until Home Assistant is connected this is a practice house */}
            <div className="title flex flex-wrap items-center gap-2">
              {headline.text}
              {sim && <span className="chip chip-warn py-0.5 text-[11px]" title="No real devices are connected yet">Simulator</span>}
            </div>
            <div className="text-xs text-dim">
              {sim && "Simulated until Home Assistant is set up · "}
              {lightsOn ? `${lightsOn} of ${rooms.length} lights on` : "All lights off"} {hasReading(t.current_f) && ` · ${degrees(t.current_f)}F inside`}{basil.state?.gym_occupied && " · In the gym"}
            </div>
          </div>
        </div>
        <div className="seg relative ml-auto" role="group" aria-label="House mode">
          {MODES.map((m) => (
            <button key={m.key} data-active={house.mode === m.key} aria-pressed={house.mode === m.key} onClick={() => void device({ kind: "mode", mode: m.key })} className="flex items-center gap-1.5">
              <Icon name={m.icon} size={14} /> {m.key}
            </button>
          ))}
        </div>
        </div>
      </div>

      <Protocols basil={basil} />
      <LightShows />
      <RoomPulse version={basil.version} />
      <HomeMap basil={basil} />

      {/* rooms */}
      <div className="grid auto-rows-[118px] grid-cols-1 gap-3 sm:grid-cols-3">
        {rooms.map(([key, room]) => {
          const glow = room.light.on ? 0.1 + room.light.brightness / 500 : 0;
          return (
            <div key={key}
              className={`group relative flex flex-col overflow-hidden rounded-xl border p-4 transition-all duration-300 ${LAYOUT[key] ?? ""} ${room.motion ? "border-warn/60" : room.light.on ? "border-warm/25" : "border-edge"}`}
              style={{
                background: room.light.on
                  ? `radial-gradient(120% 90% at 20% 0%, rgba(240,211,154,${glow}), transparent 65%), var(--color-panel)`
                  : "var(--color-panel)",
              }}>
              <div className="flex items-start gap-2">
                <span className={`flex h-8 w-8 items-center justify-center rounded-lg transition-colors ${room.light.on ? "bg-warm/15 text-warm" : "bg-raised text-faint"}`}>
                  <Icon name="bulb" size={17} />
                </span>
                <div className="min-w-0 flex-1">
                  <div className="truncate text-sm font-medium">{room.name}</div>
                  <div className="text-xs text-dim">{room.no_light ? "No bulb yet" : room.light.on ? `${room.light.brightness}%` : "Off"}</div>
                </div>
                {!room.no_light && <button className="switch switch-warm" role="switch" aria-checked={room.light.on} data-on={room.light.on} aria-label={`${room.name} light`}
                  onClick={() => void device({ kind: "light", room: key, on: !room.light.on })} />}
              </div>
              <div className="mt-auto flex items-center gap-2">
                {room.motion ? (
                  <span className="chip chip-warn"><span className="dot animate-pulse bg-warn" /> Motion</span>
                ) : (
                  <span className="text-[11px] text-faint">{room.last_motion ? `Last motion ${ago(room.last_motion)}` : "No motion"}</span>
                )}
                {sim && (
                  <button className="btn-ghost ml-auto px-2 py-1 opacity-60 group-hover:opacity-100" title="Simulate motion"
                    onClick={() => void device({ kind: "motion", room: key, active: !room.motion })}>
                    <Icon name="walk" size={15} />
                  </button>
                )}
              </div>
            </div>
          );
        })}
      </div>

      {/* security + climate */}
      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        {locks.map(([key, lock]) => (
          // an unread lock is asked to lock, never to unlock
          <button key={key} onClick={() => void device({ kind: "lock", door: key, locked: lock.locked !== true })}
            className={`panel flex items-center gap-3 p-4 text-left transition-colors hover:border-edge-strong ${lock.locked === true ? "" : lock.locked === false ? "border-bad/50" : "border-warn/50"}`}>
            <span className={`flex h-9 w-9 items-center justify-center rounded-xl ${lock.locked === true ? "bg-glow/10 text-glow" : lock.locked === false ? "bg-bad/15 text-bad" : "bg-warn/10 text-warn"}`}>
              <Icon name={lock.locked === false ? "unlock" : "lock"} size={18} />
            </span>
            <div>
              <div className="text-sm font-medium">{lock.name}</div>
              <div className={`text-xs ${lock.locked === true ? "text-dim" : lock.locked === false ? "text-bad" : "text-warn"}`}>{lock.locked === true ? "Locked" : lock.locked === false ? "Unlocked" : "Unknown"}</div>
            </div>
          </button>
        ))}
        {Object.entries(house.doors ?? {}).map(([key, door]) => (
          // a contact sensor: it reports, nothing to press
          <div key={key} className={`panel flex items-center gap-3 p-4 ${door.open === true ? "border-warn/50" : ""}`}>
            <span className={`flex h-9 w-9 items-center justify-center rounded-xl ${door.open === false ? "bg-glow/10 text-glow" : "bg-warn/10 text-warn"}`}>
              <Icon name="home" size={18} />
            </span>
            <div>
              <div className="text-sm font-medium">{door.name}</div>
              <div className={`text-xs ${door.open === false ? "text-dim" : "text-warn"}`}>{door.open === true ? "Open" : door.open === false ? "Closed" : "Unknown"}</div>
            </div>
          </div>
        ))}
        <button disabled={!garageSet} onClick={() => void device({ kind: "garage", open: garageOpen === false })}
          className={`panel flex items-center gap-3 p-4 text-left transition-colors hover:border-edge-strong ${garageOpen === true ? "border-bad/50" : garageSet && garageOpen !== false ? "border-warn/50" : ""}`}>
          <span className={`flex h-9 w-9 items-center justify-center rounded-xl ${!garageSet ? "bg-raised text-faint" : garageOpen === true ? "bg-bad/15 text-bad" : garageOpen === false ? "bg-glow/10 text-glow" : "bg-warn/10 text-warn"}`}>
            <Icon name="garage" size={18} />
          </span>
          <div>
            <div className="text-sm font-medium">Garage</div>
            <div className={`text-xs ${garageOpen === true ? "text-bad" : garageSet && garageOpen !== false ? "text-warn" : "text-dim"}`}>{!garageSet ? "Not set up" : garageOpen === true ? "Open" : garageOpen === false ? "Closed" : "Unknown"}</div>
          </div>
        </button>
        <div className="panel flex items-center gap-3 p-4">
          <span className="flex h-9 w-9 items-center justify-center rounded-xl bg-sky/10 text-sky">
            <Icon name="thermo" size={18} />
          </span>
          <div className="min-w-0">
            <div className="font-[family-name:var(--font-display)] text-xl font-semibold leading-none">{degrees(t.target_f)}</div>
            <div className="mt-1 truncate text-xs capitalize text-dim" title={`Now ${degrees(t.current_f)}`}>{hasReading(t.target_f) ? `${t.mode}${hasReading(t.humidity) ? ` · ${t.humidity}% RH` : ""}` : "No thermostat reading"}</div>
          </div>
          <div className="ml-auto flex flex-col gap-1">
            <button className="btn h-6 w-7 p-0 text-xs" aria-label="Warmer" disabled={!hasReading(t.target_f)} onClick={() => void device({ kind: "thermostat", target_f: t.target_f + 1 })}>+</button>
            <button className="btn h-6 w-7 p-0 text-xs" aria-label="Cooler" disabled={!hasReading(t.target_f)} onClick={() => void device({ kind: "thermostat", target_f: t.target_f - 1 })}>−</button>
          </div>
        </div>
      </div>
      <p className="px-1 text-xs text-faint">Unlocking and opening ask for a second confirmation{basil.state?.pin_required ? " and your PIN" : ""}.</p>
      {act.error && <p className="px-1 text-xs text-bad">{act.error}</p>}

      {sim && (scenarios.data?.length ?? 0) > 0 && (
        <div className="panel">
          <div className="flex items-center gap-2">
            <span className="label">Simulator scenarios</span>
            <span className="text-xs text-faint">Play an event and watch {NAME} react</span>
          </div>
          <div className="mt-3 grid gap-2 sm:grid-cols-2">
            {(scenarios.data ?? []).map((s) => (
              <button key={s.key} title={s.description} disabled={act.busy} onClick={() => void act.run(() => post(`/api/simulate/${s.key}`))}
                className="group flex items-start gap-3 rounded-xl border border-edge bg-raised p-3 text-left transition-colors hover:border-glow/40 disabled:opacity-40">
                <span className="mt-0.5 text-faint transition-colors group-hover:text-glow"><Icon name="activity" size={16} /></span>
                <span className="min-w-0">
                  <span className="block text-sm font-medium">{s.title.replace(/^Simulate /, "")}</span>
                  <span className="mt-0.5 block text-xs leading-snug text-dim">{s.description}</span>
                </span>
              </button>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

function ago(ts: number | string): string {
  const at = motionAt(ts); // seconds, milliseconds or Home Assistant's ISO time
  if (at === null) return "a while ago";
  const s = Math.max(0, Date.now() / 1000 - at);
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.round(s / 60)}m ago`;
  if (s < 86400) return `${Math.round(s / 3600)}h ago`;
  return `${Math.round(s / 86400)}d ago`;
}
