"""The mic often cuts the "hey" off: what's left is still a request. And on the tablet a misheard name is asked about
with the meant-for-me check, not thrown away. Both with the name the user chose, not a fixed one."""
import pytest

from basil import brand
from basil.voice.wakeword import WakeWordMatcher


@pytest.fixture
def juniper():
    brand.set_assistant("Juniper")
    yield WakeWordMatcher("juniper")
    brand.set_assistant(None)


@pytest.mark.parametrize("text, rest", [
    ("Basil is the speaker connected?", "is the speaker connected?"),
    ("Basil has the mail come yet?", "has the mail come yet?"),
    ("Basil What's the weather tomorrow?", "What's the weather tomorrow?"),
    ("Basil Play some music", "Play some music"),
])
def test_a_request_without_its_hey_is_for_it(text, rest):
    assert WakeWordMatcher().match(text) == (True, rest)


@pytest.mark.parametrize("text, rest", [
    ("Juniper is the door locked?", "is the door locked?"),
    ("Juniper What's the weather tomorrow?", "What's the weather tomorrow?"),
])
def test_the_same_with_a_chosen_name(juniper, text, rest):
    assert juniper.match(text) == (True, rest)


@pytest.mark.parametrize("text", ["Basil is the name of a herb", "Basil is great in pasta", "Basil Rathbone played Holmes",
                                  "Basil was a good king", "Basil's the best detective", "Basil is dead?"])
def test_talk_about_a_basil_is_not(text):
    assert not WakeWordMatcher().match(text)[0]


@pytest.mark.parametrize("text", ["Juniper is a shrub", "Juniper Smith was here", "Juniper was a good dog"])
def test_talk_about_a_juniper_is_not(juniper, text):
    assert not juniper.match(text)[0]


class _Voice:
    def __init__(self, meant: bool, matcher: WakeWordMatcher) -> None:
        self.meant, self.asked, self.matcher = meant, [], matcher

    def answers(self, heard, room, require_wake):
        return self.matcher.match(heard)[0]

    async def addressed(self, heard, room, fresh=False):
        self.asked.append(heard)
        return self.meant


class _Guess:
    query = {"wake": "heard"}


@pytest.mark.parametrize("heard, meant, asked, answered", [
    ("Hey Juniper, what time is it?", False, 0, True),        # named: nothing to ask
    ("Junebug, what time is it?", True, 1, True),             # nearly the name, and the check says it's meant
    ("Hey Juno, is the door locked?", True, 1, True),
    ("Hey, what did your mom say?", False, 1, False),         # a greeting to someone else
    ("Oh, princess. How are you?", True, 0, False),           # nothing like it: dropped without asking
    ("Hassle, what time is it?", True, 0, False),             # close to the old fixed name, not to this one
])
async def test_a_guessed_wake_asks_about_near_misses_of_the_chosen_name(juniper, heard, meant, asked, answered):
    from basil.server import wake_heard

    voice = _Voice(meant, juniper)
    assert await wake_heard(_Guess(), voice, heard, "tablet") is answered
    assert len(voice.asked) == asked


async def test_a_failed_check_on_a_near_miss_is_not_answered(juniper):
    from basil.server import wake_heard

    voice = _Voice(True, juniper)

    async def broken(heard, room, fresh=False):
        raise RuntimeError("down")

    voice.addressed = broken
    assert not await wake_heard(_Guess(), voice, "Junebug, what time is it?", "tablet")


async def test_a_finished_or_tapped_turn_needs_no_name():
    from basil.server import wake_heard

    class Tap:
        query: dict = {}

    assert await wake_heard(Tap(), _Voice(False, WakeWordMatcher()), "what time is it", "tablet")
