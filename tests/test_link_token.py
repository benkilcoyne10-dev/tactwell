"""A sign-in link never overwrites a saved sign-in until Basil has taken its token (security review SR29).
Runs hud/src/api.ts itself in Node (which strips the types) against a fake browser."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

API = Path(__file__).resolve().parent.parent / "hud" / "src" / "api.ts"
JS = """
const store = new Map(Object.entries(SAVED));
globalThis.localStorage = { getItem: (k) => store.get(k) ?? null, setItem: (k, v) => store.set(k, v) };
globalThis.location = { search: "?token=new", href: "http://basil.test/?token=new", origin: "http://basil.test" };
globalThis.history = { state: null, replaceState: () => { location.search = ""; } };
const sent = [];
globalThis.fetch = async (path, init) => {
  sent.push(init.headers.get("X-Basil-Token"));
  return new Response('{"ticket":"t"}', { status: path === "/api/ws-ticket" ? TICKET : STATUS });
};
const { api } = await import(URL_OF_API);
await api(PATH).catch(() => {});
const savedAfterFirst = store.get("basil.token");
await api("/api/state").catch(() => {});
console.log(JSON.stringify({ sent, savedAfterFirst }));
"""


def run(saved: dict, status: int, path: str = "/api/ws-ticket", ticket: int = 0) -> dict:
    node = shutil.which("node")
    if not node:
        pytest.skip("node isn't installed")
    js = (JS.replace("SAVED", json.dumps(saved)).replace("STATUS", str(status)).replace("TICKET", str(ticket or status))
          .replace("URL_OF_API", json.dumps(API.as_uri())).replace("PATH", json.dumps(path)))
    out = subprocess.run([node, "--input-type=module", "-e", js], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout.strip().splitlines()[-1])


def test_a_refused_link_leaves_the_saved_sign_in_alone() -> None:
    got = run({"basil.token": "good"}, 401)
    assert got == {"sent": ["new", "good"], "savedAfterFirst": "good"}


def test_a_link_that_works_replaces_the_saved_sign_in() -> None:
    got = run({"basil.token": "good"}, 200)
    assert got == {"sent": ["new", "new"], "savedAfterFirst": "new"}


def test_a_route_anyone_can_call_does_not_prove_a_token() -> None:
    # the ticket is what proves it: here the PC can't give one, and the open route's answer counts for nothing
    assert run({"basil.token": "good"}, 200, "/api/ping", ticket=500)["savedAfterFirst"] == "good"


def test_a_link_is_tried_once_before_anything_else_is_sent() -> None:
    got = run({"basil.token": "good"}, 200, "/api/ping", ticket=401)
    assert got == {"sent": ["new", "good", "good"], "savedAfterFirst": "good"}


def test_a_first_sign_in_is_saved_at_once() -> None:
    assert run({}, 200, "/api/ping")["savedAfterFirst"] == "new"
