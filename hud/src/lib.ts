/** Pure helpers shared by the HUD (also unit-tested with node --test). */

/** A volume from the server (night voice sends 0.4), kept to 0..1; anything odd plays at full. */
export function clampVolume(v: unknown): number {
  const n = typeof v === "number" ? v : Number.NaN;
  return Number.isFinite(n) ? Math.min(1, Math.max(0, n)) : 1;
}

/** A HUD open on Basil's own PC (at 127.0.0.1 or localhost). While a Bluetooth speaker is on, the PC plays
 *  announcements itself ("local" on the event), so this HUD stays quiet for them and Basil isn't heard twice. */
export function onBasilsPc(host: string = typeof location !== "undefined" ? location.hostname : ""): boolean {
  return ["127.0.0.1", "localhost", "[::1]", "::1"].includes(host);
}

/** A plain name for this device's own key ("Phone (Chrome)", "Tablet (Safari)", "PC (Edge)"). Modern Chrome hides
 *  the phone's model, so the kind and the browser are what's reliable. */
export function deviceLabel(ua: string): string {
  const u = ua.toLowerCase();
  const kind = /ipad|tablet|kindle|silk/.test(u) || (/android/.test(u) && !/mobile/.test(u)) ? "Tablet"
    : /android|iphone|mobile/.test(u) ? "Phone" : /windows|macintosh|linux|cros/.test(u) ? "PC" : "Device";
  const browser = /edg\//.test(u) ? "Edge" : /chrome\//.test(u) ? "Chrome" : /firefox\//.test(u) ? "Firefox"
    : /safari\//.test(u) ? "Safari" : "";
  return browser ? `${kind} (${browser})` : kind;
}

/** Android, including a tablet whose browser asks for desktop sites (the default on big Android tablets): its
 *  user agent then says "X11; Linux" instead of "Android", but it still has a touch screen and isn't ChromeOS. */
export function isAndroidDevice(ua: string, touchPoints: number, platform = ""): boolean {
  if (/Android/i.test(ua) || /^android$/i.test(platform)) return true;
  return /\bLinux\b/i.test(ua) && !/CrOS/i.test(ua) && touchPoints > 1;
}

/** Now playing: a paused song stays this long after Basil last saw it playing, so a resume is one tap. */
export const LINGER_MS = 10 * 60_000;

/** Show the now-playing tile? While something plays, or a little while after a pause; never for a song that was
 *  already paused when the screen opened (that's not news). */
export function showsNow(now: { playing: boolean } | null, lastPlayingMs: number, nowMs: number): boolean {
  if (!now) return false;
  return now.playing || (lastPlayingMs > 0 && nowMs - lastPlayingMs <= LINGER_MS);
}

/** How far through the song, 0..100: the server's position plus the time since it was read, while playing. */
export function progressPct(now: { playing: boolean; progress_ms: number; duration_ms: number }, sinceMs: number): number {
  if (!now.duration_ms) return 0;
  const at = now.progress_ms + (now.playing ? Math.max(0, sinceMs) : 0);
  return Math.max(0, Math.min(100, (at / now.duration_ms) * 100));
}

/** The home-screen "Capture" tile opens Basil at /?capture: the brain dump, ready to hold and talk. */
export const wantsCapture = (search: string): boolean => new URLSearchParams(search).has("capture");

export const PRONUNCIATIONS: [RegExp, string][] = [[/\bBasil\b/g, "Bahzil"], [/\bbasil\b/g, "bahzil"], [/\bBASIL\b/g, "BAHZIL"]];

/** What the browser's speech engine should say: Basil is BAH-zil, and markdown is stripped. */
export function speakable(text: string): string {
  let out = text
    .replace(/```[\s\S]*?```/g, " ")
    .replace(/`([^`]*)`/g, "$1")
    .replace(/\*\*([^*]+)\*\*/g, "$1")
    .replace(/\*([^*]+)\*/g, "$1")
    .replace(/\[([^\]]+)\]\([^)]*\)/g, "$1")
    .replace(/https?:\/\/\S+/g, "")
    .replace(/^#+\s*/gm, "")
    .replace(/^\s*[-*]\s+/gm, "")
    .replace(/\s+/g, " ")
    .trim();
  for (const [pattern, said] of PRONUNCIATIONS) out = out.replace(pattern, said);
  return out;
}

/** 16-bit mono PCM WAV from float samples in [-1, 1]. */
export function encodeWav(samples: Float32Array, sampleRate: number): Uint8Array {
  const buffer = new ArrayBuffer(44 + samples.length * 2);
  const view = new DataView(buffer);
  const write = (offset: number, text: string) => {
    for (let i = 0; i < text.length; i++) view.setUint8(offset + i, text.charCodeAt(i));
  };
  write(0, "RIFF");
  view.setUint32(4, 36 + samples.length * 2, true);
  write(8, "WAVE");
  write(12, "fmt ");
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true);
  view.setUint16(22, 1, true);
  view.setUint32(24, sampleRate, true);
  view.setUint32(28, sampleRate * 2, true);
  view.setUint16(32, 2, true);
  view.setUint16(34, 16, true);
  write(36, "data");
  view.setUint32(40, samples.length * 2, true);
  for (let i = 0; i < samples.length; i++) {
    const s = Math.max(-1, Math.min(1, samples[i]));
    view.setInt16(44 + i * 2, s < 0 ? s * 0x8000 : s * 0x7fff, true);
  }
  return new Uint8Array(buffer);
}

/** Join recorded chunks and resample to 16 kHz for Whisper. */
export function toMono16k(chunks: Float32Array[], inputRate: number): Float32Array {
  const total = chunks.reduce((n, c) => n + c.length, 0);
  const joined = new Float32Array(total);
  let offset = 0;
  for (const c of chunks) {
    joined.set(c, offset);
    offset += c.length;
  }
  if (inputRate === 16000) return joined;
  const ratio = inputRate / 16000;
  const out = new Float32Array(Math.floor(joined.length / ratio));
  for (let i = 0; i < out.length; i++) {
    const pos = i * ratio;
    const left = Math.floor(pos);
    const right = Math.min(left + 1, joined.length - 1);
    out[i] = joined[left] + (joined[right] - joined[left]) * (pos - left);
  }
  return out;
}

export function rms(samples: Float32Array): number {
  if (!samples.length) return 0;
  let sum = 0;
  for (let i = 0; i < samples.length; i++) sum += samples[i] * samples[i];
  return Math.sqrt(sum / samples.length);
}

export type TraceItem = { id: string; kind: "thinking" | "tool" | "text" | "error" | "info"; title: string; detail?: string; ts: number };

export type BusEvent = { id?: number | string; topic: string; ts: number; data: Record<string, unknown> };

/** Fold one brain event into the running trace for the console. */
export function foldTrace(trace: TraceItem[], ev: BusEvent): TraceItem[] {
  const d = ev.data ?? {};
  const now = ev.ts ?? Date.now() / 1000;
  switch (ev.topic) {
    case "brain.thinking": {
      const last = trace[trace.length - 1];
      if (last && last.kind === "thinking") {
        return [...trace.slice(0, -1), { ...last, detail: (last.detail ?? "") + String(d.delta ?? "") }];
      }
      return [...trace, { id: `t${now}`, kind: "thinking", title: "Thinking", detail: String(d.delta ?? ""), ts: now }];
    }
    case "brain.tool_call":
      return [...trace, { id: String(d.id ?? now), kind: "tool", title: String(d.name ?? "tool"), detail: JSON.stringify(d.input ?? {}), ts: now }];
    case "brain.tool_end":
      return trace.map((t) => (t.id === String(d.id) ? { ...t, title: `${t.title} ${d.ok === false ? "failed" : "done"}${d.ms !== undefined ? ` (${String(d.ms)} ms)` : ""}`, detail: `${t.detail ?? ""}\n→ ${String(d.result ?? "").slice(0, 400)}` } : t));
    case "brain.error":
      return [...trace, { id: `e${now}`, kind: "error", title: "Error", detail: String(d.error ?? ""), ts: now }];
    case "brain.retry":
      return [...trace, { id: `r${now}`, kind: "info", title: `Retrying (attempt ${String(d.attempt ?? "")})`, ts: now }];
    case "brain.compacted":
      return [...trace, { id: `c${now}`, kind: "info", title: "Compacted the conversation", ts: now }];
    default:
      return trace;
  }
}

export function timeAgo(ts: number, now = Date.now() / 1000): string {
  const s = Math.max(0, Math.round(now - ts));
  if (s < 60) return `${s}s ago`;
  if (s < 3600) return `${Math.round(s / 60)}m ago`;
  if (s < 86400) return `${Math.round(s / 3600)}h ago`;
  return `${Math.round(s / 86400)}d ago`;
}

// ------------------------------------------------------------------ tool activity ticker
const TOOL_PHRASES: [RegExp, string][] = [
  [/web_search|search_web/, "searching the web"],
  [/calendar|event/, "checking your calendar"],
  [/email|gmail|inbox|mail/, "reading your mail"],
  [/weather|forecast/, "checking the weather"],
  [/health|garmin|sleep|workout|food/, "looking at your health data"],
  [/package|shipment/, "checking your packages"],
  [/recall|list_memories|noticed/, "checking what I know"],
  [/remember|note_guess|moment/, "saving that"],
  [/remind|timer/, "setting a reminder"],
  [/light|lock|garage|thermostat|house|device|scene|home/, "checking the house"],
  [/task|loop|plan|fresh/, "updating the plan"],
  [/file|note|workspace/, "reading your files"],
  [/briefing|how_is_my_day|what_did_i_miss/, "pulling your day together"],
  [/camera|vision|snapshot/, "looking at the cameras"],
];

export function toolPhrase(name: string): string {
  const n = name.toLowerCase();
  for (const [re, phrase] of TOOL_PHRASES) if (re.test(n)) return phrase;
  return n.replace(/^mcp__\w+?__/, "").replace(/_/g, " ");
}

// ------------------------------------------------------------------ the HUD's own ears
/** A HUD on Basil's own PC while the PC's listener runs (BASIL_LOCAL_MIC): that listener owns the mic, so this HUD
 *  never listens by itself (Chrome's auto-gain turned the quiet office into 20 s clips back to back).
 *  Talk pressed on it still works. */
export function pcListens(onPc: boolean, state: { pc_mic?: boolean } | null | undefined): boolean {
  return onPc && !!state?.pc_mic;
}

/** The longest a hands-free sentence runs before it's sent anyway. */
export const HANDS_FREE_MAX_MS = 12000;

/** How long an always-listening mic waits before its next try to reopen: 2 s, doubling to a minute. */
export function micRetryMs(tries: number): number {
  return Math.min(60000, 2000 * 2 ** tries);
}

/** Steady sound (music, a fan, Chrome's auto-gain lifting a quiet room) never drops under the old background
 *  level, so a sentence never ended. After 4 s with no pause, the background rises to the quietest of the last
 *  stretch heard, so that level counts as quiet and the sentence ends. */
export function liftFloor(noise: number, recent: number[], speechMs: number, stopRatio = 1.8): number {
  if (speechMs < 4000 || recent.length < 8) return noise;
  const quietest = Math.min(...recent);
  return quietest > noise * stopRatio ? quietest / stopRatio * 1.05 : noise;
}

// ------------------------------------------------------------------ follow-up window
export const FOLLOW_UP_MS = 6000;

/** Does a sentence heard now need "Basil" first? Not inside the follow-up window after a spoken answer. */
export function needsWake(wakeMode: boolean, nowMs: number, followUntilMs: number): boolean {
  return wakeMode && nowMs >= followUntilMs;
}

/** Open a follow-up window when Basil has just finished *speaking* an answer to the user's own voice turn
 * (asked within the last 2 minutes): not after typed chat, announcements or a cut-off reply. */
export function opensFollowUp(o: { wasSpeaking: boolean; speaking: boolean; lastVoiceAskMs: number; nowMs: number; stopped?: boolean }): boolean {
  return o.wasSpeaking && !o.speaking && !o.stopped && o.lastVoiceAskMs > 0 && o.nowMs - o.lastVoiceAskMs < 120000;
}

// ------------------------------------------------------------------ barge-in
/** While Basil speaks, the mic stays open (with the browser's echo cancellation) and this decides when the user is
 * talking over him. It learns how loud the leftover echo of Basil's own voice is for the first WARM ms, then
 * fires only on sound well above both that echo and the room's background, held for BARGE_MS, so a cough, a
 * clap or Basil's own voice leaking through doesn't cut him off. */
export type BargeState = { echo: number; loudMs: number; warmMs: number };
export const BARGE_MS = 260;
export const BARGE_WARM_MS = 400;
export const bargeStart = (): BargeState => ({ echo: 0.01, loudMs: 0, warmMs: 0 });

export function bargeThreshold(s: BargeState, noise: number): number {
  return Math.max(0.045, noise * 6, s.echo * 3);
}

export function bargeStep(s: BargeState, level: number, frameMs: number, noise: number): { state: BargeState; fire: boolean } {
  const lvl = Number.isFinite(level) ? Math.max(0, level) : 0;
  if (s.warmMs < BARGE_WARM_MS) { // learning the echo: the loudest recent residual, decaying slowly
    return { state: { echo: Math.max(lvl, s.echo * 0.9 + lvl * 0.1), loudMs: 0, warmMs: s.warmMs + frameMs }, fire: false };
  }
  if (lvl >= bargeThreshold(s, noise)) {
    const loudMs = s.loudMs + frameMs;
    return { state: { ...s, loudMs }, fire: loudMs >= BARGE_MS };
  }
  // below the bar: keep tracking the echo, and let a brief spike drain away rather than add up
  return { state: { echo: s.echo * 0.95 + lvl * 0.05, loudMs: Math.max(0, s.loudMs - frameMs * 2), warmMs: s.warmMs }, fire: false };
}

// ------------------------------------------------------------------ live captions
/** A spoken sentence as a caption: markdown stripped ([link](url) -> link, no * # ` or bullets), one line. */
export function captionText(s: string): string {
  return (s || "")
    .replace(/\[([^\]]+)\]\([^)]*\)/g, "$1")
    .replace(/```[\s\S]*?```/g, " ")
    .replace(/(^|\n)\s*(?:[-*•]|\d+\.)\s+/g, "$1")
    .replace(/[*_`#>]+/g, "")
    .replace(/\s+/g, " ")
    .trim();
}

// ------------------------------------------------------------------ day ring
export type RingEvent = { id?: string; title: string; start: string; end: string; all_day?: boolean };
export type RingArc = { key: string; title: string; a0: number; a1: number; lane: number; live: boolean; past: boolean; start: number; end: number };
export type FreeBlock = { a0: number; a1: number; start: number; end: number; minutes: number };

const DAY_MS = 86400000;
/** Angle on a 24-hour dial (0° = midnight at the top, clockwise) for a time on `day0`'s day. */
export const ringAngle = (ms: number, day0: number) => Math.max(0, Math.min(360, ((ms - day0) / DAY_MS) * 360));

/** Today's events as arcs on a 24-hour ring (overlaps stacked in lanes), plus the free blocks of at least
 * `minFree` minutes left in the user's waking hours (from now, `wakeStart`..`wakeEnd` local hours). All-day
 * events and other days are left off the ring. */
export function dayRing(events: RingEvent[], now: Date, o: { wakeStart?: number; wakeEnd?: number; minFree?: number } = {}):
  { arcs: RingArc[]; free: FreeBlock[]; nowAngle: number } {
  const { wakeStart = 7, wakeEnd = 22, minFree = 45 } = o;
  const d0 = new Date(now); d0.setHours(0, 0, 0, 0);
  const day0 = d0.getTime(), day1 = day0 + DAY_MS, t = now.getTime();
  const timed = events
    .filter((e) => !e.all_day)
    .map((e) => ({ e, s: Math.max(new Date(e.start).getTime(), day0), en: Math.min(new Date(e.end).getTime(), day1) }))
    .filter(({ s, en }) => Number.isFinite(s) && Number.isFinite(en) && en > s)
    .sort((a, b) => a.s - b.s || b.en - a.en);
  const laneEnds: number[] = [];
  const arcs = timed.map(({ e, s, en }, i) => {
    let lane = laneEnds.findIndex((end) => end <= s);
    if (lane < 0) { lane = laneEnds.length; laneEnds.push(en); } else laneEnds[lane] = en;
    return { key: `${e.id ?? i}:${e.start}`, title: eventTitle(e.title), a0: ringAngle(s, day0), a1: ringAngle(en, day0), lane,
      live: s <= t && t < en, past: en <= t, start: s, end: en };
  });
  // free time: the waking window from now on, minus every event
  const winS = Math.max(t, day0 + wakeStart * 3600000), winE = day0 + wakeEnd * 3600000;
  const free: FreeBlock[] = [];
  let cursor = winS;
  const push = (a: number, b: number) => {
    const minutes = Math.round((b - a) / 60000);
    if (minutes >= minFree) free.push({ a0: ringAngle(a, day0), a1: ringAngle(b, day0), start: a, end: b, minutes });
  };
  for (const { s, en } of timed) {
    if (en <= cursor) continue;
    if (s >= winE) break;
    if (s > cursor) push(cursor, Math.min(s, winE));
    cursor = Math.max(cursor, en);
  }
  if (cursor < winE) push(cursor, winE);
  return { arcs, free, nowAngle: ringAngle(t, day0) };
}

/** SVG path for an arc of a circle centred at (c, c), angles in ring degrees (0 = top, clockwise). */
export function arcPath(c: number, r: number, a0: number, a1: number): string {
  const span = Math.min(359.99, Math.max(0, a1 - a0));
  const pt = (a: number) => {
    const rad = ((a - 90) * Math.PI) / 180;
    return `${(c + r * Math.cos(rad)).toFixed(2)} ${(c + r * Math.sin(rad)).toFixed(2)}`;
  };
  return `M ${pt(a0)} A ${r} ${r} 0 ${span > 180 ? 1 : 0} 1 ${pt(a0 + span)}`;
}

// ------------------------------------------------------------------ flight arc
export type GeoPt = { lat: number; lon: number };
export type TripLeg = { from: GeoPt & { code: string; name: string }; to: GeoPt & { code: string; name: string };
  start: string; end: string; flight: string };
type XY = [number, number];

/** Fit points into a w×h box (equirectangular, longitude scaled by cos(mean latitude) so shapes look right). */
export function fitProjection(pts: GeoPt[], w: number, h: number, pad = 24): (p: GeoPt) => XY {
  if (!pts.length) return () => [w / 2, h / 2];
  const k = Math.cos((pts.reduce((s, p) => s + p.lat, 0) / pts.length) * Math.PI / 180);
  const xs = pts.map((p) => p.lon * k), ys = pts.map((p) => -p.lat);
  const x0 = Math.min(...xs), x1 = Math.max(...xs), y0 = Math.min(...ys), y1 = Math.max(...ys);
  const scale = Math.min((w - 2 * pad) / Math.max(x1 - x0, 1e-6), (h - 2 * pad) / Math.max(y1 - y0, 1e-6));
  const ox = (w - (x1 - x0) * scale) / 2, oy = (h - (y1 - y0) * scale) / 2;
  return (p) => [ox + (p.lon * k - x0) * scale, oy + (-p.lat - y0) * scale];
}

/** Control point that bows a leg's arc upward (toward the top of the map) by `lift` of its length. */
export function arcControl(a: XY, b: XY, lift = 0.22): XY {
  const mx = (a[0] + b[0]) / 2, my = (a[1] + b[1]) / 2;
  const dx = b[0] - a[0], dy = b[1] - a[1], len = Math.hypot(dx, dy) || 1;
  let nx = -dy / len, ny = dx / len;
  if (ny > 0) { nx = -nx; ny = -ny; } // always bow up
  return [mx + nx * len * lift, my + ny * len * lift];
}

/** Point and heading (degrees, 0 = east, clockwise) at t on a quadratic curve. */
export function quadAt(a: XY, c: XY, b: XY, t: number): { x: number; y: number; deg: number } {
  const u = 1 - t;
  const x = u * u * a[0] + 2 * u * t * c[0] + t * t * b[0], y = u * u * a[1] + 2 * u * t * c[1] + t * t * b[1];
  const dx = 2 * u * (c[0] - a[0]) + 2 * t * (b[0] - c[0]), dy = 2 * u * (c[1] - a[1]) + 2 * t * (b[1] - c[1]);
  return { x, y, deg: (Math.atan2(dy, dx) * 180) / Math.PI };
}

/** Where the user is on the trip: before it, in the air on leg `leg` at fraction `t`, on the ground between legs, or landed. */
export function planeOn(legs: TripLeg[], nowMs: number): { state: "before" | "flying" | "ground" | "landed"; leg: number; t: number } {
  if (!legs.length) return { state: "before", leg: 0, t: 0 };
  for (let i = 0; i < legs.length; i++) {
    const s = new Date(legs[i].start).getTime(), e = new Date(legs[i].end).getTime();
    if (nowMs < s) return { state: i === 0 ? "before" : "ground", leg: i, t: 0 };
    if (nowMs < e) return { state: "flying", leg: i, t: Math.max(0, Math.min(1, (nowMs - s) / Math.max(1, e - s))) };
  }
  return { state: "landed", leg: legs.length - 1, t: 1 };
}

// ------------------------------------------------------------------ one conversation everywhere
/** Where a turn happened, in the user's words (mirrors basil/cos/thread.py surface). */
export function surfaceOf(roomOrSession: string): string {
  const s = String(roomOrSession ?? "");
  if (s === "console" || s === "chat") return "chat";
  const room = s.startsWith("voice:") ? s.slice(6) : s;
  if (room === "phone") return "phone";
  if (room === "" || room === "living_room") return "PC mic";
  return `${room.replace(/[_-]/g, " ")} tablet`;
}

export type ThreadTurn = { id: number; ts: number; session: string; surface: string; role: "you" | "basil"; text: string; voice?: boolean };
type ThreadMsg = { role: "you" | "basil"; text: string; ts: number; session?: string; where?: string; past?: boolean };

/** The shared thread (/api/thread) as chat messages, placed before what this screen already shows. A turn this
 * screen already has (same words within a minute) isn't added twice; turns from `here` get no "on …" tag. */
export function mergeThread<M extends ThreadMsg>(turns: ThreadTurn[], existing: M[], here = "chat"): (M | ThreadMsg)[] {
  const firstTs = existing.length ? Math.min(...existing.map((m) => m.ts)) : Infinity;
  const bare = (s: string) => s.replace(/ · by voice.*$/, "").trim();
  const seen = (t: ThreadTurn) => existing.some((m) => m.role === t.role && Math.abs(m.ts - t.ts) < 60 && bare(m.text) === t.text.trim());
  const past: ThreadMsg[] = turns
    .filter((t) => t.ts < firstTs && t.text.trim() && !seen(t))
    .map((t) => ({ role: t.role, text: t.text, ts: t.ts, session: t.session, past: true,
      ...(t.surface && t.surface !== here ? { where: t.surface } : {}) }));
  return [...past, ...existing];
}

// ------------------------------------------------------------------ stations
/** This HUD's station name from `?station=upstairs` (lowercased, short and safe), or "" when not a station.
 * Mirrors basil/voice/stations.py clean_name. */
export function stationName(search: string): string {
  const raw = (new URLSearchParams(search).get("station") ?? "").trim().toLowerCase();
  return /^[a-z0-9][a-z0-9_-]{0,23}$/.test(raw) ? raw : "";
}

/** Should this station play an announcement nobody asked for? Only the station the user was last heard at,
 * or every station when nobody was heard recently (`active` is ""). */
export function stationPlays(me: string, active: string): boolean {
  return !active || active === me;
}

/** An announcement nobody asked for: does this screen play it? An urgent one plays on every station. The screen on
 * the PC that is already playing it (`local`) never does. `plays` is this screen's answer for ordinary ones. */
export function hearsAnnouncement(d: { urgent?: unknown; local?: unknown }, station: string, plays: boolean,
  onPc: boolean): boolean {
  if (d.local === true && onPc) return false;
  return plays || (d.urgent === true && station !== "");
}

/** "upstairs" -> "Upstairs", "main-floor" -> "Main floor". */
export function stationLabel(name: string): string {
  const s = name.replace(/[-_]+/g, " ").trim();
  return s ? s[0].toUpperCase() + s.slice(1) : "";
}

// ------------------------------------------------------------------ orb states
export type OrbMode = "idle" | "listening" | "thinking" | "speaking" | "offline";

/** One rule for every orb on every page: offline beats everything, then you talking, then Basil
 * talking, then Basil working. Listening wins over speaking because the user talking over Basil stops him. */
export function orbStateOf(s: { connected: boolean; listening?: boolean; speaking?: boolean; busy?: boolean; tools?: number }): OrbMode {
  if (!s.connected) return "offline";
  if (s.listening) return "listening";
  if (s.speaking) return "speaking";
  if (s.busy || (s.tools ?? 0) > 0) return "thinking";
  return "idle";
}

/** Tool calls still running (a `brain.tool_call` with no `brain.tool_end` yet), newest-first events. */
export function toolsInFlight(events: BusEvent[], nowS: number, windowS = 120): number {
  const ended = new Set<string>();
  const open = new Set<string>();
  for (const ev of events) {
    if (nowS - (ev.ts ?? 0) > windowS) break;
    const id = String(ev.data?.id ?? "");
    if (ev.topic === "brain.tool_end") ended.add(id);
    else if (ev.topic === "brain.tool_call" && !ended.has(id)) open.add(id);
  }
  return open.size;
}

/** How lively the orb should be (0..1) for a state. Listening follows the mic, speaking follows the
 * real audio level when there is one (a synthetic cadence for browser speech, which has no level),
 * thinking speeds up with each tool in flight. `t` is seconds; with reduced motion pass t = 0. */
export function orbEnergy(state: OrbMode, o: { mic?: number; speech?: number; tools?: number; t?: number } = {}): number {
  const t = o.t ?? 0;
  const clamp = (v: number) => Math.max(0, Math.min(1, v));
  switch (state) {
    case "offline": return 0;
    case "idle": return 0.1;
    case "listening": return clamp(0.25 + (o.mic ?? 0) * 9);
    case "thinking": return clamp(0.3 + Math.min(4, o.tools ?? 0) * 0.08);
    case "speaking": {
      const live = o.speech ?? 0;
      return live > 0.002 ? clamp(0.35 + live * 6) : clamp(0.4 + 0.4 * Math.abs(Math.sin(t * 7.3) * Math.sin(t * 2.1)));
    }
  }
}

/** How fast the thinking pulse climbs the leaf: one tool is a calm 0.7/s, more tools run it faster (capped). */
export function thinkingSpeed(tools: number): number {
  return 0.7 + Math.min(4, Math.max(0, tools)) * 0.25;
}

/** What Basil is doing right now, from the bus (newest first): "checking your calendar · reading your mail (3)".
 * Tool calls from the last `windowS` seconds; `active` while any is still running. */
export function toolActivity(events: BusEvent[], nowS: number, windowS = 45): { text: string; active: boolean; lastTs: number } {
  const ended = new Set<string>();
  const counts = new Map<string, number>();
  let active = false;
  let lastTs = 0;
  for (const ev of events) {
    if (nowS - (ev.ts ?? 0) > windowS) break;
    if (ev.topic === "brain.tool_end") ended.add(String(ev.data?.id));
  }
  const calls = events.filter((ev) => ev.topic === "brain.tool_call" && nowS - (ev.ts ?? 0) <= windowS).reverse();
  for (const ev of calls) {
    const phrase = toolPhrase(String(ev.data?.name ?? "tool"));
    counts.set(phrase, (counts.get(phrase) ?? 0) + 1);
    if (!ended.has(String(ev.data?.id))) active = true;
    lastTs = Math.max(lastTs, ev.ts ?? 0);
  }
  const text = [...counts].map(([p, n]) => (n > 1 ? `${p} (${n})` : p)).join(" · ");
  return { text, active, lastTs };
}

// ------------------------------------------------------------------ key dates horizon
export type KeyDate = { date: string; title: string; time?: string; tag?: string; days_left: number };

/** Month starts inside a horizon of `days` from `todayIso`: each month's short name and where it begins (0..1). */
export function horizonMonths(todayIso: string, days: number): { label: string; pos: number }[] {
  const today = new Date(`${todayIso}T12:00`);
  const out: { label: string; pos: number }[] = [];
  const d = new Date(today.getFullYear(), today.getMonth() + 1, 1, 12);
  for (;;) {
    const left = Math.round((d.getTime() - today.getTime()) / 86_400_000);
    if (left > days) break;
    out.push({ label: d.toLocaleDateString("en-US", { month: "short" }), pos: left / days });
    d.setMonth(d.getMonth() + 1);
  }
  return out;
}

/** Labels of dots that sit close on one line alternate below (0) and above (1) it, so none hides the next.
 *  Positions in order, 0..1. Three in a crowd just overlap; the detail line names the picked one. */
export function staggerRows(positions: number[], minGap = 0.12): (0 | 1)[] {
  let below = -Infinity;
  let above = -Infinity;
  return positions.map((p) => {
    if (p - below >= minGap) { below = p; return 0; }
    if (p - above >= minGap) { above = p; return 1; }
    below = p;
    return 0;
  });
}

/** Ticks for a horizon bar: position 0..1 by days left; dates within `nearDays` are "near". */
export function horizonTicks(items: KeyDate[], days: number, nearDays = 7): (KeyDate & { pos: number; near: boolean })[] {
  return items
    .filter((i) => i.days_left >= 0 && i.days_left <= days)
    .map((i) => ({ ...i, pos: i.days_left / days, near: i.days_left <= nearDays }))
    .sort((a, b) => a.days_left - b.days_left);
}

// ------------------------------------------------------------------ travel day
export type FlightEv = { id?: string; title: string; start: string; end: string; location?: string; all_day?: boolean };
export type FlightChip = { key: string; text: string; tone: "" | "glow" | "warn"; at: number };

export const FLIGHT_RE = /\b(flight|flying|fly)\b|\b[A-Z]{2}\s?\d{3,4}\b/i;
export const FLIGHT_CODE_RE = /\b([A-Z]{2})\s?(\d{3,4})\b/;
export const AIRPORT_LEAD_MIN = 120; // domestic: two hours before the first departure
export const BOARDING_LEAD_MIN = 30;

/** "Flight to Chicago O'Hare (AA 4482)" -> "Chicago O'Hare". */
export function flightDestination(title: string): string {
  const m = title.match(/\bto\s+([^()]+?)\s*(?:\(|$)/i);
  return m ? m[1].trim() : "";
}

/** An airline record locator in calendar notes or an email ("American Airlines confirmation IANNRF",
 * "Confirmation code: X7K2PQ"): six letters and digits with at least one letter, upper-cased; "" if none. */
export function confirmationCode(text: string): string {
  const m = (text || "").match(/\b(?:confirmation(?:\s+(?:code|number|#))?|record\s+locator|booking\s+(?:code|reference)|PNR)\s*(?:is|:|#)?\s*([A-Za-z0-9]{6})\b/i);
  const code = m ? m[1].toUpperCase() : "";
  return /[A-Z]/.test(code) ? code : "";
}

export type TripEv = { id: string; title: string; start: string; end: string; location?: string; all_day?: boolean;
  description?: string };
export type TripStep = { at: number; label: string; sub?: string; kind: "airport" | "depart" | "land" };

/** The trip as milestones for a flight in the next 36 hours (connections included): be at the airport, each
 * departure with its boarding time (and the connection's length on the later legs), each landing; plus the
 * confirmation code from the flights' notes. Null when no flight is coming. */
export function tripSteps(events: TripEv[], now: number): { steps: TripStep[]; ids: Set<string>; code: string } | null {
  const flights = events
    .filter((e) => !e.all_day && FLIGHT_RE.test(e.title))
    .filter((e) => new Date(e.end).getTime() > now && new Date(e.start).getTime() - now < 36 * 3600e3)
    .sort((a, b) => +new Date(a.start) - +new Date(b.start));
  if (!flights.length) return null;
  const steps: TripStep[] = [];
  flights.forEach((f, i) => {
    const c = f.title.match(FLIGHT_CODE_RE);
    const name = c ? `${c[1]} ${c[2]}` : "Flight";
    const dep = new Date(f.start).getTime(), arr = new Date(f.end).getTime();
    const boards = `boards ${clockText(new Date(dep - BOARDING_LEAD_MIN * 60e3))}`;
    if (i === 0) steps.push({ at: dep - AIRPORT_LEAD_MIN * 60e3, label: "Be at the airport", sub: f.location || "", kind: "airport" });
    let where = f.location || "";
    if (i > 0) {
      const prev = flights[i - 1];
      const via = flightDestination(prev.title);
      where = `${spanText(dep - new Date(prev.end).getTime())} connection${via ? ` in ${via}` : ""}`;
    }
    steps.push({ at: dep, label: `${name} departs`, sub: [where, boards].filter(Boolean).join(" · "), kind: "depart" });
    const to = flightDestination(f.title);
    if (arr > dep) steps.push({ at: arr, label: `Land${to ? ` in ${to}` : "s"}`, kind: "land" });
  });
  const code = flights.map((f) => confirmationCode(`${f.description || ""} ${f.title}`)).find(Boolean) || "";
  return { steps, ids: new Set(flights.map((f) => f.id + f.start)), code };
}

export function clockText(d: Date): string {
  const h = d.getHours(), m = d.getMinutes();
  return `${h % 12 || 12}:${String(m).padStart(2, "0")} ${h < 12 ? "AM" : "PM"}`;
}

export function spanText(ms: number): string {
  const m = Math.max(0, Math.round(ms / 60000));
  if (m < 60) return `${m} min`;
  const h = Math.floor(m / 60);
  return m % 60 ? `${h} h ${String(m % 60).padStart(2, "0")} m` : `${h} h`;
}

/** Live chips for a travel day, from the calendar's flight legs: airport-by, boarding, connections and
 * landing, each counting down. Nothing before the day of travel (12 h before the first departure) and
 * nothing once the last leg has landed. */
export function flightChips(events: FlightEv[], now: Date): FlightChip[] {
  const t = now.getTime();
  const legs = events
    .filter((e) => !e.all_day && e.start.length > 10 && FLIGHT_RE.test(e.title))
    .map((e) => ({ ...e, dep: new Date(e.start).getTime(), arr: new Date(e.end).getTime() }))
    .filter((e) => !Number.isNaN(e.dep))
    .sort((a, b) => a.dep - b.dep);
  // one trip: legs that follow each other within 12 hours
  const trip: typeof legs = [];
  for (const leg of legs) {
    if (leg.arr <= t && !trip.length) continue; // an earlier trip that's done
    if (trip.length && leg.dep - trip[trip.length - 1].arr > 12 * 3600e3) break;
    trip.push(leg);
  }
  if (!trip.length) return [];
  const last = trip[trip.length - 1];
  if (last.arr <= t || trip[0].dep - t > 12 * 3600e3) return [];
  const name = (e: FlightEv) => { const c = e.title.match(FLIGHT_CODE_RE); return c ? `${c[1]} ${c[2]}` : "Your flight"; };
  const out: FlightChip[] = [];
  const first = trip[0];
  const airport = first.dep - AIRPORT_LEAD_MIN * 60e3;
  if (airport > t) out.push({ key: "airport", at: airport, tone: airport - t < 45 * 60e3 ? "warn" : "glow",
    text: `Airport by ${clockText(new Date(airport))} · in ${spanText(airport - t)}` });
  trip.forEach((leg, i) => {
    const boarding = leg.dep - BOARDING_LEAD_MIN * 60e3;
    if (leg.dep > t && boarding - t < 3 * 3600e3 && (i === 0 ? airport <= t || boarding - t < 90 * 60e3 : trip[i - 1].arr <= t)) {
      out.push(boarding > t
        ? { key: `board${i}`, at: boarding, tone: "glow", text: `${name(leg)} boarding in ${spanText(boarding - t)}` }
        : { key: `board${i}`, at: leg.dep, tone: "warn", text: `${name(leg)} boarding now · departs ${clockText(new Date(leg.dep))}` });
    }
    if (i > 0) {
      const prev = trip[i - 1];
      const gap = leg.dep - prev.arr;
      const where = flightDestination(prev.title) || "the connection";
      if (leg.dep > t && gap > 0) out.push({ key: `conn${i}`, at: leg.dep, tone: gap < 50 * 60e3 ? "warn" : "",
        text: `${spanText(gap)} connection in ${where}` });
    }
    if (leg.dep <= t && t < leg.arr) {
      const to = flightDestination(leg.title);
      out.push({ key: `land${i}`, at: leg.arr, tone: "glow", text: `Land${to ? ` in ${to}` : ""} in ${spanText(leg.arr - t)}` });
    }
  });
  return out;
}

export type MapNode = {
  id: number; label: string; parent_id: number | null; level: number; branch: string; source: string;
  provenance: "stated" | "inferred"; status: "active" | "done" | "archived"; notes: string; due: string | null;
  last_verified: string; position: number;
};
export type Placed = MapNode & { x: number; y: number; angle: number; radius: number };

/** Radial layout: the centre in the middle, branches on the first ring, and each node's
 * children in its own angular slice on the next ring out. Each subtree's slice is sized by
 * its number of leaves, so busy branches get more room. */
export function radialLayout(nodes: MapNode[], ring = 150, hidden: Set<number> = new Set()): Placed[] {
  const byParent = new Map<number | null, MapNode[]>();
  for (const n of nodes) {
    const list = byParent.get(n.parent_id) ?? [];
    list.push(n);
    byParent.set(n.parent_id, list);
  }
  for (const list of byParent.values()) list.sort((a, b) => a.position - b.position || a.id - b.id);
  const ids = new Set(nodes.map((n) => n.id));
  const root = nodes.find((n) => n.parent_id === null || !ids.has(n.parent_id));
  if (!root) return [];
  const kids = (n: MapNode) => (hidden.has(n.id) ? [] : byParent.get(n.id) ?? []);
  const leaves = new Map<number, number>();
  const count = (n: MapNode): number => {
    const c = kids(n);
    const v = c.length ? c.reduce((s, k) => s + count(k), 0) : 1;
    leaves.set(n.id, v);
    return v;
  };
  count(root);
  const out: Placed[] = [];
  const place = (n: MapNode, depth: number, start: number, end: number) => {
    const angle = depth === 0 ? 0 : (start + end) / 2;
    const radius = depth * ring;
    out.push({ ...n, angle, radius, x: Math.round(radius * Math.cos(angle) * 10) / 10, y: Math.round(radius * Math.sin(angle) * 10) / 10 });
    let cursor = start;
    const total = leaves.get(n.id) ?? 1;
    for (const k of kids(n)) {
      const span = ((end - start) * (leaves.get(k.id) ?? 1)) / total;
      place(k, depth + 1, cursor, cursor + span);
      cursor += span;
    }
  };
  place(root, 0, -Math.PI / 2, (3 * Math.PI) / 2);
  return out;
}

/** The briefing episode a notification's Play button asked for (`?play=2026-11-27.wav`), or null. Only Basil's
 * own episode file names pass, so a crafted link can't point the player anywhere else. */
export function briefingToPlay(search: string): string | null {
  const v = new URLSearchParams(search).get("play") ?? "";
  return /^\d{4}-\d{2}-\d{2}\.(wav|mp3)$/.test(v) ? v : null;
}

/** A focus block's visible countdown: the share of time left (1 → 0, for a shrinking ring) and a clock-style
 * label ("32:05", "1:04:59"). Bad or finished blocks give 0 and "0:00". */
export function countdown(start: string, until: string, now = Date.now()): { left: number; label: string; done: boolean } {
  const a = Date.parse(start), b = Date.parse(until);
  if (!Number.isFinite(a) || !Number.isFinite(b) || b <= a) return { left: 0, label: "0:00", done: true };
  const ms = Math.max(0, b - now);
  const secs = Math.ceil(ms / 1000);
  const h = Math.floor(secs / 3600), m = Math.floor((secs % 3600) / 60), s = secs % 60;
  const pad = (n: number) => String(n).padStart(2, "0");
  return { left: Math.min(1, ms / (b - a)), label: h ? `${h}:${pad(m)}:${pad(s)}` : `${m}:${pad(s)}`, done: ms === 0 };
}

/** Long-press timing for the orb's radial menu, and where its buttons sit: an arc above the orb from left to
 * right (so a thumb on a phone never covers them), `r` pixels out, rounded. */
export const LONG_PRESS_MS = 450;
export function radialSpots(n: number, r = 86, from = 200, to = 340): { x: number; y: number }[] {
  return Array.from({ length: n }, (_, i) => {
    const deg = n === 1 ? (from + to) / 2 : from + ((to - from) * i) / (n - 1);
    const a = (deg * Math.PI) / 180;
    return { x: Math.round(r * Math.cos(a)) || 0, y: Math.round(r * Math.sin(a)) || 0 }; // no -0
  });
}

/** The one calendar line for the glance screen: what's on now, else the next timed event (all-day ones skipped),
 * with a short "now · until 3:30" / "in 25 min" / "at 4:30 PM" label. Null when nothing's left. */
export function glanceEvent(events: { title: string; start: string; end: string; all_day?: boolean; location?: string }[],
  nowMs: number, fmt: (d: Date) => string = (d) => d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })):
  { title: string; when: string; live: boolean; location: string } | null {
  const timed = events.filter((e) => !e.all_day && !Number.isNaN(Date.parse(e.start)) && Date.parse(e.end || e.start) > nowMs)
    .sort((a, b) => Date.parse(a.start) - Date.parse(b.start));
  const e = timed[0];
  if (!e) return null;
  const s = Date.parse(e.start), mins = Math.round((s - nowMs) / 60000);
  const live = s <= nowMs;
  const later = new Date(s).toDateString() !== new Date(nowMs).toDateString(); // the feed carries tomorrow too
  const when = live ? `now · until ${fmt(new Date(Date.parse(e.end)))}` : mins <= 90 ? `in ${Math.max(1, mins)} min`
    : `${later ? "tomorrow " : ""}at ${fmt(new Date(s))}`;
  return { title: eventTitle(e.title), when, live, location: placeName(e.location ?? "") };
}

/** The hero's read on the day stays one short sentence: urgent facts lead, at most two facts, and the second
 * only when both fit in `budget` characters. The rest wait behind a quiet "+N" on the screen. */
export function heroFacts<T extends { text: string; urgent?: boolean }>(facts: T[], budget = 110, max = 2):
  { shown: T[]; rest: T[] } {
  const ordered = [...facts.filter((f) => f.urgent), ...facts.filter((f) => !f.urgent)];
  const shown: T[] = [];
  let len = 0;
  for (const f of ordered) {
    if (shown.length >= max) break;
    const add = f.text.length + (shown.length ? 2 : 0);
    if (shown.length && len + add > budget) break;
    shown.push(f);
    len += add;
  }
  return { shown, rest: ordered.filter((f) => !shown.includes(f)) };
}

// a street address: a house number, up to four words, then a street suffix ("1234 N Maple Ave", "55 Main St.")
const STREET_RE = /\b\d{1,6}[A-Za-z]?\s+(?:[NSEW]\.?\s+)?(?:[A-Za-z0-9.'-]+\s+){0,4}?(?:St|Street|Ave|Avenue|Rd|Road|Blvd|Boulevard|Dr|Drive|Ln|Lane|Ct|Court|Way|Pl|Place|Pkwy|Parkway|Hwy|Highway|Cir|Circle|Ter|Terrace|Trl|Trail|Sq|Square|Loop|Run|Pike)\b\.?/i;
const ZIP_TAIL_RE = /,?\s*[A-Z]{2}\s+\d{5}(?:-\d{4})?\s*$/;

/** An event title fit for a screen (the wall, Today, the glance): a street address pasted into the title is cut,
 * with the "at"/"@"/dash/comma that led into it. "Dinner at 123 Main St, Springfield, IL 62701" → "Dinner";
 * a title that is only an address keeps the street name without the house number ("1234 Maple Ave walkthrough"
 * → "Maple Ave walkthrough"). Anything else passes through untouched. */
export function eventTitle(title: string): string {
  const t = (title ?? "").trim();
  const m = STREET_RE.exec(t);
  if (!m) return t.replace(ZIP_TAIL_RE, "").trim();
  const before = t.slice(0, m.index).replace(/[\s,:;(\[–—-]+$/, "").replace(/\s+(?:at|@|in|near)$/i, "").replace(/[\s@,:;–—-]+$/, "").trim();
  if (before) return before;
  // the title is the address: drop the number, keep the street and whatever follows up to a comma
  const rest = t.slice(m.index).replace(/^\d{1,6}[A-Za-z]?\s+/, "");
  return rest.split(",")[0].replace(/[)\]]+$/, "").trim();
}

/** A calendar location as a place, not an address: "Planet Fitness, 123 Main St, Springfield, IL" → "Planet
 * Fitness"; a bare address keeps only its town ("123 Main St, Springfield, IL 62701" → "Springfield"); a street
 * alone becomes "" so nothing with a house number reaches the screen. */
export function placeName(location: string): string {
  const parts = (location ?? "").split(",").map((p) => p.trim()).filter(Boolean);
  if (!parts.length) return "";
  if (!STREET_RE.test(parts[0])) return parts[0].replace(ZIP_TAIL_RE, "").trim();
  const town = parts.slice(1).find((p) => !STREET_RE.test(p) && !/^\d/.test(p) && !/^[A-Z]{2}(?:\s+\d{5}(?:-\d{4})?)?$/.test(p)
    && !/^(?:USA|United States)$/i.test(p));
  return town ? town.replace(ZIP_TAIL_RE, "").trim() : "";
}

/** An SVG path for a tiny sparkline: evenly spaced points scaled to the box, a missing day (null) breaks the
 * line instead of dropping to zero. Empty when fewer than two real points. */
export function sparkPath(values: (number | null | undefined)[], w = 44, h = 14, pad = 1.5): string {
  const real = values.filter((v): v is number => typeof v === "number" && Number.isFinite(v));
  if (real.length < 2) return "";
  const lo = Math.min(...real), hi = Math.max(...real);
  const span = hi - lo || 1;
  const step = values.length > 1 ? (w - pad * 2) / (values.length - 1) : 0;
  let d = "", pen = false;
  values.forEach((v, i) => {
    if (typeof v !== "number" || !Number.isFinite(v)) { pen = false; return; }
    const x = pad + i * step;
    const y = hi === lo ? h / 2 : pad + (1 - (v - lo) / span) * (h - pad * 2);
    d += `${pen ? "L" : "M"}${x.toFixed(1)} ${y.toFixed(1)}`;
    pen = true;
  });
  return d;
}

/** How long a tap or motion keeps the wall display bright at night before it dims again. */
export const NIGHT_WAKE_MS = 2 * 60 * 1000;

/** Whether the wall display shows its dim, red-shifted bedside clock: quiet hours, or 10 PM–6 AM, unless Basil is
 * speaking or a tap or motion woke it in the last two minutes. */
export function nightView(o: { hour: number; quiet: boolean; speaking: boolean; wokeAtMs: number; nowMs: number }): boolean {
  const late = o.hour >= 22 || o.hour < 6;
  return (o.quiet || late) && !o.speaking && o.nowMs - o.wokeAtMs >= NIGHT_WAKE_MS;
}

/** What may break through the night clock: only what needs the user now. Unlocked doors, an open garage and urgent
 * heads-ups, nothing else (no packages, no agenda). */
export function nightUrgent(house: { locks: Record<string, { name: string; locked: boolean | null }>;
  garage: { open: boolean | null }; doors?: Record<string, { name: string; open: boolean | null }> } | undefined,
  headsUp: { key: string; text: string; urgent?: boolean }[] = []): { key: string; text: string }[] {
  const out: { key: string; text: string }[] = [];
  const open = Object.values(house?.locks ?? {}).filter((l) => l.locked === false);
  if (open.length) out.push({ key: "locks", text: open.length === 1 ? `${open[0].name} unlocked` : `${open.length} doors unlocked` });
  if (house?.garage.open === true) out.push({ key: "garage", text: "Garage open" });
  for (const [key, d] of Object.entries(house?.doors ?? {})) if (d.open === true) out.push({ key: `door:${key}`, text: `${d.name} open` });
  for (const h of headsUp) if (h.urgent) out.push({ key: h.key, text: h.text });
  return out.slice(0, 3);
}

/** A room's last-motion time as epoch seconds: the simulator sends seconds (or ms), Home Assistant an ISO
 * string. Null when there's none or it can't be read. */
export function motionAt(v: unknown): number | null {
  if (typeof v === "number" && Number.isFinite(v) && v > 0) return v > 1e12 ? v / 1000 : v;
  if (typeof v === "string" && v) {
    const t = Date.parse(v);
    return Number.isNaN(t) ? null : t / 1000;
  }
  return null;
}

export type TrailStep = { id: string; age: number; strength: number };

/** The motion trail: rooms with motion now or in the last `windowS` seconds, oldest first (the path someone
 * took through the house), each with a strength that fades from 1 (now) to 0 (window ago). */
export function motionTrail(rooms: { id: string; motion: boolean; last_motion: unknown }[], nowS: number,
  windowS = 900): TrailStep[] {
  return rooms
    .map((r) => {
      const at = motionAt(r.last_motion);
      const age = r.motion ? 0 : at === null ? Infinity : Math.max(0, nowS - at);
      return { id: r.id, age, strength: r.motion ? 1 : Math.max(0, 1 - age / windowS) };
    })
    .filter((s) => s.strength > 0)
    .sort((a, b) => b.age - a.age);
}

/** Where each service sits on the service map: evenly round an ellipse about the centre, starting at the
 * top and going clockwise, rounded to whole pixels. */
export function serviceLayout(n: number, w = 360, h = 250, rx = 128, ry = 82): { x: number; y: number }[] {
  const cx = w / 2, cy = h / 2;
  return Array.from({ length: n }, (_, i) => {
    const a = -Math.PI / 2 + (2 * Math.PI * i) / Math.max(1, n);
    return { x: Math.round(cx + rx * Math.cos(a)), y: Math.round(cy + ry * Math.sin(a)) };
  });
}

export const PLAY_BRIEFING_KEY = "basil.playBriefing";

/** Hand an episode to the briefing player: kept for a player that hasn't mounted yet (its page loads lazily),
 * and announced to one that's already on screen. */
export function queueBriefing(file: string | null): void {
  if (!file) return;
  try { sessionStorage.setItem(PLAY_BRIEFING_KEY, file); } catch { /* private mode */ }
  window.dispatchEvent(new CustomEvent("basil:play-briefing", { detail: file }));
}

/** The room an NFC sticker asked for (?room=gym), or "" (only plain lowercase keys, nothing else). */
export function roomFromUrl(search: string): string {
  const room = (new URLSearchParams(search).get("room") ?? "").trim().toLowerCase();
  return /^[a-z][a-z0-9_-]{0,23}$/.test(room) ? room : "";
}

/** A timer's time left as m:ss (or h:mm:ss), never negative. */
export function timerLabel(seconds: number): string {
  const s = Math.max(0, Math.round(seconds));
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), r = s % 60;
  return h ? `${h}:${String(m).padStart(2, "0")}:${String(r).padStart(2, "0")}` : `${m}:${String(r).padStart(2, "0")}`;
}

/** Short label for a node on the map (the full text shows on hover and in the side panel). */
export function shortLabel(label: string, max = 22): string {
  return label.length <= max ? label : `${label.slice(0, max - 1).trimEnd()}…`;
}

export type SourceChip = { kind: string; label: string; icon: string; tab: string; details: string[]; count: number; href?: string };
type SourceAction = { name: string; input?: Record<string, unknown>; ok?: boolean; server?: boolean;
  source?: { kind: string; label: string; icon: string; tab: string; detail?: string; href?: string } };

/** "Where that came from": the chips under one chat answer, from the tools Basil used for it. One chip per
 * source (two calendar reads are one Calendar chip, details merged), in first-used order; failed calls don't
 * count; Claude's own web search/fetch becomes "the web" (a fetched page links straight to it). */
export function answerSources(actions: SourceAction[]): SourceChip[] {
  const out: SourceChip[] = [];
  for (const a of actions) {
    if (a.ok === false) continue;
    let s = a.source;
    if (!s && a.server && /web_(search|fetch)/.test(a.name)) {
      const url = typeof a.input?.url === "string" ? a.input.url : "";
      const q = typeof a.input?.query === "string" ? a.input.query : "";
      s = { kind: "web", label: url ? hostOf(url) || "the web" : "the web", icon: "spark", tab: "", detail: q || url, href: /^https?:\/\//.test(url) ? url : undefined };
    }
    if (!s) continue;
    const key = `${s.kind}|${s.label}`;
    const have = out.find((c) => `${c.kind}|${c.label}` === key);
    if (have) {
      have.count += 1;
      if (s.detail && !have.details.includes(s.detail)) have.details.push(s.detail);
      if (!have.href && s.href) have.href = s.href;
    } else {
      out.push({ kind: s.kind, label: s.label, icon: s.icon, tab: s.tab, details: s.detail ? [s.detail] : [], count: 1, ...(s.href ? { href: s.href } : {}) });
    }
  }
  return out;
}

function hostOf(url: string): string {
  const m = /^https?:\/\/(?:www\.)?([^/?#]+)/i.exec(url);
  return m ? m[1] : "";
}

export type TimelinePkg = { id: string; label: string; status: string; when: string; tone: string;
  expected?: string | null; expected_end?: string | null };
export type PkgMarker = { id: string; label: string; day: string; tone: "glow" | "warn" | ""; note: string };

type Waits = { sticky: boolean; undo?: unknown; fix?: unknown; tone?: string };

/** The newest `n` toasts, plus every sticky one (a house alert stays until it's dealt with) and the newest three
 *  with a button, which newer plain notices never push out. */
export function keepToasts<T extends Waits>(list: T[], n = 4): T[] {
  let buttons = 0;
  return list.filter((t, i) => t.sticky || (t.undo || t.fix ? ++buttons <= 3 : i < n));
}

/** How long a notice stays, in ms; null stays until closed. One with a button waits ten minutes. */
export function toastMs(t: Waits): number | null {
  if (t.sticky) return null;
  return t.undo || t.fix ? 600_000 : t.tone === "done" ? 9000 : 7000;
}

/** The last `n` of a list that only grows (the chat on a screen left open for days). */
export const lastOnes = <T,>(list: T[], n = 200): T[] => (list.length > n ? list.slice(-n) : list);

/** Full-screen views that Escape leaves, newest on top: one press closes one view. */
export function escapeStack() {
  const open: (() => void)[] = [];
  return {
    add(close: () => void) {
      open.push(close);
      return () => { const i = open.lastIndexOf(close); if (i >= 0) open.splice(i, 1); };
    },
    press: () => open[open.length - 1]?.(),
  };
}

export const isoDay = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;

/** Packages on the Today timeline: each expected delivery as a box marker on its day, within `days` days from
 * today (today = 0). Out for delivery and late ones sit on today (late in warn); a delivery window shows on its
 * first day as "by Thu"; delivered, cancelled and dateless ones stay on the Arriving card only. */
export function packageMarkers(pkgs: TimelinePkg[], now: Date, days = 2): PkgMarker[] {
  const today = isoDay(now);
  const last = new Date(now); last.setDate(last.getDate() + days - 1);
  const lastDay = isoDay(last);
  const out: PkgMarker[] = [];
  for (const p of pkgs) {
    if (p.status === "delivered" || p.status === "cancelled") continue;
    const late = /^Late\b/.test(p.when);
    let day = p.status === "out_for_delivery" || late ? today : (p.expected ?? "");
    if (!day) continue;
    if (day < today) day = today;
    if (day > lastDay) continue;
    const end = p.expected_end && p.expected_end !== p.expected ? p.expected_end : "";
    const note = late ? "late" : p.status === "out_for_delivery" ? "out for delivery" : p.status === "delayed" ? "delayed"
      : end ? `by ${new Date(`${end}T12:00`).toLocaleDateString([], { weekday: "short" })}` : "arrives";
    out.push({ id: p.id, label: p.label, day, tone: late || p.status === "delayed" ? "warn" : p.status === "out_for_delivery" ? "glow" : "", note });
  }
  return out.sort((a, b) => a.day.localeCompare(b.day) || a.label.localeCompare(b.label));
}

export type BurnItem = { status: "todo" | "done" | "skipped"; updated_at?: number | null; due?: string };
export type BurnDay = { day: string; left: number | null; dueLeft: number; resolved: number };
export type Burndown = { days: BurnDay[]; total: number; todayIndex: number; movedIndex: number | null; left: number;
  behind: number };

/** Fresh Start as a burndown. `left` is steps still open at the end of each day up to today (done and skipped both
 * resolve a step, on the day they were marked); `dueLeft` is what would be left if every dated step were done on
 * its due date, the line to stay under. The window runs from 14 days back (or the first resolved step, up to 30)
 * to `ahead` days forward; `behind` is how many more are open today than the due line allows. */
export function burndown(items: BurnItem[], now: Date, movedIn = "", ahead = 14): Burndown {
  const today = isoDay(now);
  const resolvedDay = items.map((i) => (i.status !== "todo" && i.updated_at ? isoDay(new Date(i.updated_at * 1000)) : ""));
  const first = resolvedDay.filter(Boolean).sort()[0];
  const start = new Date(now); start.setHours(12, 0, 0, 0); start.setDate(start.getDate() - 14);
  if (first) {
    const f = new Date(`${first}T12:00`);
    const floor = new Date(now); floor.setHours(12, 0, 0, 0); floor.setDate(floor.getDate() - 30);
    if (f < start) start.setTime(Math.max(f.getTime(), floor.getTime()));
  }
  const total = items.length;
  const days: BurnDay[] = [];
  for (let d = new Date(start); days.length < 120; d.setDate(d.getDate() + 1)) {
    const day = isoDay(d);
    const resolvedBy = resolvedDay.filter((r) => r && r <= day).length;
    const dueLeft = total - items.filter((i) => i.due && i.due <= day).length;
    days.push({ day, left: day <= today ? total - resolvedBy : null, dueLeft, resolved: resolvedDay.filter((r) => r === day).length });
    const end = new Date(now); end.setDate(end.getDate() + ahead);
    if (day >= isoDay(end)) break;
  }
  const todayIndex = days.findIndex((d) => d.day === today);
  const mi = movedIn ? days.findIndex((d) => d.day === movedIn) : -1;
  const t = days[todayIndex];
  return { days, total, todayIndex, movedIndex: mi >= 0 ? mi : null, left: t?.left ?? total,
    behind: t ? Math.max(0, (t.left ?? 0) - t.dueLeft) : 0 };
}

/** Keyboard-first: "g" then a letter jumps to a page (Gmail/GitHub style). Values are [tab or section alias, label]. */
export const GO_KEYS: Record<string, [string, string]> = {
  t: ["Today", "Today"], p: ["Fresh start", "Plan"], m: ["Mind map", "Map"], h: ["Home", "Home"], k: ["Tasks", "Tasks"],
  b: ["Basil", "Basil"], e: ["Health", "Health"], c: ["Connections", "Connections"],
  i: ["Inbox", "Inbox"], o: ["Open loops", "Open loops"], f: ["Briefing", "Briefing"], r: ["Roadmap", "Roadmap"],
  y: ["Memory", "Memory"], w: ["Rewind", "Rewind"], u: ["Us", "Us"], s: ["Skills", "Skills"], a: ["Activity", "Activity"],
  g: ["Gym", "Gym"], d: ["Missions", "Mission Control"],
};

/** One key into the "g …" chord. `pendingAt` is when "g" was pressed (null when not waiting); the second key must
 * come within `windowMs`. Returns the new pending state and the page to open, if any. An unknown second key just
 * cancels, so a stray "g" never swallows the next shortcut for long. */
export function goChord(pendingAt: number | null, key: string, nowMs: number, windowMs = 1200): { pendingAt: number | null; target: string | null } {
  const k = key.length === 1 ? key.toLowerCase() : key;
  if (pendingAt !== null && nowMs - pendingAt <= windowMs) {
    return { pendingAt: null, target: GO_KEYS[k]?.[0] ?? null };
  }
  return { pendingAt: k === "g" ? nowMs : null, target: null };
}

/** Command palette recents: newest first, no repeats, capped. Free-text asks and recalled moments aren't kept. */
export function pushRecent(list: string[], id: string, max = 5): string[] {
  if (!id || id === "ask" || id.startsWith("said:") || id.startsWith("suggest:")) return list.slice(0, max);
  return [id, ...list.filter((x) => x !== id)].slice(0, max);
}

/** Palette commands worth offering right now from the house and the clock alone (no model call): lock up when a
 * door is unlocked, lights off late with lights on, goodnight late, the briefing in the morning. */
export function contextCommandIds(o: { hour: number; unlocked: number; lightsOn: number; mode?: string }): string[] {
  const out: string[] = [];
  if (o.unlocked > 0) out.push("lockup");
  if ((o.hour >= 22 || o.hour < 5) && o.lightsOn > 0) out.push("lights:off");
  if (o.hour >= 21 && o.mode !== "night") out.push("protocol:goodnight");
  if (o.hour >= 5 && o.hour < 11) out.push("brief");
  return out;
}

export type PaletteSection = { group: "Recent" | "Suggested" | ""; ids: string[] };

/** What the palette lists. Empty query: Recent (up to 4), then Suggested (up to 3, nothing repeated), then the
 * first few commands. With a query: matches, recent ones first, at most `limit`. Ids that no longer exist (a light
 * that's gone, a lock that's now locked) are dropped. */
export function paletteOrder(all: { id: string; text: string }[], query: string, recent: string[], suggested: string[], limit = 9): PaletteSection[] {
  const have = new Set(all.map((c) => c.id));
  const words = query.toLowerCase().split(/\s+/).filter(Boolean);
  if (words.length) {
    const hit = all.filter((c) => words.every((w) => c.text.toLowerCase().includes(w))).map((c) => c.id);
    const rank = (id: string) => { const i = recent.indexOf(id); return i < 0 ? recent.length : i; };
    return [{ group: "", ids: hit.map((id, i) => [id, i] as const).sort((a, b) => rank(a[0]) - rank(b[0]) || a[1] - b[1]).map(([id]) => id).slice(0, limit) }];
  }
  const rec = recent.filter((id) => have.has(id)).slice(0, 4);
  const sug = suggested.filter((id) => have.has(id) && !rec.includes(id)).filter((id, i, a) => a.indexOf(id) === i).slice(0, 3);
  const used = new Set([...rec, ...sug]);
  const rest = all.map((c) => c.id).filter((id) => !used.has(id)).slice(0, Math.max(0, limit - rec.length - sug.length));
  return [{ group: "Recent", ids: rec }, { group: "Suggested", ids: sug }, { group: "", ids: rest }].filter((s) => s.ids.length) as PaletteSection[];
}

/** Mic level → bar height 0..1. Speech RMS sits around 0.01–0.2, so a square-root curve makes a normal voice
 * fill about half the bar and a whisper still move it; silence (room hiss) stays flat. */
export function levelToBar(rms: number): number {
  if (!Number.isFinite(rms) || rms <= 0.004) return 0;
  return Math.min(1, Math.sqrt(rms) * 2.2);
}

/** A scrolling meter: the newest level enters on the right, keeping `n` bars. */
export function pushLevel(hist: number[], v: number, n = 7): number[] {
  const out = [...hist, v].slice(-n);
  while (out.length < n) out.unshift(0);
  return out;
}

/** Hearing nothing: every bar in the window is near silent (the chat bar then says so). */
export const hearsNothing = (hist: number[]) => hist.length > 0 && hist.every((v) => v < 0.08);

/** "Updated 3 min ago" for a card's data, and whether it's stale enough to tint (over `staleMin` minutes). */
export function freshness(at: number | null, nowMs: number, staleMin = 30): { text: string; stale: boolean } {
  if (!at) return { text: "not loaded yet", stale: true };
  const s = Math.max(0, Math.round((nowMs - at) / 1000));
  const text = s < 45 ? "updated just now" : s < 3600 ? `updated ${Math.max(1, Math.round(s / 60))} min ago`
    : s < 86400 ? `updated ${Math.round(s / 3600)} h ago` : `updated ${Math.round(s / 86400)} d ago`;
  return { text, stale: s > staleMin * 60 };
}

/** Pull to refresh: how far the page has been pulled (with resistance), and whether letting go refreshes. */
export function pullState(startY: number | null, y: number, threshold = 70): { dist: number; ready: boolean } {
  if (startY === null) return { dist: 0, ready: false };
  const raw = Math.max(0, y - startY);
  const dist = Math.min(110, raw * 0.5);
  return { dist, ready: dist >= threshold * 0.5 * 1.4 };
}

export type PhaseItem = { phase: string; status: "todo" | "done" | "skipped"; overdue: boolean; days_left: number | null };
export type PhaseRing = { phase: string; done: number; skipped: number; total: number; open: number; overdue: number;
  pct: number; nextDays: number | null; state: "done" | "late" | "soon" | "open" | "empty"; line: string };

/** One progress ring per Plan phase, in the plan's phase order. Skipped counts toward the ring (it's resolved)
 * but is reported separately. `state` drives the ring colour: late (anything overdue) beats soon (an open step
 * due within 7 days); `line` is the one-line caption under the ring. */
export function phaseRings(phases: string[], items: PhaseItem[]): PhaseRing[] {
  return phases.map((phase) => {
    const mine = items.filter((i) => i.phase === phase);
    const done = mine.filter((i) => i.status === "done").length;
    const skipped = mine.filter((i) => i.status === "skipped").length;
    const todo = mine.filter((i) => i.status === "todo");
    const overdue = todo.filter((i) => i.overdue).length;
    const dues = todo.map((i) => i.days_left).filter((d): d is number => d !== null);
    const nextDays = dues.length ? Math.min(...dues) : null;
    const total = mine.length;
    const pct = total ? (done + skipped) / total : 0;
    const state: PhaseRing["state"] = total === 0 ? "empty" : todo.length === 0 ? "done" : overdue ? "late"
      : nextDays !== null && nextDays <= 7 ? "soon" : "open";
    const line = state === "empty" ? "no steps" : state === "done" ? "all done"
      : state === "late" ? `${overdue} past date`
      : nextDays === null ? `${todo.length} left`
      : `${todo.length} left · next ${nextDays === 0 ? "today" : `in ${nextDays}d`}`;
    return { phase, done, skipped, total, open: todo.length, overdue, pct, nextDays, state, line };
  });
}

export const WALL_BRIEF_S = 600;

/** The briefing the wall display shows: the newest `briefing.ready` from the last 10 minutes, with how many
 * minutes it has left on screen. Null when there isn't one (or it's empty). */
export function wallBriefing(events: BusEvent[], nowSec: number): { text: string; minutesLeft: number } | null {
  let best: BusEvent | null = null;
  for (const ev of events) {
    if (ev.topic !== "briefing.ready" || !String(ev.data?.text ?? "").trim()) continue;
    if (nowSec - ev.ts > WALL_BRIEF_S || ev.ts - nowSec > 60) continue;
    if (!best || ev.ts > best.ts) best = ev;
  }
  if (!best) return null;
  return { text: String(best.data.text).trim(), minutesLeft: Math.max(1, Math.ceil((best.ts + WALL_BRIEF_S - nowSec) / 60)) };
}

/** Minutes as hours for people: 157 -> "2 h 37 m", 60 -> "1 h", 45 -> "45 m". Short form for narrow labels:
 *  "2.6h", "13h", "45m". */
export function hoursLabel(minutes: number, short = false): string {
  const m = Math.max(0, Math.round(minutes));
  if (short) return m >= 60 ? `${(m / 60).toFixed(m % 60 === 0 ? 0 : 1)}h` : `${m}m`;
  if (m < 60) return `${m} m`;
  const h = Math.floor(m / 60);
  const r = m % 60;
  return r ? `${h} h ${String(r).padStart(2, "0")} m` : `${h} h`;
}

/* ------------------------------------------------------------------ HUD 2.0: sentences into tiles
   DESIGN.md "HUD 2.0" (from the Appllama study, hud/research/today/patterns.md): countdowns and counts are tiles,
   the day is a timeline with an icon per event, and color says what kind of thing it is. */

/** The identity hue of a kind of thing: a hue-* class on an icon tile or a data mark, never text. */
export type Hue = "basil" | "sky" | "violet" | "amber" | "rose" | "warn" | "bad" | "gray";

export type GlanceTile = { value: string; unit: string; label: string; sub: string };

const unitWord = (u: string, n: number): string => {
  const w = u.toLowerCase();
  const base = w.startsWith("d") ? "day" : w.startsWith("w") ? "week" : w.startsWith("h") ? "hour" : "min";
  return base === "min" ? "min" : n === 1 ? base : `${base}s`;
};

/** A heads-up sentence as a tile: "Move-in in 3 days (Tue)" -> 3 · days · "Move-in" · "Tue"; "Mail today: 1 piece"
 *  -> 1 · piece · "Mail today"; "New for Acme Coaching: SBA: …" -> "New for Acme Coaching" over "SBA: …".
 *  Anything else is its own label, so nothing is ever lost. */
export function glanceOf(text: string): GlanceTile {
  const t = (text ?? "").trim().replace(/\.$/, "");
  let m = /^(.+?)\s+in\s+(\d+)\s*(days?|hours?|h|min(?:utes?)?|m|weeks?)\b\s*(?:\(([^)]+)\))?$/i.exec(t);
  if (m) return { value: m[2], unit: unitWord(m[3], Number(m[2])), label: m[1], sub: m[4] ?? "" };
  m = /^(.+?):\s*(\d+)\s+([a-z][\w ]{0,20})$/i.exec(t);
  if (m) return { value: m[2], unit: m[3], label: m[1], sub: "" };
  m = /^([^:]{3,40}):\s+(.+)$/.exec(t);
  if (m) return { value: "", unit: "", label: m[1], sub: m[2] };
  // "… tomorrow (Tue Dec 1)": the day goes under the words, so a long title cut short still says when
  m = /^(.+?)\s+(today|tomorrow)(?:\s*\(([^)]+)\))?$/i.exec(t);
  if (m) return { value: "", unit: "", label: m[1], sub: [m[2][0].toUpperCase() + m[2].slice(1), m[3]].filter(Boolean).join(" · ") };
  return { value: "", unit: "", label: t, sub: "" };
}

/** "1 of 4 days in the last 7" -> {done: 1, of: 4}, for a progress ring beside the words; null without one. */
export function ofCount(text: string): { done: number; of: number } | null {
  const m = /(\d+)\s+of\s+(\d+)/.exec(text ?? "");
  if (!m) return null;
  const done = Number(m[1]), of = Number(m[2]);
  return of > 0 && done <= of ? { done, of } : null;
}

const HUE_BY_ICON: Record<string, Hue> = {
  calendar: "sky", send: "sky", cloud: "sky", cloudsun: "sky", rain: "sky", snow: "sky", fog: "sky", storm: "sky",
  wind: "sky", pin: "sky", away: "sky",
  home: "amber", package: "amber", bulb: "amber", thermo: "amber", lock: "amber", unlock: "amber", garage: "amber",
  plug: "amber", bell: "amber",
  health: "rose", gym: "rose", activity: "rose", walk: "rose",
  spark: "violet", memory: "violet", moon: "violet", mindmap: "violet", skills: "violet", focus: "violet",
  speaker: "violet", mic: "violet", wave: "violet",
  target: "basil", tasks: "basil", sun: "basil", shield: "basil",
  bluetooth: "sky", phone: "sky", car: "sky", battery: "amber", music: "violet", mouse: "gray",
};

/** The hue for an icon tile from what the icon stands for; urgent things are amber-warn whatever they are. */
export function hueFor(icon: string, urgent = false): Hue {
  return urgent ? "warn" : HUE_BY_ICON[icon] ?? "gray";
}

/** An icon for a calendar event from its title (the Structured-style day): a flight, training, a call, rest, home
 *  and family, an install or a repair, a doctor; anything else is a calendar mark. */
export function eventIcon(title: string): string {
  const raw = title ?? "";
  const t = raw.toLowerCase();
  if (/\b(flight|fly|flying|airport|boarding)\b/.test(t) || /\b(?:AA|UA|DL|WN|AS|B6|NK|F9|G4)\s?\d{1,4}\b/.test(raw)) return "send";
  if (/\b(gym|lift|lifting|train|training|workout|run|running|basketball|lacrosse|practice|yoga|hike|swim)\b/.test(t)) return "gym";
  if (/\b(call|meeting|zoom|interview|session|sync|standup|1:1|coffee with)\b/.test(t)) return "speaker";
  if (/\b(meditate|meditation|sleep|nap|bed|bedtime)\b/.test(t)) return "moon";
  if (/\b(doctor|dentist|clinic|appointment|therapy|physical|va)\b/.test(t)) return "health";
  if (/\b(install|repair|router|fiber|internet|plumber|electrician|delivery|movers?|move-in|walkthrough|closing)\b/.test(t)) return "plug";
  if (/\b(thanksgiving|christmas|family|dinner|lunch|breakfast|party|birthday|wedding|holiday)\b/.test(t)) return "home";
  return "calendar";
}

/** A "DUE: …" block marks a deadline, not somewhere to be. */
export const isDeadline = (title: string) => /^\s*due\b\s*[:\-–]/i.test(title);

/** A note for the gap between two events (Structured's "a well-deserved break"): back to back, a short squeeze,
 *  or a long free stretch; nothing for an ordinary gap, and no squeeze beside a deadline block. */
export function gapNote(prevEnd: Date, nextStart: Date, deadline = false): { text: string; tone: "warn" | "free" } | null {
  const m = Math.round((nextStart.getTime() - prevEnd.getTime()) / 60000);
  if (m < 20 && deadline) return null;
  if (m <= 0) return { text: "Back to back", tone: "warn" };
  if (m < 20) return { text: `Only ${m} min between`, tone: "warn" };
  if (m >= 120) return { text: `Free for ${hoursLabel(m)}`, tone: "free" };
  return null;
}

export type WeekDay = { iso: string; dow: string; day: number; today: boolean; events: number; dates: string[] };

const isoOf = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;

type Span = { start: string; end?: string; all_day?: boolean };

/** A bare date is that local day; a bare Date() would read it as UTC and land on the evening before. */
const whenOf = (s: string) => new Date(s.length <= 10 ? `${s}T00:00` : s);

/** The first and last day an event covers. An end at midnight (an all-day event's) is not another day. */
export function eventDays(e: Span): { first: string; last: string } {
  const start = whenOf(e.start);
  const end = e.end ? whenOf(e.end).getTime() - 1 : start.getTime();
  return { first: isoOf(start), last: isoOf(new Date(Math.max(start.getTime(), end))) };
}

/** Where "now" sits on a day line: the index of the first timed event still ahead (the list's length when all are
 *  over), or -1 when there's no timed event or one is on right now (it carries its own "Now" chip). */
export function nowSlot(events: { start: string; end: string; all_day?: boolean }[], now: Date): number {
  const timed = events.filter((e) => !e.all_day);
  if (!timed.length || timed.some((e) => new Date(e.start) <= now && now < new Date(e.end))) return -1;
  const next = events.findIndex((e) => !e.all_day && new Date(e.start) > now);
  return next < 0 ? events.length : next;
}

/** Today's line folds two or more finished events away until `open`. `slot` is where the now marker sits. */
export function foldPast<E extends { start: string; end: string; all_day?: boolean }>(all: E[], now: Date, open = false) {
  const left = all.filter((e) => e.all_day || new Date(e.end) > now);
  const n = all.length - left.length;
  const earlier = n > 1 ? n : 0;
  const rows = earlier && !open ? left : all;
  return { earlier, rows, slot: rows !== all && rows.every((e) => e.all_day) ? rows.length : nowSlot(rows, now) };
}

/** The day an event is listed under: today while it is running, else the day it starts. */
export function listedDay(e: Span, now: Date): Date {
  const { first, last } = eventDays(e);
  return first < isoOf(now) && last >= isoOf(now) ? now : whenOf(e.start);
}

/** The week strip under the greeting: today and the next six days, each with how many calendar events run on it
 *  and the key dates that fall on it (a dot each on the strip; the titles when the user taps the day). */
export function weekDays(now: Date, events: Span[], keydates: { date: string; title: string }[], n = 7): WeekDay[] {
  const spans = events.map(eventDays);
  const out: WeekDay[] = [];
  for (let i = 0; i < n; i++) {
    const d = new Date(now.getFullYear(), now.getMonth(), now.getDate() + i);
    const iso = isoOf(d);
    out.push({
      iso, dow: d.toLocaleDateString("en-US", { weekday: "short" }), day: d.getDate(), today: i === 0,
      events: spans.filter((s) => s.first <= iso && iso <= s.last).length,
      dates: keydates.filter((k) => k.date === iso).map((k) => k.title),
    });
  }
  return out;
}

/** Hold Space to talk: every release (or the window losing focus) stops the mic, even before it has opened.
 *  Space on a button or link is left alone: it presses that. */
export function spaceTalk(start: () => void, stop: () => void) {
  let held = false;
  const release = () => { if (held) { held = false; stop(); } };
  return {
    down(e: KeyboardEvent) {
      if (e.code !== "Space" || (e.target as Element | null)?.closest?.("button,a,select,summary")) return;
      e.preventDefault();
      if (!held && !e.repeat) { held = true; start(); }
    },
    up(e: KeyboardEvent) { if (e.code === "Space" && held) { e.preventDefault(); release(); } },
    release,
  };
}

/** An online voice sends the words to its maker's servers, so it is used only when the user picked it. */
export function defaultVoice<V extends { name: string; localService: boolean }>(voices: V[], saved: string | null): V | null {
  return voices.find((v) => v.name === saved) ?? voices.find((v) => v.localService) ?? null;
}
