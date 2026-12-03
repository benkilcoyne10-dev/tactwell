import { test } from "node:test";
import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { dedupeDeclarations, dropStalePrefixes, dropUnreadVars,emptyPropertiesLayer, foldSpacing, foldTheme, letterVars, renamed, slimCss, tightenCalc, tightenCommas, unwrapColorMix } from "../scripts/cssslim.mjs";

test("cssslim: an identical declaration repeated in one rule keeps only its last copy", () => {
  assert.equal(dedupeDeclarations(".b:after{-webkit-mask-composite:xor;z-index:5;-webkit-mask-composite:xor;mask-composite:exclude}"),
    ".b:after{z-index:5;-webkit-mask-composite:xor;mask-composite:exclude}");
  // the same property with a different value is a real fallback: both stay, in order
  assert.equal(dedupeDeclarations("a{color:red;color:var(--x)}"), "a{color:red;color:var(--x)}");
  // a ; inside quotes or parentheses doesn't split a declaration
  assert.equal(dedupeDeclarations('a{content:";";content:";"}'), 'a{content:";"}');
  assert.equal(dedupeDeclarations("a{background:url(data:x;y);background:url(data:x;z)}"),
    "a{background:url(data:x;y);background:url(data:x;z)}");
  // nested blocks: only the innermost bodies are touched; CSS with no repeats comes back as is
  assert.equal(dedupeDeclarations("@media (x){a{b:1;b:1}}"), "@media (x){a{b:1}}");
  assert.equal(dedupeDeclarations("a{b:1;}"), "a{b:1;}");
});

test("cssslim: a --tw variable nothing reads goes, one read anywhere stays", () => {
  const css = '@property --_a{syntax:"*";inherits:false}@property --_b{syntax:"*";inherits:false}.x{--_a:1;--_b:2;top:var(--_b)}.y{--_a:3}';
  assert.equal(dropUnreadVars(css), '@property --_b{syntax:"*";inherits:false}.x{--_b:2;top:var(--_b)}.y{}');
  // read by another file (under either name), named in a transition list, or set by a script: kept
  assert.equal(dropUnreadVars(".y{--_a:3}", ".z{top:var(--tw-a,0)}"), ".y{--_a:3}");
  assert.equal(dropUnreadVars(".y{--_a:3;transition-property:color,--_a}"), ".y{--_a:3;transition-property:color,--_a}");
  assert.equal(dropUnreadVars(".y{--_a:3}", 'el.style.setProperty("--_a","1")'), ".y{--_a:3}");
});

test("cssslim: after the dedupe, the stale -webkit-text-decoration copies go too", () => {
  const css = "a{color:inherit;-webkit-text-decoration:inherit;-webkit-text-decoration:inherit;-webkit-text-decoration:inherit;text-decoration:inherit}";
  assert.equal(slimCss(css), "a{color:inherit;text-decoration:inherit}");
});

// The build drops Tailwind's fallbacks for browsers without color-mix/@property (hud/scripts/cssslim.mjs), keeping
// the color-mix rule that follows daylight mode's colour variables.

const MIX = "@supports (color:color-mix(in lab, red, red)){";

test("an opacity colour keeps only its color-mix rule", () => {
  const css = `.a{color:red}.bg-x\\/20{background-color:#ff000033}${MIX}.bg-x\\/20{background-color:color-mix(in oklab, var(--color-x) 20%, transparent)}}.b{color:blue}`;
  assert.equal(unwrapColorMix(css),
    ".a{color:red}.bg-x\\/20{background-color:color-mix(in oklab, var(--color-x) 20%, transparent)}.b{color:blue}");
});

test("a fallback with other declarations is kept; only the wrapper goes", () => {
  const css = `.tile{display:grid;background:var(--hue,#9ba1a8)}${MIX}.tile{background:color-mix(in srgb, var(--hue) 15%, transparent)}}`;
  assert.equal(unwrapColorMix(css),
    ".tile{display:grid;background:var(--hue,#9ba1a8)}.tile{background:color-mix(in srgb, var(--hue) 15%, transparent)}");
});

test("a different selector or property in front isn't mistaken for the fallback", () => {
  const other = `.a{color:#fff}${MIX}.b{color:color-mix(in oklab, red 5%, transparent)}}`;
  assert.equal(unwrapColorMix(other), ".a{color:#fff}.b{color:color-mix(in oklab, red 5%, transparent)}");
  const prop = `.a{border-color:#fff}${MIX}.a{color:color-mix(in oklab, red 5%, transparent)}}`;
  assert.equal(unwrapColorMix(prop), ".a{border-color:#fff}.a{color:color-mix(in oklab, red 5%, transparent)}");
});

test("blocks nested in @media and @supports unwrap in place", () => {
  const css = `@media (hover:hover){.h:hover{color:#0009}${MIX}.h:hover{color:color-mix(in oklab, var(--c) 60%, transparent)}}}` +
    `@supports (not (x:y)){::placeholder{color:currentColor}${MIX}::placeholder{color:color-mix(in oklab, currentcolor 50%, transparent)}}}`;
  assert.equal(unwrapColorMix(css),
    "@media (hover:hover){.h:hover{color:color-mix(in oklab, var(--c) 60%, transparent)}}" +
    "@supports (not (x:y)){::placeholder{color:color-mix(in oklab, currentcolor 50%, transparent)}}");
});

test("the no-@property fallback empties but the layer keeps its place", () => {
  const css = "@layer properties{@supports (((-webkit-hyphens:none))){*,:before{--tw-x:0;--tw-y:1}}}@layer theme,base;.a{color:red}";
  assert.equal(emptyPropertiesLayer(css), "@layer properties{}@layer theme,base;.a{color:red}");
  assert.equal(emptyPropertiesLayer(".a{color:red}"), ".a{color:red}");
});

test("stale -webkit- copies go only when the unprefixed one follows; app-region and masks stay", () => {
  assert.equal(dropStalePrefixes(".g{-webkit-backdrop-filter:blur(8px);backdrop-filter:blur(8px)}"), ".g{backdrop-filter:blur(8px)}");
  assert.equal(dropStalePrefixes(".u{-webkit-text-decoration-color:red;text-decoration-color:red}"), ".u{text-decoration-color:red}");
  const keep = ".a{-webkit-app-region:drag;app-region:drag}.m{-webkit-mask-image:x;mask-image:x}.o{-webkit-backdrop-filter:blur(2px)}" +
    ".l{-webkit-line-clamp:2;line-clamp:2}";
  assert.equal(dropStalePrefixes(keep), keep);
});

test("commas lose their trailing space, except inside strings and url()", () => {
  assert.equal(tightenCommas(".a{color:color-mix(in oklab, var(--x) 20%, transparent)}"), ".a{color:color-mix(in oklab,var(--x) 20%,transparent)}");
  const kept = `.q:before{content:"a, b"}.r{background:url(data:x, y)}.s{font-family:'Geist, x'}`;
  assert.equal(tightenCommas(kept), kept);
  assert.equal(tightenCommas(`.t{content:"x\\", y"}.u{a:b, c}`), `.t{content:"x\\", y"}.u{a:b,c}`);
});

test("calc() loses the spaces around * and /, never around + and -, and selectors are untouched", () => {
  assert.equal(tightenCalc(".i{height:calc(var(--spacing) * 9)}"), ".i{height:calc(var(--spacing)*9)}");
  assert.equal(tightenCalc(".j{width:calc(calc(100% / 3) + var(--x) * -1)}"), ".j{width:calc(calc(100%/3) + var(--x)*-1)}");
  const kept = ".a * .b{margin:0}.c{grid-area:1 / 2}.d{width:calc(100% - 2px)}";
  assert.equal(tightenCalc(kept), kept);
  assert.equal(tightenCalc(".e{width:calc(1px * 2"), ".e{width:calc(1px * 2");
});

test("spacing sizes become plain rem, only while --spacing has one rem definition", () => {
  const root = ":root{--spacing:.25rem}";
  assert.equal(foldSpacing(`${root}.a{padding:calc(var(--spacing)*4)}.b{margin:calc(var(--spacing)*-3)}.c{top:calc(var(--spacing)*0)}.d{gap:calc(var(--spacing)*.5)}`),
    `${root}.a{padding:1rem}.b{margin:-.75rem}.c{top:0rem}.d{gap:.125rem}`);
  // inside a longer calc() the size still folds, and what isn't a plain multiple is left alone
  assert.equal(foldSpacing(`${root}.e{margin:calc(calc(var(--spacing)*2)*var(--r))}.f{width:var(--spacing)}`),
    `${root}.e{margin:calc(.5rem*var(--r))}.f{width:var(--spacing)}`);
  const redefined = `${root}.wide{--spacing:.3rem}.a{padding:calc(var(--spacing)*4)}`;
  assert.equal(foldSpacing(redefined), redefined);
  const px = ":root{--spacing:4px}.a{padding:calc(var(--spacing)*4)}";
  assert.equal(foldSpacing(px), px);
  assert.equal(slimCss(`${root}.i{height:calc(var(--spacing) * 9)}`), `${root}.i{height:2.25rem}`);
});

test("a slimmed stylesheet gets a new name from its new content", () => {
  const a = renamed("assets/index-3qOclUOC.css", ".a{color:red}");
  assert.match(a, /^assets\/index-[0-9a-f]{8}\.css$/);
  assert.notEqual(a, "assets/index-3qOclUOC.css");
  assert.equal(renamed("assets/index-3qOclUOC.css", ".a{color:red}"), a);
  assert.notEqual(renamed("assets/index-3qOclUOC.css", ".a{color:blue}"), a);
  assert.match(renamed("assets/BodyPage-D5_-INCQ.css", "x"), /^assets\/BodyPage-[0-9a-f]{8}\.css$/);
});

test("Tailwind's variables get the short prefix, and nothing in src/ names them", () => {
  assert.equal(slimCss(".a{--tw-x:1px;left:var(--tw-x)}@property --tw-x{inherits:false}"),
    ".a{--_x:1px;left:var(--_x)}@property --_x{inherits:false}");
  const src = new URL("../src/", import.meta.url);
  for (const name of readdirSync(src, { recursive: true }) as string[]) {
    if (!/\.(tsx?|css)$/.test(name)) continue;
    assert.ok(!readFileSync(new URL(name.replace(/\\/g, "/"), src), "utf8").includes("--tw-"), `${name} names a --tw- variable`);
  }
});

test("cssslim: theme constants are written in place, colours and redefined names are not", () => {
  const css = ":root,:host{--w:600;--d:.15s;--color-ink:#000;--twice:1px;--read:2px}.a{font-weight:var(--w);x:var(--d)var(--d);c:var(--color-ink);--twice:3px;m:var(--twice) var(--read)}";
  assert.equal(foldTheme(css, "style --read"),
    ":root,:host{--color-ink:#000;--twice:1px;--read:2px}.a{font-weight:600;x:.15s .15s;c:var(--color-ink);--twice:3px;m:var(--twice) var(--read)}");
  // a use with a fallback keeps the definition
  assert.equal(foldTheme(":root,:host{--w:600}a{b:var(--w);c:var(--w,1)}"), ":root,:host{--w:600}a{b:600;c:var(--w,1)}");
});

test("CSS with nothing to slim, or a broken block, passes through untouched", () => {
  assert.equal(slimCss(".a{color:red}"), ".a{color:red}");
  const broken = `.a{color:red}${MIX}.a{color:blue}`;
  assert.equal(unwrapColorMix(broken), broken);
});

test("cssslim: long --_ names become letters, ones another file reads keep theirs", () => {
  const css = "@property --_gradient-from{inherits:false}.a{--_x:1;--_gradient-from:red;--_a:2;b:var(--_gradient-from) var(--_shadow);--_shadow:0}";
  assert.equal(letterVars(css), "@property --_b{inherits:false}.a{--_x:1;--_b:red;--_a:2;b:var(--_b) var(--_c);--_c:0}");
  assert.equal(letterVars(".a{--_shadow:0;--_ring:1}", "--_shadow --_a"), ".a{--_shadow:0;--_b:1}");
});
