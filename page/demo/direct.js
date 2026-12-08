// Device-state and calendar questions are answered here, straight from the demo's live sample data,
// so the small model never decides a fact like "is the garage open". Returns a sentence, or null.

const ROOMS = [
  ["living_room", /\b(living ?room|lounge|family room)\b/],
  ["kitchen", /\bkitchen\b/],
  ["bedroom", /\b(bed ?room|primary|master)\b/],
  ["porch", /\b(porch|front step|stoop|outside|outdoor|entry|entryway)\b/],
  ["gym", /\b(home )?gym\b/],
];
const YN = /^\s*(is|are|was|were|did|does|do|has|have|any|anything)\b/;
const lc = (s) => s.charAt(0).toLowerCase() + s.slice(1);
const list = (a) => (a.length < 2 ? a.join("") : `${a.slice(0, -1).join(", ")} and ${a.at(-1)}`);

function clock(iso) {
  const [h, m] = iso.slice(11, 16).split(":").map(Number);
  return `${h % 12 || 12}:${String(m).padStart(2, "0")} ${h < 12 ? "AM" : "PM"}`;
}
const mins = (iso) => Number(iso.slice(11, 13)) * 60 + Number(iso.slice(14, 16));
const nextDay = (d) => new Date(Date.parse(d + "T12:00:00Z") + 864e5).toISOString().slice(0, 10);

function lights(q, house) {
  const rooms = house.rooms || {};
  const room = ROOMS.find(([id, re]) => rooms[id] && re.test(q));
  const light = (r) => `the ${lc(r.name)} light`;
  if (room) {
    const r = rooms[room[0]], on = r.light.on;
    const state = on ? `on at ${r.light.brightness}%` : "off";
    if (!YN.test(q)) return `${light(r)[0].toUpperCase()}${light(r).slice(1)} is ${state}.`;
    const askOff = /\boff\b|\bdark\b/.test(q);
    return `${on !== askOff ? "Yes" : "No"}, ${light(r)} is ${state}.`;
  }
  const all = Object.values(rooms);
  const on = all.filter((r) => r.light.on).map((r) => `${lc(r.name)} (${r.light.brightness}%)`);
  const off = all.filter((r) => !r.light.on).map((r) => lc(r.name));
  const onPart = on.length ? `Lights on: ${list(on)}.` : "All the lights are off.";
  const offPart = on.length && off.length ? ` Off: ${list(off)}.` : "";
  if (YN.test(q) && /\b(any|all)\b/.test(q)) {
    const askOff = /\boff\b/.test(q);
    const yes = askOff ? (/\ball\b/.test(q) ? !on.length : off.length > 0) : (/\ball\b/.test(q) ? !off.length : on.length > 0);
    return `${yes ? "Yes" : "No"}. ${onPart}${offPart}`;
  }
  return onPart + offPart;
}

function garage(q, house) {
  const open = !!house.garage?.open, state = open ? "open" : "closed";
  if (!YN.test(q)) return `The garage door is ${state}.`;
  const askClosed = /\b(closed?|shut|down)\b/.test(q);
  return `${open !== askClosed ? "Yes" : "No"}, the garage door is ${state}.`;
}

function locks(q, house) {
  const all = Object.values(house.locks || {});
  const pick = /\bfront\b/.test(q) ? all.filter((l) => /front/i.test(l.name)) : /\b(back|rear)\b/.test(q) ? all.filter((l) => /back/i.test(l.name)) : all;
  const say = (l) => `the ${lc(l.name)} is ${l.locked ? "locked" : "unlocked"}`;
  const text = pick.length === all.length && all.every((l) => l.locked === all[0].locked)
    ? `${all.length === 2 ? "both doors are" : "all doors are"} ${all[0].locked ? "locked" : "unlocked"}` : list(pick.map(say));
  if (!YN.test(q)) return text[0].toUpperCase() + text.slice(1) + ".";
  const askUnlocked = /\bunlocked|\bopen\b/.test(q);
  const yes = pick.every((l) => l.locked !== askUnlocked);
  return `${yes ? "Yes" : "No"}, ${text}.`;
}

function climate(house) {
  const t = house.thermostat;
  if (!t) return null;
  const mode = t.mode === "off" ? "the heat and cooling are off" : `it's set to ${t.mode} to ${Math.round(t.target_f)}°F`;
  return `It's ${Math.round(t.current_f)}°F inside and ${mode}. Humidity is ${t.humidity}%.`;
}

// ---- calendar ----
function events(today) {
  const cal = today?.calendar || {};
  const loc = Object.fromEntries((cal.events || []).map((e) => [e.id, e.location]));
  const seen = new Set();
  return [...(cal.week || []), ...(cal.events || [])]
    .filter((e) => !e.all_day && !seen.has(e.id) && seen.add(e.id))
    .map((e) => ({ ...e, location: e.location || loc[e.id] || "" }))
    .sort((a, b) => a.start.localeCompare(b.start));
}
const describe = (e) => `${e.title} from ${clock(e.start)} to ${clock(e.end)}${e.location ? ` (${e.location})` : ""}`;

function overlaps(day) {
  const out = [];
  for (let i = 0; i < day.length; i++)
    for (let j = i + 1; j < day.length; j++) {
      const a = day[i], b = day[j];
      const m = Math.min(mins(a.end), mins(b.end)) - mins(b.start);
      if (m > 0) out.push(`${a.title} runs until ${clock(a.end)} and ${b.title} starts at ${clock(b.start)}, so they overlap by ${m} minute${m === 1 ? "" : "s"}`);
    }
  return out;
}

function schedule(q, today) {
  const all = events(today);
  const now = today?.now || "";
  const d0 = now.slice(0, 10), d1 = d0 && nextDay(d0);
  const on = (d) => all.filter((e) => e.start.slice(0, 10) === d);
  if (/\b(clash|clashes|overlap|overlaps|conflict|conflicts|double.?booked|back.?to.?back)\b/.test(q)) {
    const day = /\btomorrow\b/.test(q) ? on(d1) : /\btonight\b|\bthis evening\b/.test(q) ? on(d0).filter((e) => mins(e.end) > 17 * 60) : on(d0);
    const o = overlaps(day);
    return o.length ? `Yes. ${o.join(". ")}.` : "No, nothing overlaps.";
  }
  let label, day;
  if (/\btomorrow\b/.test(q)) [label, day] = ["Tomorrow", on(d1)];
  else if (/\b(tonight|this evening)\b/.test(q)) [label, day] = ["Tonight", on(d0).filter((e) => mins(e.end) > 17 * 60)];
  else if (/\b(next|coming up|upcoming)\b/.test(q)) {
    const e = all.find((x) => x.start > now);
    return e ? `Next on your calendar: ${describe(e)}${e.start.slice(0, 10) === d1 ? ", tomorrow" : ""}.` : "Nothing else is on your calendar.";
  } else [label, day] = ["Today", on(d0)];
  if (!day.length) return `${label} your calendar is clear.`;
  const o = label === "Tomorrow" ? [] : overlaps(day);
  const n = day.length === 1 ? "one event" : `${day.length} events`;
  return `${label} you have ${n}: ${list(day.map(describe))}.${o.length ? ` Heads up: ${o[0]}.` : ""}`;
}

const NOT_SCHEDULE = /\b(due|task|tasks|to-?do|invoice|sleep|slept|steps|heart|hrv|readiness|workout|protein|weather|light|lights|door|garage|lock)\b/;

export function direct(text, ctx = {}) {
  const q = String(text).toLowerCase().replace(/[’']/g, "'");
  const house = ctx.house;
  if (house) {
    if (/\bgarage\b/.test(q)) return garage(q, house);
    if (/\b(locked|unlocked|lock|locks|deadbolt|doors?)\b/.test(q) || /\b(house|home)\b.*\b(secure|locked up)\b/.test(q)) return locks(q, house);
    if (/\b(light|lights|lamp|lamps|bright|dark)\b/.test(q) || (ROOMS.some(([, re]) => re.test(q)) && /\b(on|off)\b/.test(q))) return lights(q, house);
    if (/\b(temp|temperature|thermostat|degrees|warm|cold|hot|chilly|heat|heating|humid|humidity|ac)\b/.test(q) && !/\bweather\b|\boutside\b/.test(q)) return climate(house);
  }
  if (ctx.today && /\b(today|tonight|tomorrow|this (morning|afternoon|evening)|schedule|calendar|agenda|next|coming up|upcoming|busy|clash|clashes|overlap|overlaps|conflict|conflicts|double.?booked|back.?to.?back)\b/.test(q) && !NOT_SCHEDULE.test(q))
    return schedule(q, ctx.today);
  return null;
}
