import { MAX_ITEMS, enqueue, loadOutbox, notInFlight, saveOutbox, split, without, type Outboxed } from "./outbox";
import { linkCheck, PING_EVERY_MS } from "./linkcheck";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, signInNeeded, wsUrl } from "./api";
import { player } from "./iosAudio";
import { flushPhotos, keepPhoto } from "./photoQueue";
import { play } from "./sounds";
import { toast } from "./components/Toasts";
import { captionText, clampVolume, defaultVoice, hearsAnnouncement, foldTrace, mergeThread, onBasilsPc, orbStateOf, rms, speakable, stationName, stationPlays, surfaceOf, toolsInFlight, type BusEvent, type OrbMode, type ThreadTurn, type TraceItem, lastOnes } from "./lib";
import { catchUpThread } from "./truth";

export type Action = { id: string; name: string; input: Record<string, unknown>; ok?: boolean; server?: boolean;
  card?: AnswerCard; source?: AnswerSource };
/** Where an answer's data came from (basil/brain/sources.py): one chip per kind under the reply. */
export type AnswerSource = { kind: string; label: string; icon: string; tab: string; detail?: string; href?: string };
/** A tool result shaped for the chat (basil/brain/cards.py): weather, calendar, packages or the house. */
export type AnswerCard =
  | { kind: "weather"; now: { temp_f: number; feels_f: number; wind_mph: number; label: string; icon: string };
      hours: { time: string; temp_f: number; precip_pct: number }[];
      days: { date: string; high_f: number; low_f: number; label: string; precip_pct: number }[]; stale: boolean }
  | { kind: "calendar"; events: { title: string; start: string; end: string; all_day: boolean; location: string }[];
      more: number; demo: boolean }
  | { kind: "packages"; packages: { id: string; label: string; sender: string; status: string; when: string; tone: string }[];
      more: number }
  | { kind: "house"; mode: string; lights_on: string[]; lights_total: number; unlocked: string[]; locks_total: number;
      unread?: string[]; garage_open: boolean | null; motion: string[]; thermostat: { current_f: number; target_f: number; mode: string } | null }
  | { kind: "whatif"; names: string[]; rows: { label: string; cells: string[]; same: boolean }[]; facts: string[]; note: string };
export type Msg = { role: "you" | "basil"; text: string; ts: number; streaming?: boolean; error?: boolean; cost?: number; qid?: string;
  actions?: Action[]; session?: string; source?: string; backup?: boolean; engine?: string;
  /** no model answered: the reply gets a button to set up the free one */
  setup?: boolean;
  /** one conversation everywhere: said on another device ("phone", "upstairs tablet"), and loaded from the thread */
  where?: string; past?: boolean;
  /** written to the socket under this id; becomes `qid` if the link dies before Basil has it */
  mid?: string };
export type HouseState = {
  mode: string;
  /** false, with the reason, when no house can be read */
  connected?: boolean; note?: string;
  rooms: Record<string, { name: string; light: { on: boolean; brightness: number; color: string }; no_light?: boolean; motion: boolean;
    last_motion: number | string | null; temp_f?: number }>;
  /** null: that device is offline or didn't answer */
  locks: Record<string, { name: string; locked: boolean | null }>;
  garage: { open: boolean | null; available?: boolean };
  /** door contact sensors: read only */
  doors?: Record<string, { name: string; open: boolean | null }>;
  thermostat: { current_f: number; target_f: number; mode: string; humidity: number };
};
export type AppState = {
  house: HouseState;
  hardware: string;
  /** the user is in the gym, from its door sensor */
  gym_occupied?: boolean;
  brain_available: boolean;
  brain_local?: boolean;
  model: string;
  autonomy: string;
  pin_required: boolean;
  pending: { id: string; kind: string; description: string; created: number }[];
  task_counts: Record<string, number>;
  gym_active: Record<string, unknown> | null;
  quiet_hours: { start: string; end: string; now: boolean };
  tts: string;
  voice_speed?: number;
  user_name: string;
  needs_name?: boolean; // first run: nobody has said what to call them yet
  presence?: { state: "home" | "away" | "unknown"; since: number };
  voice?: string;
  stt?: string;
  cameras?: number;
  pc_mic?: boolean; // this PC's own listener owns its mic: a HUD on this PC doesn't listen by itself
};

const SPEECH_KEY = "basil.speak";
const isMine = (s: string) => s === "console" || s.startsWith("voice");
/** The room this screen hears "Hey Basil" in, as surfaceOf names it: its own for a tablet, the desk mic for the PC. */
const hereSurface = () => (STATION ? surfaceOf(STATION) : onBasilsPc() ? "PC mic" : "");

export function useBasil() {
  const [state, setState] = useState<AppState | null>(null);
  const [connected, setConnected] = useState(false);
  const [messages, setMessages] = useState<Msg[]>([]);
  useEffect(() => { if (messages.length > 200) setMessages((m) => lastOnes(m)); }, [messages]);
  const [trace, setTrace] = useState<TraceItem[]>([]);
  const [events, setEvents] = useState<BusEvent[]>([]);
  const [busy, setBusy] = useState(false);
  // busy with *your* conversation (chat or voice), not background work like the briefing or inbox triage:
  // hands-free listening pauses only for this, so Basil never ignores you because it's busy elsewhere
  const [busyMine, setBusyMine] = useState(false);
  const busySessions = useRef<Set<string>>(new Set());
  const [voiceTail, setVoiceTail] = useState(0); // when the desk or station speaker finishes this room's reply (ms)
  useEffect(() => {
    if (!voiceTail) return;
    const id = window.setTimeout(() => setVoiceTail(0), voiceTail - Date.now());
    return () => window.clearTimeout(id);
  }, [voiceTail]);
  const [speaking, setSpeaking] = useState(false);
  const [speak, setSpeakState] = useState<boolean>(() => {
    try {
      return localStorage.getItem(SPEECH_KEY) !== "0";
    } catch {
      return true;
    }
  });
  const [version, setVersion] = useState(0);
  const wsRef = useRef<WebSocket | null>(null);
  // offline queue: what the user sends while Basil is unreachable waits here and goes out when the link is back
  const [outbox, setOutboxState] = useState<Outboxed[]>(() => loadOutbox());
  const outboxRef = useRef(outbox);
  const setOutbox = useCallback((next: Outboxed[]) => { outboxRef.current = next; saveOutbox(next); setOutboxState(next); }, []);
  const unqueue = useCallback((ids: string[]) => {
    if (ids.length) setMessages((m) => m.map((x) => (x.qid && ids.includes(x.qid) ? { ...x, qid: undefined } : x)));
  }, []);
  const linkRef = useRef<ReturnType<typeof linkCheck> | null>(null); // set only while the socket is open
  // Written to the socket, each stays in the outbox until a pong proves it arrived. A resend carries the same
  // id, so Basil never runs it twice.
  const post = useCallback((items: Outboxed[]) => {
    const ws = wsRef.current;
    if (!ws || ws.readyState !== WebSocket.OPEN || !linkRef.current || !items.length) return false;
    for (const item of items) ws.send(JSON.stringify({ type: "chat", text: item.text, session: "console", client: CLIENT_ID, id: item.id, written: item.ts }));
    linkRef.current.ping(items.map((i) => i.id));
    return true;
  }, []);
  const flushRef = useRef<() => void>(() => {});
  // ids still on their way over plain HTTP: the reconnect flush leaves them alone (at most once from here)
  const httpRef = useRef(new Set<string>());
  flushRef.current = () => void post(notInFlight(split(outboxRef.current, Date.now()).send, httpRef.current));
  const speakRef = useRef(speak);
  speakRef.current = speak;
  // discreet mode ("Basil, discreet mode"): the browser on the user's phone shows replies and never says them
  const hushRef = useRef(false);
  const onPhone = !STATION && typeof navigator !== "undefined" && /Android|iPhone/i.test(navigator.userAgent);
  useEffect(() => {
    if (!onPhone) return;
    void api<{ active: boolean }>("/api/discreet").then((r) => { hushRef.current = Boolean(r.active); }).catch(() => { /* offline: nothing is spoken anyway */ });
  }, [onPhone]);
  const speedRef = useRef(1.2); // how fast the browser's own voice talks, kept in step with Basil's setting
  speedRef.current = state?.voice_speed ?? 1.2;
  const audioRef = useRef<HTMLAudioElement | null>(null);
  // Live signals for the orb, read every animation frame without re-rendering React:
  // the mic level while the user talks, and the level of Basil's own voice while it plays.
  const micLevel = useRef(0);
  const speechLevel = useRef(0);
  // The user is talking (push-to-talk or hands-free): the Console sets it, and every orb on every page shows it.
  const [listening, setListening] = useState(false);
  // the hands-free mic is open (a station waiting for "Basil"); browsers need one tap before it can open
  const [micOpen, setMicOpen] = useState(false);
  // Live captions: the sentence Basil is saying right now (each streamed clip carries its text);
  // it lingers a moment after he stops so the last line can be read.
  const [caption, setCaptionState] = useState("");
  const captionTimer = useRef<number | undefined>(undefined);
  const showCaption = useCallback((text: string) => {
    window.clearTimeout(captionTimer.current);
    setCaptionState(captionText(text));
  }, []);
  const fadeCaption = useCallback((ms = 2500) => {
    window.clearTimeout(captionTimer.current);
    captionTimer.current = window.setTimeout(() => setCaptionState(""), ms);
  }, []);

  const refresh = useCallback(async () => {
    try {
      setState(await api<AppState>("/api/state"));
    } catch {
      /* the socket reconnect will retry */
    }
  }, []);

  // Coalesce bursts of bus events (a mind-map refresh fires dozens) into one state fetch and one
  // version bump, so every panel reloads once per burst instead of once per event.
  const bumpTimer = useRef<number | undefined>(undefined);
  const bump = useCallback(() => {
    if (bumpTimer.current !== undefined) return;
    bumpTimer.current = window.setTimeout(() => {
      bumpTimer.current = undefined;
      setVersion((v) => v + 1);
      void refresh();
    }, 400);
  }, [refresh]);

  const stopSpeaking = useCallback(() => {
    window.speechSynthesis?.cancel();
    queueRef.current = [];
    audioRef.current?.pause();
    audioRef.current = null;
    setSpeaking(false);
    fadeCaption(0);
  }, [fadeCaption]);

  // Barge-in: The user talked over Basil. Stop now, tell Basil to drop the rest of the reply he's still speaking,
  // and ignore any of its sentences already on the way until the user's next words are heard.
  const cutRef = useRef(false);
  const interrupt = useCallback(() => {
    cutRef.current = true;
    stopSpeaking();
    void api("/api/voice/interrupt", { method: "POST", json: {} }).catch(() => { /* offline: playback is stopped anyway */ });
  }, [stopSpeaking]);

  const say = useCallback((text: string, volume = 1) => {
    if (!speakRef.current || hushRef.current || !window.speechSynthesis || !text) return;
    const utter = new SpeechSynthesisUtterance(speakable(text));
    const voice = pickVoice();
    if (voice) utter.voice = voice;
    else if (listVoices().length) return; // only online voices, none picked
    utter.rate = speedRef.current; // The user's speaking speed, the same one Basil's own voices use
    utter.volume = clampVolume(volume); // night voice: softer after 10 PM, urgent alerts stay at full
    utter.onstart = () => { setSpeaking(true); showCaption(text); };
    utter.onend = () => { setSpeaking(false); fadeCaption(); };
    window.speechSynthesis.cancel();
    window.speechSynthesis.speak(utter);
  }, [showCaption, fadeCaption]);

  // Clips marked `queue` (a reply spoken sentence by sentence) play back to back; anything else
  // interrupts whatever is playing.
  type Clip = { src: string; caption: string; volume: number };
  const queueRef = useRef<Clip[]>([]);
  const playNext = useCallback(() => {
    const clip = queueRef.current.shift();
    if (!clip) {
      audioRef.current = null;
      setSpeaking(false);
      fadeCaption();
      return;
    }
    const next = player(); // on an iPhone every clip plays through one element, so the handlers are set each time
    audioRef.current = next;
    next.src = clip.src;
    next.volume = clip.volume;
    next.onplay = () => { setSpeaking(true); showCaption(clip.caption); meterSpeech(next, speechLevel); };
    next.onended = () => playNext();
    next.onerror = () => playNext();
    void next.play().catch(() => { if (audioRef.current === next && next.src === clip.src) playNext(); }); // not when a newer clip took over
  }, [showCaption, fadeCaption]);

  const playAudio = useCallback((b64: string, mime: string, queue = false, text = "", volume = 1) => {
    if (!speakRef.current || hushRef.current) return;
    const clip = { src: `data:${mime || "audio/wav"};base64,${b64}`, caption: text, volume: clampVolume(volume) };
    if (queue && audioRef.current && !audioRef.current.ended) {
      queueRef.current.push(clip);
      return;
    }
    if (!queue) {
      queueRef.current = [];
      audioRef.current?.pause();
    }
    queueRef.current.unshift(clip);
    playNext();
  }, [playNext]);

  const onEvent = useCallback(
    (ev: BusEvent) => {
      if (ev.topic !== "clock.tick") setEvents((prev) => [ev, ...prev].slice(0, 300));
      const d = ev.data ?? {};
      // Several conversations can run at once (you, a voice turn, Basil reacting on its own), so every
      // brain event is matched to the in-progress reply of its own session.
      const session = String(d.session ?? "console");
      const streamingIndex = (m: Msg[]) => {
        for (let i = m.length - 1; i >= 0; i--) if (m[i].role === "basil" && m[i].streaming && (m[i].session ?? "console") === session) return i;
        return -1;
      };
      const patchStreaming = (m: Msg[], fn: (msg: Msg) => Msg, orAppend?: Msg) => {
        const i = streamingIndex(m);
        if (i < 0) return orAppend ? [...m, orAppend] : m;
        const copy = m.slice();
        copy[i] = fn(m[i]);
        return copy;
      };
      if (ev.topic === "brain.turn_start") {
        if (session === "console" || session.startsWith("voice")) setTrace([]);
        busySessions.current.add(session);
        setBusy(true);
        setBusyMine([...busySessions.current].some(isMine));
        setMessages((m) => [...m, { role: "basil", text: "", ts: ev.ts, streaming: true, session, source: String(d.source ?? "") }]);
      } else if (ev.topic === "brain.text") {
        const delta = String(d.delta ?? "");
        setMessages((m) => patchStreaming(m, (msg) => ({ ...msg, text: msg.text + delta }),
          { role: "basil", text: delta, ts: ev.ts, streaming: true, session }));
      } else if (ev.topic === "brain.done") {
        busySessions.current.delete(session);
        setBusy(busySessions.current.size > 0);
        setBusyMine([...busySessions.current].some(isMine));
        const text = String(d.text ?? "");
        const usage = (d.usage ?? {}) as Record<string, number>;
        const cost = typeof usage.cost_usd === "number" ? usage.cost_usd : undefined;
        const backup = Boolean(d.backup); // answered by the backup brain on the PC: Claude couldn't be reached
        const engine = d.engine ? String(d.engine) : undefined; // "local": Basil's own model answered, not Claude
        const setup = d.setup === "model";
        setMessages((m) => patchStreaming(m, (msg) => ({ ...msg, text: text || msg.text, streaming: false, cost, backup, engine, setup }),
          text ? { role: "basil", text, ts: ev.ts, cost, session, backup, engine, setup } : undefined));
      } else if (ev.topic === "brain.tool_call" || ev.topic === "brain.tool_end" || (ev.topic === "brain.tool_start" && d.server)) {
        // Attach what Basil did to the reply being written, so the chat shows it as cards.
        const id = String(d.id ?? "");
        setMessages((m) => patchStreaming(m, (msg) => {
          const actions = [...(msg.actions ?? [])];
          const at = actions.findIndex((a) => a.id === id);
          if (ev.topic === "brain.tool_end") {
            if (at >= 0) actions[at] = { ...actions[at], ok: d.ok !== false, ...(d.card ? { card: d.card as AnswerCard } : {}),
              ...(d.source ? { source: d.source as AnswerSource } : {}) };
          } else if (at < 0) {
            actions.push({ id, name: String(d.name ?? "tool"), input: (d.input ?? {}) as Record<string, unknown>,
              server: Boolean(d.server), ok: d.server ? true : undefined });
          }
          return { ...msg, actions };
        }));
      } else if (ev.topic === "brain.budget") {
        // A background turn skipped for budget never produces text; nothing to show here (a toast covers it).
      } else if (ev.topic === "brain.error") {
        busySessions.current.delete(session);
        setBusy(busySessions.current.size > 0);
        setBusyMine([...busySessions.current].some(isMine));
        const why = String(d.error ?? "something went wrong");
        const friendly = d.plain ? why // the PC's own model: already in plain words, and not about Claude
          : /RateLimit|429/.test(why) ? "I'm being rate-limited by the API. Give me a minute and try again."
          : /Overloaded|529|503/.test(why) ? "Claude is overloaded right now. Try again in a moment."
          : /Connection|Timeout|getaddrinfo|Network/i.test(why) ? "I couldn't reach Claude. Check the internet connection."
          : /Authentication|401|api.key/i.test(why) ? "The API key was rejected. Check it in Assistant, Settings."
          : `That didn't work: ${why.slice(0, 200)}`;
        setMessages((m) => {
          const i = streamingIndex(m);
          const msg: Msg = { role: "basil", text: friendly, ts: ev.ts, error: true, session };
          if (i >= 0 && !m[i].text) { const copy = m.slice(); copy[i] = msg; return copy; }
          if (i >= 0) { const copy = m.slice(); copy[i] = { ...m[i], streaming: false }; return [...copy, msg]; }
          return [...m, msg];
        });
      } else if (ev.topic === "voice.transcript") {
        cutRef.current = false; // The user's next words are in: replies speak again
        const where = surfaceOf(String(d.room ?? ""));
        setMessages((m) => [...m, { role: "you", text: `${String(d.text ?? "")} · by voice`, ts: ev.ts,
          ...(where !== "PC mic" ? { where } : {}) }]);
      } else if (ev.topic === "wall.show" || ev.topic === "wall.clear") {
        // "Basil, put the plan on the wall": every station shows it, then goes home (src/wall.ts)
        if (STATION) window.dispatchEvent(new CustomEvent("basil:wall", { detail: ev.topic === "wall.show" ? d : null }));
      } else if (ev.topic === "wall.screen") {
        // "put the wall to sleep", "wall to 40%": every station applies it (src/wall.ts)
        if (STATION) window.dispatchEvent(new CustomEvent("basil:wallscreen", { detail: d }));
      } else if (ev.topic === "guest.changed") {
        window.dispatchEvent(new Event("basil:guest")); // the curtain goes up or down at once (GuestCurtain)
      } else if (ev.topic === "mission.changed" || ev.topic === "mission.speak") {
        window.dispatchEvent(new Event("basil:mission"));
      } else if (ev.topic === "hud.navigate") {
        // "Basil, show me the plan": only the screen that asked moves (never on a guess)
        if (d.client && String(d.client) === CLIENT_ID && d.tab) {
          window.dispatchEvent(new CustomEvent("basil:navigate", { detail: String(d.tab) }));
        }
      } else if (ev.topic === "voice.say" || ev.topic === "speaker.play") {
        const left = Number(d.left_s ?? 0);
        if (left > 0 && surfaceOf(String(d.room ?? "")) === hereSurface()) setVoiceTail(Date.now() + left * 1000);
        // Exactly one device speaks: the HUD that asked, or (for announcements) PCs and wall tablets.
        const client = d.client ? String(d.client) : "";
        // an announcement the PC is already playing through its Bluetooth speaker: the HUD on that PC stays quiet
        const mine = client ? client === CLIENT_ID : hearsAnnouncement(d, STATION, playsAnnouncements(), onBasilsPc());
        if (mine && (client !== "" || ownsAudio())) {
          const volume = typeof d.volume === "number" ? d.volume : 1;
          if (ev.topic === "voice.say" && !d.has_audio) say(String(d.spoken_text ?? d.text ?? ""), volume);
          if (ev.topic === "speaker.play" && d.audio_b64 && !(cutRef.current && d.queue)) playAudio(String(d.audio_b64), String(d.mime ?? "audio/wav"), Boolean(d.queue), String(d.text ?? ""), volume);
        }
      } else if (ev.topic === "discreet.changed") {
        hushRef.current = onPhone && Boolean(d.active);
        if (hushRef.current) stopSpeaking();
      } else if (ev.topic === "speaker.stop") {
        setVoiceTail(0);
        stopSpeaking();
      } else if (ev.topic === "station.heard") {
        activeStation = String(d.active ?? "");
      }
      if (ev.topic.startsWith("brain.")) setTrace((t) => foldTrace(t, ev));
      // persona: the wit picker shows the new level at once; staff: the Team page and Cayenne's card follow the work
      if (/^(automations|docsin|device|scene|confirmation|tasks|loops|gym|mcp|anomaly|autonomy|memory|skill|notification|checkin|briefing|reminder|mindmap|presence|inbox|freshstart|habits|curiosity|alert|review|health|focus|promise|persona|staff|twominute|flags|driving|discreet|pins|missions|mission|weekplan|packages|packs|localfirst|aikey|senses)/.test(ev.topic)) {
        bump();
      }
    },
    [playAudio, bump, say, stopSpeaking],
  );
  useEffect(() => {
    let closed = false;
    let retry: number | undefined;
    let attempts = 0;
    let everOpen = false;
    let newest = 0;
    const connect = async () => {
      window.clearTimeout(retry);
      const mine = ++newest;
      if (signInNeeded()) return; // no token yet: the sign-in screen is up, and a socket would only be refused
      const url = await wsUrl(); // a short-lived ticket, never the API token, in the URL
      // a wake-up during that wait starts another attempt: only the newest opens a socket, or replies arrive twice
      if (closed || mine !== newest) return;
      const ws = new WebSocket(url);
      wsRef.current = ws;
      ws.onopen = () => {
        if (wsRef.current !== ws) return;
        linkRef.current?.stop();
        linkRef.current = linkCheck((d) => ws.send(d), () => {
          // no answer: closing a dead socket can hang for a minute, so run the close handling now
          ws.onclose = null;
          gone();
          wsRef.current = null;
          ws.close();
        }, (ids) => { setOutbox(without(outboxRef.current, ids)); unqueue(ids); });
        setConnected(true);
        // events missed while disconnected never arrive, so refresh every card once on a reconnect
        if (everOpen) {
          bump();
          if (STATION) catchUpWall(true); // sleep, brightness or a throw sent while this tablet was away
          // replies finished while this screen was away are only in the thread: Basil doesn't resend them
          void api<{ turns: ThreadTurn[] }>("/api/thread?hours=12&limit=30")
            .then((r) => { if (r?.turns?.length) setMessages((m) => catchUpThread(r.turns, m) as Msg[]); })
            .catch(() => { /* switched off or older Basil: the chat stays as it was */ });
        } else {
          // One conversation everywhere: open on what was just said on the phone or another screen, not an empty chat
          void api<{ turns: ThreadTurn[] }>("/api/thread?hours=12&limit=30")
            .then((r) => { if (r?.turns?.length) setMessages((m) => mergeThread(r.turns, m) as Msg[]); })
            .catch(() => { /* switched off or older Basil: the chat just starts empty */ });
        }
        everOpen = true;
        attempts = 0;
        flushRef.current(); // anything typed while offline goes now, in order
        photosRef.current();
      };
      const gone = () => {
        setConnected(false);
        if (wsRef.current !== ws || closed) return;
        linkRef.current?.stop();
        linkRef.current = null;
        // typed but never confirmed: show it as queued, it goes again on the next link
        const unsure = new Set(outboxRef.current.map((o) => o.id));
        setMessages((m) => m.map((x) => (x.mid && unsure.has(x.mid) ? { ...x, qid: x.mid } : x)));
        // back off while Basil is down (1.5s, 3s, 6s ... 15s) instead of hammering it every 1.5s
        const delay = Math.min(15000, 1500 * 2 ** attempts++) * (0.8 + Math.random() * 0.4);
        retry = window.setTimeout(connect, delay);
      };
      ws.onclose = gone;
      ws.onmessage = (msg) => {
        if (wsRef.current !== ws) return; // a replaced socket has nothing more to say
        const data = JSON.parse(msg.data);
        linkRef.current?.heard(data.type);
        if (data.type === "hello") {
          setState(data.state);
          // a fresh connection: any "thinking" left from before it dropped will never get its done event
          busySessions.current.clear();
          setBusy(false);
          setBusyMine(false);
        }
        else if (data.type === "event") onEvent(data as BusEvent);
        else if (data.type === "error") {
          setBusy(false);
          setMessages((m) => [...m, { role: "basil", text: `Something broke: ${data.error}`, ts: Date.now() / 1000 }]);
        }
      };
    };
    // a phone waking up shouldn't wait out the backoff, or trust a socket that slept
    const onVisible = () => {
      const ws = wsRef.current;
      if (document.visibilityState !== "visible") return;
      if (!ws || ws.readyState === WebSocket.CLOSED) { attempts = 0; connect(); }
      else linkRef.current?.ping();
    };
    document.addEventListener("visibilitychange", onVisible);
    window.addEventListener("online", onVisible);
    const beat = window.setInterval(() => linkRef.current?.ping(), PING_EVERY_MS);
    connect();
    return () => {
      closed = true;
      window.clearTimeout(retry);
      window.clearInterval(beat);
      linkRef.current?.stop();
      linkRef.current = null;
      document.removeEventListener("visibilitychange", onVisible);
      window.removeEventListener("online", onVisible);
      wsRef.current?.close();
    };
  }, [onEvent, bump, setOutbox, unqueue]);

  // A station checks in every 30 s (so Basil knows it's online) and learns which station is active.
  useEffect(() => {
    if (!STATION) return;
    const beat = () => void api<{ active: string }>(`/api/stations?station=${STATION}`)
      .then((r) => { activeStation = r.active ?? ""; }).catch(() => undefined);
    beat();
    const id = window.setInterval(beat, 30000);
    catchUpWall(false); // a throw to the wall that started before this station loaded
    return () => window.clearInterval(id);
  }, []);

  const send = useCallback((text: string) => {
    const clean = text.trim();
    if (!clean) return;
    stopSpeaking();
    play("send"); // a soft blip as it goes (UI sounds: off per screen, silent in quiet hours)
    cutRef.current = false; // a typed message starts a new turn: its reply speaks
    const box = enqueue(outboxRef.current, clean, Date.now());
    if (box === outboxRef.current) { // full
      setMessages((m) => [...m, { role: "you", text: clean, ts: Date.now() / 1000, error: true },
        { role: "basil", text: `Not sent: ${MAX_ITEMS} messages are already waiting for your PC. They go when it is back.`, ts: Date.now() / 1000 }]);
      return;
    }
    const item = box[box.length - 1];
    setOutbox(box);
    if (post([item])) {
      setMessages((m) => [...m, { role: "you", text: clean, ts: Date.now() / 1000, mid: item.id }]);
      return;
    }
    // the socket is down: it waits in the outbox; try plain HTTP once in case only the socket dropped
    setMessages((m) => [...m, { role: "you", text: clean, ts: Date.now() / 1000, qid: item.id }]);
    // it stays queued until Basil has it; the id stops it running twice when both ways get through
    httpRef.current.add(item.id);
    void api("/api/chat", { method: "POST", json: { text: clean, session: "console", client: CLIENT_ID, id: item.id } })
      .then(() => { setOutbox(without(outboxRef.current, [item.id])); unqueue([item.id]); })
      .catch(() => undefined)
      .finally(() => { httpRef.current.delete(item.id); flushRef.current(); }); // failed: it goes with the next flush
  }, [stopSpeaking, setOutbox, unqueue, post]);

  const held = useMemo(() => split(outbox, Date.now()).held, [outbox]);
  const sendHeld = useCallback(() => void post(held), [held, post]);
  const discardHeld = useCallback(() => {
    const ids = held.map((h) => h.id);
    setOutbox(without(outboxRef.current, ids));
    setMessages((m) => m.map((x) => (x.qid && ids.includes(x.qid) ? { ...x, qid: undefined, error: true } : x)));
  }, [held, setOutbox]);

  /** Photos kept while the PC was away. */
  const photosRef = useRef<() => void>(() => {});
  photosRef.current = () => void flushPhotos((p) => api("/api/chat", { method: "POST",
    json: { text: p.text, session: "console", id: p.id, images: p.images.map((d) => ({ data: d })) } }),
    (_p, why) => setMessages((m) => [...m, { role: "basil", text: `A photo kept on this phone was not taken by your PC${why ? `: ${why}` : "."}`, ts: Date.now() / 1000 }]))
    .then((n) => { if (n) toast(`${n === 1 ? "Your photo" : `${n} photos`} went to your PC`, { tone: "done" }); });
  // Screenshots shared from the phone go over HTTP with the message (the reply still streams in over the socket).
  // False when it didn't arrive (offline, a dropped link): the caller keeps the picture for another try.
  const sendImages = useCallback((text: string, images: string[]): Promise<boolean> => {
    stopSpeaking();
    const n = images.length;
    setMessages((m) => [...m, { role: "you", text: `${text.trim() || "Shared from my phone"} · ${n} image${n === 1 ? "" : "s"}`, ts: Date.now() / 1000 }]);
    const id = `p${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`;
    return api("/api/chat", { method: "POST", json: { text: text.trim(), session: "console", id, images: images.map((d) => ({ data: d })) } })
      .then(() => true, async (e: Error) => {
        // no link at all (not a refusal): it waits on the phone and goes when the PC is back
        if (wsRef.current?.readyState !== WebSocket.OPEN && await keepPhoto({ id, text: text.trim(), images })) {
          toast("Kept on this phone. It goes when your PC is back.", { icon: "phone", tone: "done" });
          return true;
        }
        setMessages((m) => [...m, { role: "basil", text: `Not sent: ${e.message}`, ts: Date.now() / 1000 }]);
        return false;
      });
  }, [stopSpeaking]);

  const setSpeak = useCallback((on: boolean) => {
    setSpeakState(on);
    try {
      localStorage.setItem(SPEECH_KEY, on ? "1" : "0");
    } catch {
      /* private window */
    }
    if (!on) stopSpeaking();
  }, [stopSpeaking]);

  const tools = useMemo(() => toolsInFlight(events, Date.now() / 1000), [events]);
  const orb: OrbMode = orbStateOf({ connected, listening, speaking, busy, tools });

  // a "Hey Basil" turn answered in this screen's own room (desk mic for the PC, its own mic for a tablet)
  const voiceHere = voiceTail > 0 || [...busySessions.current].some((s) => s.startsWith("voice:") && surfaceOf(s) === hereSurface());

  return { voiceHere, state, connected, messages, trace, events, busy, busyMine, speaking, speak, setSpeak, send, sendImages, refresh, version, stopSpeaking, interrupt,
    outbox, held, sendHeld, discardHeld,
    caption, listening, setListening, micOpen, setMicOpen, micLevel, speechLevel, tools, orb };
}

/** Follow the loudness of a playing clip into `out` (0..1 RMS) so the orb moves with Basil's real voice.
 * Uses captureStream, which taps the element without rerouting its sound, so playback never depends on
 * an AudioContext being allowed to start. Where that isn't available the level stays 0 and the orb
 * falls back to its synthetic speaking cadence. */
let meterCtx: AudioContext | null = null;
function meterSpeech(audio: HTMLAudioElement, out: { current: number }) {
  const capture = (audio as HTMLAudioElement & { captureStream?: () => MediaStream }).captureStream;
  if (!capture || typeof AudioContext === "undefined") return;
  try {
    meterCtx ??= new AudioContext();
    if (meterCtx.state === "suspended") void meterCtx.resume().catch(() => undefined);
    const stream = capture.call(audio);
    if (!stream.getAudioTracks().length) return;
    const src = meterCtx.createMediaStreamSource(stream);
    const an = meterCtx.createAnalyser();
    an.fftSize = 1024;
    src.connect(an);
    const buf = new Float32Array(an.fftSize);
    const tick = () => {
      if (audio.paused || audio.ended) {
        out.current = 0;
        src.disconnect();
        return;
      }
      an.getFloatTimeDomainData(buf);
      out.current = out.current * 0.6 + rms(buf) * 0.4;
      requestAnimationFrame(tick);
    };
    requestAnimationFrame(tick);
  } catch {
    out.current = 0;
  }
}

export type Basil = ReturnType<typeof useBasil>;

export const VOICE_KEY = "basil.voice";

/** This HUD's id (per tab). Voice replies carry the id of the HUD that asked and play only there. */
export const CLIENT_ID: string = (() => {
  try {
    const have = sessionStorage.getItem("basil.client");
    if (have) return have;
    const id = Math.random().toString(36).slice(2, 10);
    sessionStorage.setItem("basil.client", id);
    return id;
  } catch {
    return Math.random().toString(36).slice(2, 10);
  }
})();

/** This HUD's station name (`?station=upstairs`), or "" on phones and PCs. */
export const STATION: string = typeof location !== "undefined" ? stationName(location.search) : "";
/** The station the user was last heard at ("" = nobody recently, so every station plays announcements). */
let activeStation = "";

/** What the wall was told while this station wasn't listening. After a reconnect, "showing nothing" counts too. */
function catchUpWall(reconnect: boolean) {
  void api<{ showing: unknown; screen?: unknown }>("/api/wall")
    .then((r) => {
      if (r.showing || reconnect) window.dispatchEvent(new CustomEvent("basil:wall", { detail: r.showing ?? null }));
      if (r.screen) window.dispatchEvent(new CustomEvent("basil:wallscreen", { detail: r.screen }));
    })
    .catch(() => undefined);
}

/** Announcements nobody asked for (alerts, briefings) play on PCs and wall tablets, not on every phone too. */
export function playsAnnouncements(): boolean {
  if (STATION) return stationPlays(STATION, activeStation); // one station per floor: the one near the user
  const kiosk = new URLSearchParams(location.search).has("kiosk");
  const touchPhone = typeof matchMedia !== "undefined" && matchMedia("(pointer: coarse)").matches && innerWidth < 900;
  return kiosk || !touchPhone;
}

/** One HUD per device speaks: if two tabs of Basil are open in the same browser, only the newest plays sound. */
const ownerChannel = typeof BroadcastChannel !== "undefined" ? new BroadcastChannel("basil-audio") : null;
let audioOwner = true;
ownerChannel?.addEventListener("message", (e) => { if (e.data?.claim && e.data.claim !== CLIENT_ID) audioOwner = false; });
ownerChannel?.postMessage({ claim: CLIENT_ID });
if (typeof window !== "undefined") {
  window.addEventListener("focus", () => { audioOwner = true; ownerChannel?.postMessage({ claim: CLIENT_ID }); });
}
export function ownsAudio(): boolean {
  return audioOwner;
}

/** Browser voices worth hearing, best first. Neural/"Natural"/"Online" voices beat the classic desktop ones. */
function voiceScore(v: SpeechSynthesisVoice): number {
  const n = v.name.toLowerCase();
  let s = 0;
  if (!v.lang.toLowerCase().startsWith("en")) return -100;
  if (v.lang.toLowerCase() === "en-us") s += 5;
  if (/natural|neural|online/.test(n)) s += 50;
  if (/(andrew|brian|christopher|guy|davis|ryan|eric|roger|steffan)/.test(n)) s += 8; // calm male neural voices
  if (/(ava|emma|jenny|aria|sonia|libby)/.test(n)) s += 6;
  if (n.startsWith("google")) s += 25;
  if (/(david|zira|mark|hazel)/.test(n) && !/natural/.test(n)) s -= 10; // the old robotic set
  return s;
}

export function listVoices(): SpeechSynthesisVoice[] {
  if (!window.speechSynthesis) return [];
  return window.speechSynthesis.getVoices().filter((v) => voiceScore(v) > -100).sort((a, b) => voiceScore(b) - voiceScore(a));
}

export function pickVoice(): SpeechSynthesisVoice | null {
  const voices = listVoices();
  let saved: string | null = null;
  try { saved = localStorage.getItem(VOICE_KEY); } catch { /* ignore */ }
  return defaultVoice(voices, saved);
}

// Chrome loads its voice list asynchronously; touching it early makes the first reply use the right voice.
if (typeof window !== "undefined" && window.speechSynthesis) {
  window.speechSynthesis.getVoices();
  window.speechSynthesis.addEventListener?.("voiceschanged", () => window.speechSynthesis.getVoices());
}
