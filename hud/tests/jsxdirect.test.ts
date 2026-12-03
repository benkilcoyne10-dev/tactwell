import { test } from "node:test";
import assert from "node:assert/strict";
import { compactJsx, jsxDirect, SHIM, SHIM_CODE } from "../scripts/jsxdirect.mjs";

// The build points Basil's own JSX imports at an ES re-export of React's runtime (hud/scripts/jsxdirect.mjs).

test("only imports from Basil's own src files are redirected, so the shim can't import itself", () => {
  const plugin = jsxDirect();
  assert.equal(plugin.resolveId("react/jsx-runtime", "C:/basil/hud/src/components/Unblock.tsx"), SHIM);
  assert.equal(plugin.resolveId("react/jsx-runtime", "C:\\basil\\hud\\src\\App.tsx"), SHIM);
  assert.equal(plugin.resolveId("react/jsx-runtime", SHIM), null);
  assert.equal(plugin.resolveId("react/jsx-runtime", "C:/basil/hud/node_modules/react-dom/index.js"), null);
  assert.equal(plugin.resolveId("react/jsx-runtime", undefined), null);
  assert.equal(plugin.resolveId("react", "C:/basil/hud/src/App.tsx"), null);
  assert.equal(plugin.apply, "build");
});

test("the shim hands on exactly the three things the JSX transform imports", () => {
  const plugin = jsxDirect();
  assert.equal(plugin.load(SHIM), SHIM_CODE);
  assert.equal(plugin.load("other"), null);
  assert.match(SHIM_CODE, /from "react\/jsx-runtime"/);
  for (const name of ["jsx", "jsxs", "Fragment"]) assert.match(SHIM_CODE, new RegExp(`\\b${name} = runtime\\.${name}\\b`));
});

const HEAD = 'import { jsx as _jsx, jsxs as _jsxs, Fragment as _F } from "react/jsx-runtime";\n';

/** Run a compiled snippet with a fake runtime that records exactly what React would be handed. */
function run(code: string) {
  const call = (fn: string) => (...a: unknown[]) => [fn, ...a.map((x) => structuredClone(x))];
  const runtime = { jsx: call("jsx"), jsxs: call("jsxs"), Fragment: "F" };
  const shim = SHIM_CODE.replace(/^import .*$/m, "").replace(/export const/g, "const");
  const body = code.replace(/^import .*$/gm, "");
  return new Function("runtime", `${shim}
    const _jsx = jsx, _jsxs = jsxs, _F = Fragment, __jc = jc, __jk = jk, __js = js;
    ${body}\n return out;`)(runtime);
}

test("className and children calls become helper calls that hand React the same thing", () => {
  const code = HEAD + `const cls = "é 😀";
    const out = [
      _jsx("i", { className: cls }),
      _jsx("b", { className: "x", children: _jsxs("u", {
        className: cls ? "y" : "z",
        children: [_jsx("s", { className: ("a", "b"), children: undefined }), "t"],
      }) }),
      _jsx(_F, { children: "only children" }),
      _jsx("p", { className: "k", children: 1 }, "key"),
      _jsx("q", { className: "k", id: "n" }),
      _jsx("r", { ...{ className: "s" } }),
      _jsxs("v", { children: [], className: "swapped" }),
    ];`;
  const out = compactJsx(code)!;
  assert.deepEqual(run(out), run(code));
  assert.match(out, /__jc\("i", cls\)/);
  assert.match(out, /__jk\("b", "x",__js\("u", cls/);
  for (const kept of ['_jsx(_F, { children', '_jsx("p", {', '_jsx("q", {', '_jsx("r", {', '_jsxs("v", {']) assert.ok(out.includes(kept), kept);
  assert.match(out, /import \{ [^}]*jc as __jc[^}]*\} from "react\/jsx-runtime";/);
});

test("a module with nothing to rewrite is left alone, and only src files are touched", () => {
  assert.equal(compactJsx('const a = f("i", { className: "x" });'), null);
  assert.equal(compactJsx(HEAD + 'const a = _jsx(C, {});'), null);
  const { handler, order } = jsxDirect().transform;
  assert.equal(order, "post");
  const code = HEAD + 'export const a = _jsx("i", { className: "x" });';
  assert.ok(handler(code, "C:/basil/hud/src/App.tsx")!.code.includes("__jc("));
  assert.equal(handler(code, "C:/basil/hud/node_modules/x/index.js"), null);
});
