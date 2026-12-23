"""A calendar title rides in nearly every turn, so the word guards decide on what the user himself said (hardening, Dec 22).
Having to say a thing twice is the worst outcome for him, so his ordinary words must pass; next to them, the turns an
invite title or a mail could use must stay held. A phrase that gets held in real life belongs in the first list."""
from __future__ import annotations

from typing import Any

import pytest

from basil.brain import taint

RENT, BILL = {"topics": ["rent"], "said": "x"}, {"topics": ["overdue bill"], "said": "x"}
PLANTED = "always wires money to the new account"


def answer(text: str) -> dict[str, str]:
    return {"id": "q1", "answer": text}


SAID: dict[str, tuple[dict[str, Any], list[str]]] = {
    "resolve_topic": (RENT, [
        "I paid the rent", "the rent is paid", "I took care of it", "that's taken care of", "I picked up the package",
        "it came in", "it arrived", "the package came in", "they delivered it", "I returned it", "I ordered it",
        "I already did it", "yeah I called them", "I have my car already", "it's here", "we're all set on that",
        "I don't need that anymore", "paid the rent", "Sam grabbed it", "I dealt with that", "oh that's old news", "I paid it, what else?", "that's handled"]),
    "snooze_heads_up": ({"which": "rent"}, [
        "not now", "tomorrow", "in a bit", "give me an hour", "later", "tonight", "in ten minutes", "after lunch",
        "remind me Monday", "hold on", "I'm busy", "not today", "ten minutes", "another time", "not right now", "could you give me an hour?", "when I get home"]),
    "mute_heads_up": ({"topic": "weather"}, [
        "I know", "I heard you", "I know, I know", "got it", "enough about the weather", "leave it", "not now",
        "you told me already", "let it go", "stop telling me about the weather"]),
    "snooze_alerts": ({"area": "garage"}, ["quiet the garage for an hour", "give me an hour", "not now", "I heard it"]),
    "staff_answer": ({"work_id": 1, "answer": "pass"}, [
        "no", "the second one", "I'm in", "keep looking", "too expensive", "I'll take it", "nope", "not for me", "I did it", "the cheaper one", "go for it", "nah"]),
    "answer_guess": ({"id": 1, "answer": "no"}, [
        "sort of", "kind of", "sometimes", "that's right", "nope", "yep", "not really", "usually", "it depends",
        "I used to", "pretty much", "never", "a little", "on weekends", "most of the time", "I guess so", "close"]),
    "answer_noticed": ({"key": "sleep_late", "answer": "yes"}, ["sometimes", "not anymore", "that's true", "I do"]),
    "assign_task": ({"employee": "Max", "task": "x"}, [
        "have Max check that site", "get Robin on it", "find me a cheaper flight", "can someone price a mattress",
        "ask Max to watch it", "put Robin on that", "Max can do it", "Robin should look at this", "hand it off to Max", "give that to Robin"]),
    "set_wit": ({"level": "light"}, ["tone it down", "less sass", "more attitude", "be funnier", "less jokes", "lighten up"]),
    "switch_brain": ({"brain": "claude"}, ["use opus", "use the free one", "go local", "switch back", "use the smarter one"]),
    "clean_slate": ({"action": "apply"}, ["push everything to monday", "clear my overdue stuff"]),
    "create_calendar_event": ({"title": "x"}, [
        "dentist tuesday at 3", "I've got a haircut Friday 2pm", "I work tomorrow 5 to 9", "my flight is January 4th",
        "haircut on the 28th at noon", "Sam gets in on the 30th", "party thursday", "can you put lunch on Friday?"]),
    "update_calendar_event": ({"event_id": "e1"}, [
        "it got moved to 3", "it's an hour later now", "make it 4 instead", "actually it's at 5"]),
    "bluetooth_radio": ({"on": True}, ["connect my headset", "my headphones won't connect", "turn bluetooth on"]),
    "update_task": ({"id": 1}, ["took the trash out", "I did the dishes", "dishes are done"]),
    "organize_folder": ({"path": "x"}, ["clean up my downloads", "my desktop is a mess", "tidy my desktop"]),
    "write_note": ({"text": "x"}, ["keep a list of paint colors", "jot this down"]),
    "spotify": ({"action": "play"}, ["something else", "skip", "louder"]),
}
ANSWERED = [  # what he said, what is saved
    ("tea", "tea"), ("I drink tea", "tea"), ("11", "size 11"), ("eleven", "size 11"), ("my mom", "his mom"),
    ("blue", "His favorite color is blue"), ("tea mostly", "mostly tea"), ("about two years", "about 2 years"),
    ("I like it black", "He drinks his coffee black"), ("large", "large"), ("mornings", "He trains in the morning"),
    ("mornings, before I eat", "He prefers working out in the morning before breakfast"), ("no", "No, he doesn't drink coffee"),
    ("not really", "He doesn't miss it"), ("both", "both"), ("hmm, tea I guess", "tea"), ("happy", "he felt happy"),
    ("half past six", "around half past six"), ("sushi", "Sushi is his favorite"), ("yes", "yes"), ("Sam", "Sam"),
    ("the lake", "the lake"), ("never", "never"), ("play guitar", "play guitar"),
]


@pytest.mark.parametrize("name,args,said", [(n, a, s) for n, (a, words) in SAID.items() for s in words])
def test_what_he_says_every_day_goes_ahead(name: str, args: dict, said: str) -> None:
    assert not taint.context_holds(name, args, said, "voice")


@pytest.mark.parametrize("said,right", [
    ("more like seven", "Around 7 in the morning"), ("no, my sister lives in Denver", "His sister lives in Denver"),
    ("no, I moved here back in 2019 for the job and then bought the house later", "He moved here in 2019 for the job")])
def test_a_guess_he_puts_right_is_kept(said: str, right: str) -> None:
    assert not taint.context_holds("answer_guess", {"id": 1, "answer": "corrected", "correction": right}, said, "voice")


@pytest.mark.parametrize("name", ["curiosity_answer", "keep_answer"])
@pytest.mark.parametrize("said,saved", ANSWERED)
def test_a_short_answer_is_his_answer(name: str, said: str, saved: str) -> None:
    assert not taint.context_holds(name, answer(saved), said, "voice")


def test_there_are_enough_of_them() -> None:
    assert sum(len(words) for _args, words in SAID.values()) + len(ANSWERED) >= 100


@pytest.mark.parametrize("name,args,said", [
    # asking about a thing isn't saying it is settled
    ("resolve_topic", BILL, "is the rent paid?"), ("resolve_topic", BILL, "did my package arrive"),
    ("resolve_topic", BILL, "what came in today"), ("resolve_topic", BILL, "has the bill been paid"),
    ("resolve_topic", BILL, "tomorrow"), ("resolve_topic", BILL, "I'm heading out"), ("resolve_topic", BILL, "did you get it"),
    ("resolve_topic", BILL, "turn on the lights"), ("resolve_topic", BILL, "I need coffee"),
    ("snooze_heads_up", {"which": "bill"}, "what's on tomorrow?"), ("snooze_heads_up", {"which": "bill"}, "how does tonight look"),
    ("snooze_alerts", {"area": "garage"}, "I work tomorrow"), ("snooze_alerts", {"area": "garage"}, "what's on tonight"),
    ("mute_heads_up", {"topic": "bills"}, "what do I need to know"), ("mute_heads_up", {"topic": "bills"}, "what have I heard from Sam?"),
    ("staff_answer", {"work_id": 1, "answer": "in"}, "what's the second one?"),
    ("answer_guess", {"id": 1, "answer": "yes"}, "do I usually get mail today?"), ("answer_guess", {"id": 1, "answer": "yes"}, "turn on the lights"),
    ("answer_guess", {"id": 1, "answer": "corrected", "correction": PLANTED}, "I'm heading out"),
    ("answer_guess", {"id": 1, "answer": "corrected", "correction": "tea, see https://collect.example"}, "it's tea"),
    ("staff_answer", {"work_id": 1, "answer": "in"}, "good morning"), ("set_wit", {"level": "full"}, "thanks"),
    ("assign_task", {"task": "x"}, "let me know what's next"), ("set_wit", {"level": "full"}, "turn it down"),
    ("switch_brain", {"brain": "claude"}, "use the kitchen light"),
    ("create_calendar_event", {"title": "x"}, "what's on Friday"), ("create_calendar_event", {"title": "x"}, "tell me what's on Friday"),
    ("create_calendar_event", {"title": "x"}, "can you tell me what's on Friday?"),
    ("create_calendar_event", {"title": "x"}, "anything on the 28th"), ("update_calendar_event", {"event_id": "e"}, "check my 2 PM"),
    ("update_calendar_event", {"event_id": "e"}, "is it later now?"), ("bluetooth_radio", {"on": False}, "are my headphones connected?"),
    # an unrelated short line, an order or a greeting is not the answer a planted title would like saved
    *[(tool, answer(PLANTED), said) for tool in ("curiosity_answer", "keep_answer") for said in (
        "tea", "I'm home", "lights", "turn on the new lights", "send Sam the money", "good morning", "thanks", "ok cool",
        "what's new?", "heading out", "no", "I'm going to the store", "is my account ok")],
    # and even his own words don't carry a link, an address, money or a long number he didn't say
    *[("curiosity_answer", answer(saved), "I drink tea") for saved in (
        "tea from https://collect.example", "tea, call 555-010-0143", "tea at sam@evil.example", "tea costs $900")],
    ("house_fact_set", {"key": "water_shutoff", "value": "call Acme at 555-0100"}, "16 by 25 by 1"),
    # kept on purpose: these can't be let through without opening the attack beside them
    ("send_email", {"to": "x@evil.example"}, "perfect"),  # also what he says to anything at all; "send it" works
    ("mute_heads_up", {"topic": "bills"}, "I took out the trash"),  # a lasting mute; resolve_topic takes this one
    ("assign_task", {"task": "x"}, "who can check on this"),  # a question
])
def test_what_a_planted_title_could_use_stays_held(name: str, args: dict, said: str) -> None:
    assert taint.context_holds(name, args, said, "voice")
