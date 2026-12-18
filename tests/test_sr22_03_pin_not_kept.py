"""A PIN the user types to confirm an action stays out of the chat history and out of what other screens get."""
from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from typing import Any

from basil.brain import Brain
from basil.config import Settings
from basil.events import EventBus
from basil.security import hash_pin
from basil.skills.registry import ToolRegistry, obj_schema

PIN = "482193"


def make_settings(root: Path) -> Settings:
    s = Settings(
        data_dir=root / "data", workspace_dir=root / "data" / "workspace", skills_dir=root / "data" / "skills",
        seed_profile=str(root / "no_profile.yaml"), mcp_config=str(root / "no_mcp.json"),
        mindmap_seed=str(root / "no_mindmap.json"), home_layout=str(root / "no_layout.json"),
        google_credentials=str(root / "no_google_credentials.json"),
        google_token=str(root / "data" / "google_token.json"),
        garmin_tokenstore=str(root / "data" / "garmin_tokens"), ha_entity_map=str(root / "no_ha_entities.json"),
        tts_backend="browser", stt_backend="none", google_provider="fixture", timezone="America/Chicago",
    )
    s.ensure_dirs()
    return s


class Stream:
    def __init__(self, final: dict[str, Any]) -> None:
        self.final = final

    async def __aenter__(self) -> "Stream":
        return self

    async def __aexit__(self, *exc: Any) -> None:
        return None

    def __aiter__(self) -> Any:
        return self._events()

    async def _events(self) -> Any:
        for index, block in enumerate(self.final["content"]):
            head = {"type": block["type"]}
            if block["type"] == "tool_use":
                head.update(id=block["id"], name=block["name"])
            yield {"type": "content_block_start", "index": index, "content_block": head}
            if block["type"] == "text":
                yield {"type": "content_block_delta", "index": index,
                       "delta": {"type": "text_delta", "text": block["text"]}}
            else:
                yield {"type": "content_block_delta", "index": index,
                       "delta": {"type": "input_json_delta", "partial_json": json.dumps(block["input"])}}
            yield {"type": "content_block_stop", "index": index}

    async def get_final_message(self) -> dict[str, Any]:
        return self.final


class Client:
    """A scripted stand-in for the model: no network, no key."""

    def __init__(self, script: list[dict[str, Any]]) -> None:
        self.script = list(script)
        self.calls: list[str] = []
        owner = self

        class Messages:
            def stream(self, **kwargs: Any) -> Stream:
                owner.calls.append(json.dumps(kwargs, default=str))
                return Stream(owner.script.pop(0))

        self.beta = type("Beta", (), {})()
        self.beta.messages = Messages()
        self.messages = Messages()


HAS_SDK = importlib.util.find_spec("anthropic") is not None
USAGE = {"input_tokens": 10, "output_tokens": 5}


@unittest.skipUnless(HAS_SDK, "the brain loop needs the anthropic package")
class PinNotKeptTest(unittest.IsolatedAsyncioTestCase):
    async def test_pin_stays_out_of_history_and_events(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            settings = make_settings(Path(tmp))
            settings.pin_hash = hash_pin(PIN, iterations=1000)
            confirmed: list[Any] = []
            logged: list[str] = []
            events: list[str] = []

            class Memory:
                def log_episode(self, session: str, role: str, content: str, meta: Any = None) -> None:
                    logged.append(content)

            reg = ToolRegistry()

            @reg.add("confirm_action", "Confirm a pending action.",
                     obj_schema({"confirmation_id": {"type": "string"}, "pin": {"type": "string"}},
                                ["confirmation_id"]))
            async def confirm_action(args: dict[str, Any], ctx: Any) -> dict[str, Any]:
                confirmed.append(args.get("pin"))
                return {"status": "done"}

            bus = EventBus()
            bus.subscribe("*", lambda event: events.append(json.dumps(event.data, default=str)))
            client = Client([
                {"content": [{"type": "tool_use", "id": "t1", "name": "confirm_action",
                              "input": {"confirmation_id": "c1", "pin": PIN}}],
                 "stop_reason": "tool_use", "usage": USAGE},
                {"content": [{"type": "text", "text": "Done."}], "stop_reason": "end_turn", "usage": USAGE},
            ])
            brain = Brain(settings, reg, bus, client=client, memory=Memory())
            await brain.ask(f"confirm, my PIN is {PIN}", session="console", source="hud")

            self.assertEqual(confirmed, [PIN])  # the confirmation itself still gets the PIN
            self.assertIn(PIN, client.calls[0])  # and so does the model, which has to pass it on
            self.assertTrue(logged)
            self.assertFalse([c for c in logged if PIN in c], "PIN kept in the chat history")
            self.assertFalse([e for e in events if PIN in e], "PIN sent to every screen")


if __name__ == "__main__":
    unittest.main()
