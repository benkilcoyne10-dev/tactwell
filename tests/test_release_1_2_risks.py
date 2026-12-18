"""One test per 1.2 item, each on the path most likely to go wrong that nothing else tested.

1 readiness race, 2 Rewind's late batch, 3 Haiku for scheduled write-ups, 4 Hue, 5 Kasa/Tapo, 6 phone web app,
7 hosting, 8 Mac package, 9 Linux/Docker, 10 the downloaded Supertonic voice. No network, no real device, no key.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import hashlib
import io
import json
import re
import ssl
import sys
import time
import types
import wave
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import aiohttp
import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from basil.brain import batch
from basil.brain.jobs import HAIKU, JOB_MODEL_KEY
from basil.brain.local_engine import LocalEngine
from basil.events import EventBus
from basil.skills.registry import ToolRegistry
from basil.usage import BATCH, UsageLedger
from tests.conftest import FakeAnthropic, FakeResponse, text_message
from tests.test_brain_model_identity import _TwoSizes
from tests.test_local_engine import make_brain
from tests.test_tplink import house  # noqa: F401  (the pretend python-kasa fixture)

ROOT = Path(__file__).resolve().parent.parent
CHI = dt.timezone(dt.timedelta(hours=-6))


# ---------------------------------------------------------------- 1. readiness race
class _SwitchingServer(_TwoSizes):
    """Runs the next planned model switch while an inventory ("inv") or size ("show") request is being answered."""

    def __init__(self, sizes: dict[str, int]) -> None:
        super().__init__(sizes)
        self.plan: list[tuple[str, Any]] = []

    def _maybe(self, kind: str) -> None:
        if self.plan and self.plan[0][0] == kind:
            self.plan.pop(0)[1]()

    async def models(self, request: web.Request) -> web.Response:
        self.inventories.append(list(self.listed))
        self._maybe("inv")
        return web.json_response({"data": [{"id": m} for m in self.listed]})

    async def show(self, request: web.Request) -> web.Response:
        self._maybe("show")
        return web.json_response({"parameters": f"num_ctx {self.sizes[(await request.json())['model']]}"})


@pytest.mark.parametrize("plan", [
    ("inv", "inv"), ("inv", "show"), ("show", "inv"), ("show", "show"), ("inv",) * 5,  # 0.1.4: five stay local too
])
async def test_switching_models_twice_mid_turn_with_fallback_on_never_pays_claude(settings, bus, plan) -> None:
    """Fallback on, both models installed: a quick A->B->A while a chat turn checks readiness stays local."""
    claude = FakeAnthropic(script=[text_message("Claude must not run.")], create_replies=[text_message("nor this")])
    async with _SwitchingServer({"model-a": 100_000, "model-b": 100_000}) as fake:
        local = LocalEngine(bus, ToolRegistry(), fake.url, "model-a", lambda: "S")
        local.use("model-a")  # picked on Systems earlier: every turn checks readiness again
        picks = ["model-b", "model-a"] * 3
        fake.plan = [(kind, (lambda m=m: local.use(m))) for kind, m in zip(plan, picks)]
        brain = make_brain(settings, bus, claude, local, "local")
        brain.claude_fallback_fn = lambda: True
        reply = await brain.ask("hi", session="s", source="chat")
        assert reply.engine == "local"
        # 0.2.0 pins the turn's model when it starts: one request, to an installed model; the last pick answers next
        assert len(fake.requests) == 1 and fake.requests[0]["model"] in fake.listed
        fake.plan = []  # no more switches: any left over would land in the next turn
        assert (await brain.ask("again", session="s", source="chat")).engine == "local"
        assert fake.requests[-1]["model"] == local.model  # the model selected last answers the next turn
    assert claude.stream_calls == [] and claude.create_calls == []


# ---------------------------------------------------------------- 2. Rewind: a batch that lands the next day
class _Batches:
    """One accepted batch that has ended with ``outcome``; its message ran on ``model``."""

    def __init__(self, outcome: str, model: str) -> None:
        self.outcome, self.model, self.created, self.asked = outcome, model, 0, 0

    async def create(self, requests: Any) -> Any:
        self.created += 1
        return {"id": "msgbatch_new"}

    async def retrieve(self, batch_id: str) -> Any:
        self.asked += 1
        return {"processing_status": "ended"}

    async def results(self, batch_id: str) -> Any:
        reply = FakeResponse("Written by the batch.")
        reply.model, reply.usage = self.model, {"input_tokens": 9000, "output_tokens": 1000}

        async def lines() -> Any:
            if self.outcome == "succeeded":
                yield {"result": {"type": "succeeded", "message": reply}}
            else:
                yield {"result": {"type": self.outcome}}

        return lines()


@pytest.mark.parametrize("outcome,entry_since", [("succeeded", False), ("succeeded", True), ("errored", False)])
async def test_last_nights_haiku_batch_landing_today_is_counted_once_at_its_own_price(
        db, clock, outcome, entry_since) -> None:
    from basil.brain.jobs import job_costs
    from basil.cos.rewind import Rewind

    night = dt.date(2026, 11, 25)
    batches = _Batches(outcome, HAIKU)
    client = FakeAnthropic()
    client.messages.batches = batches
    ledger = UsageLedger(db, lambda: clock.now().date())
    brain = SimpleNamespace(client=client, available=True, ledger=ledger,
                            settings=SimpleNamespace(model="claude-opus-5-5"))
    db.set_setting(batch.PENDING_PREFIX + f"rewind-{night}", json.dumps({"id": "msgbatch_old", "at": time.time()}))
    kept = {"text": "Refreshed by hand.", "at": time.time()} if entry_since else \
        {"text": "The plain entry.", "at": time.time(), "pending": True}
    db.set_setting(f"rewind.diary.{night}", json.dumps(kept))
    rewind = Rewind(db, clock, brain=brain)

    await rewind.collect_late()
    await rewind.collect_late()  # a further tick finds nothing left to count

    assert batches.created == 0 and client.create_calls == [] and client.stream_calls == []  # never a new charge
    assert not db.get_setting(batch.PENDING_PREFIX + f"rewind-{night}")
    text = json.loads(db.get_setting(f"rewind.diary.{night}"))["text"]
    if outcome == "succeeded":
        assert list(ledger.day()) == [HAIKU + BATCH]  # Haiku's batch price, not the chat model's
        assert ledger.day()[HAIKU + BATCH]["calls"] == 1
        assert text == ("Refreshed by hand." if entry_since else "Written by the batch.")
        jobs = job_costs(db, clock.now().date(), 1)["jobs"]
        assert [(j["purpose"], j["runs"]) for j in jobs] == [("rewind", 1)]
    else:  # an errored batch isn't billed: nothing counted, the plain entry stays
        assert ledger.day() == {} and text == "The plain entry."


# ---------------------------------------------------------------- 3. Haiku switch flipped while a batch waits
@pytest.mark.parametrize("ran_on,switch_now", [("claude-opus-5-5", "haiku"), (HAIKU, "")])
async def test_a_resumed_review_batch_is_priced_at_the_model_that_ran_it(db, bus, clock, ran_on, switch_now) -> None:
    """The Sunday batch was sent, the app restarted, then the Haiku switch changed: the batch picked up on the next
    tick is billed at the model it ran on, or the daily cap would see a tenth of an Opus bill."""
    from basil.cos.review import WeeklyReview

    batches = _Batches("succeeded", ran_on)
    client = FakeAnthropic()
    client.messages.batches = batches
    ledger = UsageLedger(db, lambda: clock.now().date())
    brain = SimpleNamespace(client=client, available=True, ledger=ledger,
                            settings=SimpleNamespace(model="claude-opus-5-5"))
    review = WeeklyReview(db, bus, clock, brain)
    db.set_setting(batch.PENDING_PREFIX + f"review-{review._week_start().isoformat()}",
                   json.dumps({"id": "msgbatch_before_restart", "at": time.time()}))
    db.set_setting(JOB_MODEL_KEY, switch_now)

    with pytest.raises(json.JSONDecodeError):  # the stand-in's words aren't a review; the cost is counted first
        await review._ask({"week": "facts"}, batched=True)

    assert batches.created == 0  # the waiting batch was collected, not sent again
    assert list(ledger.day()) == [ran_on + BATCH]


# ---------------------------------------------------------------- 4. Hue: only the paired bridge gets the key
def _self_signed(folder: Path, name: str) -> tuple[ssl.SSLContext, str]:
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])
    now = dt.datetime.now(dt.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(subject).issuer_name(subject).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now - dt.timedelta(days=1))
            .not_valid_after(now + dt.timedelta(days=30)).sign(key, hashes.SHA256()))
    (folder / f"{name}.crt").write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    (folder / f"{name}.key").write_bytes(key.private_bytes(serialization.Encoding.PEM,
                                                           serialization.PrivateFormat.PKCS8,
                                                           serialization.NoEncryption()))
    context = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
    context.load_cert_chain(folder / f"{name}.crt", folder / f"{name}.key")
    return context, hashlib.sha256(cert.public_bytes(serialization.Encoding.DER)).hexdigest()


async def test_a_bridge_with_another_certificate_never_receives_the_key(tmp_path) -> None:
    from basil.hal.hue import HueHome

    bridge_tls, paired = _self_signed(tmp_path, "bridge")
    _, other = _self_signed(tmp_path, "impostor")
    keys_seen: list[str] = []

    async def resource(request: web.Request) -> web.Response:
        keys_seen.append(request.headers.get("hue-application-key", ""))
        kind = request.match_info["kind"]
        data = [{"id": "l1", "owner": {"rid": "d1"}, "metadata": {"name": "Lamp"}, "on": {"on": True},
                 "dimming": {"brightness": 60.0}}] if kind == "light" else \
            [{"metadata": {"name": "Study"}, "children": [{"rid": "d1"}]}]
        return web.json_response({"errors": [], "data": data})

    app = web.Application()
    app.router.add_get("/clip/v2/resource/{kind}", resource)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0, ssl_context=bridge_tls)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]  # type: ignore[union-attr]
    base = f"https://127.0.0.1:{port}"
    try:
        good = HueHome(EventBus(), {"host": "192.168.1.20", "key": "made-up-key", "sha256": paired}, base=base)
        state = await good.get_state()
        assert state["hardware"] == "hue" and state["rooms"]["study"]["light"] == \
            {"on": True, "brightness": 60, "color": "warm"}
        assert keys_seen == ["made-up-key", "made-up-key"]
        await good.stop()

        keys_seen.clear()
        swapped = HueHome(EventBus(), {"host": "192.168.1.20", "key": "made-up-key", "sha256": other}, base=base)
        state = await swapped.get_state()
        assert state["connected"] is False and state["rooms"] == {}
        with pytest.raises(aiohttp.ClientError):
            await swapped.set_light("study", on=False)
        await swapped.stop()
        assert keys_seen == []  # refused at the handshake: the key was never sent
    finally:
        await runner.cleanup()


# ---------------------------------------------------------------- 5. Kasa/Tapo: a lamp unplugged mid-session
async def test_an_unplugged_device_drops_out_alone_and_comes_back(house) -> None:  # noqa: F811
    from basil.hal import tplink

    home = tplink.KasaHome(EventBus(), ["192.168.1.30", "192.168.1.31"])
    assert set((await home.get_state())["rooms"]) == {"desk_lamp", "fan", "hall"}
    lamp = house["192.168.1.30"]
    asked = len(house["logins"])

    async def unplugged() -> None:
        raise OSError("No route to host")

    lamp.update = unplugged
    state = await home.get_state()
    assert set(state["rooms"]) == {"fan", "hall"} and state["hardware"] == "kasa"  # the strip keeps working
    assert lamp.closed == 1 and "192.168.1.30" not in home._devices  # its old connection is let go once
    await home.set_light("hall", on=True)
    assert house["192.168.1.31"].children[1].calls == [("on",)]
    with pytest.raises(ValueError, match="unknown room"):
        await home.set_light("desk lamp", on=True)
    assert lamp.calls == []

    async def back() -> None:
        return None

    lamp.update = back
    assert set((await home.get_state())["rooms"]) == {"desk_lamp", "fan", "hall"}
    assert len(house["logins"]) > asked  # opened fresh, not through the dead connection
    await home.set_light("desk lamp", on=False)
    assert lamp.calls == [("off",)]
    await home.stop()


# ---------------------------------------------------------------- 6. phone: no token, came through a proxy
async def test_without_a_token_a_phone_through_a_proxy_gets_nothing(settings, fake_client) -> None:
    """Tailscale serve (or any reverse proxy) on this PC connects from 127.0.0.1 and may hand Basil a local Host.
    Its own headers still say the request came from another device, so with no token it gets nothing."""
    from basil.app import BasilApp
    from basil.server import create_app

    settings.api_token = ""
    app = BasilApp(settings, client=fake_client, background=False)
    client = TestClient(TestServer(create_app(app)))
    await client.start_server()
    try:
        here = {"Host": "127.0.0.1:8765"}
        assert (await client.get("/api/state", headers=here)).status == 200  # the HUD on this PC
        for proxied in ({"X-Forwarded-For": "100.64.0.2"}, {"Tailscale-User-Login": "someone@example.com"},
                        {"Forwarded": "for=100.64.0.2"}, {"X-Real-IP": "192.168.1.40"}):
            assert (await client.get("/api/state", headers={**here, **proxied})).status == 403, proxied
            assert (await client.post("/api/chat", json={"text": "hi"}, headers={**here, **proxied})).status == 403
            with pytest.raises(aiohttp.WSServerHandshakeError):
                await client.ws_connect("/ws", headers={**here, **proxied})
    finally:
        await client.close()
        app.db.close()


# ---------------------------------------------------------------- 7. hosting: the deploy check against the app
async def test_the_deploy_check_passes_only_when_the_hosted_app_refuses_strangers(settings, fake_client,
                                                                                  monkeypatch) -> None:
    """The app run the way weeny-start.sh runs it (token set, BASIL_BEHIND_PROXY=1, the host's proxy connecting
    from 127.0.0.1): ``--check`` says safe. The same app without the proxy setting would serve a stranger, and the
    check must say so."""
    from basil.app import BasilApp
    from basil.server import create_app
    from scripts.weeny_deploy import locked

    for name in ("NO_PROXY", "no_proxy"):
        monkeypatch.setenv(name, "127.0.0.1,localhost")
    settings.api_token = "made-up-hosting-token"
    app = BasilApp(settings, client=fake_client, background=False)
    server = TestServer(create_app(app), host="127.0.0.1")
    client = TestClient(server)
    await client.start_server()
    url = f"http://127.0.0.1:{server.port}"
    try:
        monkeypatch.setenv("BASIL_BEHIND_PROXY", "1")
        assert await asyncio.to_thread(locked, url) is True
        assert (await client.get("/api/state", headers={"Host": "localhost:8765"})).status == 401
        assert (await client.get("/api/state", headers={"X-Basil-Token": "made-up-hosting-token"})).status == 200

        monkeypatch.delenv("BASIL_BEHIND_PROXY")
        assert await asyncio.to_thread(locked, url) is False  # "NOT SAFE": the check catches a missing setting
    finally:
        await client.close()
        app.db.close()


# ---------------------------------------------------------------- 8. Mac: the packages the zip leaves out
async def test_without_the_packages_the_mac_zip_leaves_out_the_app_runs_and_says_what_is_missing(
        settings, fake_client, monkeypatch, tmp_path) -> None:
    """build_mac_zip.py drops cryptography, pywebpush and fitparse. The app must start and answer, and the two
    features that need them must say so instead of failing with a server error."""
    sys.path.insert(0, str(ROOT / "scripts"))
    try:
        import build_mac_zip
    finally:
        sys.path.remove(str(ROOT / "scripts"))
    for name in list(sys.modules):
        if name.split(".")[0] in build_mac_zip.DROPPED:
            monkeypatch.delitem(sys.modules, name)
    for name in build_mac_zip.DROPPED:
        monkeypatch.setitem(sys.modules, name, None)  # import fails, as on the Mac

    from basil.app import BasilApp
    from basil.server import create_app

    app = BasilApp(settings, client=fake_client, background=False)
    client = TestClient(TestServer(create_app(app)))
    await client.start_server()
    try:
        here = {"Host": "127.0.0.1:8765"}
        assert (await client.get("/api/state", headers=here)).status == 200
        key = await client.get("/api/push/key", headers=here)
        assert key.status == 503 and "notifications" in (await key.json())["error"].lower()
        fit = tmp_path / "ride.fit"
        fit.write_bytes(b"not really a fit file")
        with pytest.raises(RuntimeError, match="fitparse"):
            app.health.import_fit(fit)
    finally:
        await client.close()
        app.db.close()


# ---------------------------------------------------------------- 9. Linux/Docker: what the image takes in
def _docker_ignored(path: str, patterns: list[str]) -> bool:
    """.dockerignore's rule: the last matching line wins; a match on a folder covers everything in it."""
    def regex(p: str) -> re.Pattern[str]:
        out, i = "", 0
        while i < len(p):
            if p.startswith("**/", i):
                out, i = out + "(?:.*/)?", i + 3
            elif p.startswith("**", i):
                out, i = out + ".*", i + 2
            elif p[i] == "*":
                out, i = out + "[^/]*", i + 1
            elif p[i] == "?":
                out, i = out + "[^/]", i + 1
            else:
                out, i = out + re.escape(p[i]), i + 1
        return re.compile(out + "$")

    parts = path.split("/")
    prefixes = ["/".join(parts[:n]) for n in range(1, len(parts) + 1)]
    ignored = False
    for line in patterns:
        negate = line.startswith("!")
        rx = regex(line.lstrip("!").strip("/"))
        if any(rx.match(p) for p in prefixes):
            ignored = not negate
    return ignored


def test_no_key_or_personal_file_in_a_folder_the_image_copies_gets_into_it() -> None:
    """The Dockerfile copies whole folders (basil/, config/, samples/). Every kind of private file .gitignore keeps
    out of git must stay out of the image too, wherever in those folders it sits."""
    lines = [ln.strip() for ln in (ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()]
    patterns = [ln for ln in lines if ln and not ln.startswith("#")]
    final_stage = (ROOT / "Dockerfile").read_text(encoding="utf-8").rsplit("\nFROM ", 1)[1]  # what ships
    copied = sorted({m.group(1) for m in re.finditer(r"^COPY (?!--from)(\S+)/ ", final_stage, re.MULTILINE)})
    assert copied == ["basil", "config", "samples"]
    private = [".env", ".env.local", "google_credentials.json", "google_token.json", "client_secret_1.json",
               "basil.db", "basil.db-wal", "push_vapid.json", "secrets.yaml", "bridge.pem", "basil.log",
               "home_assistant_backup_emergency_kit.txt", "release.keystore", "phone.p12"]
    let_in = [f"{folder}/{name}" for folder in copied for name in private
              if not _docker_ignored(f"{folder}/{name}", patterns)]
    assert let_in == []
    for kept in ("basil/app.py", "config/ha_entities.example.json", "config/mcp.example.json", "samples/README.md"):
        assert not _docker_ignored(kept, patterns), kept


# ---------------------------------------------------------------- 10. Supertonic: speaking, end to end
class _Session:
    """A stand-in onnxruntime model: right output shapes, made-up numbers."""

    def __init__(self, name: str, calls: list[str]) -> None:
        self.name, self.calls = name, calls

    def run(self, outputs: Any, feeds: dict[str, Any]) -> list[Any]:
        import numpy as np

        self.calls.append(self.name)
        if self.name == "duration_predictor":
            return [np.array([0.05 * feeds["text_ids"].shape[1]], dtype=np.float32)]
        if self.name == "text_encoder":
            return [np.zeros((1, 4, feeds["text_ids"].shape[1]), dtype=np.float32)]
        if self.name == "vector_estimator":
            return [feeds["noisy_latent"] * 0.5]
        latent = feeds["latent"]
        return [np.full((1, latent.shape[2] * 64), 2.0, dtype=np.float32)]  # louder than full scale: clipped


def test_the_downloaded_voice_speaks_long_odd_and_empty_replies_as_wav(tmp_path, monkeypatch) -> None:
    from basil.voice import supertonic

    calls: list[str] = []
    monkeypatch.setitem(sys.modules, "onnxruntime", types.SimpleNamespace(
        InferenceSession=lambda path, providers=None: _Session(Path(path).stem, calls)))
    onnx = tmp_path / "onnx"
    onnx.mkdir()
    (onnx / "tts.json").write_text(json.dumps({"ae": {"sample_rate": 8000, "base_chunk_size": 16},
                                               "ttl": {"chunk_compress_factor": 4, "latent_dim": 6}}))
    table = [-1] * 128
    for i, c in enumerate("abcdefghijklmnopqrstuvwxyz .,!?'"):
        table[ord(c)] = i
    (onnx / "unicode_indexer.json").write_text(json.dumps(table))
    (tmp_path / "voice_styles").mkdir()
    style = {"style_ttl": {"data": [0.0] * 8, "dims": [1, 2, 4]}, "style_dp": {"data": [0.0] * 4, "dims": [1, 4]}}
    (tmp_path / "voice_styles" / "F2.json").write_text(json.dumps(style))
    voice = supertonic.SupertonicTTS(tmp_path, voice="F2")

    def spoken(text: str) -> tuple[int, int, bytes]:
        audio, mime = asyncio.run(voice.synthesize(text))
        assert mime == "audio/wav"
        with wave.open(io.BytesIO(audio)) as w:
            assert (w.getnchannels(), w.getsampwidth(), w.getframerate()) == (1, 2, 8000)
            return w.getnframes(), calls.count("duration_predictor"), w.readframes(w.getnframes())

    frames, pieces, pcm = spoken("i finished the plan. " * 40)  # longer than one piece: split, with pauses
    assert pieces == len(supertonic.chunks(supertonic.tidy("i finished the plan. " * 40))) > 1
    assert frames > 0 and max(abs(int.from_bytes(pcm[i:i + 2], "little", signed=True))
                              for i in range(0, len(pcm), 2)) == 32767
    calls.clear()
    frames, pieces, _ = spoken("\U0001F44D 你好")  # nothing the voice can say: a short silence, no error
    assert frames > 0 and pieces == 1
    calls.clear()
    frames, pieces, _ = spoken("")
    assert frames > 0 and pieces == 0
    assert calls.count("vector_estimator") == 0
