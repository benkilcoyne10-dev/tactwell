import { useCallback, useEffect, useState } from "react";
import { api } from "../api";
import { FIRST_SCREEN_FEEDS } from "../nearview";

/** Stale-while-revalidate: show the last good response instantly (tab switches, app reopen), then
 * refresh in the background. Every path is cached in memory; a small allowlist also survives reloads in
 * localStorage, so the phone opens on real data instead of empty cards. */
const memory = new Map<string, unknown>();
// Today's first screen (FIRST_SCREEN_FEEDS) plus a few small ones, so the phone opens on real data at once.
const PERSIST = new Set<string>([...FIRST_SCREEN_FEEDS, "/api/habits", "/api/fresh-start", "/api/mind", "/api/guest", "/api/handled", "/api/handled/own"]);
const KEY = (path: string) => `basil.swr:${path}`;
const MAX_BYTES = 150_000;

function cached<T>(path: string): T | null {
  if (memory.has(path)) return memory.get(path) as T;
  if (!PERSIST.has(path)) return null;
  try {
    const raw = localStorage.getItem(KEY(path));
    if (!raw) return null;
    const value = JSON.parse(raw) as T;
    memory.set(path, value);
    return value;
  } catch {
    return null;
  }
}

function remember(path: string, value: unknown): void {
  memory.set(path, value);
  if (!PERSIST.has(path)) return;
  try {
    const raw = JSON.stringify(value);
    if (raw.length <= MAX_BYTES) localStorage.setItem(KEY(path), raw);
  } catch {
    /* private mode or storage full: the memory cache still works */
  }
}

// One request per path at a time: when a bus event bumps every card at once, cards that read the
// same path share the fetch instead of each making their own.
const inflight = new Map<string, { p: Promise<{ value: unknown; raw: string }>; sent: boolean; next?: Promise<{ value: unknown; raw: string }> }>();
const lastRaw = new Map<string, string>();
// When each path last came back from Basil (ms), for the "updated 2 min ago" stamps. Persisted paths keep it
// across reloads, so a phone opening on cached data says how old that data is.
const fetchedAt = new Map<string, number>();
const AT_KEY = (path: string) => `basil.swr.at:${path}`;
function cachedAt(path: string): number | null {
  if (fetchedAt.has(path)) return fetchedAt.get(path)!;
  if (!PERSIST.has(path)) return null;
  try { const v = Number(localStorage.getItem(AT_KEY(path))); return v > 0 ? v : null; } catch { return null; }
}
function stamp(path: string, at: number): void {
  fetchedAt.set(path, at);
  if (PERSIST.has(path)) { try { localStorage.setItem(AT_KEY(path), String(at)); } catch { /* private mode */ } }
}
/** Pull to refresh (and anything else) fires this; every card on screen reloads its data. */
export const REFRESH_EVENT = "basil:refresh";

function fetchShared(path: string): Promise<{ value: unknown; raw: string }> {
  const open = inflight.get(path);
  if (open) {
    if (!open.sent) return open.p;
    // asked after the request left, so its answer may predate the change: one more fetch follows it
    return (open.next ??= open.p.catch(() => {}).then(() => fetchShared(path)));
  }
  // sent a microtask later, so cards asking in the same tick share it without a follow-up
  const job = { sent: false } as NonNullable<ReturnType<typeof inflight.get>>;
  job.p = Promise.resolve()
    .then(() => { job.sent = true; return api<unknown>(path); })
    .then((value) => ({ value, raw: JSON.stringify(value) }))
    .finally(() => inflight.delete(path));
  inflight.set(path, job);
  return job.p;
}

const hidden = () => typeof document !== "undefined" && document.visibilityState === "hidden";

/** GET a path, reloading whenever `version` changes (bus events) or on demand. Polling pauses while
 * the page is hidden and catches up when it's visible again; an unchanged response doesn't re-render. */
export function useData<T>(path: string, version: number, poll = 0) {
  const [data, setData] = useState<T | null>(() => cached<T>(path));
  const [error, setError] = useState("");
  const [updatedAt, setUpdatedAt] = useState<number | null>(() => cachedAt(path));
  const reload = useCallback(async () => {
    try {
      const { value, raw } = await fetchShared(path);
      if (lastRaw.get(path) !== raw || !memory.has(path)) {
        lastRaw.set(path, raw);
        remember(path, value);
      }
      if (!fetchedAt.has(path) || Date.now() - fetchedAt.get(path)! > 1000) stamp(path, Date.now());
      // the cache holds one object per path, so identical data keeps its identity and React skips the render
      setData(memory.get(path) as T);
      setUpdatedAt(fetchedAt.get(path) ?? null);
      setError("");
    } catch (e) {
      setError((e as Error).message);
    }
  }, [path]);
  useEffect(() => {
    void reload();
  }, [reload, version]);
  useEffect(() => {
    const onRefresh = () => void reload();
    window.addEventListener(REFRESH_EVENT, onRefresh);
    return () => window.removeEventListener(REFRESH_EVENT, onRefresh);
  }, [reload]);
  useEffect(() => {
    if (!poll) return;
    const id = window.setInterval(() => { if (!hidden()) void reload(); }, poll);
    const onVisible = () => { if (!hidden()) void reload(); };
    document.addEventListener("visibilitychange", onVisible);
    return () => { window.clearInterval(id); document.removeEventListener("visibilitychange", onVisible); };
  }, [poll, reload]);
  return { data, error, reload, updatedAt };
}

export function useAction() {
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const run = useCallback(async <T,>(fn: () => Promise<T>): Promise<T | undefined> => {
    setBusy(true);
    setError("");
    try {
      return await fn();
    } catch (e) {
      setError((e as Error).message);
      return undefined;
    } finally {
      setBusy(false);
    }
  }, []);
  return { run, error, busy, setError };
}
