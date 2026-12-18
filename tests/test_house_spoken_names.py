"""A light or plug asked for by a name that isn't the house's own key (basil.hal.devicematch in basil.tools.house)."""
import pytest

from basil.hal.factory import Hardware
from basil.hal.simulator import SimulatedCameras, SimulatedHome, SimulatedSpeakers
from basil.security import ConfirmationManager
from basil.skills.registry import ToolContext, ToolRegistry
from basil.tools.house import register_house_tools, spoken_key


class House:
    def __init__(self, rooms, plugs=()):
        self.rooms, self.plugs = rooms, plugs

    async def room_ids(self):
        return list(self.rooms)

    async def get_state(self):
        return {"rooms": {}, "switches": {p: {"on": False} for p in self.plugs}}


HOME = House(["kitchen", "living_room", "office", "guest_bedroom", "master_bedroom"],
             ["fan", "office_lamp", "space_heater"])


@pytest.mark.parametrize("domain, said, key", [
    ("light", "kitchen", "kitchen"),
    ("light", "Living Room", "Living Room"),  # already a key once normalized: untouched
    ("light", "kitchen lights", "kitchen"),
    ("light", "kitchin", "kitchen"),          # a mishearing devicematch lists is the same word
    ("light", "the living_room lamp", "living_room"),
    ("light", "guest", "guest_bedroom"),
    ("switch", "the fan", "fan"),
    ("switch", "fan outlet", "fan"),
    ("light", "office lamp", "office lamp"),  # that is a plug, so it never becomes the office light
    ("switch", "kitchen light", "kitchen light"),
])
async def test_a_clear_name_is_resolved_and_an_unknown_one_is_left_alone(domain, said, key):
    assert await spoken_key(HOME, said, domain, "voice") == key


@pytest.mark.parametrize("domain, said, names", [
    ("light", "bedroom", ["guest bedroom light", "master bedroom light"]),
    ("light", "offise", ["office light"]),
    ("switch", "heater", ["space heater plug"]),  # part of a plug's name is not enough to switch it
])
async def test_an_unclear_name_asks_and_switches_nothing(domain, said, names):
    with pytest.raises(ValueError, match="Nothing was switched") as err:
        await spoken_key(HOME, said, domain, "voice")
    assert all(n in str(err.value) for n in names)


async def test_a_name_that_matches_nothing_says_so_and_lists_what_there_is():
    with pytest.raises(ValueError, match="Nothing was switched: I have no light called 'attic'") as err:
        await spoken_key(HOME, "attic", "light", "voice")
    assert "kitchen, living room, office, guest bedroom, master bedroom" in str(err.value)
    with pytest.raises(ValueError, match="no plug called 'xylophone'"):
        await spoken_key(HOME, "xylophone", "switch", "voice")


async def test_a_wrong_number_is_not_a_room():
    with pytest.raises(ValueError, match="no light called 'kitchen 2'"):
        await spoken_key(HOME, "kitchen 2", "light", "voice")


async def test_nothing_to_list_leaves_the_house_error():
    assert await spoken_key(House([]), "attic", "light", "voice") == "attic"


async def test_automatic_runs_get_no_guessing():
    assert await spoken_key(HOME, "kitchen lights", "light", "autonomous") == "kitchen lights"


async def test_the_light_tool_uses_it_and_locks_do_not(bus, clock):
    home = SimulatedHome(bus, clock)
    registry = ToolRegistry()
    register_house_tools(registry, Hardware(home, SimulatedCameras(bus, home), SimulatedSpeakers(bus), "simulator"),
                         ConfirmationManager())
    voice = ToolContext(source="voice")
    ok = await registry.execute("set_light", {"room": "kitchen lights", "on": True}, voice)
    assert not ok.is_error and (await home.get_state())["rooms"]["kitchen"]["light"]["on"] is True
    before = (await home.get_state())["locks"]
    assert (await registry.execute("set_lock", {"door": "frunt", "locked": True}, voice)).is_error
    assert (await home.get_state())["locks"] == before
