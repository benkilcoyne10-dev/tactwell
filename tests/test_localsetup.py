"""One-step local model setup (basil/localsetup.py, LocalEngine.pull / smoke / num_ctx, localfirst.setup).

Everything here runs against fakes: a fake Ollama on this machine, a fake installer download, a fake signature
check, a fake disk. Nothing is downloaded, installed or started for real.
"""
from __future__ import annotations

import asyncio
import subprocess
from collections import namedtuple
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from basil import localfirst, localsetup
from basil.brain import local_engine
from basil.brain.local_engine import LocalEngine
from tests.test_local_default_path import HERE, QWEN_CAPS, Ollama, _convo, _ctx, _registry
from tests.test_local_engine import FakeModelServer, tool_call, words
from tests.test_localfirst import FAST, Answering, _app


@pytest.fixture(autouse=True)
def _hardware_as_the_test_sets_it(monkeypatch: pytest.MonkeyPatch) -> None:
    """The app reads this PC's hardware in the background at start. These tests set local_mind.hw themselves, and on a
    fast read (a Mac runner) the real answer landed after theirs and replaced it."""
    from basil.app import BasilApp

    async def routes_only(self: Any) -> None:
        await self.local_mind.plan_routes()

    monkeypatch.setattr(BasilApp, "_local_tier", routes_only)

QWEN = "qwen3:4b-instruct-2507-q4_K_M"  # what tier 1 and 2 are offered (brain/model_router.py)
Usage = namedtuple("Usage", "total used free")


def disk(free_gb: float) -> Any:
    return lambda path: Usage(500e9, 500e9 - free_gb * 1e9, free_gb * 1e9)


class Puller(Ollama):
    """The fake Ollama with a scripted /api/pull (one entry per request: its lines, as text) and /api/delete."""

    def __init__(self, pulls: list[str], installed: dict[str, dict[str, Any]] | None = None,
                 ps: list[dict[str, Any]] | None = None) -> None:
        super().__init__([], "none", dict(installed or {}))
        self.pulls, self.deleted, self.ps_rows = list(pulls), [], ps
        self.server.app.router.add_delete("/api/delete", self.delete)

    async def pull(self, request: web.Request) -> web.StreamResponse:
        self.pulled.append(await request.json())
        return web.Response(text=self.pulls.pop(0))

    async def delete(self, request: web.Request) -> web.Response:
        self.deleted.append(await request.json())
        return web.json_response({})

    async def ps(self, request: web.Request) -> web.Response:
        return web.json_response({"models": self.ps_rows if self.ps_rows is not None else []})


PART = '{"status":"pulling abc","digest":"sha256:abc","total":1000,"completed":400}\n'
REST = ('{"status":"pulling abc","digest":"sha256:abc","total":1000,"completed":1000}\n'
        '{"status":"verifying sha256 digest"}\n{"status":"success"}\n')


async def _no_wait(seconds: float) -> None:
    return None


def _engine(bus: Any, fake: Any, model: str = QWEN, hw: Any = None) -> LocalEngine:
    eng = LocalEngine(bus, _registry([]), fake.url, model, lambda: "S")
    eng.hw = hw or {"tier": 2}
    return eng


@pytest.fixture(autouse=True)
def _clean(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(localfirst.ENV, raising=False)
    monkeypatch.delenv(local_engine.CTX_ENV, raising=False)
    monkeypatch.setattr(localsetup, "_driver", [""])  # no test asks a real graphics driver
    localsetup.INSTALL.clear()


# ---------------------------------------------------------------------- 1. no Ollama, and Ollama already here
async def test_with_no_ollama_the_setup_offers_the_install_and_downloads_nothing(settings, clock, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(localsetup, "sys", SimpleNamespace(platform="win32"))
    basil = await _app(settings, clock, "http://127.0.0.1:9/v1")  # nothing listens there
    try:
        out = await localfirst.setup(basil, {}, find_exe=lambda: "")
        assert not out["ok"] and out["ollama"] == "missing" and out["can_install"] is True
        assert "Install Ollama" in out["how"] and localsetup.INSTALL == {}  # offered, not started
        monkeypatch.setattr(localsetup, "sys", SimpleNamespace(platform="linux"))
        assert localfirst.last_result(basil, {})["can_install"] is False  # only a Windows PC gets the button
    finally:
        await basil.stop()


async def test_an_ollama_that_is_already_here_is_reused_with_its_models(settings, clock) -> None:  # type: ignore[no-untyped-def]
    async with Answering({**HERE, **FAST}) as fake:
        basil = await _app(settings, clock, fake.url)
        try:
            out = await localfirst.setup(basil, {})
            assert out["ok"] and out["ollama"] == "answering" and out["model"] == "tactwell-fast:latest"
            assert fake.pulled == [] and not out["can_install"] and out["install"] == {} and out["pull"] == {}
            assert "ready" in out["say"] and out["warn"] == ""
            test = fake.requests[-1]  # the tool test went to Ollama's own API, with the context floor
            assert [t["function"]["name"] for t in test["tools"]] == ["set_timer"]
            assert test["options"]["num_ctx"] == 32768
        finally:
            await basil.stop()


# ---------------------------------------------------------------------- 2. the installer
def _installer(sig: dict[str, str], code: int = 0) -> tuple[dict[str, Any], Any, Any, Any]:
    seen: dict[str, Any] = {"ran": [], "exe": [""], "written": None}

    async def fetch(url: str, dest: Path, tell: Any) -> None:
        seen["url"], seen["written"] = url, dest
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(b"MZ not really an installer")
        tell(percent=50, mbps=12.5)

    def check(path: str) -> dict[str, str]:
        seen["checked"] = path
        return sig

    def run(cmd: list[str], **kw: Any) -> Any:
        seen["ran"].append(cmd)
        seen["exe"][0] = "C:/Users/x/AppData/Local/Programs/Ollama/ollama.exe"  # now it's installed
        return subprocess.CompletedProcess(cmd, code)

    return seen, fetch, check, run


async def _install(seen: dict[str, Any], fetch: Any, check: Any, run: Any, tmp_path: Path, starts: bool = True) -> dict[str, Any]:
    async def start(exe: str, local: Any) -> bool:
        seen["started"] = exe
        return starts

    local = SimpleNamespace(url="http://127.0.0.1:9/v1", models=None)  # nothing answers there
    return await localsetup.install_ollama(local, fetch=fetch, check=check, run=run, find_exe=lambda: seen["exe"][0],
                                           start=start, tmp=str(tmp_path))


async def test_a_signed_installer_is_run_for_this_user_and_then_removed(tmp_path) -> None:  # type: ignore[no-untyped-def]
    seen, fetch, check, run = _installer({"status": "Valid", "signer": "Ollama Inc."})
    state = await _install(seen, fetch, check, run, tmp_path)
    assert state["ok"] and state["status"] == "done" and state["busy"] is False
    assert seen["url"] == "https://ollama.com/download/OllamaSetup.exe"  # Ollama's own site, nowhere else
    assert seen["ran"] == [[str(seen["written"]), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"]]
    assert seen["checked"] == str(seen["written"]) and seen["started"].endswith("ollama.exe")
    assert not seen["written"].exists()  # 2 GB isn't left behind


@pytest.mark.parametrize("sig", [
    {"status": "Valid", "signer": "Some Other Company"},     # properly signed, by someone else
    {"status": "NotSigned", "signer": ""},
    {"status": "HashMismatch", "signer": "Ollama Inc."},     # Ollama's name, but the file was changed
    {"status": "UnknownError", "signer": "Ollama Inc."},     # Ollama's name on a certificate Windows doesn't trust
    {"status": "Valid", "signer": "Ollama Inc. "},           # close is not the same
    {"status": "", "signer": ""},                            # the check itself couldn't run
])
async def test_an_installer_with_a_bad_signature_is_refused_and_never_run(sig, tmp_path) -> None:  # type: ignore[no-untyped-def]
    seen, fetch, check, run = _installer(sig)
    state = await _install(seen, fetch, check, run, tmp_path)
    assert not state["ok"] and state["status"] == "failed" and state["busy"] is False
    assert seen["ran"] == [] and "started" not in seen  # never run
    assert not seen["written"].exists()  # and deleted
    assert "isn't signed by Ollama" in state["say"] and "Nothing was installed" in state["say"]


async def test_an_installer_that_fails_or_an_ollama_already_here_is_said_plainly(tmp_path) -> None:  # type: ignore[no-untyped-def]
    seen, fetch, check, run = _installer({"status": "Valid", "signer": "Ollama Inc."}, code=5)
    state = await _install(seen, fetch, check, run, tmp_path)
    assert not state["ok"] and "code 5" in state["say"] and "started" not in seen
    seen, fetch, check, run = _installer({"status": "Valid", "signer": "Ollama Inc."})
    seen["exe"][0] = "C:/already/ollama.exe"
    state = await _install(seen, fetch, check, run, tmp_path)
    assert not state["ok"] and "already on this PC" in state["say"] and seen["written"] is None  # nothing downloaded


def test_the_signature_is_read_from_windows_and_unreadable_is_not_signed() -> None:
    asked: list[Any] = []

    def run(cmd: list[str], **kw: Any) -> Any:
        asked.append((cmd, kw["env"]["TACTWELL_CHECK_FILE"]))
        return subprocess.CompletedProcess(cmd, 0, stdout='\ufeff{"status":"Valid","signer":"Ollama Inc."}\r\n')

    sig = localsetup.signature(r"C:\tmp\Ollama Setup's.exe", run=run)
    assert sig == {"status": "Valid", "signer": "Ollama Inc."} and localsetup.signed_by_ollama(sig)
    assert asked[0][1] == r"C:\tmp\Ollama Setup's.exe"  # the path goes in by environment, never pasted into the command
    assert "Ollama Setup" not in " ".join(asked[0][0]) and "Get-AuthenticodeSignature" in asked[0][0][-1]
    for out in ("", "not json", "[]"):
        got = localsetup.signature("x.exe", run=lambda cmd, **kw: subprocess.CompletedProcess(cmd, 0, stdout=out))
        assert got == {"status": "", "signer": ""} and not localsetup.signed_by_ollama(got)

    def broken(cmd: list[str], **kw: Any) -> Any:
        raise OSError("no PowerShell")

    assert not localsetup.signed_by_ollama(localsetup.signature("x.exe", run=broken))


class _Body:
    def __init__(self, chunks: list[bytes]) -> None:
        self.chunks = chunks

    async def iter_chunked(self, n: int) -> Any:
        for c in self.chunks:
            yield c


class _Web:
    """A stand-in for the web: one response, whatever is asked for."""

    def __init__(self, scheme: str = "https", status: int = 200, chunks: tuple[bytes, ...] = (b"abc", b"de"),
                 length: int | None = 5) -> None:
        self.url = SimpleNamespace(scheme=scheme)
        self.status, self.content = status, _Body(list(chunks))
        self.headers = {} if length is None else {"Content-Length": str(length)}

    def __call__(self) -> "_Web":
        return self

    def get(self, url: str, **kw: Any) -> "_Web":
        return self

    async def __aenter__(self) -> "_Web":
        return self

    async def __aexit__(self, *exc: Any) -> None:
        return None


async def test_the_installer_download_is_https_only_complete_and_fits_the_disk(tmp_path) -> None:  # type: ignore[no-untyped-def]
    dest = tmp_path / "setup" / "OllamaSetup.exe"
    await localsetup.download("https://x/y", dest, lambda **kw: None, session_factory=_Web(), usage=disk(50))
    assert dest.read_bytes() == b"abcde"
    for web_, words_ in ((_Web(scheme="http"), "secure connection"), (_Web(status=503), "answered 503"),
                         (_Web(chunks=(b"abc",)), "stopped before it finished")):
        with pytest.raises(localsetup.SetupError, match=words_):
            await localsetup.download("https://x/y", dest, lambda **kw: None, session_factory=web_, usage=disk(50))
    with pytest.raises(localsetup.SetupError, match="Not enough free space to install Ollama"):
        await localsetup.download("https://x/y", dest, lambda **kw: None, usage=disk(4),
                                  session_factory=_Web(chunks=(), length=2_000_000_000))  # 2 GB wants 6 GB free


async def test_the_install_route_needs_a_yes(settings, clock, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from basil.server import create_app

    started: list[Any] = []

    async def fake_install(local: Any) -> dict[str, Any]:
        started.append(local)
        return {}

    monkeypatch.setattr(localsetup, "install_ollama", fake_install)
    monkeypatch.setattr(localsetup, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(localfirst, "ollama_exe", lambda *a, **k: "")
    basil = await _app(settings, clock, "http://127.0.0.1:9/v1")
    client = TestClient(TestServer(create_app(basil)))
    await client.start_server()
    try:
        assert (await client.post("/api/local-first/install", json={})).status == 400 and started == []
        ok = await client.post("/api/local-first/install", json={"agree": True})
        assert ok.status == 200 and (await ok.json())["install"]["status"] == "downloading"
        again = await client.post("/api/local-first/install", json={"agree": True})  # a second click: still one run
        assert again.status == 200
        await asyncio.sleep(0)
        assert len(started) == 1
        monkeypatch.setattr(localfirst, "ollama_exe", lambda *a, **k: "C:/ollama.exe")
        localsetup.INSTALL.clear()
        assert (await client.post("/api/local-first/install", json={"agree": True})).status == 409  # already here
    finally:
        await client.close()
        await basil.stop()


# ---------------------------------------------------------------------- 3. hardware and the CPU warning
def test_the_hardware_read_gives_card_memory_disk_and_driver(tmp_path) -> None:  # type: ignore[no-untyped-def]
    local = SimpleNamespace(hw={"tier": 3, "gpu": "NVIDIA GeForce RTX 4070", "vram_gb": 12.0, "ram_gb": 31.9})
    env = {"OLLAMA_MODELS": str(tmp_path / "models")}  # not made yet: the drive it will be on is what's measured
    hw = localsetup.hardware(local, env, driver=lambda: "536.23", usage=disk(40))
    assert (hw["gpu"], hw["vram_gb"], hw["ram_gb"], hw["tier"]) == ("NVIDIA GeForce RTX 4070", 12.0, 31.9, 3)
    assert hw["disk_free_gb"] == 40.0 and hw["disk"] == tmp_path.anchor and hw["driver"] == "536.23" and len(hw["notes"]) == 1 and "551.61 or newer" in hw["notes"][0]
    assert localsetup.hardware(local, env, driver=lambda: "572.16", usage=disk(40))["notes"] == []
    assert localsetup.hardware(SimpleNamespace(hw=None), env, driver=lambda: "")["known"] is False
    assert localsetup.models_dir({}) == Path.home() / ".ollama" / "models"
    assert localsetup.models_dir(env) == tmp_path / "models"
    assert localsetup.free_gb(Path("Q:/no/such/drive"), usage=disk(40)) in (None, 40.0)  # no drive: not known
    assert localsetup.nvidia_driver(which=lambda n: None) == ""  # no NVIDIA card: nothing is run
    assert localsetup.nvidia_driver(which=lambda n: "nvidia-smi", run=lambda cmd: "551.61\n551.61\n") == "551.61"
    assert localsetup.driver_old("550.99") and not localsetup.driver_old("551.61") and not localsetup.driver_old("?")


def test_a_model_partly_or_fully_on_the_processor_gets_a_plain_warning() -> None:
    card, none = {"gpu": "NVIDIA GeForce RTX 3060"}, {"gpu": None}
    assert localsetup.cpu_note({"size": 8_000, "size_vram": 8_000}, card) == ""  # all of it on the card
    part = localsetup.cpu_note({"size": 8_000, "size_vram": 6_000}, card)
    assert "About 25%" in part and "processor" in part and "slower" in part
    full = localsetup.cpu_note({"size": 8_000, "size_vram": 0}, card)
    assert "not the graphics card" in full and "driver" in full
    assert "no graphics card the model can use" in localsetup.cpu_note({"size": 8_000, "size_vram": 0}, none)
    assert localsetup.cpu_note(None, card) == "" and localsetup.cpu_note({"size": 0, "size_vram": 0}, card) == ""
    for text in (part, full):  # plain words
        assert not any(w in text for w in ("VRAM", "CPU", "GPU", "offload", "layers"))


async def test_the_setup_warns_when_the_loaded_model_is_partly_on_the_processor(settings, clock) -> None:  # type: ignore[no-untyped-def]
    class Split(Answering):
        async def ps(self, request: web.Request) -> web.Response:
            return web.json_response({"models": [{"name": "tactwell-fast:latest", "size": 8_000_000_000,
                                                  "size_vram": 5_000_000_000, "context_length": 32768}]})

    async with Split(FAST) as fake:
        basil = await _app(settings, clock, fake.url)
        basil.local_mind.hw = {"tier": 3, "gpu": "NVIDIA GeForce RTX 3060", "vram_gb": 8.0, "ram_gb": 16.0}
        try:
            out = await localfirst.setup(basil, {})
            assert out["ok"] and "About 38%" in out["warn"] and "processor" in out["warn"]
            assert localfirst.last_result(basil, {})["warn"] == out["warn"]  # kept for the screen
            assert await basil.local_mind.loaded() == [{"name": "tactwell-fast:latest", "size": 8_000_000_000,
                                                        "size_vram": 5_000_000_000, "ctx": 32768}]
        finally:
            await basil.stop()


# ---------------------------------------------------------------------- 4. the context floor
async def test_every_request_to_ollama_asks_for_the_context_floor(bus, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    installed = {QWEN: {"family": "qwen3", "params": "4.0B", "caps": QWEN_CAPS}}
    async with Ollama([words("Hi."), words("A summary.")], QWEN, installed) as fake:
        eng = _engine(bus, fake)
        await eng.turn(_convo("hi"), _ctx("hi"), voice=True)
        assert await eng.complete("Summarise.", "Text.", max_tokens=50) == "A summary."
        await eng.bench(QWEN)
    turn, job = fake.requests
    assert turn["options"] == {"num_ctx": 32768, "num_predict": local_engine.MAX_TOKENS} and "max_tokens" not in turn
    assert job["options"] == {"num_ctx": 32768, "num_predict": 50} and job["stream"] is False
    warm, bench = fake.generate[0], fake.generate[-1]  # the keep-warm load after the turn, and the test run
    assert warm["options"] == {"num_ctx": 32768} and bench["options"]["num_ctx"] == 32768  # one size: no reloads

    assert eng._info[QWEN]["gb"] == 2.5  # its size on disk, from /api/tags, for the context plan
    eng.hw = {"tier": 3, "vram_gb": 24.0}
    assert eng.num_ctx(QWEN) == 65536  # 24 GB of graphics memory or more
    eng.hw = {"tier": 3, "vram_gb": 23.9}
    assert eng.num_ctx(QWEN) == 32768
    eng._info["big"] = {"ctx": 131072}
    assert eng.num_ctx("big") == 131072  # a model made with more keeps it: the floor never lowers one
    monkeypatch.setenv(local_engine.CTX_ENV, "16384")
    assert eng.num_ctx(QWEN) == 16384  # the owner's own floor
    monkeypatch.setenv(local_engine.CTX_ENV, "lots")
    assert eng.num_ctx(QWEN) == 32768


async def test_a_tool_call_and_its_result_go_to_ollama_in_its_own_format(bus) -> None:  # type: ignore[no-untyped-def]
    ran: list[Any] = []
    installed = {QWEN: {"family": "qwen3", "params": "4.0B", "caps": QWEN_CAPS, "ctx": 16384}}
    async with Ollama([tool_call("set_light", {"room": "office", "on": True}), words("Done.")], QWEN, installed) as fake:
        eng = LocalEngine(bus, _registry(ran), fake.url, QWEN, lambda: "S")
        out = await eng.turn(_convo("office light on"), _ctx("office light on"))
    assert ran == [{"room": "office", "on": True}] and out["text"] == "Done."
    second = fake.requests[1]["messages"]
    call = next(m for m in second if m.get("tool_calls"))["tool_calls"][0]
    assert call == {"function": {"name": "set_light", "arguments": {"room": "office", "on": True}}}  # an object
    assert any(m["role"] == "tool" for m in second)


async def test_a_server_that_is_not_ollama_keeps_the_openai_endpoint(bus) -> None:  # type: ignore[no-untyped-def]
    async with FakeModelServer([words("Hi.")], "some-model") as fake:  # no /api/show: llama.cpp, LM Studio, vLLM
        eng = LocalEngine(bus, _registry([]), fake.url, "some-model", lambda: "S")
        await eng.turn(_convo("hi"), _ctx("hi"))
    assert fake.requests[0]["max_tokens"] == local_engine.MAX_TOKENS and "options" not in fake.requests[0]


# ---------------------------------------------------------------------- 5. the first download
def test_a_short_disk_blocks_the_download_with_a_clear_message(tmp_path) -> None:  # type: ignore[no-untyped-def]
    local = SimpleNamespace(hw={"tier": 2})  # offered: a 2.5 GB model, which wants 4.8 GB free
    env = {"OLLAMA_MODELS": str(tmp_path / "models")}
    block = localsetup.pull_block(local, env, usage=disk(3.0))
    assert QWEN in block and "4.8 GB" in block and "3 GB" in block and "Free some space" in block
    assert localsetup.pull_block(local, env, usage=disk(4.8)) == ""
    assert localsetup.pull_block(local, env, usage=disk(200)) == ""

    def unreadable(path: Any) -> Any:
        raise OSError("no such drive")

    assert localsetup.pull_block(local, env, usage=unreadable) == ""  # can't tell: Ollama itself will say


async def test_the_download_route_refuses_when_the_disk_is_short(settings, clock, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from basil.server import create_app

    async with Puller([PART + REST]) as fake:
        basil = await _app(settings, clock, fake.url)
        basil.local_mind.hw = {"tier": 2}
        client = TestClient(TestServer(create_app(basil)))
        await client.start_server()
        try:
            monkeypatch.setattr(localsetup.shutil, "disk_usage", disk(3.0))
            r = await client.post("/api/brain/local/pull", json={"model": QWEN})
            assert r.status == 409 and "Not enough free space" in (await r.json())["error"]
            assert fake.pulled == [] and basil.local_mind.pulling == {}  # nothing started
        finally:
            await client.close()
            await basil.stop()


async def test_a_download_shows_progress_and_speed(bus) -> None:  # type: ignore[no-untyped-def]
    seen: list[Any] = []
    bus.subscribe("brain.local.pull", lambda e: seen.append(e.data))
    two = ('{"status":"pulling manifest"}\n'
           '{"status":"pulling abc","digest":"sha256:abc","total":900,"completed":450}\n'
           '{"status":"pulling def","digest":"sha256:def","total":100,"completed":50}\n' + '{"status":"success"}\n')
    async with Puller([two]) as fake:
        eng = _engine(bus, fake)
        assert await eng.pull(QWEN, sleep=_no_wait) is True
    assert [e["percent"] for e in seen] == [-1, 50, 100]  # not known yet, half of both files together, done
    assert seen[-1]["done"] and seen[-1]["status"] == "success" and all("mbps" in e for e in seen)
    assert eng.pulling["done"] and eng.pulling["error"] == ""


@pytest.mark.parametrize("first", [
    PART,                                                             # the stream just ends
    PART + '{"error":"max retries exceeded: unexpected EOF"}\n',      # Ollama gave up on the connection
    '{"error":"pull model manifest: Get \\"https://registry.ollama.ai/v2/\\": dial tcp: lookup registry.ollama.ai: no such host"}\n',
])
async def test_a_dropped_connection_carries_on_from_where_it_stopped(bus, first) -> None:  # type: ignore[no-untyped-def]
    seen: list[Any] = []
    waits: list[float] = []
    bus.subscribe("brain.local.pull", lambda e: seen.append(e.data))

    async def wait(seconds: float) -> None:
        waits.append(seconds)

    async with Puller([first, REST]) as fake:
        eng = _engine(bus, fake)
        assert await eng.pull(QWEN, sleep=wait) is True
    assert len(fake.pulled) == 2 and fake.deleted == []  # asked again; what's there is kept, not removed
    assert "waiting" in [e["status"] for e in seen] and waits == [2] and seen[-1]["done"]


async def test_a_connection_that_never_comes_back_gives_up_and_keeps_the_part(bus) -> None:  # type: ignore[no-untyped-def]
    async with Puller([PART] * 10) as fake:
        eng = _engine(bus, fake)
        assert await eng.pull(QWEN, sleep=_no_wait) is False
    assert len(fake.pulled) == local_engine.PULL_TRIES and fake.deleted == []  # asked that many times, removed nothing
    assert eng.pulling["status"] == "failed" and "kept dropping" in eng.pulling["error"] and not eng.pulling["done"]


async def test_a_damaged_download_is_removed_and_fetched_again_once(bus) -> None:  # type: ignore[no-untyped-def]
    bad = PART + '{"error":"digest mismatch, file must be downloaded again: want sha256:abc, got sha256:fff"}\n'
    seen: list[Any] = []
    bus.subscribe("brain.local.pull", lambda e: seen.append(e.data))
    async with Puller([bad, PART + REST]) as fake:
        eng = _engine(bus, fake)
        assert await eng.pull(QWEN, sleep=_no_wait) is True
    assert fake.deleted == [{"model": QWEN}] and len(fake.pulled) == 2  # removed, then one more try
    assert "cleaning" in [e["status"] for e in seen] and seen[-1]["done"]

    async with Puller([bad, bad, PART + REST]) as fake:  # damaged again: no third try
        eng = _engine(bus, fake)
        assert await eng.pull(QWEN, sleep=_no_wait) is False
    assert len(fake.deleted) == 1 and len(fake.pulled) == 2
    assert "damaged twice" in eng.pulling["error"]


async def test_other_download_errors_stop_with_a_plain_reason(bus) -> None:  # type: ignore[no-untyped-def]
    async with Puller(['{"error":"write /models/blobs/sha256-abc-partial: no space left on device"}\n',
                       '{"error":"pull model manifest: file does not exist"}\n']) as fake:
        eng = _engine(bus, fake)
        assert await eng.pull(QWEN, sleep=_no_wait) is False and "drive filled up" in eng.pulling["error"]
        assert await eng.pull(QWEN, sleep=_no_wait) is False and "file does not exist" in eng.pulling["error"]
    assert len(fake.pulled) == 2 and fake.deleted == []  # neither is tried again


# ---------------------------------------------------------------------- 6. the tool test
async def test_the_tool_test_passes_only_on_one_tool_call_that_parses(bus) -> None:  # type: ignore[no-untyped-def]
    installed = {QWEN: {"family": "qwen3", "params": "4.0B", "caps": QWEN_CAPS}}
    replies = [tool_call("set_timer", {"minutes": 5}), tool_call("set_timer", {"minutes": "5"}),
               words("Sure, your timer is set."), tool_call("set_timer", {"minutes": 50}),
               tool_call("start_clock", {"minutes": 5}), 500,
               words('<tool_call>{"name": "set_timer", "arguments": {"minutes": 5}}</tool_call>')]
    async with Ollama(replies, QWEN, installed) as fake:
        eng = _engine(bus, fake)
        got = [await eng.smoke(QWEN) for _ in replies]
    assert got[0] == {"ok": True, "why": ""} and got[1]["ok"]  # "5" for a number is fixed up, as in a real turn
    assert not got[2]["ok"] and got[2]["why"] == "It answered in words instead of using the tool."
    assert not got[3]["ok"] and "wrong details" in got[3]["why"]
    assert not got[4]["ok"] and "doesn't exist" in got[4]["why"]
    assert not got[5]["ok"] and "didn't answer the tool test" in got[5]["why"]
    assert got[6]["ok"]  # a call the model wrote out as text is read the same way a real turn reads it
    sent = fake.requests[0]
    assert sent["messages"][-1] == {"role": "user", "content": "Set a timer for 5 minutes."} and len(sent["tools"]) == 1


async def test_a_model_that_cannot_use_tools_is_not_reported_ready(settings, clock) -> None:  # type: ignore[no-untyped-def]
    async with Answering(FAST, wordy=("tactwell-fast:latest",)) as fake:
        basil = await _app(settings, clock, fake.url)
        try:
            env: dict[str, str] = {}
            out = await localfirst.setup(basil, env)
            assert not out["ok"] and out["model"] == "" and env == {} and "ready" not in out["say"].replace("isn't ready", "")
            assert "failed the tool test" in out["say"] and "answered in words instead of using the tool" in out["how"]
            assert out["tried"][0]["ok"] is False and basil.brain.background_mode() == "claude"  # nothing switched
        finally:
            await basil.stop()


async def test_a_model_that_fails_the_tool_test_is_passed_over_for_one_that_passes(settings, clock) -> None:  # type: ignore[no-untyped-def]
    async with Answering({**HERE, **FAST}, wordy=("tactwell-fast:latest",)) as fake:
        basil = await _app(settings, clock, fake.url)
        try:
            out = await localfirst.setup(basil, {})
            assert out["ok"] and out["model"] == QWEN and "ready" in out["say"]
            assert [(t["model"], t["ok"]) for t in out["tried"]] == [("tactwell-fast:latest", False), (QWEN, True)]
        finally:
            await basil.stop()


async def test_the_screen_gets_hardware_and_the_download_block_with_the_result(settings, clock, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(localsetup.shutil, "disk_usage", disk(3.0))
    async with Answering({}) as fake:  # Ollama is here, with no models yet
        basil = await _app(settings, clock, fake.url)
        basil.local_mind.hw = {"tier": 2, "gpu": None, "vram_gb": None, "ram_gb": 15.8}
        try:
            out = await localfirst.setup(basil, {})
            assert not out["ok"] and out["recommend"]["model"] == QWEN
            assert out["hardware"]["ram_gb"] == 15.8 and out["hardware"]["disk_free_gb"] == 3.0
            assert "Not enough free space" in out["pull_block"]
        finally:
            await basil.stop()


# ---------------------------------------------------------------------- the context steps down to fit this PC
@pytest.mark.parametrize(("hw", "ctx", "short"), [
    ({"vram_gb": 12.0, "ram_gb": 32.0}, 32768, False),  # 2.5 GB model + 32K: about 7.6 GB, fits the card
    ({"vram_gb": 6.0, "ram_gb": 32.0}, 16384, True),    # 32K doesn't fit; 16K (about 5.1 GB) does
    ({"vram_gb": 4.0, "ram_gb": 32.0}, 8192, True),     # only 8K (about 3.8 GB) fits
    ({"vram_gb": 2.0, "ram_gb": 32.0}, 8192, True),     # nothing fits: the smallest, and the processor warning says so
    ({"vram_gb": None, "ram_gb": 15.8}, 32768, False),  # no card: RAM, with 4 GB left over
    ({"vram_gb": None, "ram_gb": 10.0}, 16384, True),
    ({"vram_gb": None, "ram_gb": 8.0}, 8192, True),
    ({"vram_gb": 24.0, "ram_gb": 64.0}, 65536, False),  # a 24 GB card keeps 65,536 when it fits
    ({}, 32768, False),                                 # hardware not read: the floor
])
def test_the_context_steps_down_to_what_fits(bus, hw, ctx, short) -> None:  # type: ignore[no-untyped-def]
    eng = LocalEngine(bus, _registry([]), "http://127.0.0.1:11434/v1", QWEN, lambda: "S")
    eng.hw, eng._info[QWEN] = hw, {"ctx": 0, "gb": 2.5}
    assert eng.ctx_plan(QWEN) == (ctx, short)


def test_the_context_steps_keep_a_model_s_own_size_the_owner_s_number_and_an_unknown_size(bus, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    eng = LocalEngine(bus, _registry([]), "http://127.0.0.1:11434/v1", QWEN, lambda: "S")
    eng.hw = {"vram_gb": 4.0}
    eng._info = {QWEN: {"ctx": 16384, "gb": 2.5}, "big": {"ctx": 0, "gb": 22.6}, "unknown": {"ctx": 0, "gb": 0.0}}
    assert eng.ctx_plan(QWEN) == (16384, True)  # made with 16K: never lower than that
    assert eng.ctx_plan("unknown") == (32768, False)  # size not known: the floor
    eng.hw = {"vram_gb": 24.0}
    assert eng.ctx_plan("big") == (8192, True)  # a 22.6 GB model leaves no room on a 24 GB card
    monkeypatch.setenv(local_engine.CTX_ENV, "32768")
    eng.hw = {"vram_gb": 4.0}
    assert eng.ctx_plan(QWEN) == (32768, False)  # the owner's own number is used as it is


async def test_a_short_context_is_sent_and_said_once_in_settings(settings, clock) -> None:  # type: ignore[no-untyped-def]
    async with Answering(FAST) as fake:
        basil = await _app(settings, clock, fake.url)
        basil.local_mind.hw = {"tier": 2, "gpu": "NVIDIA GeForce GTX 1650", "vram_gb": 4.0, "ram_gb": 16.0}
        try:
            out = await localfirst.setup(basil, {})
            assert out["ok"] and out["short_memory"] is True
            sent = [r["options"]["num_ctx"] for r in fake.requests if "options" in r]
            assert sent and set(sent) == {8192}  # every request asks for the same, shorter, context
        finally:
            await basil.stop()
        basil = await _app(settings, clock, fake.url)  # a PC with room: nothing to say
        basil.local_mind.hw = {"tier": 3, "gpu": "NVIDIA GeForce RTX 4070", "vram_gb": 12.0, "ram_gb": 32.0}
        try:
            assert (await localfirst.setup(basil, {}))["short_memory"] is False
        finally:
            await basil.stop()
