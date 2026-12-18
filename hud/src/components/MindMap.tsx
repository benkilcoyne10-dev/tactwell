import { NAME } from "../brand";
import { useEffect, useLayoutEffect, useMemo, useRef, useState, type PointerEvent as Press } from "react";
import { del, patch, post } from "../api";
import type { MapNode } from "../lib";
import { clampView, daysUntil, dueText, fitView, focusLayout, gesture, indexMap, ITEM_LABEL, NARROW, overviewLayout, reveal,
  shortLabel, zoomAt, type Box, type Point, type Tally, type View } from "../mindmap";
import type { Basil } from "../useBasil";
import Icon from "./Icon";
import { useAction, useData } from "./useData";
import { T, TOPIC, TOPIC_NEUTRAL, withAlpha } from "../tokens";

type Graph = { nodes: MapNode[]; stale: number[] };
type Index = ReturnType<typeof indexMap>;

/** What needs a look under a card, as counts. */
function Signals({ t, calm }: { t: Tally; calm?: string }) {
  if (!t.late && !t.due && !t.quiet) return <>{calm}</>;
  return <>
    {t.late > 0 && <span className="font-semibold text-warn">{t.late} past date</span>}
    {t.due > 0 && <span className="font-semibold text-warn">{t.due} due</span>}
    {t.quiet > 0 && <span className="text-faint">{t.quiet} quiet</span>}
  </>;
}

/** A count on a solid disc in the branch's colour. */
const Disc = ({ n, c, size }: { n: number; c: string; size: number }) => (
  <span className="num grid shrink-0 place-items-center rounded-full" style={{ width: size, height: size, background: c, color: T.ink, fontSize: size * 0.44 }}>{n}</span>
);

function Due({ n }: { n: MapNode }) {
  const d = daysUntil(n.due);
  if (d === null || !n.due) return null;
  const tone = n.status !== "active" ? "text-faint" : d <= 7 ? "font-semibold text-warn" : "text-faint";
  return <span className={`shrink-0 ${tone}`}>{dueText(d, n.due)}</span>;
}

/** One card on the canvas: the centre, a branch, the open branch's header, or an item. */
function MapCard({ box, map, c, picked, onTap, onKeyFocus }: { box: Box; map: Index; c: string; picked: boolean; onTap: () => void; onKeyFocus: () => void }) {
  const n = map.byId.get(box.id);
  if (!n) return null;
  const done = n.status === "done", guess = n.provenance === "inferred";
  const kids = map.kids(n.id);
  const props = {
    onClick: onTap,
    onFocus: (e: React.FocusEvent<HTMLElement>) => { if (e.target.matches(":focus-visible")) onKeyFocus(); },
  };
  const at = { left: box.x, top: box.y, width: box.w, height: box.h };
  const edge = `1px ${guess ? "dashed" : "solid"} ${withAlpha(c.slice(0, 7), picked ? 1 : 0.4)}`;
  const wash = (pct: number) => `color-mix(in srgb, ${c} ${pct}%, var(--color-panel))`;
  // the branch's colour down the side its link arrives on (its own element: a border side is lost when the card's border changes)
  const bar = <span className="absolute inset-y-0 w-1" style={{ [box.side < 0 ? "right" : "left"]: 0, background: c }} />;

  if (box.kind === "center") {
    const sum = map.tally(n.id);
    let used = 0;
    return (
      <button {...props} style={at} className="press mm-pop absolute grid place-items-center rounded-full bg-panel text-center shadow-2xl">
        {/* the ring is a reading: each branch's share of what's open, in its colour */}
        <svg viewBox="0 0 100 100" className="absolute inset-0 -rotate-90" aria-hidden="true">
          <circle cx="50" cy="50" r="46" fill="none" stroke="var(--color-edge)" strokeWidth="6" />
          {map.branches.filter((b) => map.tally(b.id).open).map(({ id }) => {
            const share = map.tally(id).open / sum.open * 100, from = used;
            used += share;
            return <circle key={id} cx="50" cy="50" r="46" fill="none" stroke={TOPIC[map.branchOf(id) % TOPIC.length]} strokeWidth="6" pathLength="100"
              strokeDasharray={`${Math.max(0.6, share - 1)} 100`} strokeDashoffset={-from} />;
          })}
        </svg>
        <span className="relative flex flex-col items-center px-5">
          <span className="line-clamp-1 text-[13px] font-semibold text-dim">{shortLabel(n.label, 18)}</span>
          <span className="num leading-none" style={{ fontSize: box.w * 0.27 }}>{sum.open}</span>
          <span className="text-[12px] text-faint">open</span>
          <span className="flex gap-1.5 text-[11.5px]"><Signals t={{ ...sum, quiet: 0 }} /></span>
        </span>
      </button>
    );
  }

  if (box.kind === "branch") {
    const t = map.tally(n.id), phone = box.w < 200, next = kids.slice(0, box.lines);
    const roomy = phone && box.h > 70; // a phone card with its own "next" line; otherwise counts sit under the name
    return (
      <button {...props} style={{ ...at, border: edge, background: wash(11) }}
        className={`press mm-pop absolute flex flex-col overflow-hidden rounded-2xl text-left shadow-2xl ${phone ? "p-2.5" : "p-3"} ${done ? "opacity-50" : ""}`}>
        {bar}
        <span className="flex w-full shrink-0 items-center gap-2" style={{ height: roomy ? 34 : phone ? 36 : 40 }}>
          <Disc n={t.open} c={c} size={phone ? 30 : 36} />
          <span className="min-w-0 flex-1">
            <span className={`font-semibold ${roomy ? "line-clamp-2 text-[13px] leading-[17px]" : `block truncate leading-snug ${!phone ? "text-[15px]" : n.label.length > 15 ? "text-[12px] tracking-tight" : "text-[13px]"}`}`}>{n.label}</span>
            {!roomy && <span className="flex gap-2 truncate text-[12px] text-faint"><Signals t={phone ? { ...t, quiet: 0 } : t} calm={t.open ? "nothing due" : "nothing open"} /></span>}
          </span>
        </span>
        {roomy ? (
          <span className="mt-1.5 flex h-5 w-full items-center gap-1.5 text-[11.5px] text-dim">
            <span className="flex shrink-0 gap-1.5"><Signals t={{ ...t, quiet: 0 }} /></span>
            <span className="truncate">{next[0] ? shortLabel(next[0].label, 30) : "nothing open"}</span>
          </span>
        ) : !phone && next.length > 0 && (
          <span className="mt-1.5 block w-full">
            {next.map((k) => (
              <span key={k.id} className="flex h-6 items-center gap-2 text-[12.5px]">
                <span className={`min-w-0 flex-1 truncate text-dim ${k.status === "done" ? "line-through" : ""}`}>{shortLabel(k.label, 40)}</span>
                <span className="text-[11.5px]"><Due n={k} /></span>
              </span>
            ))}
          </span>
        )}
      </button>
    );
  }

  if (box.kind === "head") {
    const t = map.tally(n.id);
    return (
      <button {...props} style={{ ...at, border: `2px solid ${c}`, background: wash(16) }}
        className="press mm-pop absolute flex items-center gap-3 overflow-hidden rounded-3xl px-4 text-left shadow-2xl">
        <Disc n={t.open} c={c} size={54} />
        <span className="min-w-0 flex-1">
          <span className="deck-display line-clamp-2 text-[18px] leading-[22px]">{n.label}</span>
          <span className="mt-1 flex gap-2 truncate text-[12px] text-faint"><Signals t={t} calm="nothing due" /><span className="ml-auto">Details</span></span>
        </span>
      </button>
    );
  }

  return (
    <button {...props} style={{ ...at, border: edge, background: wash(picked ? 18 : 6), padding: "10px 12px 10px 14px" }}
      className={`press mm-pop absolute flex flex-col justify-center overflow-hidden rounded-xl text-left ${done ? "opacity-50" : ""}`}>
      {bar}
      <span className={`block text-[14px] font-medium leading-[19px] ${box.lines > 1 ? "line-clamp-2" : "w-full truncate"} ${done ? "line-through" : ""}`}>{shortLabel(n.label, ITEM_LABEL)}</span>
      {(n.due || kids.length > 0 || guess || map.quiet.has(n.id)) && (
        <span className="mt-1 flex h-5 w-full items-center gap-2 overflow-hidden whitespace-nowrap text-[11.5px] text-faint">
          <Due n={n} />
          {map.quiet.has(n.id) && <span>quiet</span>}
          {guess && <span>{NAME}'s guess</span>}
          {kids.length > 0 && <span className="ml-auto rounded-full px-2 font-semibold" style={{ background: c, color: T.ink }}>+{kids.length}</span>}
        </span>
      )}
    </button>
  );
}

/** Mind map 2.0: you in the middle, a ring showing where the open items are, and a card per branch with its count
 * and next items. Tap a branch to open it; tap an item for details and actions. Drag, pinch or scroll to move. */
export default function MindMap({ basil }: { basil: Basil }) {
  const graph = useData<Graph>("/api/mindmap", basil.version);
  const act = useAction();
  const [focusId, setFocusId] = useState<number | null>(null);
  const [selected, setSelected] = useState<number | null>(null);
  const [showDone, setShowDone] = useState(false);
  const [query, setQuery] = useState<string | null>(null); // null: search closed
  const [edit, setEdit] = useState<{ label: string; notes: string; due: string } | null>(null);
  const [newLabel, setNewLabel] = useState("");
  const [size, setSize] = useState({ w: 0, h: 0 });
  const [view, setView] = useState<View>({ x: 0, y: 0, k: 1 });
  const [glide, setGlide] = useState(false); // eases the buttons' moves, never a finger's
  const stage = useRef<HTMLDivElement>(null);
  const fingers = useRef(new Map<number, Point>());
  const dragged = useRef(false);
  const reload = () => void graph.reload();

  const map = useMemo(() => indexMap(graph.data?.nodes ?? [], showDone, graph.data?.stale), [graph.data, showDone]);
  const root = map.root;
  const head = focusId !== null && focusId !== root?.id ? map.byId.get(focusId) : undefined;
  const sel = selected !== null ? map.byId.get(selected) : undefined;
  const phone = size.w < NARROW;
  const layout = useMemo(() => {
    if (!root || !size.w) return null;
    if (head) return focusLayout(head.id, map.kids(head.id).map((n) => ({ id: n.id, chars: shortLabel(n.label, ITEM_LABEL).length,
      meta: !!(n.due || map.kids(n.id).length || n.provenance === "inferred" || map.quiet.has(n.id)) })), size.w);
    return overviewLayout(root.id, map.branches.map((b) => ({ id: b.id, open: map.tally(b.id).open, previews: map.kids(b.id).length })), size.w, size.h);
  }, [map, root, head, size]);
  const tint = (id: number) => (id === root?.id ? T.text : TOPIC[map.branchOf(id) % TOPIC.length] ?? TOPIC_NEUTRAL);

  const fit = () => { if (layout) setView(fitView(layout.bounds, size.w, size.h, head ? "top" : "center")); };
  const ease = (fn: (v: View) => View) => { setGlide(true); setView(fn); };
  const zoom = (f: number) => ease((v) => zoomAt(v, size.w / 2, size.h / 2, f));
  const show = (box: Box) => ease((v) => reveal(v, box, size.w, size.h));
  // fit on a new branch, a new screen size or the done switch; a background refresh leaves the view where the user put it
  useLayoutEffect(() => { setGlide(false); fit(); }, [head?.id, size.w, size.h, showDone, !!layout]); // eslint-disable-line react-hooks/exhaustive-deps
  useLayoutEffect(() => { // the details panel never covers the card it's about
    const box = layout?.boxes.find((b) => b.id === selected);
    if (box) setView((v) => reveal(v, box, size.w, size.h, phone ? 0 : 352, phone ? size.h * 0.66 : 0));
  }, [selected, head?.id, size.w, size.h]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    const el = stage.current;
    if (!el) return;
    const ro = new ResizeObserver(() => setSize({ w: el.clientWidth, h: el.clientHeight }));
    ro.observe(el);
    // a listener of its own: React's wheel handler can't stop the page from scrolling too
    const wheel = (e: WheelEvent) => {
      e.preventDefault();
      const box = el.getBoundingClientRect();
      setGlide(false);
      setView((v) => zoomAt(v, e.clientX - box.left, e.clientY - box.top, Math.exp(-e.deltaY * (e.ctrlKey ? 0.01 : 0.0015))));
    };
    el.addEventListener("wheel", wheel, { passive: false });
    return () => { ro.disconnect(); el.removeEventListener("wheel", wheel); };
  }, []);

  const spot = (e: Press): Point => { const b = e.currentTarget.getBoundingClientRect(); return { x: e.clientX - b.left, y: e.clientY - b.top }; };
  const press = (e: Press) => {
    if (e.button) return;
    if (!fingers.current.size) dragged.current = false;
    fingers.current.set(e.pointerId, spot(e));
  };
  const drag = (e: Press) => {
    const was = fingers.current.get(e.pointerId);
    if (!was || !layout) return;
    const now = spot(e);
    // a tap that wobbles is still a tap
    if (!dragged.current && fingers.current.size < 2 && Math.hypot(now.x - was.x, now.y - was.y) < 6) return;
    dragged.current = true;
    e.currentTarget.setPointerCapture(e.pointerId);
    const before = [...fingers.current.values()];
    fingers.current.set(e.pointerId, now);
    const after = [...fingers.current.values()];
    setGlide(false);
    setView((v) => clampView(gesture(v, before, after), layout.bounds, size.w, size.h));
  };
  const lift = (e: Press) => { fingers.current.delete(e.pointerId); };

  const go = (id: number | null) => { setFocusId(id === root?.id ? null : id); setSelected(null); };
  const open = (n: MapNode) => {
    setSelected(n.id);
    setEdit({ label: n.label, notes: n.notes, due: n.due ?? "" });
    setNewLabel("");
  };
  const tap = (id: number) => {
    const n = map.byId.get(id);
    if (!n) return;
    if (n.id !== root?.id && n.id !== head?.id && map.kids(n.id).length) go(n.id); else open(n);
  };
  /** Straight to a node from search or the "Inside" list: its branch opens, then its details. */
  const jump = (n: MapNode) => {
    if (n.status === "done") setShowDone(true);
    setFocusId(n.parent_id === root?.id ? null : n.parent_id);
    open(n);
    setQuery(null);
  };
  const back = () => go(head?.parent_id ?? null);
  const turn = (step: number) => {
    const list = map.branches, i = list.findIndex((b) => b.id === map.trail(head!.id)[0]?.id);
    go(list[(i + step + list.length) % list.length].id);
  };
  const add = (parent: number) => {
    if (newLabel.trim()) void act.run(() => post("/api/mindmap/nodes", { label: newLabel, parent_id: parent }).then(() => { setNewLabel(""); reload(); }));
  };

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      dragged.current = false;
      if (e.key !== "Escape") return;
      if (query !== null) setQuery(null);
      else if ((e.target as HTMLElement)?.matches?.("input, textarea")) return;
      else if (selected !== null) setSelected(null);
      else if (head) back();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  const q = (query ?? "").trim().toLowerCase();
  const results = q.length < 2 ? [] : map.all.filter((n) => n.level > 0 && `${n.label} ${n.notes}`.toLowerCase().includes(q)).slice(0, 8);
  const inside = sel ? map.kids(sel.id) : [];

  return (
    <div className="deck-card relative flex h-[calc(100dvh-180px)] min-h-[480px] flex-col overflow-hidden lg:h-full">
      <div className="relative z-20 flex items-center gap-1 border-b border-white/[0.06] px-3 py-2">
        {head && <button className="btn-ghost p-2" onClick={back} aria-label="Back"><Icon name="chevron" size={16} className="rotate-180" /></button>}
        <nav className="flex min-w-0 flex-1 items-center gap-1 overflow-x-auto whitespace-nowrap text-[13px]" aria-label="Where you are">
          <button className={`rounded-lg px-2 py-1 font-semibold ${head ? "text-dim hover:text-text" : "text-text"}`} onClick={() => go(null)}>
            {head ? "All" : "Your map"}
          </button>
          {head && map.trail(head.id).map((n) => (
            <button key={n.id} aria-current={n.id === head.id ? "true" : undefined} className={`flex items-center gap-1 rounded-lg px-1 py-1 ${n.id === head.id ? "font-semibold text-text" : "text-dim hover:text-text"}`} onClick={() => go(n.id)}>
              <Icon name="chevron" size={12} className="text-faint" />{shortLabel(n.label, 24)}
            </button>
          ))}
        </nav>
        <button className="btn-ghost text-xs" aria-expanded={query !== null} onClick={() => setQuery(query === null ? "" : null)}>Search</button>
        <button className={`btn-ghost text-xs ${showDone ? "bg-selected text-text" : ""}`} aria-pressed={showDone} title="Show finished items" onClick={() => setShowDone(!showDone)}>Finished</button>
        <button className="btn-ghost text-xs" disabled={act.busy} title="Pull new items from calendar, mail and tasks"
          onClick={() => void act.run(() => post("/api/mindmap/refresh").then(reload))}>{act.busy ? "…" : "Refresh"}</button>
      </div>

      <div className="relative min-h-0 flex-1">
        <div ref={stage} className="absolute inset-0 cursor-grab touch-none select-none bg-ink active:cursor-grabbing" style={{ overflow: "clip" }}
          onPointerDown={press} onPointerMove={drag} onPointerUp={lift} onPointerCancel={lift}
          onPointerLeave={(e) => { if (!e.currentTarget.hasPointerCapture(e.pointerId)) lift(e); }}
          onClickCapture={(e) => { if (dragged.current) { e.stopPropagation(); dragged.current = false; } }}>
          {/* the dotted canvas moves with the map, so a pan reads as a pan */}
          <svg className="pointer-events-none absolute inset-0 h-full w-full" aria-hidden="true">
            <pattern id="mm-dots" width={26 * view.k} height={26 * view.k} x={view.x} y={view.y} patternUnits="userSpaceOnUse">
              <circle cx="1" cy="1" r="1" fill="var(--color-edge-strong)" />
            </pattern>
            <rect width="100%" height="100%" fill="url(#mm-dots)" />
          </svg>
          {layout && (
            <div className="absolute left-0 top-0 origin-top-left" style={{ transform: `translate(${view.x}px, ${view.y}px) scale(${view.k})`,
              transition: glide ? "transform var(--dur-arrive) var(--ease-out)" : "none" }}>
              <svg className="pointer-events-none absolute left-0 top-0 overflow-visible" width="1" height="1" aria-hidden="true">
                {layout.links.map((l) => {
                  const n = map.byId.get(l.id), d = daysUntil(n?.due ?? null);
                  const soon = n?.status === "active" && d !== null && d <= 7;
                  return <path key={l.id} d={l.d} fill="none" stroke={tint(l.id)} strokeWidth={l.width} strokeLinecap="round" strokeOpacity={n?.status === "done" ? 0.2 : 0.65}
                    strokeDasharray={soon ? "6 6" : n?.provenance === "inferred" && head ? "2 5" : undefined} className={soon ? "mm-flow" : undefined} />;
                })}
              </svg>
              {layout.boxes.map((b) => (
                <MapCard key={`${b.kind}-${b.id}`} box={b} map={map} c={tint(b.id)} picked={selected === b.id} onTap={() => tap(b.id)} onKeyFocus={() => show(b)} />
              ))}
            </div>
          )}
          {!root && (
            <p className="absolute inset-0 grid place-items-center px-6 text-center text-sm text-dim">
              {graph.data ? "Nothing on the map yet. Tap Refresh." : "Loading your map…"}
            </p>
          )}
        </div>

        {query !== null && (
          <div className="absolute inset-x-2 top-2 z-30 rounded-2xl border border-white/10 bg-panel p-2 shadow-2xl sm:left-auto sm:w-96">
            <input autoFocus aria-label="Search the map" className="input" placeholder="Search the map…" value={query} onChange={(e) => setQuery(e.target.value)} />
            <ul className="max-h-72 overflow-y-auto">
              {results.map((r) => (
                <li key={r.id}>
                  <button className="flex w-full items-center gap-2 rounded-lg px-2 py-2 text-left text-[13px] hover:bg-raised" onClick={() => jump(r)}>
                    <span className="dot shrink-0" style={{ background: tint(r.id) }} />
                    <span className="min-w-0 flex-1 truncate">{r.label}</span>
                    <span className="shrink-0 text-[11px] text-faint">{r.branch}</span>
                  </button>
                </li>
              ))}
            </ul>
            {q.length >= 2 && !results.length && <p className="px-2 py-2 text-[13px] text-faint">No matches.</p>}
          </div>
        )}

        {head && map.branches.length > 1 && !sel && (
          <div className="absolute bottom-2 left-2 z-10 flex rounded-full border border-white/10 bg-raised">
            <button className="btn-ghost p-2.5" aria-label="Previous branch" onClick={() => turn(-1)}><Icon name="chevron" size={16} className="rotate-180" /></button>
            <button className="btn-ghost p-2.5" aria-label="Next branch" onClick={() => turn(1)}><Icon name="chevron" size={16} /></button>
          </div>
        )}
        <div className="absolute bottom-2 right-2 z-10 flex rounded-full border border-white/10 bg-raised">
          <button className="btn-ghost w-10 text-base" aria-label="Zoom out" onClick={() => zoom(1 / 1.25)}>−</button>
          <button className="btn-ghost text-xs" title="Fit everything on screen" onClick={() => { setGlide(true); fit(); }}>Fit</button>
          <button className="btn-ghost w-10 text-base" aria-label="Zoom in" onClick={() => zoom(1.25)}>+</button>
        </div>

        {sel && edit && (
          <aside className="sheet-in absolute inset-x-2 bottom-2 z-20 max-h-[66%] overflow-y-auto rounded-3xl border border-white/10 bg-panel p-4 shadow-2xl sm:inset-x-auto sm:bottom-3 sm:right-3 sm:top-3 sm:max-h-none sm:w-[340px]">
            <div className="flex items-start gap-3">
              {inside.length ? <Disc n={map.tally(sel.id).open} c={tint(sel.id)} size={40} /> : <span className="dot mt-1.5 shrink-0" style={{ background: tint(sel.id) }} />}
              <div className="min-w-0 flex-1">
                <div className="text-[12px] font-semibold text-faint">{sel.level === 0 ? "You" : sel.level === 1 ? "Life area" : sel.branch}</div>
                <div className="deck-display text-[17px] leading-snug">{sel.label}</div>
                <div className="mt-0.5 text-[11px] text-faint">
                  {sel.provenance === "inferred" ? `${NAME}'s guess` : "yours"} · from {sel.source} · checked {sel.last_verified}
                </div>
              </div>
              <button className="btn-ghost -mr-1 -mt-1 p-1.5" onClick={() => setSelected(null)} aria-label="Close"><Icon name="close" size={15} /></button>
            </div>
            <div className="mt-3 flex flex-col gap-2 text-[13px]">
              <input className="input py-1.5" value={edit.label} onChange={(e) => setEdit({ ...edit, label: e.target.value })} aria-label="Label" />
              <textarea aria-label="Notes" className="input py-1.5" rows={3} placeholder="Notes" value={edit.notes} onChange={(e) => setEdit({ ...edit, notes: e.target.value })} />
              <div className="flex flex-wrap items-center gap-2">
                <input aria-label="Due date" type="date" className="input w-auto py-1.5" value={edit.due} onChange={(e) => setEdit({ ...edit, due: e.target.value })} />
                <button className="btn-primary" disabled={act.busy}
                  onClick={() => void act.run(() => patch(`/api/mindmap/nodes/${sel.id}`, { ...(edit.label !== sel.label ? { label: edit.label } : {}), notes: edit.notes, due: edit.due }).then(reload))}>Save</button>
                {sel.level > 0 && (
                  <button className="btn" onClick={() => void act.run(() => patch(`/api/mindmap/nodes/${sel.id}`, { status: sel.status === "done" ? "active" : "done" }).then(reload))}>
                    {sel.status === "done" ? "Not done" : "Done"}
                  </button>
                )}
              </div>
              {inside.length > 0 && (
                <div className="mt-1">
                  <div className="deck-eyebrow mb-1">Inside · {inside.length}</div>
                  <ul>
                    {inside.slice(0, 12).map((k) => (
                      <li key={k.id}><button className="w-full truncate rounded-lg px-2 py-1 text-left text-dim hover:bg-raised hover:text-text" onClick={() => jump(k)}>{k.label}</button></li>
                    ))}
                  </ul>
                </div>
              )}
              <div className="flex gap-2">
                <input aria-label="Add under this" className="input py-1.5" placeholder="Add under this…" value={newLabel} onChange={(e) => setNewLabel(e.target.value)}
                  onKeyDown={(e) => { if (e.key === "Enter") add(sel.id); }} />
                <button className="btn" disabled={!newLabel.trim()} onClick={() => add(sel.id)}>Add</button>
              </div>
              <div className="flex flex-wrap items-center gap-3 pt-1 text-xs">
                {sel.level > 0 && <button className="text-glow" onClick={() => basil.send(`What's the latest on "${sel.label}" in my ${sel.branch} branch?`)}>Ask {NAME} about this</button>}
                {sel.level > 0 && inside.length > 0 && sel.id !== head?.id && <button className="text-dim hover:text-text" onClick={() => go(sel.id)}>Open branch</button>}
                {sel.level > 0 && <button className="ml-auto text-bad hover:underline"
                  onClick={() => void act.run(() => del(`/api/mindmap/nodes/${sel.id}`).then(() => { if (sel.id === head?.id) back(); setSelected(null); reload(); }))}>Put away</button>}
              </div>
            </div>
          </aside>
        )}
      </div>

      {(graph.error || act.error) && <div className="absolute bottom-14 left-4 z-30 text-xs text-bad">{graph.error || act.error}</div>}
    </div>
  );
}
