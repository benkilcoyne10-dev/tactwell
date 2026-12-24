import OfflineBanner from "./components/OfflineBanner";
import UpdateBanner from "./components/UpdateBanner";
import { focusConfirm } from "./components/Confirmations";
import { lazy, Suspense, useEffect, useMemo, useRef, useState } from "react";
import { transit } from "./motion";
import { STATION, useBasil, type Basil } from "./useBasil";
import Console from "./components/Console";
import Confirmations from "./components/Confirmations";
import ReplyNews from "./components/ReplyNews";
import SinceLeft from "./components/SinceLeft";
import { WIDE_QUERY, sidePage, wideColumns } from "./wide";

// Today is its own file, asked for at once: the shell paints first and Today lands with the first answer.
const todayCode = import("./components/Today");
const Today = lazy(() => todayCode);
// Everything but Today and the chat loads on first visit: a smaller first paint on the phone.
const HomePage = lazy(() => import("./components/HomePage"));
const Tasks = lazy(() => import("./components/Tasks"));
const BodyPage = lazy(() => import("./components/BodyPage"));
const Mcp = lazy(() => import("./components/Mcp"));
const MindMap = lazy(() => import("./components/MindMap"));
const FreshStart = lazy(() => import("./components/FreshStart"));
const BasilPage = lazy(() => import("./components/BasilPage"));
const MissionControl = lazy(() => import("./components/MissionControl"));
const Ambient = lazy(() => import("./components/Ambient"));
const SpokenLayer = lazy(() => import("./components/SpokenLayer"));
const Glance = lazy(() => import("./components/Glance"));
const RoomMode = lazy(() => import("./components/RoomMode"));
const Debrief = lazy(() => import("./components/Debrief"));
const CommandPalette = lazy(() => import("./components/CommandPalette")); // Ctrl+K: mounted just after first paint
import Toasts from "./components/Toasts";
import GuestCurtain, { GuestButton } from "./components/GuestCurtain";
const MissionChip = lazy(() => import("./components/MissionModes").then((m) => ({ default: m.MissionChip })));
import { openBrainDump } from "./braindump";
import Boot from "./components/Boot";
const NamePrompt = lazy(() => import("./components/NamePrompt")); // first run only
const TokenGate = lazy(() => import("./components/TokenGate")); // a phone with no sign-in only
import Icon from "./components/Icon";
import NotificationDrawer from "./components/NotificationDrawer";
import Avatar from "./components/Avatar";
import TactwellMark from "./components/TactwellMark";
const FirstRun = lazy(() => import("./components/FirstRun"));
import { CHAT_LABEL, PUBLIC_NAME } from "./brand";
import { useData } from "./components/useData";
import { type PacksState } from "./packs";
import { visibleTabs } from "./packtabs";
import { openSection } from "./components/Sections";
import { briefingToPlay, goChord, onBasilsPc, queueBriefing, roomFromUrl, wantsCapture } from "./lib";
import { driftMinutes, startDrift } from "./drift";
import { wallRemainingMs, wallScreen, wallThrow, type WallScreen } from "./wall";
import { BUILD_CHECK_MS, HEARTBEAT_MS, heartbeatBody, mayReload, ownBuild, shouldReload, tabShouldReload } from "./heartbeat";
import { api, post, signInNeeded } from "./api";
import { useDaylight } from "./useDaylight";
import { setSoundContext } from "./sounds";
import { useAppBadge } from "./useAppBadge";
import { navStep, sameView, viewIn, withView, type View } from "./phoneNav";
import { usePhoneTyping } from "./usePhoneTyping";
// rarely on screen: loaded after first paint so the entry bundle stays inside its budget
// only attaches touch listeners, so it can arrive after the first paint (keeps the entry inside its budget)
const TwoMinuteTimer = lazy(() => import("./components/TwoMinute"));
const PullToRefresh = lazy(() => import("./components/PullToRefresh"));
const PinMenu = lazy(() => import("./components/Pins"));
const KeyboardHelp = lazy(() => import("./components/KeyboardHelp"));
const BrainDump = lazy(() => import("./components/BrainDump"));
const MilestoneMoment = lazy(() => import("./components/MilestoneMoment"));
import InstallButton from "./components/InstallButton";
import TalkButton from "./components/TalkButton";
import { startTalk, useTalk, type Talk } from "./useTalk";
const TalkSheet = lazy(() => import("./components/TalkSheet"));
// the phone's own first screen: asked for together with Today, so one round trip draws it
if (typeof matchMedia === "function" && !matchMedia("(min-width: 1024px)").matches) void import("./components/PhoneHome");

// Core tabs are always in view; the rest live under "More" (sidebar) and the command palette.
const TABS = [
  { key: "Today", label: "Today", icon: "sun", hint: "Your day at a glance", core: true },
  { key: "Fresh start", label: "Plan", icon: "walk", hint: "One step at a time", core: true },
  { key: "Mind map", label: "Map", icon: "mindmap", hint: "How your life fits together", core: true },
  { key: "Home", label: "Home", icon: "home", hint: "The house", core: true },
  { key: "Tasks", label: "Tasks", icon: "tasks", hint: "Waiting on you, promises", core: true },
  { key: "Missions", label: "Projects", icon: "target", hint: "Each project, its pace and next move", core: false },
  { key: "Basil", label: CHAT_LABEL, icon: "spark", hint: "Memory, activity, skills, systems", core: false },
  { key: "Health", label: "Wellness", icon: "health", hint: "Sleep, food, workouts", core: false },
  { key: "Connections", label: "Settings", icon: "plug", hint: "Phone, going live, tools", core: false },
] as const;
type Tab = (typeof TABS)[number]["key"];
// Pages that became sections: old saved tabs and palette entries land on the right view.
const ALIASES: Record<string, [Tab, string, string]> = {
  Memory: ["Basil", "memory", "memory"],
  Activity: ["Basil", "activity", "activity"],
  Skills: ["Basil", "skills", "skills"],
  Gym: ["Health", "gym", "gym"],
  Vision: ["Home", "cameras", "vision"],
  Inbox: ["Tasks", "inbox", "send"],
  Rewind: ["Basil", "rewind", "calendar"],
  Us: ["Basil", "us", "spark"],
  Roadmap: ["Basil", "roadmap", "tasks"],
  "Open loops": ["Tasks", "board", "tasks"],
  Briefing: ["Tasks", "briefing", "sun"],
  Systems: ["Basil", "systems", "spark"],
  Upkeep: ["Home", "upkeep", "home"],
  Facts: ["Home", "facts", "home"],
};
const PALETTE_TABS = [...TABS, ...Object.entries(ALIASES).map(([key, [, , icon]]) => ({ key, icon }))];
// HUD 2.0: each page's identity hue for its icon tile in the More sheet and the sidebar (DESIGN.md "HUD 2.0")
const TAB_HUE: Record<string, string> = {
  Today: "hue-basil", "Fresh start": "hue-basil", "Mind map": "hue-violet", Home: "hue-amber", Tasks: "hue-sky",
  Missions: "hue-rose", Basil: "hue-violet", Health: "hue-rose", Connections: "hue-gray",
};
// the phone's floating tab bar: two places on each side of the talk button, all under the thumb
const BAR: readonly (readonly [string, string, string])[] = [["Today", "sun", "Today"], ["Chat", "chat", "Chat"],
  ["Fresh start", "walk", "Plan"], ["More", "more", "More"]];
const HAS_VT = typeof document !== "undefined" && "startViewTransition" in document;
const CORE = TABS.filter((t) => t.core).map((t) => t.key);
const TAB_KEY = "basil.tab";

/** "claude-fable-5-2" -> "Fable 5.2" */
export function prettyModel(id?: string): string {
  if (!id) return "…";
  const m = id.match(/^claude-([a-z]+)-(\d+)(?:-(\d+))?/);
  if (!m) return id;
  return `${m[1][0].toUpperCase()}${m[1].slice(1)} ${m[2]}${m[3] ? `.${m[3]}` : ""}`;
}

export default function App() {
  const basil = useBasil();
  useDaylight(); // the accent warms through the day from the real sunrise and sunset (off per screen in Systems)
  // someone touched the HUD on Basil's own PC: The user's at the desk, so he's home (a welcome-home surprise may be set)
  useEffect(() => {
    if (!onBasilsPc()) return;
    let last = 0;
    const here = () => {
      const now = Date.now();
      if (now - last < 10 * 60_000) return;
      last = now;
      void post("/api/welcome/here", {}).catch(() => undefined);
    };
    window.addEventListener("pointerdown", here);
    window.addEventListener("keydown", here);
    return () => { window.removeEventListener("pointerdown", here); window.removeEventListener("keydown", here); };
  }, []);
  useAppBadge(basil.version); // the installed app's icon: how many things need the user
  const quietNow = !!basil.state?.quiet_hours?.now;
  const [tab, setTabState] = useState<Tab>(() => {
    try {
      // a tapped notification opens /?tab=Inbox (or Today, Open loops…): that wins over the last tab
      const asked = new URLSearchParams(location.search).get("tab");
      if (asked && (ALIASES[asked] || TABS.some((t) => t.key === asked))) localStorage.setItem(TAB_KEY, asked);
      const saved = localStorage.getItem(TAB_KEY) ?? "";
      if (ALIASES[saved]) {
        localStorage.setItem(`basil.section.${ALIASES[saved][0]}`, ALIASES[saved][1]);
        localStorage.setItem(TAB_KEY, ALIASES[saved][0]);
      }
      return (ALIASES[saved]?.[0] ?? TABS.find((t) => t.key === saved)?.key ?? "Today") as Tab;
    } catch {
      return "Today";
    }
  });
  // a station (?station=upstairs) is a wall tablet: it opens on the ambient display and behaves as a kiosk
  const [ambient, setAmbient] = useState(() => new URLSearchParams(location.search).has("ambient") || !!STATION);
  // UI sounds stay silent in quiet hours, and on a wall display at night
  useEffect(() => setSoundContext({ quiet: quietNow, wall: ambient || !!STATION }), [quietNow, ambient]);
  // the home-screen "Now" shortcut (?glance): a one-second look, no boot splash
  const [glance, setGlance] = useState(() => new URLSearchParams(location.search).has("glance") && !STATION);
  // an NFC sticker (?room=gym): open as that room's control panel, no boot splash
  const [room, setRoom] = useState(() => roomFromUrl(location.search));
  const [mobileChat, setMobileChat] = useState(false); // phones open on Today; the leaf tab is the chat
  const [chatOpen, setChatOpenState] = useState(() => {
    // a station (the wall tablet) starts with the chat folded away: the page gets the room, the leaf opens it
    try { const v = localStorage.getItem("basil.chat"); return v === null ? !STATION : v !== "closed"; } catch { return !STATION; }
  });
  const setChatOpen = (open: boolean) => {
    setChatOpenState(open);
    try { localStorage.setItem("basil.chat", open ? "open" : "closed"); } catch { /* private mode */ }
  };
  // the big curved monitor: a window over WIDE_MIN px gets a side column (follows the window, no setting)
  const [wide, setWide] = useState(() => typeof matchMedia === "function" && matchMedia(WIDE_QUERY).matches);
  useEffect(() => {
    const m = matchMedia(WIDE_QUERY), f = () => setWide(m.matches);
    m.addEventListener("change", f);
    return () => m.removeEventListener("change", f);
  }, []);
  const [moreOpen, setMoreOpen] = useState(false);
  const [keysOpen, setKeysOpen] = useState(false); // the "?" shortcuts sheet
  const [dumpAsked, setDumpAsked] = useState(false), dumpText = useRef(""); // the brain dump's code loads on the first ask
  useEffect(() => {
    const on = (e: Event) => { dumpText.current ||= String((e as CustomEvent).detail ?? ""); setDumpAsked(true); };
    window.addEventListener("basil:braindump", on);
    return () => window.removeEventListener("basil:braindump", on);
  }, []);
  const headerRef = useRef<HTMLElement | null>(null);
  const setTab = (target: string) => {
    const alias = ALIASES[target];
    if (alias) openSection(alias[0], alias[1]);
    const t = (alias?.[0] ?? target) as Tab;
    // shared axis: a page further down the list comes in from the right, an earlier one from the left
    const at = (k: Tab) => TABS.findIndex((x) => x.key === k);
    const root = document.documentElement;
    root.dataset.vt = at(t) < at(tab) ? "back" : "";
    // opened from a tile: the page grows out of it instead of gliding in from the side
    const tile = (window.event?.target as Element | null)?.closest?.(".deck-card")?.getBoundingClientRect();
    // going back to where the tile was: the page shrinks into its place
    if (t === root.dataset.home) root.dataset.vt = "shrink";
    root.dataset.home = tile ? tab : "";
    if (tile) {
      root.dataset.vt = "grow";
      root.style.setProperty("--vt-at", `${tile.x + tile.width / 2}px ${tile.y + tile.height / 2}px`);
    }
    const apply = () => {
      setTabState(t);
      try { localStorage.setItem(TAB_KEY, t); } catch { /* private mode */ }
    };
    // Native View Transitions (Chrome/Edge 111+, Safari 18+, Firefox 144+): the page glides, the chrome stays put.
    transit(apply, true);
  };
  const s = basil.state;
  const waiting = s?.task_counts?.waiting_on_you ?? 0;
  const current = TABS.find((t) => t.key === tab)!;
  // first-run packs: a pack that wasn't picked adds nothing to the screen (nothing is hidden before a pick)
  const hiddenTabs = useData<PacksState>("/api/packs", basil.version, 5 * 60000).data?.hidden_tabs;
  const tabs = visibleTabs(TABS, hiddenTabs);
  useEffect(() => { if (hiddenTabs?.includes(tab)) setTabState("Today"); }, [hiddenTabs, tab]);
  // in the truck ("Basil, I'm driving"): a chip in the header while Basil keeps it short; tap to end it
  const driving = useData<{ active: boolean }>("/api/driving", basil.version, 60000);
  // in public ("Basil, discreet mode"): the phone answers in text only until this chip is tapped or the user says so
  const discreet = useData<{ active: boolean }>("/api/discreet", basil.version, 60000);

  // "Basil, show me the plan": useBasil passes on a navigate meant for this screen only
  const setTabRef = useRef(setTab);
  setTabRef.current = setTab;
  useEffect(() => {
    const go = (e: Event) => {
      const target = String((e as CustomEvent).detail || "");
      if (!ALIASES[target] && !TABS.some((t) => t.key === target)) return;
      setTabRef.current(target);
      setMobileChat(false);
      setMoreOpen(false);
    };
    window.addEventListener("basil:navigate", go);
    return () => window.removeEventListener("basil:navigate", go);
  }, []);

  // Notification taps: strip ?tab= once used, and follow the service worker when Basil is already open.
  useEffect(() => {
    const params = new URLSearchParams(location.search);
    // Android share sheet ("Share → Basil") and the "Talk to Basil" home-screen shortcut land here.
    const share = { title: params.get("share_title") ?? "", text: params.get("share_text") ?? "", url: params.get("share_url") ?? "",
      images: (params.get("share_images") ?? "").split(",").filter((p) => p.startsWith("/shared/")), note: params.get("share_note") ?? "" };
    const anyShare = !!(share.title || share.text || share.url || share.images.length || share.note);
    if (anyShare || params.has("chat")) {
      setMobileChat(true);
      setChatOpen(true);
      if (anyShare) {
        setTimeout(() => window.dispatchEvent(new CustomEvent("basil:share", { detail: share })), 300);
      }
    }
    queueBriefing(briefingToPlay(location.search)); // the morning push's Play button
    // the home-screen "Capture" tile (?capture): straight into the brain dump, nothing else in the way
    if (wantsCapture(location.search)) { setGlance(false); setAmbient(false); setTimeout(() => openBrainDump(), 300); }
    if (params.has("talk")) { setGlance(false); setAmbient(false); setTimeout(startTalk, 400); }
    // a "Confirm?" push: straight to the confirm sheet for that request
    const confirmId = params.get("confirm");
    if (confirmId) { setGlance(false); setAmbient(false); setMobileChat(false); setTimeout(() => focusConfirm(confirmId), 300); }
    const used = ["tab", "chat", "share_title", "share_text", "share_url", "share_images", "share_note", "play", "glance", "confirm", "talk", "capture"].filter((k) => params.has(k));
    if (used.length) {
      used.forEach((k) => params.delete(k));
      history.replaceState(history.state, "", location.pathname + (params.toString() ? `?${params}` : "") + location.hash);
    }
    // a quick action that starts a message opens the chat (full screen on phones) so the user can finish it
    const openChat = () => { setMobileChat(true); setChatOpen(true); };
    window.addEventListener("basil:prefill", openChat);
    // a source chip under a chat answer ("Calendar", "Memory") opens the page that data lives on
    const openTab = (e: Event) => {
      const asked = String((e as CustomEvent).detail ?? "");
      if (TABS.some((t) => t.key === asked)) { setTab(asked as Tab); setMobileChat(false); setAmbient(false); }
    };
    window.addEventListener("basil:tab", openTab);
    const follow = (url: string) => {
      const target = new URL(url, location.origin), q = target.searchParams;
      const asked = q.get("tab");
      if (asked && (ALIASES[asked] || TABS.some((t) => t.key === asked))) { setTab(asked); setMobileChat(false); setAmbient(false); }
      if (wantsCapture(target.search)) { setGlance(false); setAmbient(false); openBrainDump(); }
      if (q.has("talk")) { setGlance(false); setAmbient(false); startTalk(); }
      if (q.has("chat")) { setGlance(false); setAmbient(false); openChat(); }
      queueBriefing(briefingToPlay(target.search));
      const cid = q.get("confirm");
      if (cid) { setGlance(false); setAmbient(false); setMobileChat(false); focusConfirm(cid); }
    };
    // a home-screen shortcut pressed while the app is open: Chrome brings the app forward and hands the address here
    let first = true; // the launch that opened this page was already read from its own address above
    const opened = performance.getEntriesByType("navigation")[0]?.name;
    (window as { launchQueue?: { setConsumer: (f: (p: { targetURL?: string }) => void) => void } }).launchQueue
      ?.setConsumer((p) => { if (p.targetURL && !(first && p.targetURL === opened)) follow(p.targetURL); first = false; });
    const sw = navigator.serviceWorker;
    if (!sw) return () => { window.removeEventListener("basil:prefill", openChat); window.removeEventListener("basil:tab", openTab); };
    const onMessage = (e: MessageEvent) => {
      if (e.data?.type === "basil:open") follow(String(e.data.url ?? "/"));
    };
    sw.addEventListener("message", onMessage);
    return () => { sw.removeEventListener("message", onMessage); window.removeEventListener("basil:prefill", openChat); window.removeEventListener("basil:tab", openTab); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Android Back (Tactwell phone round): every page or chat the user opens is one history entry, so Back goes to the
  // view and selection before it instead of out of the app. Seeded after the URL tidy above, which keeps the state.
  const viewRef = useRef<View>({ tab, chat: mobileChat });
  const poppedRef = useRef<View | null>(null);
  const talkRef = useRef<Talk | null>(null), talkEntry = useRef(false);
  useEffect(() => {
    try { history.replaceState(withView(history.state, viewRef.current), ""); } catch { /* sandboxed frame */ }
    const onPop = (e: PopStateEvent) => {
      const v = viewIn(e.state);
      if (!v || !TABS.some((t) => t.key === v.tab)) return; // not an entry of ours: Back does what it always did
      setMoreOpen(false);
      talkEntry.current = false;
      if (talkRef.current?.open) talkRef.current.close();
      if (sameView(v, viewRef.current)) return;
      poppedRef.current = v;
      // straight to the view, no page glide: a transition would land the tab after the chat and push a stray entry
      setTabState(v.tab as Tab);
      try { localStorage.setItem(TAB_KEY, v.tab); } catch { /* private mode */ }
      setMobileChat(v.chat);
    };
    window.addEventListener("popstate", onPop);
    return () => window.removeEventListener("popstate", onPop);
  }, []);
  useEffect(() => {
    const next: View = { tab, chat: mobileChat };
    if (sameView(viewRef.current, next)) return;
    const step = navStep(viewRef.current, next, poppedRef.current, !!STATION);
    viewRef.current = next;
    poppedRef.current = null; // Back's target is reached (or the user moved on): either way it's spent
    if (step === "push") {
      try { history.pushState(withView(null, next), "", location.pathname + location.search + location.hash); } catch { /* sandboxed frame */ }
    }
  }, [tab, mobileChat]);
  const [signIn, setSignIn] = useState(signInNeeded);
  useEffect(() => { // a refused token was dropped: ask again
    const ask = () => setSignIn(true);
    addEventListener("basil:signin", ask);
    return () => removeEventListener("basil:signin", ask);
  }, []);
  // the on-screen keyboard is up: the floating tab bar steps aside so the composer sits right above the keys
  const typing = usePhoneTyping();
  // the phone's talk button. Something to approve closes the talk screen, so the question is never behind it.
  const talk = useTalk(basil);
  const pendingN = basil.state?.pending?.length ?? 0;
  useEffect(() => { if (pendingN) talk.close(); }, [pendingN]); // eslint-disable-line react-hooks/exhaustive-deps
  // Back closes the talk screen: it gets a history entry of its own, taken away again when it closes any other way
  talkRef.current = talk;
  useEffect(() => {
    if (!talk.open || STATION) return;
    try { history.pushState(withView(null, viewRef.current), ""); } catch { return; }
    talkEntry.current = true;
    return () => { if (talkEntry.current) { talkEntry.current = false; history.back(); } };
  }, [talk.open]);

  useEffect(() => {
    let pendingAt: number | null = null; // waiting for the second key of "g …"
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setAmbient(false);
      // Keyboard-first: 1-5 jump to the core tabs, "g" + letter to any page, "/" the command palette,
      // "?" the cheat sheet. Never while typing.
      const el = e.target as HTMLElement | null;
      if (e.ctrlKey || e.metaKey || e.altKey || el?.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(el?.tagName ?? "")) return;
      const chord = goChord(pendingAt, e.key, Date.now());
      const waited = pendingAt !== null;
      pendingAt = chord.pendingAt;
      if (chord.target) { e.preventDefault(); setTab(chord.target); setMobileChat(false); setAmbient(false); return; }
      if (waited || chord.pendingAt !== null) return; // "g" itself, or the key that ended a chord
      const n = Number(e.key);
      if (n >= 1 && n <= CORE.length) { e.preventDefault(); setTab(CORE[n - 1] as Tab); }
      else if (e.key === "/") { e.preventDefault(); window.dispatchEvent(new Event("basil:palette")); }
      else if (e.key === "?") { e.preventDefault(); setKeysOpen((o) => !o); }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  // Kiosk (?kiosk) or a station: keep the screen awake and drift home to Ambient after a few quiet minutes
  // (?drift=N minutes per station, 0 = never). Voice and an open confirmation hold the page (src/drift.ts).
  const kiosk = useMemo(() => new URLSearchParams(location.search).has("kiosk") || !!STATION, []);
  const driftMs = useMemo(() => driftMinutes(location.search) * 60_000, []);
  const drift = useRef<{ poke: () => void } | null>(null);
  const holding = useRef({ ambient, busy: false });
  const [screen, setScreen] = useState<WallScreen>({ asleep: false, brightness: 100 });
  const screenRef = useRef<WallScreen>(screen);
  const wakeLock = useRef<{ release: () => Promise<void> } | null>(null);
  const regrab = useRef<() => void>(() => {});
  holding.current = {
    ambient,
    busy: basil.busy || basil.speaking || basil.listening || (basil.state?.pending?.length ?? 0) > 0,
  };
  useEffect(() => {
    if (!kiosk) return;
    const nav = navigator as Navigator & { wakeLock?: { request: (t: "screen") => Promise<{ release: () => Promise<void> }> } };
    const grab = () => {
      if (screenRef.current.asleep) return; // asleep on the user's word: let the tablet's own timeout switch it off
      nav.wakeLock?.request("screen").then((l) => { wakeLock.current = l; }).catch(() => {});
    };
    regrab.current = grab;
    grab();
    const onVisible = () => { if (document.visibilityState === "visible") grab(); };
    const watch = driftMs > 0 ? startDrift({
      idleMs: driftMs, now: () => Date.now(),
      every: (fn, ms) => window.setInterval(fn, ms), stop: (id) => window.clearInterval(id as number),
      busy: () => holding.current.busy, home: () => holding.current.ambient, goHome: () => setAmbient(true),
    }) : null;
    drift.current = watch;
    const poke = () => watch?.poke();
    document.addEventListener("visibilitychange", onVisible);
    const inputs = ["pointerdown", "touchstart", "keydown", "wheel"];
    inputs.forEach((e) => window.addEventListener(e, poke, { passive: true }));
    return () => {
      watch?.dispose();
      drift.current = null;
      document.removeEventListener("visibilitychange", onVisible);
      inputs.forEach((e) => window.removeEventListener(e, poke));
      void wakeLock.current?.release().catch(() => {});
      wakeLock.current = null;
      regrab.current = () => {};
    };
  }, [kiosk, driftMs]);
  // "Basil, put the wall to sleep" / "wake the wall" / "wall to 40%": stations only (useBasil). Sleep is a black
  // screen with the wake lock released; a tap wakes this one tablet. Brightness is a dimming filter.
  useEffect(() => {
    if (!STATION) return;
    const onScreen = (e: Event) => {
      const s = wallScreen((e as CustomEvent).detail);
      if (!s) return;
      setScreen(s);
      screenRef.current = s;
      if (s.asleep) { void wakeLock.current?.release().catch(() => {}); wakeLock.current = null; }
      else { setAmbient(true); regrab.current(); }
    };
    window.addEventListener("basil:wallscreen", onScreen);
    return () => window.removeEventListener("basil:wallscreen", onScreen);
  }, []);
  // "Basil, put the plan on the wall": a station shows that page, then drifts home to Ambient when the time is up
  // (or at once on "take it off the wall"). Only stations get these events (useBasil).
  useEffect(() => {
    if (!STATION) return;
    let home: number | undefined;
    const onWall = (e: Event) => {
      window.clearTimeout(home);
      const w = wallThrow((e as CustomEvent).detail, Date.now());
      if (!w) { setAmbient(true); return; }
      setTabRef.current(w.tab);
      setMobileChat(false);
      setMoreOpen(false);
      setAmbient(false);
      drift.current?.poke(); // the idle drift must not cut a throw short
      home = window.setTimeout(() => setAmbient(true), wallRemainingMs(w, Date.now()));
    };
    window.addEventListener("basil:wall", onWall);
    return () => { window.removeEventListener("basil:wall", onWall); window.clearTimeout(home); };
  }, []);
  // A station checks in every few minutes with its battery, so Systems lists it and Basil can say if it's dying.
  // The reply carries the server's HUD build: once it differs from ours, reload the next time the wall is idle
  // on Ambient (never mid-conversation or with a confirmation open), so a tablet never runs last month's HUD.
  const serverBuild = useRef("");
  const mine = useMemo(() => ownBuild(Array.from(document.scripts)), []);
  const reloadIfIdle = () => {
    if (shouldReload(mine, serverBuild.current, holding.current.ambient, holding.current.busy)) location.reload();
  };
  useEffect(() => {
    if (!STATION) return;
    const beat = () => {
      void heartbeatBody(STATION, navigator as Navigator & Parameters<typeof heartbeatBody>[1])
        .then((body) => post<{ build?: string }>("/api/stations/heartbeat", body))
        .then((r) => { serverBuild.current = r?.build ?? ""; reloadIfIdle(); })
        .catch(() => { /* offline: Basil notices */ });
    };
    beat();
    const id = window.setInterval(beat, HEARTBEAT_MS);
    return () => window.clearInterval(id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  useEffect(() => { if (STATION) reloadIfIdle(); }); // a pending new build waits for the wall to go idle
  // Every other tab asks for the build itself every few minutes. Every tab, a station too, also asks when it's shown,
  // focused or resumed: a hidden tab's timers can be throttled or frozen (Edge's sleeping tabs), so a station's
  // heartbeat alone may never run in time (integrated Sandbox run 2).
  useEffect(() => {
    const check = (shown: boolean) => {
      void api<{ build?: string }>("/api/build").then((r) => {
        serverBuild.current = r?.build ?? "";
        const s = { hidden: document.hidden, shown, onAmbient: holding.current.ambient, busy: holding.current.busy };
        if (tabShouldReload(mine, serverBuild.current, s) && mayReload()) location.reload();
      }).catch(() => { /* offline or signed out: ask again later */ });
    };
    const onVisible = () => { if (!document.hidden) check(true); };
    const onFocus = () => check(true);
    const id = STATION ? 0 : window.setInterval(() => check(false), BUILD_CHECK_MS); // a station has its heartbeat
    if (!STATION) check(true); // the phone opens from its own copy, which can be a build behind
    document.addEventListener("visibilitychange", onVisible);
    document.addEventListener("resume", onFocus); // a frozen tab woke up (Page Lifecycle)
    window.addEventListener("focus", onFocus);
    return () => {
      window.clearInterval(id);
      document.removeEventListener("visibilitychange", onVisible);
      document.removeEventListener("resume", onFocus);
      window.removeEventListener("focus", onFocus);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  return (
    <div className="flex h-full" style={STATION && screen.brightness < 100 ? { filter: `brightness(${screen.brightness / 100})` } : undefined}>
      {STATION && screen.asleep && (
        <button className="fixed inset-0 z-[100] cursor-default bg-black" aria-label="Wall is asleep; tap to wake"
          onClick={() => { const s = { ...screenRef.current, asleep: false }; screenRef.current = s; setScreen(s); setAmbient(true); regrab.current(); }} />
      )}
      {/* sidebar (desktop) */}
      <aside className="hidden w-[232px] shrink-0 flex-col border-r border-edge bg-ink px-3 py-4 lg:flex">
        <div className="app-dragstrip flex items-center gap-2.5 px-2 pb-5">
          <TactwellMark size={34} label="" />
          <div className="font-[family-name:var(--font-display)] text-[21px] font-semibold leading-none tracking-tight">{PUBLIC_NAME}</div>
        </div>
        <nav className="flex flex-1 flex-col gap-1 overflow-y-auto">
          {tabs.map((t, i, list) => (
            <div key={t.key}>
              {!t.core && list[i - 1]?.core && <div className="mx-3 my-2.5 border-t border-white/[0.05]" />}
              <button onClick={() => setTab(t.key)} aria-current={tab === t.key ? "page" : undefined}
                className={`group relative flex w-full items-center gap-3 rounded-xl px-2 py-1.5 text-[14px] font-medium transition-colors ${tab === t.key ? "bg-selected text-text" : t.core ? "text-dim hover:bg-white/[0.04] hover:text-text" : "text-faint hover:bg-white/[0.04] hover:text-text"}`}>
                <span className={`icon-tile icon-tile-sm ${tab === t.key ? TAB_HUE[t.key] ?? "hue-gray" : "hue-gray"}`}>
                  <Icon name={t.icon} size={15} />
                </span>
                <span className="flex-1 text-left">{t.label}</span>
                {t.key === "Tasks" && waiting > 0 && <span className="rounded-full bg-warn px-1.5 text-[11px] font-semibold text-ink">{waiting}<span className="sr-only"> waiting on you</span></span>}
                {t.core && <kbd className="font-mono text-[10px] text-faint opacity-0 transition-opacity group-hover:opacity-100">{CORE.indexOf(t.key) + 1}</kbd>}
              </button>
            </div>
          ))}
        </nav>
        <StatusCard basil={basil} onAmbient={() => setAmbient(true)} />
      </aside>

      {/* main column */}
      <div className="flex min-w-0 flex-1 flex-col">
        <header ref={headerRef} className="app-titlebar flex flex-wrap items-center gap-3 px-4 pb-1.5 pt-3 lg:border-b lg:border-edge lg:px-6 lg:py-3">
          {/* phones: the page's name beside the leaf, nothing else competing with it (the model and spend live on
              the Basil page; the wall is under More) */}
          <div className="flex min-w-0 items-center gap-2.5 lg:hidden">
            <TactwellMark size={28} />
            <span className="truncate font-[family-name:var(--font-display)] text-[17px] font-semibold tracking-[-0.02em]">
              {mobileChat ? "Chat" : current.label}
            </span>
          </div>
          <div className="hidden lg:block">
            <div className="title text-[19px]">{current.label}</div>
            <div className="text-xs text-faint">{current.hint}</div>
          </div>
          <div className="ml-auto flex items-center gap-2">
            <InstallButton />
            <button className="chip hidden hover:border-edge-strong hover:text-text sm:inline-flex" onClick={() => window.dispatchEvent(new Event("basil:palette"))}
              title="Command palette (Ctrl+K)">
              <Icon name="spark" size={13} /> <kbd className="font-mono text-[10px] text-faint [@media(pointer:coarse)]:hidden">Ctrl K</kbd>
            </button>
            <NotificationDrawer basil={basil} swipeTarget={headerRef}
              onTab={(t) => { setTab(t); setMobileChat(false); setMoreOpen(false); }} />
            {s?.gym_active && <span className="chip chip-glow"><span className="dot animate-pulse bg-glow" /> Gym</span>}
            {discreet.data?.active && (
              <button className="chip chip-glow py-1" title="Discreet mode: text only on your phone. Tap to end it."
                onClick={async () => { await post("/api/discreet", { on: false }); await discreet.reload(); }}>
                <Icon name="speaker" size={13} /> Discreet
              </button>
            )}
            <Suspense fallback={null}><MissionChip basil={basil} /></Suspense>
            {driving.data?.active && (
              <button className="chip chip-glow py-1" title="Driving mode: short, spoken answers. Tap to end it."
                onClick={async () => { await post("/api/driving", { on: false }); await driving.reload(); }}>
                <Icon name="car" size={13} /> Driving
              </button>
            )}
            {/* one status light: model, spend, and whether everything is healthy; opens the Basil page */}
            <button onClick={() => setTab(s && !s.brain_available && !s.brain_local ? "Today" : "Basil")} title={`${s?.model ?? ""}${s?.quiet_hours?.now ? " · quiet hours" : ""} · tap for systems`}
              className={`chip ${s?.brain_available || s?.brain_local ? "" : "chip-warn"} hidden hover:brightness-125 sm:inline-flex`}>
              <span className={`dot ${s?.brain_available || s?.brain_local ? "bg-glow" : "bg-warn"}`} />
              {s?.brain_available ? prettyModel(s.model) : s?.brain_local ? "On this PC" : "No model yet"}
              <span className="hidden text-faint sm:contents"><UsageChip basil={basil} /></span>
            </button>
            {/* phones: no model at all is the one status worth a light in the header; it leads to setup step 1 on Today */}
            {s && !s.brain_available && !s.brain_local && (
              <button className="chip chip-warn sm:hidden" onClick={() => setTab("Today")}>No model yet</button>
            )}
            <button className="btn-ghost hidden sm:inline-flex lg:hidden" onClick={() => setAmbient(true)} title="Ambient display"><Icon name="expand" size={16} /></button>
            <button className={`hidden lg:inline-flex ${chatOpen ? "chip chip-glow" : "chip"}`} aria-pressed={chatOpen} onClick={() => setChatOpen(!chatOpen)}
              title={chatOpen ? "Hide the chat panel" : "Show the chat panel"}>
              <Avatar size={14} /> {chatOpen ? "Hide chat" : `Open ${CHAT_LABEL}`}
            </button>
          </div>
        </header>

        <div className={`flex min-h-0 flex-1 flex-col gap-4 p-3 sm:p-4 lg:overflow-hidden lg:p-6 lg:pb-6 ${typing ? "pb-2 sm:pb-2" : "pb-[calc(104px+env(safe-area-inset-bottom))] sm:pb-[calc(104px+env(safe-area-inset-bottom))]"} ${mobileChat ? "overflow-hidden" : "overflow-y-auto"}`}>
          <OfflineBanner basil={basil} quiet={tab === "Today" && !mobileChat} />
          <UpdateBanner version={basil.version} />
          <Confirmations basil={basil} />
          <ReplyNews messages={basil.messages} />
          <SinceLeft onMore={() => { setTab("Today" as Tab); setMobileChat(false); }} />
          <Suspense><TwoMinuteTimer version={basil.version} /></Suspense>
          {/* On a phone a tab grows to its content so the scroll area's bottom padding clears the tab bar
              (with min-h-0 the grid shrank to the screen and the last card hid under the bar); the phone
              chat keeps the fixed height so its box fills the screen and scrolls inside. */}
          <main className={`grid flex-1 grid-cols-[minmax(0,1fr)] gap-4 ${mobileChat ? "min-h-0" : "lg:min-h-0"} ${wide ? wideColumns(chatOpen) : chatOpen ? "lg:grid-cols-[minmax(340px,0.72fr)_minmax(0,1.4fr)]" : "lg:grid-cols-1"}`}>
            {/* On a phone the chat is its own screen; it stays mounted so hands-free talk keeps running. */}
            <div className={`min-h-0 min-w-0 ${mobileChat ? "chat-grow flex flex-col" : "hidden"} ${chatOpen ? "lg:flex" : "lg:hidden"} lg:flex-col`}><Console basil={basil} onCollapse={() => setChatOpen(false)} /></div>
            <section key={tab} data-page style={{ viewTransitionName: "page" }} className={`min-h-0 min-w-0 ${HAS_VT ? "" : "animate-rise"} lg:block lg:overflow-y-auto lg:pr-1 ${mobileChat ? "hidden" : ""} ${chatOpen ? "" : "lg:mx-auto lg:w-full lg:max-w-[1180px]"}`}>
              <Suspense fallback={<div className="deck-card h-64 animate-pulse" />}>
                {tab === "Today" && <Today basil={basil} onTab={(t) => { setTab(t as Tab); setMobileChat(false); }} />}
                {tab === "Home" && <HomePage basil={basil} />}
                {tab === "Fresh start" && <FreshStart basil={basil} />}
                {tab === "Tasks" && <Tasks basil={basil} />}
                {tab === "Mind map" && <MindMap basil={basil} />}
                {tab === "Missions" && <MissionControl basil={basil} />}
                {tab === "Basil" && <BasilPage basil={basil} />}
                {tab === "Health" && <BodyPage basil={basil} />}
                {tab === "Connections" && <Mcp basil={basil} />}
              </Suspense>
            </section>
            {wide && (
              <aside className="min-h-0 min-w-0 overflow-y-auto pr-1" aria-label="Side column">
                <Suspense fallback={null}>
                  {sidePage(tab) === "Today" ? <Today basil={basil} onTab={(t) => setTab(t as Tab)} /> : <HomePage basil={basil} />}
                </Suspense>
              </aside>
            )}
          </main>
        </div>
      </div>

      {talk.open && <Suspense fallback={null}><TalkSheet basil={basil} talk={talk} onChat={() => { talkEntry.current = false; talk.close(); setMobileChat(true); }} /></Suspense>}
      {/* the phone's floating tab bar (phones and small tablets): the talk button in the middle, two pages on each side */}
      <nav className={`fixed inset-x-0 bottom-0 z-30 bg-gradient-to-t from-ink from-25% to-transparent px-3 pb-[calc(10px+env(safe-area-inset-bottom))] lg:hidden ${typing ? "hidden" : ""}`} aria-label="Main">
        <div className="relative mx-auto max-w-md">
          <div className={`flex h-[64px] items-center rounded-full bg-raised/85 px-1.5 shadow-[0_18px_40px_-14px_rgba(0,0,0,0.95)] ring-1 ring-white/[0.08] backdrop-blur-xl ${talk.open ? "invisible" : ""}`}>
            {BAR.map(([key, icon, label], i) => {
              const active = key === "More" ? moreOpen || (!mobileChat && !["Today", "Fresh start"].includes(tab))
                : key === "Chat" ? mobileChat && !moreOpen : !mobileChat && !moreOpen && tab === key;
              return (
                <button key={key} aria-current={active ? "page" : undefined}
                  className={`relative flex h-[52px] min-w-0 flex-1 flex-col items-center justify-center gap-0.5 rounded-full text-[11px] font-semibold transition-colors duration-150 ${i === 2 ? "ml-[84px]" : ""} ${active ? "bg-white/[0.09] text-text" : "text-faint"}`}
                  onClick={() => {
                    if (key === "More") setMoreOpen((o) => !o);
                    else if (key === "Chat") { setMobileChat(true); setMoreOpen(false); }
                    else { setTab(key as Tab); setMobileChat(false); setMoreOpen(false); }
                  }}>
                  <Icon name={icon} size={20} strokeWidth={key === "More" ? 3 : 1.7} className={active ? "text-glow" : ""} />
                  {label}
                  {key === "Chat" && basil.busy && <span className="absolute right-[26%] top-2 h-2 w-2 animate-pulse rounded-full bg-sky" />}
                  {key === "More" && waiting > 0 && <span className="absolute right-[26%] top-2 h-2 w-2 rounded-full bg-warn"><span className="sr-only">, {waiting} waiting on you</span></span>}
                </button>
              );
            })}
          </div>
          <TalkButton talk={talk} />
        </div>
      </nav>
      {moreOpen && (
        <div className="fixed inset-0 z-20 bg-black/50 lg:hidden" onClick={() => setMoreOpen(false)}>
          <div className="absolute inset-x-3 bottom-[calc(84px+env(safe-area-inset-bottom))] rounded-3xl bg-panel p-3 shadow-2xl ring-1 ring-white/[0.08] animate-rise"
            onClick={(e) => e.stopPropagation()}>
            <div className="grid grid-cols-3 gap-1.5">
              {tabs.filter((t) => !["Today", "Fresh start"].includes(t.key)).map((t) => (
                <button key={t.key} onClick={() => { setTab(t.key); setMobileChat(false); setMoreOpen(false); }}
                  className={`press relative flex flex-col items-center gap-2 rounded-2xl px-2 py-3.5 text-[12.5px] font-medium ${tab === t.key && !mobileChat ? "bg-raised text-text" : "text-dim"}`}>
                  <span className={`icon-tile ${TAB_HUE[t.key] ?? "hue-gray"}`}><Icon name={t.icon} size={18} /></span> {t.label}
                  {t.key === "Tasks" && waiting > 0 && <span className="absolute right-[30%] top-2.5 h-2 w-2 rounded-full bg-warn"><span className="sr-only">, {waiting} waiting on you</span></span>}
                </button>
              ))}
              <button onClick={() => { setMoreOpen(false); setAmbient(true); }} className="press hidden min-[700px]:flex flex-col items-center gap-2 rounded-2xl px-2 py-3.5 text-[12.5px] font-medium text-dim">
                <span className="icon-tile hue-sky"><Icon name="expand" size={18} /></span> Wall display
              </button>
              <GuestButton basil={basil} onDone={() => setMoreOpen(false)} className="press hidden min-[700px]:flex flex-col items-center gap-2 rounded-2xl px-2 py-3.5 text-[12.5px] font-medium text-dim">
                <span className="icon-tile hue-gray"><Icon name="shield" size={18} /></span> Guest mode
              </GuestButton>
              <button onClick={() => { setMoreOpen(false); window.dispatchEvent(new Event("basil:palette")); }} className="press flex flex-col items-center gap-2 rounded-2xl px-2 py-3.5 text-[12.5px] font-medium text-dim">
                <span className="icon-tile hue-gray"><Icon name="skills" size={18} /></span> Commands
              </button>
            </div>
          </div>
        </div>
      )}

      {/* collapsed chat: a floating face brings it back (desktop) */}
      {!chatOpen && (
        <button onClick={() => setChatOpen(true)} title={`Open ${CHAT_LABEL}`}
          className="fixed bottom-6 right-6 z-20 hidden h-14 w-14 items-center justify-center rounded-full border border-glow/30 bg-ink/80 shadow-[0_10px_30px_-8px_rgba(0,0,0,0.8)] backdrop-blur transition-transform hover:scale-105 lg:flex">
          <Avatar size={26} />
          {basil.busy && <span className="absolute right-1 top-1 h-2.5 w-2.5 animate-pulse rounded-full bg-sky" />}
        </button>
      )}
      {!ambient && !glance && !room && <Boot basil={basil} />}
      {!STATION && !ambient && !glance && !room && !signIn && <Suspense fallback={null}><FirstRun /></Suspense>}
      {!ambient && !glance && !room && basil.state?.needs_name && <Suspense fallback={null}><NamePrompt basil={basil} wait={!STATION && !signIn} /></Suspense>}
      {signIn && <Suspense fallback={null}><TokenGate /></Suspense>}
      {room && (
        <Suspense fallback={null}>
          <RoomMode basil={basil} room={room} onClose={() => {
            setRoom("");
            const p = new URLSearchParams(location.search);
            p.delete("room");
            history.replaceState(history.state, "", location.pathname + (p.toString() ? `?${p}` : "") + location.hash);
          }} />
        </Suspense>
      )}
      {glance && (
        <Suspense fallback={null}>
          <Glance basil={basil} onClose={() => { setGlance(false); setTab("Today"); }} />
        </Suspense>
      )}
      <Toasts basil={basil} lift={moreOpen} />
      {/* the Hybrid look: Today and the wall or monitor display. A station's own wall home draws it (it knows what the app hears) */}
      {(ambient ? !STATION : tab === "Today" && !mobileChat && !glance && !room && !talk.open) && <Suspense fallback={null}><SpokenLayer basil={basil} /></Suspense>}
      <GuestCurtain basil={basil} />
      {/* long-press or right-click a card or chip: Pin to Today (not on the wall display or a room panel) */}
      <Suspense fallback={null}>
        {!ambient && !room && <PinMenu tab={tab} />}
        <MilestoneMoment basil={basil} />
      </Suspense>
      {keysOpen && <Suspense fallback={null}><KeyboardHelp open={keysOpen} onClose={() => setKeysOpen(false)} core={CORE} /></Suspense>}
      {!ambient && !glance && !room && <Suspense><PullToRefresh onRefresh={basil.refresh} /></Suspense>}
      {dumpAsked && <Suspense fallback={null}><BrainDump openNow first={dumpText.current} /></Suspense>}
      {/* the morning debrief: once a night on a screen someone holds, never on the wall display */}
      {!ambient && !glance && !room && !kiosk && (
        <Suspense fallback={null}>
          <Debrief basil={basil} onTab={(t) => { setTab(t); setMobileChat(false); setMoreOpen(false); }} />
        </Suspense>
      )}
      <Suspense fallback={null}>
        <CommandPalette basil={basil} tabs={hiddenTabs?.length ? PALETTE_TABS.filter((t) => !hiddenTabs.includes(ALIASES[t.key]?.[0] ?? t.key)) : PALETTE_TABS}
          onTab={setTab} onAmbient={() => setAmbient(true)} />
      </Suspense>
      {ambient && (
        <Suspense fallback={null}>
          <Ambient basil={basil} onClose={() => { drift.current?.poke(); setAmbient(false); }} />
        </Suspense>
      )}
    </div>
  );
}

type Usage = { today: { cost: number; calls: number }; week_cost: number; note: string;
  days: { date: string; cost: number; calls: number }[] };

/** Estimated API spend today, from list prices. Hover for the week. */
function UsageChip({ basil }: { basil: Basil }) {
  const usage = useData<Usage>("/api/usage", basil.version, 60000);
  const u = usage.data;
  if (!u) return null;
  const fmt = (n: number) => (n < 0.01 && n > 0 ? "<$0.01" : `$${n.toFixed(2)}`);
  const title = [`Estimated API cost (list prices). ${u.note}`, "",
    ...u.days.map((d) => `${d.date}: ${fmt(d.cost)} · ${d.calls} calls`), "", `7 days: ${fmt(u.week_cost)}`].join("\n");
  return <span className="font-mono text-[10.5px]" title={title}>· {fmt(u.today.cost)}</span>;
}

function StatusCard({ basil, onAmbient }: { basil: Basil; onAmbient: () => void }) {
  const s = basil.state;
  return (
    <div className="mt-3 flex items-center gap-2 rounded-xl px-2 py-1.5 text-xs">
      <span className={`dot ${basil.connected ? "bg-glow" : "animate-pulse bg-bad"}`} />
      <span className="text-faint" title={s?.autonomy ? `autonomy: ${s.autonomy}` : ""}>{basil.connected ? "Live" : "Reconnecting"}</span>
      <GuestButton basil={basil} className="btn-ghost ml-auto px-2 py-1 text-xs"><Icon name="shield" size={14} /> Guests</GuestButton>
      <button className="btn-ghost px-2 py-1 text-xs" onClick={onAmbient} title="Wall display"><Icon name="expand" size={14} /> Wall</button>
    </div>
  );
}
