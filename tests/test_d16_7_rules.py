"""D16-7 milestone 1: automations: the rule, the validator, the plain words, sun times and the sentence parser."""
from __future__ import annotations

from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from basil.automations.parse import NotUnderstood, parse, parse_with_model
from basil.automations.rule import Refused, readable, resolve_rooms, validate
from basil.automations.sun import is_dark, location, sun_times

TZ = ZoneInfo("America/Chicago")
ROOMS = {"living_room": "Living room", "kitchen": "Kitchen", "bedroom": "Primary bedroom", "porch": "Front step",
         "gym": "Home gym", "hallway": "Hallway"}

READS = [
    ("When I get home after dark, turn on the hall light and tell me what came in the mail.",
     "When you get home, if it's dark out: turn on the Hallway light, then show you what came in the mail."),
    ("At sunset turn on the porch light", "At sunset: turn on the Front step light."),
    ("30 minutes before sunrise on weekdays, set the thermostat to 68",
     "30 minutes before sunrise, on weekdays: set the thermostat to 68°F."),
    ("Every weekday at 6:30 am turn on the kitchen lights at 40% and tell me what's next on my calendar",
     "On weekdays at 6:30 AM: turn on the Kitchen light at 40%, then show you what's next on your calendar."),
    ("When everyone leaves, turn off all the lights and set the thermostat to 62",
     "When everyone has left: turn off all the lights, then set the thermostat to 62°F."),
    ("When motion in the porch after dark, turn on the porch light, wait 10 minutes then turn off the porch light",
     "When motion starts in the Front step, if it's dark out: turn on the Front step light, wait 10 minutes, then "
     "turn off the Front step light. It doesn't run in quiet hours."),
    ("10 minutes before my meeting called standup, say \"Standup in ten, grab your coffee\"",
     "10 minutes before an event matching \"standup\" starts: say \"Standup in ten, grab your coffee\"."),
    ("When mail arrives from school, tell me what came in the mail",
     "When mail arrives from \"school\": show you what came in the mail. It doesn't run in quiet hours."),
    ("When the garage opens, turn on the gym light", "When the garage opens: turn on the Home gym light. It doesn't run in quiet hours."),
    ("At 11 pm put the house in night mode and turn off the living room and kitchen lights",
     "Every day at 11:00 PM: put the house in night mode, turn off the Living room light, then turn off the Kitchen "
     "light."),
    ("When I get home, text Sam that I'm home",
     "When you get home: ask you before any message to Sam (\"I'm home\"); it sends nothing."),
    ("At 9 pm, remind me to take out the trash, not during quiet hours",
     "Every day at 9:00 PM: say \"Reminder: take out the trash\". It doesn't run in quiet hours."),
    ("When it gets dark, turn on the living room lamp at 30%", "At sunset: turn on the Living room light at 30%."),
    ("When I get home, if nobody is home, set the thermostat to 70 after 5 minutes",
     "When you get home, if nobody is home: set the thermostat to 70°F. It waits 5 minutes first and checks again."),
    ("At noon on weekends, say \"Lunch?\"", "On weekends at noon: say \"Lunch?\""),
]


@pytest.mark.parametrize("sentence,expected", READS)
def test_sentences_read_back_in_plain_words(sentence: str, expected: str) -> None:
    rule = resolve_rooms(parse(sentence), ROOMS)
    assert readable(rule, ROOMS) == expected


@pytest.mark.parametrize("sentence", [
    "When I get home, unlock the front door", "At 10 pm lock the doors", "At sunset open the garage",
    "When everyone leaves, arm the alarm", "When I leave, turn on the cameras", "At midnight disarm the alarm",
    "When motion in the porch, start recording",
])
def test_locks_garage_alarm_and_cameras_are_never_a_rules(sentence: str) -> None:
    with pytest.raises(Refused, match="never change locks"):
        parse(sentence)


def test_messages_and_money_only_ask() -> None:
    rule = parse("When I get home, pay the cleaner")
    assert rule["actions"] == [{"type": "ask", "kind": "money", "to": "", "text": "pay the cleaner"}]
    assert "it pays nothing" in readable(rule)
    with pytest.raises(Refused, match="away mode"):
        validate({"trigger": {"type": "presence", "to": "away"}, "actions": [{"type": "house_mode", "mode": "away"}]})
    for bad in ({"type": "lock", "door": "front"}, {"type": "garage", "open": True}, {"type": "camera"}):
        with pytest.raises(Refused):
            validate({"trigger": {"type": "time", "at": "07:00"}, "actions": [bad]})


@pytest.mark.parametrize("sentence", ["Make me a sandwich", "turn on the lights", "", "x" * 401,
                                      "When I get home, do the thing"])
def test_what_it_cant_read_it_says(sentence: str) -> None:
    with pytest.raises(NotUnderstood):
        parse(sentence)


def base(**kw: object) -> dict[str, object]:
    return {"trigger": {"type": "time", "at": "07:00"}, "actions": [{"type": "say", "text": "hi"}], **kw}


@pytest.mark.parametrize("rule", [
    {"trigger": {"type": "time", "at": "25:00"}, "actions": [{"type": "say", "text": "hi"}]},
    {"trigger": {"type": "time", "at": "07:00", "days": [7]}, "actions": [{"type": "say", "text": "hi"}]},
    {"trigger": {"type": "time", "at": "07:00", "days": [True]}, "actions": [{"type": "say", "text": "hi"}]},
    {"trigger": {"type": "sun", "event": "noon"}, "actions": [{"type": "say", "text": "hi"}]},
    {"trigger": {"type": "device", "kind": "light", "id": "x", "to": "open"}, "actions": [{"type": "say", "text": "x"}]},
    {"trigger": {"type": "time", "at": "07:00"}, "actions": []},
    {"trigger": {"type": "time", "at": "07:00"}, "actions": [{"type": "wait", "min": 5}]},
    {"trigger": {"type": "time", "at": "07:00"}, "actions": [{"type": "say", "text": "x"}] * 7},
    {"trigger": {"type": "time", "at": "07:00"}, "actions": [{"type": "light", "room": "k", "on": True, "brightness": 101}]},
    {"trigger": {"type": "time", "at": "07:00"}, "actions": [{"type": "light", "room": "k", "on": "yes"}]},
    {"trigger": {"type": "time", "at": "07:00"}, "actions": [{"type": "thermostat", "target_f": 95}]},
    {"trigger": {"type": "time", "at": "07:00"}, "actions": [{"type": "thermostat"}]},
    {"trigger": {"type": "time", "at": "07:00"}, "actions": [{"type": "say", "text": "x" * 301}]},
    {"trigger": {"type": "time", "at": "07:00"}, "actions": [{"type": "send_email"}]},
    base(conditions=[{"type": "dark"}, {"type": "light"}]),
    base(conditions=[{"type": "between", "start": "07:00", "end": "07:00"}]),
    base(delay_min=121), base(delay_min=True), base(cooldown_min=0),
    base(actions=[{"type": "wait", "min": 120}, {"type": "wait", "min": 121}, {"type": "say", "text": "x"}]),
    "not a rule",
])
def test_the_validator_takes_only_good_rules(rule: object) -> None:
    with pytest.raises(ValueError):
        validate(rule)


def test_rooms_are_matched_to_the_house() -> None:
    rule = parse("At 7 am turn on the hall light and the kitchen light")
    assert [a["room"] for a in resolve_rooms(rule, ROOMS)["actions"]] == ["hallway", "kitchen"]
    with pytest.raises(ValueError, match="no attic light here. The rooms are: Front step, Hallway"):
        resolve_rooms(parse("At 7 am turn on the attic light"), ROOMS)
    with pytest.raises(ValueError, match="could be"):
        resolve_rooms(parse("At 7 am turn on the room light"), {"a_room": "A room", "b_room": "B room"})
    assert resolve_rooms(parse("At 7 am turn off all the lights"), ROOMS)["actions"][0]["room"] == "all"
    trig = resolve_rooms(parse("When motion in the hall, turn on the hall light"), ROOMS)["trigger"]
    assert trig == {"type": "device", "kind": "motion", "id": "hallway", "to": "on"}


def test_sun_times_and_dark() -> None:
    lat, lon = location("40.0", "-90.0")  # a made-up spot in the middle of the US
    rise, sets = sun_times(date(2026, 12, 21), lat, lon, TZ) or (None, None)
    assert rise is not None and sets is not None
    assert (7, 0) <= (rise.hour, rise.minute) <= (7, 30) and (16, 30) <= (sets.hour, sets.minute) <= (16, 50)
    summer = sun_times(date(2026, 6, 21), lat, lon, TZ)
    assert summer is not None and summer[1].hour == 20
    assert sun_times(date(2026, 6, 21), 78.0, 15.0, ZoneInfo("Europe/Oslo")) is None  # midnight sun
    assert is_dark(datetime(2026, 12, 21, 17, 30, tzinfo=TZ), lat, lon)
    assert not is_dark(datetime(2026, 6, 21, 17, 30, tzinfo=TZ), lat, lon)
    assert is_dark(datetime(2026, 6, 21, 18, 30, tzinfo=TZ), None, None)  # no town set: 6 PM to 7 AM
    assert not is_dark(datetime(2026, 6, 21, 7, 30, tzinfo=TZ), None, None)
    assert location("91", "0") == (None, None) and location("", "") == (None, None)


async def test_the_model_fallback_is_checked_like_the_parser() -> None:
    answers = ['Sure! {"trigger": {"type": "time", "at": "7am"}, "actions": [{"type": "say", "text": "hi"}]}',
               '```json\n{"trigger": {"type": "time", "at": "07:00"}, "actions": [{"type": "say", "text": "hi"}]}\n```']
    seen: list[str] = []

    async def call(system: str, user: str, max_tokens: int) -> str:
        seen.append(user)
        return answers.pop(0)

    rule = await parse_with_model("every morning at seven say hi", call)
    assert rule["trigger"] == {"type": "time", "at": "07:00", "days": [0, 1, 2, 3, 4, 5, 6]}
    assert "the time is a time like 07:30" in seen[1]  # the retry showed the mistake

    async def locks(system: str, user: str, max_tokens: int) -> str:
        return '{"trigger": {"type": "presence", "to": "home"}, "actions": [{"type": "lock", "door": "front"}]}'

    with pytest.raises(Refused):
        await parse_with_model("when I get home do the door thing", locks)

    async def says_no(system: str, user: str, max_tokens: int) -> str:
        return '{"refused": "it asks to unlock a door"}'

    with pytest.raises(Refused):
        await parse_with_model("unlock it when I'm near", says_no)

    async def junk(system: str, user: str, max_tokens: int) -> str:
        return "I'm not sure"

    with pytest.raises(NotUnderstood):
        await parse_with_model("whatever", junk)


@pytest.mark.parametrize("sentence,at", [
    ("At 7 every evening say hi", "19:00"),
    ("every night at 9 say hi", "21:00"),
    ("every morning at 7 say hi", "07:00"),
    ("at 6:45 in the morning say hi", "06:45"),
    ("At 10 at night turn off all the lights", "22:00"),
])
def test_time_words_after_or_before_the_hour(sentence: str, at: str) -> None:
    rule = parse(sentence)
    trig = rule["trigger"]
    assert trig["type"] == "time" and trig["at"] == at
    assert trig["days"] in ([], list(range(7)))
    assert readable(rule).startswith("Every day at ")
