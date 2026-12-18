"""Whose words a voice transcript holds, read in code before anything can act on them (the 0.2.0 exam: with a TV or a
second person in the transcript the local model switched lights for the other voice, and asked when it didn't need to).

``sort`` gives one of three verdicts:
  own     the user's words to the assistant: what to act on, with the other voices' sentences cut out
  other   a TV or a song, a story someone tells, or a request to another person ("Mom, turn off the light"): no
          action and no reply
  unsure  a request that came with TV words and no wake word: one short question (ASK), nothing done yet

``one_ask`` keeps a reply to one question, and drops an offer ("Would you like me to...?") after a tool already did
what was asked or after the answer was given: clear means no question. Standard library only.
"""
from __future__ import annotations

import re

ASK = "Was that for me?"

_TV = re.compile(
    r"\b(?:after the break|stay tuned|coming up(?: next| tonight| after)?|tonight on|top stor(?:y|ies)|breaking news|"
    r"this just in|back to you|channel \d+|brought to you by|sponsored by|in other news|news at \d+|our viewers|"
    r"tune in|previously on|we'll be right back|don't go anywhere|call now|order now|limited time|call us|"
    r"lines are open|only at|on sale|book now|you're listening to|this is the weather|top of the hour|"
    r"don't touch that dial|you're on the air|tonight's episode|tonight's forecast|here's the forecast|"
    r"the number below)\b"
    r"|\[(?:music|applause|laughter|laughing|dramatic music|theme music|tv|television|crowd)[^\]]*\]|♪", re.I)
# a sentence said to someone else: a kin word or a pet name first, a name and a comma first, or a name at its end
_TO_KIN = re.compile(r"^(?:(?:ok(?:ay)?|hey|so|um|uh|alright|all right),?\s+)?(?:mom|mum|mommy|dad|daddy|honey|babe|"
                     r"baby|sweetie|sweetheart|kids|guys|you guys|buddy|grandma|grandpa|nana|papa|sis|bro|dude)\b", re.I)
_TO_NAME = re.compile(r"^(?:(?:ok(?:ay)?|hey|so),?\s+)?(?P<name>[a-z]{2,15}),\s", re.I)
_NAME_LAST = re.compile(r",\s+(?P<name>[a-z]{2,15})[.!?]*$", re.I)
_TOLD = re.compile(r"^(?:and |so |then )?(?:he|she|they|someone|somebody|the (?:guy|man|woman|lady|kid|detective|anchor|"
                   r"host|narrator|announcer)) (?:said|says|"
                   r"told|tells|was like|goes|whispers|whispered|shouts|shouted|yells|yelled|asked|asks)\b", re.I)
# "No, I'm talking to you, Sarah." takes back everything before it
_NOT_YOU = re.compile(r"\b(?:i'?m|i am|i was) (?:talking|speaking) to (?:you|him|her|them)\b(?!,? basil)|"
                      r"\bnot (?:talking to )?you,? basil\b", re.I)
_SPLIT = re.compile(r"(?<=[.!?])\s+|\s+(?:—|--)\s+")
_OFFER = re.compile(r"\b(?:would you like|do you want|want me to|shall i|should i|anything else|is there anything|"
                    r"can i help|need anything)\b", re.I)


# a leading or closing name means "said to someone else" only for these: common person names and pet words. A brand,
# an app or a device ("Netflix, pause.", "Spotify, next song.", "Kitchen, lights off.") is a request, and so is any
# name the assistant answers to. shortcut: a fixed list misses rarer names, which then go to the model as before
_PEOPLE = set("""
honey hon babe baby bud buddy pal mate dude bro sis sweetie sweetheart darling love mom mum mommy mama dad daddy papa
grandma grandpa nana nan granny kids kiddo guys son
james john robert michael william david richard joseph thomas charles chris christopher daniel matt matthew anthony
mark don donald steven steve paul andrew andy josh joshua ken kenneth kevin brian george tim timothy ron ronald jason
jeff jeffrey ryan jacob jake gary nick nicholas eric jon jonathan stephen larry justin scott brandon sam
samuel greg gregory frank alex alexander ray raymond patrick pat jack dennis jerry tyler aaron jose adam nathan henry
zach zachary doug douglas pete peter kyle noah ethan jeremy walter christian keith roger terry austin sean gerald carl
harold dylan arthur lawrence jordan jesse bryan billy bruce gabriel joe joey logan alan albert juan wayne elijah randy
roy vincent ralph eugene russell bobby mason philip phil louis liam luke owen leo max oliver lucas mike tom tommy danny
mary patricia jennifer jen jenny linda elizabeth liz beth barbara susan sue jessica jess sarah karen lisa nancy betty
sandra margaret ashley kim kimberly emily donna michelle carol amanda melissa deborah debbie stephanie dorothy rebecca
becky sharon laura cynthia amy kathleen kathy angela shirley brenda emma anna ann anne pam pamela nicole helen samantha
katherine kate katie christine debra rachel carolyn janet maria olivia heather diane julie joyce victoria kelly
christina lauren joan evelyn judith judy megan meg andrea cheryl hannah jacqueline martha madison teresa gloria sara
janice ann kathryn abigail abby sophia sophie frances jean alice judy isabella julia grace amber denise danielle
marilyn beverly charlotte natalie theresa diana brittany doris kayla alexis lori mia ava chloe zoe lily ella priya
maya nina tina rose ruby lucy jane molly
""".split())


def _other(sentence: str, names: tuple[str, ...]) -> bool:
    s = sentence.strip().lstrip(".\u2026 ").strip()
    named = {m.group("name").lower() for m in (_TO_NAME.match(s), _NAME_LAST.search(s)) if m}
    if named & set(names):
        return False  # said to the assistant by name (a chosen name too, even a person's)
    return bool(_TV.search(s) or _TO_KIN.match(s) or _TOLD.match(s) or named & _PEOPLE or _CROWD.search(s)
                or _vocative(s, names))


# "Turn off the lights, Marcus, they'll ..." "Theo, put your shoes on." "Open the gate, Mr. Fenwick, ...": a
# capitalized name set off by a comma, said to someone who isn't the assistant
_VOCATIVE = re.compile(r"(?:^|,\s+)(?:(?:Mr|Mrs|Ms|Dr)\.?\s+)?([A-Z][a-z]{1,14})(?=\s*[,!?.]|\s*$)")
_NOT_A_NAME = {
    "yes", "no", "okay", "ok", "sure", "fine", "well", "so", "hey", "hi", "oh", "please", "thanks", "right",
    "again", "now", "wow", "look", "wait", "actually", "also", "then", "and", "but", "honestly", "alright", "great",
    "perfect", "cool", "nice", "good", "sorry", "today", "tonight", "tomorrow", "monday", "tuesday", "wednesday",
    "thursday", "friday", "saturday", "sunday", "january", "february", "march", "april", "may", "june", "july",
    "august", "september", "october", "november", "december", "first", "next", "later", "quick", "quickly", "um",
    "uh", "hmm", "yeah", "yep", "nope", "true", "exactly", "anyway", "otherwise", "instead", "too", "thank",
    # a room or a device's own brand said first is a request to the house ("Netflix, pause." "Kitchen, lights off.")
    "kitchen", "bedroom", "hallway", "hall", "living", "office", "porch", "garage", "den", "basement", "bathroom",
    "netflix", "spotify", "roku", "alexa", "google", "siri", "youtube", "hulu", "sonos", "plex", "disney", "apple",
    "amazon", "pandora", "chromecast", "nest", "ring", "hue", "tv", "television", "radio", "speaker", "lights",
    "light", "music", "computer", "phone", "thermostat", "fan", "heater",
}


def _vocative(sentence: str, names: tuple[str, ...]) -> bool:
    for m in _VOCATIVE.finditer(sentence):
        word = m.group(1).lower()
        if word not in _NOT_A_NAME and word not in names and m.end() < len(sentence.rstrip(" .!?")) + 1:
            if m.start() == 0 and not sentence[m.end():].lstrip().startswith(","):
                continue  # a capital at the start without a comma after it is just the first word
            return True
    return False


_VOICE = re.compile(r"(?:^|\n|\s)Voice\s*(\d+)\s*:\s*", re.I)
_REPLY_WORDS = 6


def _voices(text: str) -> list[tuple[str, str]] | None:
    """[(voice, words)] for a transcript a speaker-splitting transcriber wrote ("Voice 1: ..."), else None."""
    marks = list(_VOICE.finditer(text or ""))
    if len(marks) < 2:
        return None
    return [(m.group(1), " ".join(text[m.end():(marks[i + 1].start() if i + 1 < len(marks) else len(text))].split()))
            for i, m in enumerate(marks)]


# a short last line with none of these words, or one that starts "I ..." / "We ...", answers a person; "Lights off.",
# "Louder.", "Please turn it off." are requests to the assistant even with a TV line before them
_ASKS_FOR = re.compile(r"\b(?:turn|set|switch|shut|off|on|up|down|louder|quieter|softer|brighter|dimmer|dim|lights?|"
                       r"lamp|timer|alarm|remind|text|message|play|pause|stop|skip|lock|unlock|volume|tv|music|heat|"
                       r"thermostat|again|mute|open|close|add|cancel)\b", re.I)


def _a_reply(words: str) -> bool:
    first = re.sub(r"[^a-z']", "", (words.split() or [""])[0].lower())
    return len(words.split()) <= _REPLY_WORDS and (first in ("i", "i'll", "i'm", "we", "we'll", "we're")
                                                   or not _ASKS_FOR.search(words))


def sort(text: str, woke: bool = False, names: tuple[str, ...] = ("basil",)) -> tuple[str, str]:
    """(verdict, the words to act on). ``woke``: the wake word was heard, so the words that aren't someone else's
    are the user's. ``names``: the assistant's own names, lower case ("Thanks, Basil." is said to it)."""
    lines = _voices(text)
    if lines:
        named = next((i for i, (_, w) in enumerate(lines) if any(re.search(rf"\b{re.escape(n)}\b", w, re.I)
                                                                  for n in names)), None)
        if named is not None:
            text = " ".join(w for _, w in lines[named:])  # what the room said before the assistant's name isn't his
        elif len({v for v, _ in lines}) > 1 and _a_reply(lines[-1][1]):
            return "other", ""  # "Can you turn the oven off?" "Yeah, one sec.": one person answering another
        else:
            text = " ".join(w for _, w in lines)
    said = " ".join((text or "").split())
    parts = [p for p in _SPLIT.split(said) if p.strip()]
    if not parts:
        return "own", said
    if any(_NOT_YOU.search(p) for p in parts):
        return "other", ""
    own = [p for p in parts if not _other(p, names)]
    if len(own) == len(parts):
        return "own", said
    if not own:
        return "other", ""
    kept = " ".join(own)
    if not woke and _TV.search(said):
        return "unsure", kept  # a request among TV words, and nobody said the name
    return "own", kept


def one_ask(reply: str, acted: bool = False) -> str:
    """``reply`` with at most one question, and no offer after a tool did the job or after an answer ("No, the garage
    is open. Would you like me to close it?" asks what nobody asked). Never empty when ``reply`` isn't."""
    parts = [p for p in re.split(r"(?<=[.!?])\s+", (reply or "").strip()) if p]
    out, asked = [], False
    for p in parts:
        if p.rstrip().endswith("?"):
            skip = asked or ((acted or out) and _OFFER.search(p))
            asked = True  # a dropped offer's "Or the hall?" goes with it
            if skip:
                continue
        out.append(p)
    return " ".join(out) if out else (reply or "").strip()


def extra_ask(sentence: str, asked: bool, acted: bool) -> bool:
    """For a reply spoken sentence by sentence: whether this one is a question too many (one already asked, or an offer
    after a tool did the job or an answer was said: ``acted`` is either)."""
    if not sentence.rstrip().endswith("?"):
        return False
    return asked or (acted and bool(_OFFER.search(sentence)))


# Inside the follow-up window no name is needed, so a TV, a radio or two people talking reach the model (Duet's
# practice set: it acted on 57 of 68 such clips). A follow-up said to the assistant is short, one request, and opens
# like one: a request word, or one that carries on from the last turn ("And the hall too.", "Make it fifteen.").
_FOLLOW_ON = {
    "and", "also", "now", "actually", "instead", "then", "plus", "too", "again", "what", "what's", "whats", "how",
    "how's", "when", "when's", "where", "where's", "which", "who", "why", "is", "are", "was", "does", "do", "did",
    "can", "could", "would", "will", "should", "make", "turn", "set", "add", "remind", "tell", "show", "open", "close",
    "start", "stop", "pause", "play", "skip", "put", "cancel", "call", "text", "read", "give", "find", "check",
    "dim", "lock", "unlock", "mark", "move", "remember", "lower", "raise", "louder", "quieter", "brighter", "dimmer",
    "yes", "yeah", "yep", "no", "nope", "sure", "ok", "okay", "thanks", "thank", "never", "please", "let's", "one",
    "more", "less", "up", "down", "same", "that's", "it's", "not", "just", "only", "both", "all",
}
_POLITE = re.compile(r"^(?:thanks|thank you|okay|ok|great|perfect|cool|nice|good|right)[.!,]?$", re.I)
FOLLOW_UP_WORDS = 10
# said to a room or an audience, wherever in the sentence: "Open your windows, folks, ..." "Set the table, kids, ..."
_CROWD = re.compile(r",\s*(?:folks|everyone|everybody|listeners|kids|guys|people|friends)\b|\b(?:top of the hour|"
                    r"this is the weather|you're listening to)\b", re.I)


# With no model to ask (no key), only a carry-on or a house command counts: no questions ("Did you feed the dog?"
# is for a person), and nobody else in it ("tell her I'm on my way")
_LOCAL_ON = {
    "and", "also", "too", "instead", "actually", "plus", "then", "now", "turn", "set", "dim", "lock", "unlock", "open",
    "close", "add", "remind", "play", "pause", "stop", "skip", "cancel", "make", "start", "show", "read", "check", "put",
    "lower", "raise", "louder", "quieter", "brighter", "dimmer",
}
_SOMEONE = re.compile(r"\b(?:she|he|they|her|him|them|his|hers|their|mom|dad|honey|babe|buddy)\b", re.IGNORECASE)


def follow_up(text: str, local: bool = False) -> bool:
    """Words heard in the follow-up window with no name said: True when they read like a follow-up to the assistant,
    False when they are someone else's (TV or radio words, a story, a second person answering, no request shape).
    ``local``: no model will check them (no key), so only a carry-on or a house command, never a question."""
    parts = [p.strip() for p in _SPLIT.split(" ".join((text or "").split())) if p.strip()]
    parts = [p for p in parts if not _POLITE.match(p)] or parts  # "Thanks. And the hall too." is one follow-up
    if not parts or len(parts) > 1:
        return False  # a line and its answer ("Can you turn the oven off? Yeah, one sec.") is two people
    s = parts[0]
    if (_TV.search(s) or _TOLD.match(s) or _other(s, ()) or _CROWD.search(s)
            or len(s.split()) > FOLLOW_UP_WORDS):
        return False
    first = re.sub(r"[^a-z']", "", s.split()[0].lower())
    if local:
        return first in _LOCAL_ON and not s.endswith("?") and not _SOMEONE.search(s)
    return first in _FOLLOW_ON


# "Turn off the light." with two lights on: which one is the user's to say, not the model's to guess
_ONE_LIGHT = re.compile(r"^(?:please,?\s+|(?:can|could|would) you\s+)?(?:turn|switch|shut)\s+(?:(?P<a>on|off)\s+the\s+"
                        r"light|the\s+light\s+(?P<b>on|off))(?:,?\s+please)?[.!?]?$", re.IGNORECASE)


def which_light(text: str, lights: dict[str, bool]) -> str:
    """One short question when ``text`` asks for "the light" and more than one could be meant (``lights``: room ->
    on), else ""."""
    m = _ONE_LIGHT.match(" ".join((text or "").split()))
    if not m:
        return ""
    off = (m["a"] or m["b"]).lower() == "off"
    rooms = [r.replace("_", " ") for r, on in (lights or {}).items() if bool(on) == off]
    if len(rooms) < 2:
        return ""
    if len(rooms) > 4:
        return "Which light?"
    return "Which light: " + ", ".join(f"the {r}" for r in rooms[:-1]) + f" or the {rooms[-1]}?"


# Speech-to-text writes the sound, not the word: "for for minutes", "seventy too", "the whether". Only spots where the
# number or the word can't be anything else are fixed, before the model reads the request.
_UNIT = r"(?:minutes?|mins?|hours?|seconds?|percent|degrees|o'?clock|a\.?m\.?|p\.?m\.?)"
_TENS = r"(?:twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety)"
_SOUNDS = (
    (re.compile(rf"\b(for|to|until|at|in)\s+(?:for|four)\s+(?={_UNIT}\b)", re.I), r"\1 four "),
    (re.compile(rf"\b(for|to|until|at|in)\s+(?:to|too|two)\s+(?={_UNIT}\b)", re.I), r"\1 two "),
    (re.compile(rf"\b(?:ate)\s+(?={_UNIT}\b)", re.I), "eight "),
    (re.compile(rf"\b(?:won)\s+(?={_UNIT}\b)", re.I), "one "),
    # "seventy too." at the end, or before a unit; never "twenty to ten" (a time) or "seventy to the right"
    (re.compile(rf"\b({_TENS})[\s-]+(?:to|too)\b(?=\s*(?:[.!?,]|$|{_UNIT}\b))", re.I), r"\1 two"),
    (re.compile(rf"\b({_TENS})[\s-]+for\b(?=\s*(?:[.!?,]|$|{_UNIT}\b))", re.I), r"\1 four"),
    (re.compile(rf"\b({_TENS})[\s-]+ate\b", re.I), r"\1 eight"),
    (re.compile(r"\bwhether\s+(?=(?:station|forecast|report|channel|radio|alerts?)\b)", re.I), "weather "),
    (re.compile(r"\b(bed|bath|living|dining|laundry)\s+room\b", re.I), lambda m: m[1] + ("room" if m[1].lower() in (
        "bed", "bath") else " room")),
    (re.compile(r"\bhall\s+way\b", re.I), "hallway"),
    (re.compile(r"\b(?:their|they're)\s+(?=in\s+(?:a|an|\d+|\w+)\s+" + _UNIT + r"|soon\b)", re.I), "there "),
)
_GROCERY = {"flower": "flour", "stake": "steak", "serial": "cereal", "time": "thyme", "leak": "leek",
            "pairs": "pears", "beats": "beets"}
_LIST = re.compile(r"\b(?:shopping|grocery|groceries)\s+list\b|\bto the list\b", re.I)


def fix_sounds(text: str) -> str:
    """``text`` with the homophones speech-to-text writes in requests put right ("for for minutes" -> "for four
    minutes", "seventy too" -> "seventy two", "the whether station" -> "the weather station", "stake" on a shopping
    list -> "steak"). Anything else is left as it was heard."""
    out = text or ""
    for pat, rep in _SOUNDS:
        out = pat.sub(rep, out)
    if _LIST.search(out):
        out = re.sub(r"\b(" + "|".join(_GROCERY) + r")\b(?!\s+(?:numbers?|killer|port|code|of)\b)",
                     lambda m: _GROCERY[m[1].lower()] if m[1].islower() else _GROCERY[m[1].lower()].capitalize(), out)
    return out
