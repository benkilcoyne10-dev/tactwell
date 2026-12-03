// Basil's own components call React's JSX functions directly.
//
// React ships `react/jsx-runtime` as CommonJS, so the bundler writes every element of every component as
// `(0,l.jsx)(…)` to keep CommonJS calling rules: eight characters of wrapping on each of about 4,500 elements.
// Pointing the app's own imports at a tiny ES module that re-exports the same three functions lets the minifier
// write `u(…)` instead. Same functions, same arguments; only the build is changed (the dev server isn't).
// Measured Nov 29: about 36 KB off a 1,000 KB build.
//
// Most elements pass only a className, or a className and children. Those calls are also rewritten to a helper that
// takes the two as plain arguments, so `{className:` and `,children:` aren't written thousands of times. The helper
// builds the same props object, in the same order. Anything else (a key, another prop, a spread) is left as it was.

import { parseAst } from "rolldown/parseAst";

const SOURCE = "react/jsx-runtime";
export const SHIM = "\0basil-jsx";

export const SHIM_CODE = `import * as runtime from "${SOURCE}";
export const jsx = runtime.jsx, jsxs = runtime.jsxs, Fragment = runtime.Fragment;
export const jc = (t, c) => runtime.jsx(t, { className: c });
export const jk = (t, c, k) => runtime.jsx(t, { className: c, children: k });
export const js = (t, c, k) => runtime.jsxs(t, { className: c, children: k });
`;

// helper by (runtime function, number of props)
const HELPERS = { "jsx 1": "jc", "jsx 2": "jk", "jsxs 2": "js" };
const KEYS = ["className", "children"];
// the text around each value must be exactly this, so parentheses or comments there leave the call alone
const GAPS = [/^\{\s*className:\s*$/, /^\s*,\s*children:\s*$/];
const TAIL = /^\s*,?\s*\}$/;

/** Rewrite a compiled module's className/children calls, or return null when there are none. */
export function compactJsx(code) {
  const ast = parseAst(code);
  const runtime = new Map(); // local name -> "jsx" | "jsxs"
  for (const node of ast.body) {
    if (node.type !== "ImportDeclaration" || node.source.value !== SOURCE) continue;
    for (const s of node.specifiers) {
      const name = s.imported?.name;
      if (name === "jsx" || name === "jsxs") runtime.set(s.local.name, name);
    }
  }
  if (!runtime.size) return null;
  const edits = []; // [start, end, text], never overlapping
  const used = new Set();
  const visit = (node) => {
    if (Array.isArray(node)) return node.forEach(visit);
    if (!node || typeof node !== "object") return;
    if (node.type === "CallExpression") rewrite(node);
    for (const value of Object.values(node)) if (value && typeof value === "object") visit(value);
  };
  const rewrite = ({ callee, arguments: args }) => {
    const fn = callee.type === "Identifier" && runtime.get(callee.name);
    if (!fn || args.length !== 2 || args[1].type !== "ObjectExpression") return;
    const [, obj] = args;
    const props = obj.properties;
    const helper = HELPERS[`${fn} ${props.length}`];
    if (!helper) return;
    const plain = props.every((p, i) => p.type === "Property" && p.kind === "init" && !p.computed && !p.shorthand
      && !p.method && p.key.name === KEYS[i]);
    if (!plain) return;
    let from = obj.start;
    const gaps = [];
    for (const [i, p] of props.entries()) {
      if (!GAPS[i].test(code.slice(from, p.value.start))) return;
      gaps.push([from, p.value.start, i ? "," : ""]);
      from = p.value.end;
    }
    if (!TAIL.test(code.slice(from, obj.end))) return;
    used.add(helper);
    edits.push([callee.start, callee.end, `__${helper}`], ...gaps, [from, obj.end, ""]);
  };
  visit(ast.body);
  if (!edits.length) return null;
  edits.sort((a, b) => a[0] - b[0]);
  let out = "";
  let at = 0;
  for (const [start, end, text] of edits) {
    out += code.slice(at, start) + text;
    at = end;
  }
  const names = [...used].map((h) => `${h} as __${h}`).join(", ");
  return `${out}${code.slice(at)}\nimport { ${names} } from "${SOURCE}";\n`;
}

/** Vite plugin: only imports made by files under src/ are redirected; React's own code is left alone. */
export function jsxDirect() {
  return {
    name: "basil-jsx-direct",
    apply: "build",
    enforce: "pre",
    resolveId(source, importer) {
      return source === SOURCE && /[\\/]src[\\/]/.test(importer ?? "") ? SHIM : null;
    },
    load(id) {
      return id === SHIM ? SHIM_CODE : null;
    },
    transform: {
      order: "post", // after the JSX is compiled
      handler(code, id) {
        if (!/[\\/]src[\\/][^?]*\.tsx?$/.test(id)) return null;
        const out = compactJsx(code);
        return out && { code: out, map: null };
      },
    },
  };
}
