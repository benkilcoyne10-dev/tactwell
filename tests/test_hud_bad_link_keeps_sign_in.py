"""A link with a wrong token never costs a phone the sign-in it already has.

api.ts tries a link's token without saving it and, when Basil refuses it, says the saved one is back. But the next
line on the same 401 ran dropRejectedToken(), which deletes the saved token too: one old link signed the phone out.

Where node 22.6 or later is on the PATH the real api.ts runs with stand-ins for the browser; otherwise the source
is read."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

API = Path(__file__).resolve().parent.parent / "hud" / "src" / "api.ts"

HARNESS = r"""
const store = new Map([["basil.token", "saved-good-token"]]);
globalThis.localStorage = { getItem: (k) => (store.has(k) ? store.get(k) : null), setItem: (k, v) => store.set(k, String(v)),
  removeItem: (k) => store.delete(k) };
globalThis.location = { search: "?token=old-link-token", hostname: "basil.example.invalid", protocol: "https:",
  host: "basil.example.invalid", origin: "https://basil.example.invalid", href: "https://basil.example.invalid/?token=old-link-token" };
globalThis.history = { state: null, replaceState: (_s, _t, u) => { location.search = new URL(u, location.origin).search; } };
globalThis.dispatchEvent = () => true;
const sent = [];
globalThis.fetch = async (_path, init) => {
  const tok = new Headers(init.headers).get("X-Basil-Token");
  sent.push(tok);
  const ok = tok === "saved-good-token";
  return new Response(ok ? "{}" : JSON.stringify({ error: "wrong token" }), { status: ok ? 200 : 401 });
};
const api = await import(process.argv[2]);
let first = "ok";
try { await api.api("/api/state"); } catch { first = "refused"; }
let second = "ok";
try { await api.api("/api/state"); } catch { second = "refused"; }
console.log(JSON.stringify({ saved: store.get("basil.token") ?? null, first, second, sent }));
"""


def _node() -> str:
    node = shutil.which("node")
    if not node:
        return ""
    try:
        out = subprocess.run([node, "--version"], capture_output=True, text=True, timeout=30).stdout.strip()
        major, minor = (int(x) for x in out.lstrip("v").split(".")[:2])
    except (OSError, ValueError, subprocess.SubprocessError):
        return ""
    return node if (major, minor) >= (22, 6) else ""


class BadLinkKeepsSignIn(unittest.TestCase):
    def test_the_refusal_of_a_tried_link_never_reaches_the_drop(self) -> None:
        text = API.read_text(encoding="utf-8")
        drop = re.search(r"^\s*if \((.*res\.status === 401.*)\)\s*dropRejectedToken\(\);", text, re.M)
        self.assertIsNotNone(drop)
        self.assertRegex(text, r"let trial = \"\"")  # this version tries a link's token before saving it
        self.assertRegex(drop.group(1), r"!\s*\w*[Tt]ri", "a refused link token also drops the saved one")

    def test_with_node_a_refused_link_leaves_the_saved_token(self) -> None:
        node = _node()
        if not node:
            self.skipTest("node 22.6 or later isn't on the PATH")
        with tempfile.TemporaryDirectory() as tmp:
            harness = Path(tmp) / "harness.mjs"
            harness.write_text(HARNESS, encoding="utf-8")
            run = subprocess.run([node, "--experimental-strip-types", "--no-warnings", str(harness), API.as_uri()],
                                 capture_output=True, text=True, timeout=120)
        self.assertEqual(run.returncode, 0, run.stderr)
        out = json.loads(run.stdout.strip().splitlines()[-1])
        self.assertEqual(out["first"], "ok")  # the old link is tried on its own first, then the saved one goes on
        self.assertEqual(out["saved"], "saved-good-token")
        self.assertEqual(out["second"], "ok")  # and the phone is still signed in
        self.assertEqual(out["sent"], ["old-link-token", "saved-good-token", "saved-good-token"])


if __name__ == "__main__":
    unittest.main()
