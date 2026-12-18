"""Disk walks and image decodes run on a worker thread, so Basil keeps listening while they do."""
import asyncio
import threading

from basil import pc as pcmod
from basil.cos import securitywatch
from basil.tools import files
from basil.vision import pipeline


def spy(seen, result):
    def call(*a, **k):
        seen.append(threading.current_thread() is threading.main_thread())
        return result
    return call


class Registry:
    def __init__(self):
        self.tools = {}

    def register(self, tool):
        self.tools[tool.name] = tool


def test_file_tools_leave_the_loop(tmp_path, monkeypatch):
    seen = []
    ws, registry = files.Workspace(str(tmp_path)), Registry()
    for name in ("list", "read", "search", "organize"):
        monkeypatch.setattr(ws, name, spy(seen, {}))
    files.register_file_tools(registry, ws)
    for tool, args in (("list_files", {}), ("read_file", {"path": "a"}), ("search_files", {"query": "a"}),
                       ("organize_folder", {})):
        asyncio.run(registry.tools[tool].handler(args, None))
    assert seen == [False] * 4


def test_the_app_menu_walk_leaves_the_loop(monkeypatch):
    seen, registry = [], Registry()
    monkeypatch.setattr(pcmod, "start_menu_apps", spy(seen, {}))

    class PC:
        def gate(self, source):
            return None

    class Ctx:
        source = "test"

    pcmod.register_pc_tools(registry, PC())
    out = asyncio.run(registry.tools["pc_open"].handler({"target": "zz no such app"}, Ctx()))
    assert out["status"] == "not found" and seen == [False]


def test_the_package_lists_leave_the_loop(tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(securitywatch, "npm_packages", spy(seen, []))

    async def post(url, body):
        return {"results": []}

    asyncio.run(securitywatch.check_deps(post, tmp_path, pkgs=spy(seen, [])))
    assert seen == [False, False]


def test_camera_decoding_leaves_the_loop(monkeypatch):
    seen = []
    monkeypatch.setattr(pipeline, "thumbnail_b64", spy(seen, ""))

    class Cameras:
        async def get_frame(self, camera):
            return b"jpeg"

    class Detector:
        update = staticmethod(spy(seen, (True, 1.0)))

    class Analyzer:
        available = True

        async def analyze(self, *a):
            return {"summary": "x"}

    class Bus:
        async def publish(self, *a):
            pass

    class Clock:
        def now(self):
            from datetime import datetime
            return datetime(2026, 1, 1)

    vision = pipeline.VisionPipeline.__new__(pipeline.VisionPipeline)
    vision.cameras, vision.detector, vision.analyzer, vision.bus = Cameras(), Detector(), Analyzer(), Bus()
    vision.clock, vision.home, vision.auto_analyze, vision.latest = Clock(), None, True, {}
    assert asyncio.run(vision.check_camera("porch")) == {"summary": "x"}
    assert seen == [False, False]
