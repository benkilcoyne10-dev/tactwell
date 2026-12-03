// Mind map 2.0: what the map counts, where everything sits and how the canvas moves. Apart from the component so
// tests run it (tests/mindmap.test.ts). Boxes are in world pixels and never overlap; no link runs under a card.
import type { MapNode } from "./lib.ts";

export type Tally = { open: number; due: number; late: number; quiet: number };
export type Rect = { x: number; y: number; w: number; h: number };
/** `lines`: preview rows on a branch, title lines on an item. `side`: which way a branch faces (-1 left, 1 right). */
export type Box = Rect & { id: number; kind: "center" | "branch" | "head" | "item"; lines: number; side: number };
export type Layout = { boxes: Box[]; links: { id: number; d: string; width: number }[]; bounds: Rect };
export type View = { x: number; y: number; k: number };
export type Point = { x: number; y: number };

export const NARROW = 640; // a stage narrower than this is a phone
export const ITEM_LABEL = 52;
const MIN_K = 0.35, MAX_K = 2.5, READ_K = 0.9;
const clamp = (v: number, lo: number, hi: number) => Math.max(lo, Math.min(hi, v));
const r = (v: number) => Math.round(v * 10) / 10;

export function daysUntil(due: string | null, now = new Date()): number | null {
  if (!due) return null;
  const d = new Date(due.slice(0, 10) + "T12:00"), t = new Date(now); t.setHours(12, 0, 0, 0);
  return Number.isNaN(d.getTime()) ? null : Math.round((d.getTime() - t.getTime()) / 86400000);
}

export function dueText(days: number, due: string): string {
  if (days < 0) return `${-days}d past date`;
  if (days < 2) return days ? "tomorrow" : "today";
  if (days <= 7) return `in ${days}d`;
  return new Date(due.slice(0, 10) + "T12:00").toLocaleDateString("en-US", { month: "short", day: "numeric" });
}

/** A label cut to glance length: asides in brackets go, then everything after the first break, then whole words. */
export function shortLabel(label: string, max = 34): string {
  const s = label.replace(/\s*\([^)]*\)/g, "").trim() || label.trim();
  if (s.length <= max) return s;
  const head = s.split(/(?::|;|,|\.)\s| [|–—-] /)[0];
  if (head.length >= 8 && head.length <= max) return head;
  const cut = s.slice(0, max - 1), space = cut.lastIndexOf(" ");
  return (space > max * 0.55 ? cut.slice(0, space) : cut).replace(/[\s,;:.|–—-]+$/, "") + "…";
}

/** The live map: children in reading order, deep counts, and the trail from a branch down to any node. */
export function indexMap(nodes: MapNode[], showDone: boolean, stale: number[] = [], now = new Date()) {
  const all = nodes.filter((n) => n.status !== "archived");
  const byId = new Map(all.map((n) => [n.id, n]));
  const root = all.find((n) => n.parent_id === null);
  const quiet = new Set(stale);
  const board = (a: MapNode, b: MapNode) => a.position - b.position || a.id - b.id;
  // open before done, then what's due soonest, then the board's own order
  const when = (n: MapNode) => daysUntil(n.due, now) ?? 1e9;
  const urgent = (a: MapNode, b: MapNode) => +(a.status === "done") - +(b.status === "done") || when(a) - when(b) || board(a, b);
  const children = new Map<number, MapNode[]>();
  for (const n of all) {
    if (n.parent_id === null || (!showDone && n.status === "done")) continue;
    const list = children.get(n.parent_id);
    if (list) list.push(n); else children.set(n.parent_id, [n]);
  }
  // branches keep the board's order, so each stays where the user last saw it
  for (const [id, list] of children) list.sort(id === root?.id ? board : urgent);
  const kids = (id: number) => children.get(id) ?? [];
  const memo = new Map<number, Tally>();
  const tally = (id: number): Tally => {
    let t = memo.get(id);
    if (t) return t;
    memo.set(id, t = { open: 0, due: 0, late: 0, quiet: 0 });
    for (const k of kids(id)) {
      const under = tally(k.id), d = daysUntil(k.due, now), live = k.status === "active";
      t.open += under.open + +(live && id !== root?.id); // the branches themselves aren't things to do
      t.late += under.late + +(live && d !== null && d < 0);
      t.due += under.due + +(live && d !== null && d >= 0 && d <= 7);
      t.quiet += under.quiet + +quiet.has(k.id);
    }
    return t;
  };
  /** Branch first, the node last; empty for the centre. */
  const trail = (id: number): MapNode[] => {
    const out: MapNode[] = [];
    for (let n = byId.get(id); n && n.parent_id !== null && !out.includes(n); n = byId.get(n.parent_id)) out.unshift(n);
    return out;
  };
  const order = all.filter((n) => n.parent_id === root?.id).sort(board).map((n) => n.id);
  /** A branch's place on the board (its colour), the same whether done items show or not. */
  const branchOf = (id: number) => order.indexOf(trail(id)[0]?.id);
  return { all, root, byId, quiet, kids, tally, trail, branchOf, branches: root ? kids(root.id) : [] };
}

function bounded(boxes: Box[], links: Layout["links"]): Layout {
  const x = Math.min(...boxes.map((b) => b.x)), y = Math.min(...boxes.map((b) => b.y));
  return { boxes, links, bounds: { x, y, w: Math.max(...boxes.map((b) => b.x + b.w)) - x, h: Math.max(...boxes.map((b) => b.y + b.h)) - y } };
}

/** The whole map: you in the middle. A wide screen fans the branches out left and right with their next items; a
 * phone stacks them in two columns above and below, the links running down the gap between like transit lines. */
export function overviewLayout(rootId: number, branches: { id: number; open: number; previews: number }[], vw: number, vh: number): Layout {
  const n = branches.length, links: Layout["links"] = [];
  const phone = vw < NARROW, c = phone ? 132 : vw < 900 ? 176 : 216;
  const boxes: Box[] = [{ id: rootId, kind: "center", x: -c / 2, y: -c / 2, w: c, h: c, lines: 0, side: 0 }];
  const add = (b: { id: number; open: number }, box: Omit<Box, "id" | "kind">, d: string) => {
    boxes.push({ id: b.id, kind: "branch", ...box });
    links.push({ id: b.id, d, width: r(2 + Math.min(phone ? 2 : 5, Math.sqrt(b.open))) });
  };
  if (phone) {
    const gap = 28, space = 10, off = c / 2 + 18, count = Math.ceil(n / 2), above = Math.floor(count / 2);
    // a line of "next" under each name while the whole map still fits the screen; a short screen gets compact cards
    const fits = (2 * off + count * 82 + Math.max(0, count - 2) * space) * READ_K <= vh - 20;
    const h = fits ? 82 : 60;
    const w = clamp(Math.floor((vw - 16 - gap) / 2), 150, 180);
    branches.forEach((b, i) => {
      const row = i >> 1, up = row < above, dir = up ? -1 : 1, rank = up ? above - 1 - row : row - above;
      const alone = i === n - 1 && i % 2 === 0; // an odd last branch takes the middle
      const side = alone ? 0 : i % 2 ? 1 : -1;
      const y = up ? -off - (rank + 1) * h - rank * space : off + rank * (h + space);
      const lane = side * Math.min(3 + 4 * rank, gap / 2 - 2), mid = y + h / 2;
      add(b, { x: alone ? -w / 2 : side > 0 ? gap / 2 : -gap / 2 - w, y, w, h, lines: fits ? Math.min(1, b.previews) : 0, side },
        alone ? `M0,${dir * c / 2}V${y}`
          : `M${lane},${r(dir * Math.sqrt((c / 2) ** 2 - lane ** 2))}V${mid - dir * 14}Q${lane},${mid} ${side * gap / 2},${mid}`);
    });
  } else {
    const w = vw < 900 ? 216 : 264, space = 14, split = Math.ceil(n / 2);
    const columns = [branches.slice(0, split), branches.slice(split)];
    const rows = (b: { previews: number }, most: number) => Math.min(most, b.previews);
    const high = (b: { previews: number }, most: number) => 66 + (rows(b, most) ? 6 + rows(b, most) * 24 : 0);
    const tall = (list: typeof branches, most: number) => list.reduce((s, b) => s + high(b, most) + space, -space);
    // as many next items per branch as still read at a glance
    // nothing fits even bare: the most compact cards (they pan), never a row more
    const most = [3, 2, 1, 0].find((m) => Math.max(c, ...columns.map((l) => tall(l, m))) * READ_K <= vh - 64) ?? 0;
    const gap = clamp(Math.floor((vw - 2 * w - c) / 2) - 24, 56, 132);
    columns.forEach((list, col) => {
      const side = col ? 1 : -1, total = tall(list, most);
      let y = -total / 2;
      for (const b of list) {
        const h = high(b, most), mid = y + h / 2, t = Math.min(1, Math.abs(mid) / Math.max(total / 2, c));
        // the fan: the farther from the middle row, the closer in, so a link never passes under a nearer card
        const inner = r(c / 2 + gap - (gap - 28) * t * t), end = side * inner;
        const len = Math.hypot(end, mid), sx = r(end / len * c / 2), sy = r(mid / len * c / 2), bend = r((sx + end) / 2);
        add(b, { x: side > 0 ? inner : -inner - w, y, w, h, lines: rows(b, most), side },
          `M${sx},${sy}C${bend},${sy} ${bend},${mid} ${end},${mid}`);
        y += h + space;
      }
    });
  }
  return bounded(boxes, links);
}

/** One branch (or anything with items inside): its card on top, the items in as many columns as fit, each column
 * hanging from its own spine. */
export function focusLayout(headId: number, items: { id: number; chars: number; meta: boolean }[], vw: number): Layout {
  const phone = vw < NARROW, pitch = 36, indent = 22, headH = 100;
  const w = phone ? clamp(vw - 16 - indent, 260, 400) : 264;
  const cols = phone ? 1 : clamp(Math.floor((vw - 32) / (w + pitch)), 1, Math.min(4, items.length) || 1);
  const total = cols * (w + pitch) - pitch + indent, left = -total / 2, headW = phone ? total : 360;
  const boxes: Box[] = [{ id: headId, kind: "head", x: -headW / 2, y: 0, w: headW, h: headH, lines: 2, side: 0 }];
  const links: Layout["links"] = [], ends: number[] = Array(cols).fill(headH + 40);
  const perLine = Math.floor((w - 40) / 7.6);
  for (const item of items) {
    const col = ends.indexOf(Math.min(...ends)), x = left + indent + col * (w + pitch), y = ends[col];
    const lines = item.chars > perLine ? 2 : 1, h = Math.max(48, 22 + lines * 19 + (item.meta ? 24 : 0));
    const mid = y + h / 2, spine = x - 14, from = phone ? spine : 0;
    boxes.push({ id: item.id, kind: "item", x, y, w, h, lines, side: 1 });
    links.push({ id: item.id, width: 2, d: `M${from},${headH}C${from},${headH + 20} ${spine},${headH + 8} ${spine},${headH + 28}V${mid - 12}Q${spine},${mid} ${x},${mid}` });
    ends[col] = y + h + 10;
  }
  return bounded(boxes, links);
}

/** The view that shows a layout: as big as fits, never too small to read if the width allows. What's still too tall
 * pans: a branch from its top, the whole map from its centre. screen = world × k + (x, y) */
export function fitView(b: Rect, vw: number, vh: number, anchor: "center" | "top"): View {
  const wide = (vw - 20) / b.w, high = (vh - 60) / b.h; // the bottom strip is the zoom buttons'
  const k = clamp(Math.max(Math.min(wide, high, 1.3), Math.min(READ_K, wide)), MIN_K, 1.3);
  const x = vw / 2 - (b.x + b.w / 2) * k;
  if (b.h * k <= vh - 20) return { k, x, y: Math.max(10 - b.y * k, (vh - 40) / 2 - (b.y + b.h / 2) * k) };
  return { k, x, y: anchor === "top" ? 10 - b.y * k : vh / 2 };
}

export function zoomAt(v: View, px: number, py: number, factor: number): View {
  const k = clamp(v.k * factor, MIN_K, MAX_K), f = k / v.k;
  return { k, x: px - (px - v.x) * f, y: py - (py - v.y) * f };
}

/** One step of a drag (one finger) or a pinch (two): move with the fingers, zoom about the point between them. */
export function gesture(v: View, before: Point[], after: Point[]): View {
  const mid = (p: Point[]) => p.length > 1 ? { x: (p[0].x + p[1].x) / 2, y: (p[0].y + p[1].y) / 2 } : p[0];
  const spread = (p: Point[]) => p.length > 1 ? Math.hypot(p[0].x - p[1].x, p[0].y - p[1].y) : 0;
  const a = mid(before), b = mid(after), s = spread(before);
  const moved = { k: v.k, x: v.x + b.x - a.x, y: v.y + b.y - a.y };
  return s ? zoomAt(moved, b.x, b.y, spread(after) / s) : moved;
}

/** Keep at least a thumb's width of the map on screen, so it can't be flung out of sight. */
export function clampView(v: View, b: Rect, vw: number, vh: number): View {
  return {
    k: v.k,
    x: clamp(v.x, 80 - (b.x + b.w) * v.k, vw - 80 - b.x * v.k),
    y: clamp(v.y, 80 - (b.y + b.h) * v.k, vh - 80 - b.y * v.k),
  };
}

/** The smallest pan that shows a box clear of whatever covers the right or bottom of the stage. */
export function reveal(v: View, b: Rect, vw: number, vh: number, right = 0, bottom = 0): View {
  const shift = (at: number, size: number, room: number) => Math.max(8, Math.min(at, room - 8 - size)) - at;
  return {
    k: v.k,
    x: v.x + shift(v.x + b.x * v.k, b.w * v.k, vw - right),
    y: v.y + shift(v.y + b.y * v.k, b.h * v.k, vh - bottom),
  };
}
