"""A sentence to a rule. The plain parser below handles the usual shapes with no model, no cost and no internet;
``parse_with_model`` is the fallback: a checked JSON answer, with one retry that shows the model its mistake.
Either way the result goes through ``rule.validate``, so a model can't write a rule the parser couldn't.

"When I get home after dark, turn on the hall light and tell me what came in the mail."
-> presence home; dark; light hall on, mail_summary.
"""
from __future__ import annotations

import json
import re
from typing import Any, Awaitable, Callable

from .rule import ACTIONS, CONDITIONS, NEVER, NEVER_WORDS, TRIGGERS, WEEKDAYS, WEEKEND, Refused, validate

DAY_WORDS = {"monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3, "friday": 4, "saturday": 5, "sunday": 6,
             "mon": 0, "tue": 1, "tues": 1, "wed": 2, "thu": 3, "thur": 3, "thurs": 3, "fri": 4, "sat": 5, "sun": 6}
_DAY = r"(?:mon|tue|tues|wed|thu|thur|thurs|fri|sat|sun)(?:day|nesday|sday|urday|rsday)?s?"
_TIME = r"(?:(?P<h>\d{1,2})(?::(?P<m>\d{2}))?(?:\s*(?P<ap>a\.?m\.?|p\.?m\.?))?|(?P<word>noon|midnight))"
_NUM = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "five": 5, "ten": 10, "fifteen": 15, "twenty": 20,
        "thirty": 30, "forty five": 45, "half an": 30, "a half": 30}
_N = r"(\d{1,3}|a|an|one|two|three|five|ten|fifteen|twenty|thirty|half an)"


class NotUnderstood(ValueError):
    """The plain parser couldn't read the sentence; the model may."""


def _n(word: str) -> int:
    return int(word) if word.isdigit() else _NUM.get(word, 0)


def _span_minutes(n: str, unit: str) -> int:
    return _n(n) * (60 if unit.startswith("h") else 1)


def _hm(m: re.Match[str]) -> str:
    if m.group("word"):
        return "12:00" if m.group("word") == "noon" else "00:00"
    h, mins = int(m.group("h")), int(m.group("m") or 0)
    ap = (m.group("ap") or "").replace(".", "")
    if ap == "pm" and h < 12:
        h += 12
    elif ap == "am" and h == 12:
        h = 0
    if h > 23 or mins > 59:
        raise NotUnderstood("that time isn't on a clock")
    return f"{h:02d}:{mins:02d}"


def _days_in(text: str) -> list[int] | None:
    if re.search(r"\b(weekdays?|work ?days?|monday (to|through) friday)\b", text):
        return list(WEEKDAYS)
    if re.search(r"\bweekends?\b", text):
        return list(WEEKEND)
    found = [DAY_WORDS[w.rstrip("s")[:3] if w.rstrip("s")[:3] in DAY_WORDS else w.rstrip("s")]
             for w in re.findall(rf"\b{_DAY}\b", text) if (w.rstrip("s")[:3]) in DAY_WORDS]
    return sorted(set(found)) or None


class _Text:
    """The sentence, with each understood part cut out so what's left is the actions."""

    def __init__(self, sentence: str) -> None:
        s = sentence.strip().lower()
        s = s.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
        self.raw = re.sub(r"\s+", " ", s).rstrip(".!")
        self.left = self.raw

    def take(self, pattern: str) -> re.Match[str] | None:
        m = re.search(pattern, self.left)
        if m:
            self.left = (self.left[:m.start()] + " , " + self.left[m.end():])
        return m


def _trigger(t: _Text) -> dict[str, Any] | None:
    m = t.take(r"\b(?:when|once|as soon as|whenever) (?:i|we|someone|anyone|you) (?:get|gets|come|comes|arrive|"
               r"arrives|am|are) (?:back )?home\b|\bwhen i arrive\b|\bwhen i'm home\b")
    if m:
        return {"type": "presence", "to": "home"}
    m = t.take(r"\bwhen (?:i|we|everyone|everybody) (?:leave|leaves|go out|head out|have left|has left)"
               r"(?: (?:home|the house))?\b|\bwhen (?:nobody|no one|no-one) is (?:home|left)\b")
    if m:
        return {"type": "presence", "to": "away"}
    if t.take(r"\bwhen it (?:gets|is getting|'s getting|turns) dark\b"):
        return {"type": "sun", "event": "sunset", "offset_min": 0, "days": []}
    m = t.take(rf"\b(?:(?P<n>{_N}) (?P<u>minutes?|mins?|hours?) (?P<rel>before|after) |at |when it's |^)"
               r"(?P<ev>sunset|sundown|dusk|sunrise|dawn|sun ?up|sun ?down)\b")
    if m:
        ev = "sunset" if m.group("ev") in ("sunset", "sundown", "dusk", "sun down", "sundown") else "sunrise"
        if m.group("ev") in ("sun up", "sunup"):
            ev = "sunrise"
        off = _span_minutes(m.group("n"), m.group("u")) if m.group("n") else 0
        if m.group("rel") == "before":
            off = -off
        days = _days_in(t.left)
        if days:
            t.take(r"\b(?:on |every )?(?:weekdays?|weekends?|work ?days?)\b")
        return {"type": "sun", "event": ev, "offset_min": off, "days": days or []}
    m = t.take(rf"\b(?P<n>{_N}) (?P<u>minutes?|mins?|hours?) (?P<rel>before|after) (?:my |a |an |the |each |every )?"
               r"(?:next |first )?(?:(?P<pre>[a-z0-9'&-]{2,30}(?: [a-z0-9'&-]{2,30})?) )??"
               r"(?P<what>meetings?|events?|appointments?|calls?)"
               r"(?: (?:called|about|for|with|named) \"?(?P<match>[a-z0-9 '&-]{2,60}?)\"?)?"
               r"(?P<edge> (?:starts?|begins?|ends?|finishes))?(?=,|$| and | then |\.)")
    if m:
        off = _span_minutes(m.group("n"), m.group("u"))
        edge = "end" if (m.group("edge") or "").strip().startswith(("end", "fin")) else "start"
        return {"type": "calendar", "when": edge, "offset_min": -off if m.group("rel") == "before" else off,
                "match": (m.group("match") or m.group("pre") or "").strip()}
    m = t.take(r"\bwhen (?:my |a |an |the )?(?:next )?(?P<what>meeting|event|appointment|call)"
               r"(?: (?:called|about|for|with|named) \"?(?P<match>[a-z0-9 '&-]{2,60}?)\"?)? "
               r"(?P<edge>starts|begins|ends|finishes)\b")
    if m:
        return {"type": "calendar", "when": "end" if m.group("edge") in ("ends", "finishes") else "start",
                "offset_min": 0, "match": (m.group("match") or "").strip()}
    m = t.take(r"\bwhen (?:i get |i receive |there's |there is )?(?:an? |new )?(?:e-?mail|mail|message)s? "
               r"(?:comes in |arrives |shows up )?(?:from \"?(?P<frm>[a-z0-9 .@&'-]{2,60}?)\"?)?"
               r"(?: about \"?(?P<about>[a-z0-9 .&'-]{2,60}?)\"?)?(?: (?:comes in|arrives|shows up))?(?=,|$| and | then )")
    if m and (m.group("frm") or m.group("about") or re.search(r"\b(comes in|arrives|shows up|new|get|receive)\b",
                                                              m.group(0))):
        return {"type": "mail", "from": re.sub(r"^the ", "", (m.group("frm") or "").strip()),
                "about": (m.group("about") or "").strip()}
    m = t.take(r"\bwhen (?:there's |there is )?motion (?:starts |is seen )?(?:in|on|at) (?:the )?(?P<room>[a-z ]{2,30}?)"
               r"(?=,|$| and | then | after | if | between | turn | switch )")
    if m:
        return {"type": "device", "kind": "motion", "id": m.group("room").strip(), "to": "on"}
    m = t.take(r"\bwhen (?:the )?(?P<room>[a-z ]{2,30}?) lights? (?:turns?|goes|go|is turned|are turned|comes|come) "
               r"(?P<st>on|off)\b")
    if m:
        return {"type": "device", "kind": "light", "id": m.group("room").strip(), "to": m.group("st")}
    m = t.take(r"\bwhen (?:the )?garage(?: door)? (?P<st>opens|is opened|closes|is closed)\b")
    if m:
        return {"type": "device", "kind": "garage", "id": "garage", "to": "open" if "open" in m.group("st") else "closed"}
    m = t.take(r"\bwhen (?:the )?(?P<door>front|back) door (?P<st>unlocks|is unlocked|locks|is locked)\b")
    if m:
        return {"type": "device", "kind": "door", "id": m.group("door"),
                "to": "unlocked" if "unlock" in m.group("st") else "locked"}
    m = t.take(rf"\b(?P<days>every day |each day |daily |every morning |every evening |every night |(?:on |every )?"
               rf"(?:weekdays?|weekends?|work ?days?|{_DAY}(?:(?:,| and| or) {_DAY})*) )?at {_TIME}"
               rf"(?P<tail> (?:every day|each day|daily|every morning|every evening|every night|in the morning|"
               rf"in the evening|at night|tonight|(?:on |every )?(?:weekdays?|weekends?|work ?days?)))?\b")
    if m:
        days = _days_in((m.group("days") or "") + (m.group("tail") or ""))
        at = _hm(m)
        said = (m.group("days") or "") + (m.group("tail") or "")
        if not m.group("ap") and not m.group("word") and 1 <= int(m.group("h")) <= 11 \
                and re.search(r"evening|night|tonight", said):
            at = f"{int(at[:2]) + 12:02d}:{at[3:]}"
        return {"type": "time", "at": at, "days": days or []}
    # "if the garage door is open past 10 PM": checked at that time, each day. Only with am/pm, noon or midnight.
    m = t.take(rf"\b(?:past|after|by|come) (?:(?P<h>\d{{1,2}})(?::(?P<m>\d{{2}}))?\s*(?P<ap>a\.?m\.?|p\.?m\.?)|"
               rf"(?P<word>noon|midnight))(?P<tail> (?:at night|every night|every day|on weekdays|on weekends))?")
    if m:
        return {"type": "time", "at": _hm(m), "days": _days_in(m.group("tail") or "") or []}
    return None


def _conditions(t: _Text) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    if t.take(r"\b(?:after dark|after sunset|before sunrise|when it's dark|if it's dark(?: out(?:side)?)?|while it's dark|at night|in the dark|"
              r"when it is dark|if it is dark)\b"):
        out.append({"type": "dark"})
    elif t.take(r"\b(?:during the day|in daylight|while it's light|if it's light(?: out)?|when it's light(?: out)?|"
                r"in the daytime)\b"):
        out.append({"type": "light"})
    m = t.take(rf"\b(?:but )?(?:only )?(?:if it's |when it's )?between {_TIME.replace('?P<', '?P<a')} "
               rf"and {_TIME.replace('?P<', '?P<b')}")
    if m:
        groups = m.groupdict()

        def side(p: str) -> str:
            g = {k[1:]: v for k, v in groups.items() if k.startswith(p)}

            class _M:
                def group(self, k: str) -> Any:
                    return g.get(k)
            return _hm(_M())  # type: ignore[arg-type]

        start, end = side("a"), side("b")
        if not m.group("aap") and m.group("bap") and m.group("ah"):  # "between 10 and 6 am"
            h = int(start[:2])
            start = f"{h + 12:02d}:{start[3:]}" if h < 12 and int(end[:2]) < h else start
        out.append({"type": "between", "start": start, "end": end})
    m = t.take(r"\b(?:but )?(?:only )?(?:if|when|while|and) (?P<who>nobody|no one|no-one|someone|anyone|somebody|"
               r"everyone) (?:is|'s) (?:home|away|out|here)\b")
    if m:
        out.append({"type": "presence", "is": "away" if m.group("who") in ("nobody", "no one", "no-one", "everyone")
                    and "home" in m.group(0) or "away" in m.group(0) or "out" in m.group(0) else "home"})
        if m.group("who") == "everyone" and "home" in m.group(0):
            out[-1]["is"] = "home"
    m = t.take(r"\b(?:but )?(?:only )?(?:if|while) (?:the )?(?P<room>[a-z ]{2,30}?) lights? (?:is|are) (?P<st>on|off)\b")
    if m:
        out.append({"type": "device", "kind": "light", "id": m.group("room").strip(), "is": m.group("st")})
    m = t.take(r"\b(?:but )?(?:only )?(?:if|when|while) (?:the )?garage(?: door)? (?:is|'s) (?:still |left )?"
               r"(?P<st>open|closed|shut)\b")
    if m:
        out.append({"type": "device", "kind": "garage", "id": "garage",
                    "is": "open" if m.group("st") == "open" else "closed"})
    m = t.take(r"\b(?:but )?(?:only )?(?:if|when|while) (?:the )?(?P<door>front|back) door (?:is|'s) (?:still |left )?"
               r"(?P<st>unlocked|locked)\b")
    if m:
        out.append({"type": "device", "kind": "door", "id": m.group("door"), "is": m.group("st")})
    m = t.take(r"\b(?:but )?(?:only )?(?:on|during) (?P<d>weekdays|weekends|work ?days)\b")
    if m:
        out.append({"type": "days", "days": _days_in(m.group("d")) or []})
    return out


_SPLIT = re.compile(r"\s*(?:,\s*and then|, then|,\s*and|\band then\b|\bthen\b|\band also\b|,|;|\band\b)\s*")
_VERB = re.compile(r"^(?:please |also |and |then )*(turn|switch|dim|brighten|set|put|tell|say|announce|remind|notify|alert|"
                   r"text|message|email|e-mail|send|call|pay|buy|order|transfer|venmo|lock|unlock|open|close|arm|"
                   r"disarm|record|start|stop|let me know|read|give|wait)\b")


def _action(phrase: str, verb_before: str) -> list[dict[str, Any]] | None:
    p = phrase.strip(" ,.")
    if not p:
        return []
    if not _VERB.match(p) and verb_before:
        p = f"{verb_before} {p}"
    if NEVER.search(p) and re.match(r"^(?:please )?(lock|unlock|open|close|arm|disarm|record|start|stop|turn|switch|"
                                    r"set|put)\b", p) and not re.search(r"\blights?\b", p):
        raise Refused(NEVER_WORDS)
    m = re.match(r"^(?:please )?(?:turn|switch) (?P<st>on|off) (?:the |all the |all )?(?P<room>[a-z ]{0,30}?) ?"
                 r"(?P<l>lights?|lamps?)(?: (?:on|off))?(?: (?:to|at) (?P<b>\d{1,3}) ?%)?$", p) or \
        re.match(r"^(?:please )?(?:turn|switch) (?:the |all the |all )?(?P<room>[a-z ]{0,30}?) ?(?P<l>lights?|lamps?) "
                 r"(?P<st>on|off)(?: (?:to|at) (?P<b>\d{1,3}) ?%)?$", p)
    if m:
        room = (m.group("room") or "").strip() or "all"
        if room in ("the", "all the"):
            room = "all"
        out: dict[str, Any] = {"type": "light", "room": room, "on": m.group("st") == "on"}
        if m.group("b") and out["on"]:
            out["brightness"] = int(m.group("b"))
        return [out]
    m = re.match(r"^(?:please )?(?:dim|brighten|set) (?:the |all the )?(?P<room>[a-z ]{0,30}?) ?(?:lights?|lamps?) "
                 r"(?:to|at) (?P<b>\d{1,3}) ?(?:%|percent)$", p)
    if m:
        room = (m.group("room") or "").strip() or "all"
        return [{"type": "light", "room": room, "on": True, "brightness": int(m.group("b"))}]
    m = re.match(rf"^(?:please )?wait (?:for )?(?P<n>{_N}) (?P<u>minutes?|mins?|hours?)(?: first)?$", p)
    if m:
        return [{"type": "wait", "min": _span_minutes(m.group("n"), m.group("u"))}]
    m = re.match(r"^(?:please )?(?:set|turn) (?:the )?(?:thermostat|heat|heating|temperature|ac|a/c|air)"
                 r"(?: (?:up|down))? to (?P<f>\d{2})(?: ?(?:°|degrees?)(?: ?f)?)?$", p)
    if m:
        return [{"type": "thermostat", "target_f": int(m.group("f"))}]
    m = re.match(r"^(?:please )?(?:set|switch|put) (?:the )?thermostat (?:to |on )?(?P<mode>heat|cool|auto|off)$", p)
    if m:
        return [{"type": "thermostat", "mode": m.group("mode")}]
    m = re.match(r"^(?:please )?(?:put|set|switch) (?:the )?house (?:in|into|to) (?P<mode>night|home|away)(?: mode)?$", p)
    if m:
        return [{"type": "house_mode", "mode": m.group("mode")}]
    if re.match(r"^(?:please )?(?:tell|read|give) me (?:what came in the mail|what's in the mail|the mail|"
                r"what the mail (?:was|is)|about the mail|my mail)$|^(?:please )?let me know what came in the mail$", p):
        return [{"type": "mail_summary"}]
    if re.match(r"^(?:please )?(?:tell|read|give) me (?:what's next|what is next|my next (?:meeting|event)|"
                r"what's on my calendar|my agenda|the agenda)(?: on my calendar| today)?$", p):
        return [{"type": "next_event"}]
    m = re.match(r"^(?:please )?(?:notify|alert|tell|warn|ping) me(?: (?:that|about) \"?(?P<t>.{1,280}?)\"?)?$|"
                 r"^(?:please )?(?:let me know|send me (?:a |an )?(?:notification|alert|heads up))$", p)
    if m:
        return [{"type": "notify", "text": _cap(m.group("t") or "")}]  # no words given: parse() writes them
    m = re.match(r"^(?:please )?(?:say|announce) \"?(?P<t>.{1,300}?)\"?$", p)
    if m:
        return [{"type": "say", "text": _cap(m.group("t"))}]
    m = re.match(r"^(?:please )?remind me (?:to |about |that )?(?P<t>.{1,280})$", p)
    if m:
        return [{"type": "say", "text": "Reminder: " + m.group("t").strip()}]
    m = re.match(r"^(?:please )?(?:text|message|email|e-mail|send (?:a )?(?:text|message|email) to|call) "
                 r"(?P<to>[a-z0-9 .@'-]{1,40}?)(?:(?: (?:that|saying|to say|and say))? \"(?P<q>[^\"]{1,280})\"|"
                 r" (?:that|saying|to say|and say) (?P<t>.{1,280}?))?$", p)
    if m:
        return [{"type": "ask", "kind": "message", "to": m.group("to").strip(),
                 "text": (m.group("q") or m.group("t") or "a message").strip()}]
    if re.match(r"^(?:please )?(?:pay|buy|order|transfer|venmo|send money|send \$)", p):
        return [{"type": "ask", "kind": "money", "to": "", "text": p}]
    return None


def _as_written(sentence: str, text: str) -> str:
    """The user's own capitals back on words the rule will say ("Reminder: " and quotes aside)."""
    head = "Reminder: " if text.startswith("Reminder: ") else ""
    body = text[len(head):]
    flat = re.sub(r"\s+", " ", sentence.replace("\u2019", "'").replace("\u2018", "'"))
    m = re.search(re.escape(body), flat, re.I)
    if not m:
        return text
    found = m.group(0)
    return head + (found[:1].upper() + found[1:] if not head and text[:1].isupper() else found)


def _notice(trigger: dict[str, Any], conditions: list[dict[str, Any]]) -> str:
    """What "notify me" says when the sentence gave no words: the thing the rule watches."""
    from .rule import check_condition, check_trigger, condition_text, trigger_text

    seen = [condition_text(check_condition(c)) for c in conditions if c["type"] == "device"]
    if seen:
        return _cap(" and ".join(seen)) + "."
    return _cap(re.sub(r"^when ", "", trigger_text(check_trigger(trigger)), flags=re.I)) + "."


def _cap(text: str) -> str:
    text = text.strip()
    return text[:1].upper() + text[1:]


def parse(sentence: str) -> dict[str, Any]:
    """The rule's parts from a sentence, checked by ``validate``. Raises NotUnderstood or Refused."""
    if not sentence or len(sentence) > 400:
        raise NotUnderstood("Say the rule in one sentence, under 400 characters.")
    t = _Text(sentence)
    quoted: list[str] = []

    def keep(m: re.Match[str]) -> str:  # "say 'dinner's ready'": the words inside quotes aren't parsed
        quoted.append(m.group(1))
        return f"\x00{len(quoted) - 1}\x00"

    t.left = re.sub(r"\"([^\"]{1,300})\"", keep, t.left)
    trigger = _trigger(t)
    if trigger is None:
        raise NotUnderstood("I couldn't tell what should start it (a time, sunset, getting home, a device, a "
                            "meeting or a mail).")
    conditions = _conditions(t)
    delay = 0
    m = t.take(rf"\b(?:after (?P<n>{_N}) (?P<u>minutes?|mins?|hours?)|(?P<n2>{_N}) (?P<u2>minutes?|mins?|hours?) "
               r"later)\b")
    if m:
        delay = _span_minutes(m.group("n") or m.group("n2"), m.group("u") or m.group("u2"))
    skip_quiet = True if t.take(r"\b(?:but )?(?:not|never) (?:during|in) quiet hours\b|\bunless it's quiet hours\b") \
        else False if t.take(r"\b(?:and )?(?:also|even) (?:during|in) quiet hours\b") else None  # None: rule.py decides
    rest = re.sub(r"^\s*(?:when|if|at|on|then|,|\s)+", "", t.left)
    rest = re.sub(r"\s*,\s*(?:,\s*)+", ", ", rest).strip(" ,")
    rest = re.sub(r"\b([a-z]+(?: [a-z]+)?) and (?:the )?([a-z]+(?: [a-z]+)?) (lights|lamps)\b", r"\1 \3, \2 \3", rest)
    actions: list[dict[str, Any]] = []
    verb = ""
    for piece in _SPLIT.split(rest):
        piece = re.sub(r"\x00(\d+)\x00", lambda q: f"\"{quoted[int(q.group(1))]}\"", piece).strip()
        if not piece or piece in ("please", "also"):
            continue
        found = _action(piece, verb)
        for act in found or []:
            if act["type"] == "notify" and not act["text"]:
                act["text"] = _notice(trigger, conditions)
            elif act["type"] in ("say", "ask", "notify"):
                act["text"] = _as_written(sentence, act["text"])
                if act["type"] == "ask" and act.get("to"):
                    act["to"] = _as_written(sentence, act["to"])
        if found is None:
            raise NotUnderstood(f"I couldn't read \"{piece}\" as something a rule can do.")
        actions.extend(found)
        vm = re.match(r"^(?:please )?((?:turn|switch) (?:on|off))\b", piece)
        if vm:
            verb = vm.group(1)
        elif _VERB.match(piece):
            verb = ""
    if not actions:
        raise NotUnderstood("I couldn't tell what the rule should do.")
    return validate({"trigger": trigger, "conditions": conditions, "actions": actions, "delay_min": delay,
                     "skip_quiet": skip_quiet})


# ------------------------------------------------------------------ the model, when the parser can't
MODEL_SYSTEM = f"""You turn one sentence into a home automation rule for the user's assistant. Answer with only one
JSON object: {{"trigger": {{...}}, "conditions": [...], "actions": [...], "delay_min": 0}}.
Add "skip_quiet": true only if the sentence says not in quiet hours, or false only if it says also in quiet hours.
trigger "type" is one of {", ".join(TRIGGERS)}:
  time {{"at": "HH:MM", "days": [0-6, Monday is 0]}}; sun {{"event": "sunrise"|"sunset", "offset_min": -30}};
  device {{"kind": "light"|"motion"|"door"|"garage"|"thermostat"|"house_mode", "id": "kitchen", "to": "on"}};
  presence {{"to": "home"|"away"}}; calendar {{"when": "start"|"end", "offset_min": -10, "match": "dentist"}};
  mail {{"from": "school", "about": ""}}.
conditions, each "type" one of {", ".join(CONDITIONS)}: dark; light; between {{"start": "22:00", "end": "06:00"}};
  days {{"days": [0,1,2,3,4]}}; presence {{"is": "home"|"away"}}; device {{"kind": "light", "id": "porch", "is": "off"}}.
actions, each "type" one of {", ".join(ACTIONS)}: light {{"room": "hallway", "on": true, "brightness": 60}};
  thermostat {{"target_f": 68}} or {{"mode": "heat"}}; house_mode {{"mode": "home"|"night"}}; say {{"text": "..."}};
  notify {{"text": "..."}} (a line on the screen and phone, for "notify me", "tell me", "let me know");
  mail_summary {{}}; next_event {{}}; wait {{"min": 10}}; ask {{"kind": "message"|"money", "to": "...", "text": "..."}}.
A rule never changes locks, the garage, the alarm or cameras: if the sentence asks for that, answer
{{"refused": "why"}}. A message or a payment is always an "ask" action. Use only what the sentence says."""


class _Unusable(ValueError):
    """The model's answer can't be used, with the reason in words it can act on."""


def _json_in(text: str) -> Any:
    """The first JSON object in the answer, past a code fence, a <think> block or a sentence around it."""
    t = re.sub(r"<think>.*?(?:</think>|\Z)", "", str(text or ""), flags=re.S | re.I)
    dec = json.JSONDecoder()
    for m in re.finditer(r"\{", t):
        try:
            value, _end = dec.raw_decode(t, m.start())
        except ValueError:
            continue
        if isinstance(value, dict):
            return value
    raise _Unusable("There was no JSON object in the answer. Answer with only the JSON object.")


async def parse_with_model(sentence: str, call: Callable[[str, str, int], Awaitable[str]],
                           tries: list[str] | None = None) -> dict[str, Any]:
    """Ask, check, and on a bad answer ask once more with the mistake shown. ``tries`` collects each mistake."""
    def check(obj: Any) -> dict[str, Any]:
        if isinstance(obj, dict) and obj.get("refused"):
            raise Refused(NEVER_WORDS)
        try:
            return validate(obj)
        except Refused:
            raise
        except ValueError as exc:
            raise _Unusable(str(exc)) from None

    user = f"<sentence>{json.dumps(sentence)}</sentence>"
    text = await call(MODEL_SYSTEM, user, 700)
    try:
        return check(_json_in(text))
    except _Unusable as first:
        if tries is not None:
            tries.append(str(first))
        again = (f"{user}\n\nYour last answer couldn't be used: {first}\nYour last answer was:\n"
                 f"{' '.join(str(text or '').split())[:600]}\nAnswer again with only the JSON object.")
        try:
            return check(_json_in(await call(MODEL_SYSTEM, again, 700)))
        except _Unusable as second:
            if tries is not None:
                tries.append(str(second))
            raise NotUnderstood(f"I couldn't turn that into a rule: {second}") from None
