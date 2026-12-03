// Slim the built stylesheet for the browsers Basil actually runs on (Android Chrome on the phone, the Galaxy Tab's
// WebView, Chrome/Edge on the PC: all current). Run by the `basil-css-slim` plugin in vite.config.ts on every build.
//
// Tailwind 4 writes two kinds of fallbacks those browsers never use:
// 1. Every opacity colour (`bg-accent/20`, `text-text/70`) is written twice: a precomputed hex first, then the real
//    rule inside `@supports (color:color-mix(in lab, red, red)){…}`. color-mix has shipped in Chrome since 111
//    (2023), so the wrapper is unwrapped and the hex fallback in front of it dropped. The color-mix rule is the one
//    that follows the theme (daylight mode redefines the colour variables), so it's the one kept.
// 2. `@layer properties{@supports (old Safari / old Firefox){…}}` re-declares every `--tw-*` variable for browsers
//    without @property. The block is emptied; the layer itself stays so the cascade order doesn't move.
// Both are pure removals of rules a color-mix/@property browser already overrides, so nothing renders differently.

import { createHash } from "node:crypto";

const MIX = "@supports (color:color-mix(in lab, red, red)){";

/** Index just past the `}` that closes the block whose `{` is at `open`. */
function closeOf(css, open) {
  let depth = 0;
  for (let i = open; i < css.length; i++) {
    if (css[i] === "{") depth++;
    else if (css[i] === "}" && --depth === 0) return i + 1;
  }
  return -1;
}

/** `sel{prop:value}` directly in front of `end` (one declaration), or null. */
function ruleBefore(css, end) {
  if (css[end - 1] !== "}") return null;
  const open = css.lastIndexOf("{", end - 1);
  if (open < 0) return null;
  const body = css.slice(open + 1, end - 1);
  if (body.includes(";") || body.includes("{") || body.includes("}")) return null;
  let start = open;
  while (start > 0 && css[start - 1] !== "}" && css[start - 1] !== "{" && css[start - 1] !== ";") start--;
  const sel = css.slice(start, open);
  const colon = body.indexOf(":");
  if (!sel || sel.startsWith("@") || colon < 0) return null;
  return { start, sel, prop: body.slice(0, colon) };
}

/** Unwrap every color-mix @supports block and drop the hex fallback written just before it. */
export function unwrapColorMix(css) {
  let out = "";
  let i = 0;
  for (;;) {
    const at = css.indexOf(MIX, i);
    if (at < 0) return out + css.slice(i);
    const open = at + MIX.length - 1;
    const end = closeOf(css, open);
    if (end < 0) return out + css.slice(i);
    const inner = css.slice(open + 1, end - 1);
    let head = css.slice(i, at);
    // the fallback is dropped only when the block re-declares the same property on the same selector
    const fb = ruleBefore(head, head.length);
    const m = fb && inner.match(/^([^{}]+)\{([^:{};]+):[^{};]+\}$/);
    if (fb && m && m[1] === fb.sel && m[2] === fb.prop) head = head.slice(0, fb.start);
    out += head + inner;
    i = end;
  }
}

/** Empty the `@layer properties` block's no-@property fallback, keeping the layer's place in the order. */
export function emptyPropertiesLayer(css) {
  const at = css.indexOf("@layer properties{");
  if (at < 0) return css;
  const open = at + "@layer properties".length;
  const end = closeOf(css, open);
  if (end < 0) return css;
  return css.slice(0, at) + "@layer properties{}" + css.slice(end);
}

// -webkit- copies Chrome hasn't needed for years (backdrop-filter since 76, text-decoration-* since 57, user-select
// since 54), dropped only where the unprefixed declaration follows in the same rule. Never app-region (Chrome only
// knows the prefixed one), mask-* or line-clamp.
const STALE_PREFIXES = ["backdrop-filter", "text-decoration-color", "text-decoration", "user-select"];
const PREFIX_RE = new RegExp(`-webkit-(${STALE_PREFIXES.join("|")}):[^;{}]+;(?=\\1:)`, "g");

/** Drop a stale -webkit- declaration when the same property, unprefixed, comes right after it. */
export function dropStalePrefixes(css) {
  return css.replace(PREFIX_RE, "");
}

/** A rule body's declarations, split on the `;` that end them (never one inside quotes or parentheses). */
function declarations(body) {
  const out = [];
  let depth = 0, quote = "", from = 0;
  for (let i = 0; i < body.length; i++) {
    const ch = body[i];
    if (quote) { if (ch === "\\") i++; else if (ch === quote) quote = ""; }
    else if (ch === '"' || ch === "'") quote = ch;
    else if (ch === "(") depth++;
    else if (ch === ")") depth--;
    else if (ch === ";" && depth === 0) { out.push(body.slice(from, i)); from = i + 1; }
  }
  out.push(body.slice(from));
  return out;
}

/** Lightning CSS writes some prefixed copies more than once in one rule (`-webkit-mask-composite:xor` four times
 * in `.beam:after`). A declaration identical to a later one in the same rule is dropped: the later copy is the one
 * that wins either way, so nothing renders differently. Only innermost blocks are touched. */
export function dedupeDeclarations(css) {
  return css.replace(/\{([^{}]*)\}/g, (whole, body) => {
    const ds = declarations(body);
    const kept = ds.filter((d, i) => !d || ds.indexOf(d, i + 1) < 0);
    return kept.length === ds.length ? whole : `{${kept.join(";")}}`;
  });
}

/** Tailwind's output keeps a space after every comma in values (`color-mix(in oklab, var(--x) 20%, transparent)`);
 * a comma needs none. Strings and url(…) are left exactly as written. */
export function tightenCommas(css) {
  let out = "";
  let i = 0;
  while (i < css.length) {
    const ch = css[i];
    if (ch === '"' || ch === "'") {
      let j = i + 1;
      while (j < css.length && css[j] !== ch) j += css[j] === "\\" ? 2 : 1;
      out += css.slice(i, j + 1);
      i = j + 1;
    } else if (css.startsWith("url(", i)) {
      const j = css.indexOf(")", i);
      const end = j < 0 ? css.length : j + 1;
      out += css.slice(i, end);
      i = end;
    } else if (ch === "," && css[i + 1] === " ") {
      out += ",";
      i += 2;
      while (css[i] === " ") i++;
    } else {
      out += ch;
      i++;
    }
  }
  return out;
}

/** Inside calc(), `*` and `/` need no spaces (only `+` and `-` do): `calc(var(--spacing) * 9)` → `calc(var(--spacing)*9)`.
 * Only calc() is touched, so a selector like `.a * .b` keeps its spaces. */
export function tightenCalc(css) {
  let out = "";
  let i = 0;
  for (;;) {
    const at = css.indexOf("calc(", i);
    if (at < 0) return out + css.slice(i);
    let depth = 0;
    let j = at + 4;
    for (; j < css.length; j++) {
      if (css[j] === "(") depth++;
      else if (css[j] === ")" && --depth === 0) break;
    }
    if (j >= css.length) return out + css.slice(i);
    out += css.slice(i, at) + css.slice(at, j + 1).replace(/ ([*/]) /g, "$1");
    i = j + 1;
  }
}

/** Tailwind writes every size as `calc(var(--spacing)*4)`. When the stylesheet defines --spacing exactly once, in rem
 * (nothing redefines it), each of those is a constant and is written as one: `1rem`. Zero keeps its unit, which
 * calc() needs. Any second definition, or another unit, and the stylesheet is left as it was. */
export function foldSpacing(css) {
  const defs = css.match(/--spacing:[^;}]+/g) ?? [];
  const one = defs.length === 1 && defs[0].match(/^--spacing:(\d*\.?\d+)rem$/);
  if (!one) return css;
  return css.replace(/calc\(var\(--spacing\)\*(-?\d*\.?\d+)\)/g,
    (_, n) => `${String(+(Number(one[1]) * Number(n)).toFixed(5)).replace(/^(-?)0\./, "$1.")}rem`);
}

/** Tailwind's own variables (`--tw-translate-x`) are named hundreds of times and only its CSS reads them (a test
 * keeps `--tw-` out of src/), so they get a two-character prefix: about 1 KB off the build. */
export function shortVars(css) {
  return css.replace(/--tw-/g, "--_");
}

/** Some of those variables are set by a utility (`.tracking-wide` sets `--tw-tracking`) and read by nothing in the
 * build: their declarations and @property rules go, about 1 KB. A name is dropped only when every mention of it,
 * here and in every other built file, is a declaration or its @property rule. */
export function dropUnreadVars(css, taken = "") {
  const all = `${css}\n${taken}`;
  const read = new Set();
  for (const m of all.matchAll(/--(?:_|tw-)([\w-]+)/g)) {
    const before = all.slice(Math.max(0, m.index - 10), m.index);
    const declared = /[{;]$/.test(before) && all[m.index + m[0].length] === ":";
    if (!declared && before !== "@property ") read.add(m[1]);
  }
  return css
    .replace(/@property --_([\w-]+)\{[^{}]*\}/g, (rule, n) => (read.has(n) ? rule : ""))
    .replace(/\{([^{}]*)\}/g, (whole, body) => {
      const ds = declarations(body);
      const kept = ds.filter((d) => { const m = d.match(/^--_([\w-]+):/); return !m || read.has(m[1]); });
      return kept.length === ds.length ? whole : `{${kept.join(";")}}`;
    });
}

/** Theme constants (`--font-weight-semibold:600`,`--default-transition-duration:.15s`) are written once in
 * `:root` and read by name hundreds of times: each `var(--name)` becomes the value, about 2 KB off the build. Only a
 * variable defined exactly once, with a literal value, and never a colour (daylight redefines those) or a `--tw-`
 * one. `taken` is every other built file's text: a script may set a name found there, so it's left alone. */
export function foldTheme(css, taken = "") {
  const defs = new Map();
  for (const [, name] of css.matchAll(/(?<=[;{])(--[\w-]+):/g)) defs.set(name, (defs.get(name) ?? 0) + 1);
  let out = css;
  for (const [, body] of css.matchAll(/:root,:host\{([^{}]*)\}/g)) {
    for (const [decl, name, value] of body.matchAll(/(?<=^|;)(--[\w-]+):([^;"']+)(?:;|$)/g)) {
      if (defs.get(name) !== 1 || /^--(tw-|color-)/.test(name) || value.includes("var(") || taken.includes(name)) continue;
      const use = `var(${name})`;
      if (!out.includes(use)) continue;
      out = out.split(use).reduce((a, b) => a + (a.endsWith(")") ? " " : "") + value + (/^([\w.(-]|$)/.test(b) ? " " : "") + b);
      if (!out.includes(`var(${name},`)) out = out.replace(decl, ""); // a use with a fallback still needs it
    }
  }
  return out;
}

/** What's left of those names is still long (`--_gradient-via-position`, hundreds of uses): each becomes `--_` and one
 * or two letters, most used first, about 4 KB off the build. A name any other built file mentions keeps its name, and
 * no letter is handed out that is already taken. */
export function letterVars(css, taken = "") {
  const uses = new Map();
  for (const [, n] of css.matchAll(/--_([\w-]+)/g)) uses.set(n, (uses.get(n) ?? 0) + 1);
  const abc = [..."abcdefghijklmnopqrstuvwxyz"];
  const free = [...abc, ...abc.flatMap((a) => abc.map((b) => a + b))]
    .filter((n) => !uses.has(n) && !taken.includes(`--_${n}`));
  const names = new Map();
  for (const [n] of [...uses].sort((a, b) => b[1] - a[1])) {
    if (n.length > 2 && !taken.includes(`--_${n}`) && !taken.includes(`--tw-${n}`) && free.length) names.set(n, free.shift());
  }
  return css.replace(/--_([\w-]+)/g, (whole, n) => (names.has(n) ? `--_${names.get(n)}` : whole));
}

export function slimCss(css, taken = "") {
  return letterVars(dropUnreadVars(shortVars(foldTheme(foldSpacing(tightenCalc(tightenCommas(dropStalePrefixes(dedupeDeclarations(emptyPropertiesLayer(unwrapColorMix(css))))))), taken)), taken), taken);
}

/** A slimmed stylesheet's new name: Vite hashed the file before it was slimmed, and the server lets phones keep
 * assets for good (and precompress.mjs skips names it has already compressed), so the name must change with the
 * content. `assets/index-3qOclUOC.css` → `assets/index-<8 hex of the slimmed bytes>.css`. */
export function renamed(fileName, css) {
  const hash = createHash("sha256").update(css).digest("hex").slice(0, 8);
  return fileName.replace(/-[\w-]{6,}\.css$/, "") + `-${hash}.css`;
}

/** Vite plugin: slim every emitted stylesheet, rename it for its new content and update everything that names it. */
export function cssSlim() {
  return {
    name: "basil-css-slim",
    apply: "build",
    enforce: "post",
    generateBundle(_options, bundle) {
      const moves = [];
      for (const [key, file] of Object.entries(bundle)) {
        if (file.type !== "asset" || !file.fileName.endsWith(".css")) continue;
        const src = typeof file.source === "string" ? file.source : new TextDecoder().decode(file.source);
        const taken = Object.values(bundle).filter((o) => o !== file)
          .map((o) => (o.type === "chunk" ? o.code : typeof o.source === "string" ? o.source : "")).join("\n");
        const slim = slimCss(src, taken);
        if (slim === src) continue;
        moves.push([key, file.fileName, renamed(file.fileName, slim), slim]);
      }
      for (const [key, from, to, slim] of moves) {
        // Rolldown ignores assignments into the bundle: drop the old file and emit the slim one under its new name
        delete bundle[key];
        this.emitFile({ type: "asset", fileName: to, source: slim });
        const base = (p) => p.slice(p.lastIndexOf("/") + 1);
        for (const other of Object.values(bundle)) {
          if (other.type === "chunk") {
            other.code = other.code.split(base(from)).join(base(to));
            if (other.viteMetadata?.importedCss?.has(from)) {
              other.viteMetadata.importedCss.delete(from);
              other.viteMetadata.importedCss.add(to);
            }
          } else if (typeof other.source === "string") {
            other.source = other.source.split(base(from)).join(base(to));
          }
        }
      }
    },
  };
}
