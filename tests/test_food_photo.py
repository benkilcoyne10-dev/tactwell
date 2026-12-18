"""Food by photo: the camera button's words must not count as the user asking to log, so the save waits for their yes."""
import re
from pathlib import Path

from basil.brain import taint

CONSOLE = Path(__file__).resolve().parents[1] / "hud" / "src" / "components" / "Console.tsx"
MEAL_ASK = re.search(r'const MEAL_ASK = "([^"]+)"', CONSOLE.read_text(encoding="utf-8")).group(1)


def test_photo_turn_holds_the_food_log():
    for source in taint.PERSON_SOURCES:
        assert taint.should_hold("log_food", None, ["a shared item"], MEAL_ASK, source)
        assert taint.should_hold("log_food", None, ["a shared item"], f"lunch at Chipotle. {MEAL_ASK}", source)


def test_his_yes_on_the_next_turn_saves():
    assert not taint.should_hold("log_food", None, [], "yes, log it", "chat")
