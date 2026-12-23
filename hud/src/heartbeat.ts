// A station tablet checks in every few minutes with its battery level and charging state (Battery Status API
// where the browser has it), so Systems can list each station and Basil can say when one is dying or offline.

export const HEARTBEAT_MS = 4 * 60_000;

type BatteryLike = { level: number; charging: boolean };
type NavLike = { getBattery?: () => Promise<BatteryLike> };

/** This page's own build id: its entry script's file name ("index-Byaeu8tJ.js"), matching basil/hudbuild.py.
 * "" in dev (no hashed bundle), which never triggers a reload. */
export function ownBuild(scripts: Iterable<{ src: string; type?: string }>): string {
  for (const s of scripts) {
    const m = /\/assets\/(index-[^/?#]+\.js)(?:[?#].*)?$/.exec(s.src || "");
    if (m && (s.type ?? "module") === "module") return m[1];
  }
  return "";
}

/** Reload for a new build only when it's safe: a newer build exists, the tablet sits on Ambient, and nothing's
 * going on (no voice, no confirmation waiting). */
export function shouldReload(mine: string, server: string, onAmbient: boolean, busy: boolean): boolean {
  return !!mine && !!server && mine !== server && onAmbient && !busy;
}

/** At most one reload a minute: a kept page that is a build behind can't loop. */
export function mayReload(now = Date.now()): boolean {
  try {
    if (now - Number(sessionStorage.getItem("basil.buildReload") ?? 0) < 60_000) return false;
    sessionStorage.setItem("basil.buildReload", String(now));
  } catch { /* private mode: reload anyway */ }
  return true;
}

// Any other tab (a laptop, a phone) asks /api/build this often, and when it's shown or focused again.
export const BUILD_CHECK_MS = 5 * 60_000;

/** A tab that isn't a station reloads into a new build when the user can't be cut off: it's hidden, or it was
 * just shown again (before they touch it), or it sits on Ambient; never while talking or with a confirmation open.
 * Before 0.1.5 only stations checked, so a plain tab ran the old HUD until it was refreshed by hand. */
export function tabShouldReload(mine: string, server: string, s: { hidden: boolean; shown: boolean; onAmbient: boolean; busy: boolean }): boolean {
  return shouldReload(mine, server, s.hidden || s.shown || s.onAmbient, s.busy);
}

/** The heartbeat body for this station; battery fields are left out when the browser can't tell. */
export async function heartbeatBody(station: string, nav: NavLike): Promise<{ station: string; battery?: number; charging?: boolean }> {
  const body: { station: string; battery?: number; charging?: boolean } = { station };
  try {
    const b = await nav.getBattery?.();
    if (b && Number.isFinite(b.level)) {
      body.battery = Math.round(b.level * 100) / 100;
      body.charging = !!b.charging;
    }
  } catch { /* not allowed here (iOS, insecure origin): heartbeat without battery */ }
  return body;
}
