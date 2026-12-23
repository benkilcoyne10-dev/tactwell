import { CHAT_LABEL, NAME } from "../brand";
import { useEffect, useMemo, useRef, useState } from "react";
import { useFlags } from "./FlagSwitch";
import { api, post } from "../api";
import { runCheckin } from "../checkin";
import type { Basil } from "../useBasil";
import Icon from "./Icon";
import { useModalFocus } from "./useModalFocus";
import { contextCommandIds, paletteOrder, pushRecent } from "../lib";
import { controllable, thermostatSteps, unlockedDoors } from "../truth";

export type Command = { id: string; title: string; group: string; icon: string; hint?: string; run: () => void };
type Moment = { id: number; date: string; you: string; basil: string };
type Suggestion = { key: string; icon: string; text: string; detail: string; tab: string;
  action?: { post: string; body: Record<string, unknown> } };
const RECENT_KEY = "basil.palette.recent";

/** Ctrl/Cmd+K: jump anywhere, control the house, find something we said, or type anything to ask Basil. */
export default function CommandPalette({ basil, tabs, onTab, onAmbient }: {
  basil: Basil; tabs: { key: string; icon: string }[]; onTab: (t: string) => void; onAmbient: () => void;
}) {
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState("");
  const [sel, setSel] = useState(0);
  const input = useRef<HTMLInputElement | null>(null);
  const box = useModalFocus(open); // Escape is handled with Ctrl+K below
  const [recent, setRecent] = useState<string[]>(() => {
    try { const r = JSON.parse(localStorage.getItem(RECENT_KEY) ?? "[]"); return Array.isArray(r) ? r.filter((x) => typeof x === "string") : []; }
    catch { return []; }
  });

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setOpen((o) => !o);
      } else if (e.key === "Escape") setOpen(false);
    };
    const onOpen = () => setOpen(true);
    window.addEventListener("keydown", onKey);
    window.addEventListener("basil:palette", onOpen);
    return () => { window.removeEventListener("keydown", onKey); window.removeEventListener("basil:palette", onOpen); };
  }, []);
  useEffect(() => {
    if (open) { setQ(""); setSel(0); setTimeout(() => input.current?.focus(), 0); }
  }, [open]);

  const house = controllable(basil.state?.house);
  const { owner } = useFlags(basil.version);
  const device = (json: Record<string, unknown>) => void post("/api/device", json).then(() => basil.refresh());
  const commands = useMemo<Command[]>(() => {
    const list: Command[] = tabs.map((t) => ({ id: `tab:${t.key}`, title: `Go to ${t.key}`, group: "Navigate", icon: t.icon, run: () => onTab(t.key) }));
    list.push({ id: "ambient", title: "Ambient display", group: "Navigate", icon: "expand", hint: "full-screen clock", run: onAmbient });
    if (house) {
      for (const [key, room] of Object.entries(house.rooms)) {
        if (room.no_light) continue;
        list.push({ id: `light:${key}`, title: `${room.light.on ? "Turn off" : "Turn on"} ${room.name.toLowerCase()} light`, group: "House",
          icon: "bulb", hint: room.light.on ? `${room.light.brightness}%` : "off", run: () => device({ kind: "light", room: key, on: !room.light.on }) });
      }
      list.push({ id: "lights:off", title: "All lights off", group: "House", icon: "bulb",
        run: () => Object.keys(house.rooms).filter((k) => !house.rooms[k].no_light).forEach((k) => device({ kind: "light", room: k, on: false })) });
      for (const [key, lock] of Object.entries(house.locks)) {
        if (!lock.locked) list.push({ id: `lock:${key}`, title: `Lock ${lock.name.toLowerCase()}`, group: "House", icon: "lock", run: () => device({ kind: "lock", door: key, locked: true }) });
      }
      list.push({ id: "lockup", title: "Lock up: lock every door and close the garage", group: "House", icon: "shield",
        run: () => { Object.keys(house.locks).forEach((k) => device({ kind: "lock", door: k, locked: true })); device({ kind: "garage", open: false }); } });
      for (const mode of ["home", "away", "night"]) {
        if (house.mode !== mode) list.push({ id: `mode:${mode}`, title: `Set house to ${mode}`, group: "House", icon: mode === "night" ? "moon" : mode === "away" ? "away" : "sun", run: () => device({ kind: "mode", mode }) });
      }
      for (const { id, word, to } of thermostatSteps(house.thermostat?.target_f)) {
        list.push({ id, title: `Thermostat ${word} to ${to}°`, group: "House", icon: "thermo", run: () => device({ kind: "thermostat", target_f: to }) });
      }
    }
    for (const [key, name, icon] of [["morning", "Morning", "sun"], ["goodnight", "Goodnight", "moon"], ["leaving", "Leaving", "away"], ["home", "Home", "home"],
      ["lockdown", "Lockdown", "shield"], ...(owner ? [["training", "Training", "gym"] as const] : [])] as const) {
      list.push({ id: `protocol:${key}`, title: `${name} protocol`, group: "Protocols", icon,
        run: () => void post(`/api/protocols/${key}`).then(() => basil.refresh()) });
    }
    list.push({ id: "brief", title: "Morning briefing", group: "Basil", icon: "sun", run: () => void post("/api/briefing", { speak: true }) });
    list.push({ id: "checkin", title: "Run a check-in now", group: "Basil", icon: "tasks", run: () => void runCheckin() });
    list.push({ id: "scout", title: "Scout GitHub for improvements", group: "Basil", icon: "skills", hint: "a minute or two", run: () => void post("/api/scout/run") });
    list.push({ id: "voice", title: basil.speak ? "Mute spoken replies" : "Speak replies aloud", group: "Basil", icon: "speaker", run: () => basil.setSpeak(!basil.speak) });
    return list;
  }, [tabs, house, basil, onTab, onAmbient, owner]); // eslint-disable-line react-hooks/exhaustive-deps

  // Suggested: Today's context suggestions (computed locally on the server, no model call) plus what the house
  // and the clock say right now. Recent: what you ran last, remembered on this device.
  const [suggest, setSuggest] = useState<Suggestion[]>([]);
  const [caps, setCaps] = useState<{ name: string; items: { id: string; name: string; say: string }[] }[]>([]);
  useEffect(() => {
    if (!open) return;
    let live = true;
    void api<{ suggest?: Suggestion[] }>("/api/today").then((r) => { if (live) setSuggest(r.suggest ?? []); }).catch(() => {});
    // the capability map is the first owner's (basil/generic.py): a new install has no such route, so don't ask
    if (owner) void api<{ groups?: typeof caps }>("/api/capabilities").then((r) => { if (live) setCaps(r.groups ?? []); }).catch(() => {});
    return () => { live = false; };
  }, [open, owner]);
  const fromToday = useMemo<Command[]>(() => suggest.map((s) => ({
    id: `suggest:${s.key}`, title: s.text, group: "Suggested", icon: s.icon || "spark", hint: s.detail,
    run: () => (s.action ? void post(s.action.post, s.action.body).then(() => basil.refresh()) : onTab(s.tab)),
  })), [suggest, basil, onTab]);
  const lightsOn = house ? Object.values(house.rooms).filter((r) => r.light.on).length : 0;
  const unlocked = house ? unlockedDoors(house).length : 0;
  // last: the capability map, everything Basil can do filed by mission; picking one asks it
  const all = useMemo(() => [...fromToday, ...commands, ...caps.flatMap((g) => g.items.map((c): Command => ({
    id: `can:${c.id}`, title: c.say, group: g.name, icon: "spark", hint: c.name, run: () => basil.send(c.say) })))],
  [fromToday, commands, caps, basil]);
  const sections = paletteOrder(all.map((c) => ({ id: c.id, text: `${c.title} ${c.group} ${c.hint ?? ""}` })), q, recent,
    [...fromToday.map((c) => c.id), ...contextCommandIds({ hour: new Date().getHours(), unlocked, lightsOn, mode: house?.mode })]);
  const byId = new Map(all.map((c) => [c.id, c]));
  const matches: Command[] = sections.flatMap((s) => s.ids.map((id) => {
    const c = byId.get(id)!;
    return s.group ? { ...c, group: s.group } : c;
  }));
  const ask: Command | null = q.trim() ? { id: "ask", title: `Ask ${NAME}: “${q.trim()}”`, group: "Basil", icon: "send", run: () => basil.send(q.trim()) } : null;
  // "Said before": the best matches from everything we've said (searched locally, no model call)
  const [said, setSaid] = useState<Moment[]>([]);
  useEffect(() => {
    const query = q.trim();
    if (!open || query.length < 3) { setSaid([]); return; }
    const id = window.setTimeout(() => {
      void api<{ moments: Moment[] }>(`/api/conversations/search?k=3&q=${encodeURIComponent(query)}`)
        .then((r) => setSaid(r.moments ?? [])).catch(() => setSaid([]));
    }, 250);
    return () => window.clearTimeout(id);
  }, [q, open]);
  const recalled: Command[] = said.map((m) => ({
    id: `said:${m.id}`, title: m.you ? `You: “${m.you}”` : `${NAME}: “${m.basil}”`, group: "Said before", icon: "memory", hint: m.date,
    run: () => basil.send(`Bring up what we said on ${m.date} about “${q.trim()}”.`),
  }));
  const items = [...matches, ...recalled, ...(ask ? [ask] : [])];
  useEffect(() => setSel(0), [q]);
  useEffect(() => { document.getElementById(`palette-row-${sel}`)?.scrollIntoView({ block: "nearest" }); }, [sel]);
  if (!open) return null;

  const choose = (c: Command | undefined) => {
    if (!c) return;
    setOpen(false);
    const next = pushRecent(recent, c.id);
    setRecent(next);
    try { localStorage.setItem(RECENT_KEY, JSON.stringify(next)); } catch { /* private mode */ }
    c.run();
  };

  return (
    <div className="fixed inset-0 z-[60] flex items-start justify-center bg-black/55 px-4 pt-[12vh] backdrop-blur-sm animate-rise" onClick={() => setOpen(false)}>
      <div className="w-full max-w-xl overflow-hidden rounded-2xl border border-edge-strong bg-panel shadow-[0_30px_80px_-20px_rgba(0,0,0,0.8)]" onClick={(e) => e.stopPropagation()}
        ref={box} tabIndex={-1} role="dialog" aria-modal="true" aria-label="Command palette">
        <div className="flex items-center gap-3 border-b border-edge px-4 py-3">
          <Icon name="spark" size={16} className="text-glow" />
          <input aria-label="Command or question" ref={input} role="combobox" aria-expanded="true" aria-controls="palette-list"
            aria-activedescendant={items[sel] ? `palette-row-${sel}` : undefined} value={q} onChange={(e) => setQ(e.target.value)} placeholder={`Type a command, or ask ${NAME} anything…`}
            className="flex-1 bg-transparent text-[15px] text-text outline-none placeholder:text-faint"
            onKeyDown={(e) => {
              if (e.key === "ArrowDown") { e.preventDefault(); setSel((s) => Math.min(items.length - 1, s + 1)); }
              else if (e.key === "ArrowUp") { e.preventDefault(); setSel((s) => Math.max(0, s - 1)); }
              else if (e.key === "Enter") { e.preventDefault(); choose(items[sel]); }
            }} />
          <kbd className="rounded-md border border-edge bg-raised px-1.5 py-0.5 font-mono text-[10px] text-faint">Esc</kbd>
        </div>
        <ul id="palette-list" role="listbox" aria-label="Commands" className="max-h-[50vh] overflow-y-auto p-1.5">
          {items.length === 0 && <li className="px-3 py-6 text-center text-sm text-faint">Nothing matches. Type a question to ask {NAME}.</li>}
          {items.map((c, i) => (
            <li key={c.id} role="presentation">
              <button id={`palette-row-${i}`} role="option" aria-selected={i === sel} onMouseEnter={() => setSel(i)} onClick={() => choose(c)}
                className={`flex w-full items-center gap-3 rounded-xl px-3 py-2 text-left text-sm transition-colors ${i === sel ? "bg-raised text-text" : "text-dim"}`}>
                <Icon name={c.icon} size={16} className={i === sel ? "text-glow" : "text-faint"} />
                <span className="flex-1 truncate">{c.title}</span>
                {c.hint && <span className="text-xs text-faint">{c.hint}</span>}
                <span className="text-[12px] font-semibold text-faint">{c.group === "Basil" ? CHAT_LABEL : c.group}</span>
              </button>
            </li>
          ))}
        </ul>
        <div className="flex gap-4 border-t border-edge px-4 py-2 text-[11px] text-faint">
          <span>↑↓ move</span><span>Enter run</span>
        </div>
      </div>
    </div>
  );
}
