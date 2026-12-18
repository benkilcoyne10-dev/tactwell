"""Wake on the assistant's chosen name, with or without "hey" in front (off unless BASIL_WAKE_BY_NAME is on).

Microphones often cut the "hey" off, so "Juniper is the door locked?" arrives without it. This matcher takes any
one- or two-word name and decides from the words alone whether the line is said to the assistant or about someone
(or something) with that name:

* where the name stands: the start of the line or of a sentence, after a greeting or a pause word ("um", "so",
  "okay so", "hold on."), or at the very end ("lights off, Juniper");
* what follows it: a request ("turn...", "what...", "is the...?", "can you...") rather than talk about a person
  ("Juniper said...", "Juniper's bike", "Juniper Falls is on"), a song, a message read out, or words to a pet or a
  child ("Juniper, sit.", "...your shoes");
* how it was heard: speech to text misspells names, so close spellings count too ("Junipur", "Juni per", "Dr. Fern").

A wake only says the line was meant for the assistant. The request still goes through the app's usual path, so an
unlock or a garage door still waits for its confirmation (basil/security.py), and a line that is only "yes" or "no"
never wakes it here: a yes belongs to the follow-up window, not to a passing "Jack, yes."
"""
from __future__ import annotations

import re
from difflib import SequenceMatcher

from ..brand import heard

GREETS = {"hey", "hi", "hello", "okay", "ok", "yo", "hiya"}
PAUSES = {"um", "umm", "uh", "uhh", "er", "erm", "hmm", "so", "okay", "ok", "alright", "right", "oh", "well",
          "wait", "hold", "on", "sorry", "actually", "now", "excuse", "me"}
ABBREVIATIONS = {"dr": "doctor", "ms": "miss", "mrs": "missus", "mr": "mister", "capt": "captain", "st": "saint"}
# reading out someone else's words: the name after one of these (or after a colon or a quote mark) isn't a wake
REPORTED = {"says", "said", "say", "texted", "wrote", "writes", "message", "note", "reads", "read", "reading",
            "card", "letter", "sang", "sings", "singing", "lyrics", "quote", "email", "asks", "asked"}
# a word right before a name at the end that makes it talk about the person ("I'm meeting Juniper.")
BEFORE_END = {"is", "are", "was", "were", "with", "to", "for", "at", "from", "about", "like", "and", "or", "than",
              "of", "by", "call", "tell", "ask", "text", "saw", "met", "seen", "see", "meet", "meeting", "invite",
              "love", "miss", "thank", "thanks", "hug", "find", "called", "named", "told", "the", "a", "my", "our",
              "your", "his", "her", "their", "dear", "sweet", "poor", "good", "bad", "oh"}
WH = {"what", "what's", "whats", "when", "when's", "where", "where's", "who", "who's", "why", "how", "how's", "which"}
STRONG = {"turn", "switch", "set", "play", "pause", "resume", "skip", "add", "remind", "tell", "show", "read", "lock",
          "unlock", "open", "close", "dim", "brighten", "raise", "lower", "start", "cancel", "check", "find",
          "search", "list", "mute", "unmute", "wake", "shuffle", "repeat", "increase", "decrease", "remove",
          "delete", "schedule", "text", "call", "message", "send", "order", "volume", "lights", "light", "timer",
          "louder", "quieter", "next", "previous", "goodnight", "announce", "broadcast", "define", "spell",
          "translate", "convert", "calculate", "look", "give"}
WEAK = {"put", "make", "get", "let's", "lets", "stop", "help", "bring", "keep", "leave", "go", "i", "i'd", "let"}
AUX = {"is", "are", "was", "were", "do", "does", "did", "can", "could", "will", "would", "should", "has", "have",
       "may", "shall"}
SUBJECTS = {"the", "it", "there", "my", "our", "your", "this", "that", "these", "those", "a", "an", "any", "anyone",
            "someone", "anything", "something", "i", "we", "you", "he", "she", "they", "all", "everything"}
DOMAIN = {"light", "lights", "lamp", "lamps", "thermostat", "heat", "heating", "temperature", "degrees", "door",
          "doors", "lock", "locked", "unlocked", "garage", "timer", "timers", "alarm", "alarms", "reminder",
          "reminders", "weather", "rain", "snow", "forecast", "music", "song", "songs", "playlist", "volume",
          "time", "calendar", "schedule", "list", "shopping", "grocery", "tasks", "task", "news", "traffic",
          "fan", "tv", "television", "blinds", "camera", "cameras", "minutes", "minute", "hours", "seconds",
          "tomorrow", "today", "sunset", "sunrise", "radio", "podcast", "speaker", "thermometer", "ac"}
# words to a person or a pet, not to the assistant
PERSON = {"your", "yours", "homework", "shoes", "teeth", "bath", "peas", "buddy", "sit", "stay", "heel", "fetch",
          "hungry", "sleepy", "school", "dog", "boy", "girl", "kitty", "sweetie", "honey", "darling",
          "love", "miss", "cry", "kiss", "hug", "dinner", "breakfast", "lunch", "nap", "potty", "chewing",
          "barking", "naughty", "treat", "treats", "leash", "walkies", "toy", "toys"}
YES_NO = {"yes", "yeah", "yep", "yup", "no", "nope", "ok", "okay", "sure", "thanks", "thank", "you", "please",
          "fine", "right", "alright", "go", "ahead", "do", "it", "confirm", "confirmed"}
# little words that sound like part of a name now and then but must never stand for one on their own
NEVER_NAME = {"a", "an", "the", "i", "it", "is", "are", "was", "and", "or", "of", "to", "in", "on", "at", "for",
              "you", "he", "she", "we", "they", "me", "my", "so", "oh", "ok", "hey", "hi", "if", "said", "say",
              "be", "by", "do", "go", "no", "up", "us", "as", "um", "uh", "can", "will", "would", "what", "that",
              "this", "with", "not", "but", "all", "any", "her", "him", "his", "its", "our", "out", "off"}
_TOKEN = re.compile(r"[A-Za-z0-9]+(?:'[A-Za-z]+)?")
_ABBREV = re.compile(r"\b(%s)\." % "|".join(ABBREVIATIONS), re.I)


def sound_key(word: str) -> str:
    """A rough key for how an English speller would write what was heard: Rows and Rose, Macs and Max match."""
    w = re.sub(r"[^a-z]", "", word.lower())
    if not w:
        return ""
    if len(w) > 3:  # a last "-er", "-ar", "-a" or "-ah" sound the same when the r isn't said: River, Riva, Rivah
        w = re.sub(r"(?:[aeiouy]r|ah|uh|a)$", "@", w)
    for a, b in (("^kn", "n"), ("^wr", "r"), ("^ps", "s"), ("^x", "s"), ("ph", "f"), ("gh", ""), ("ck", "k"),
                 ("tch", "ch"), ("dg", "j"), ("qu", "kw"), ("sch", "sk"), ("c(?=[eiy])", "s"), ("sh|ch|tio|sio", "X"),
                 ("c", "k"), ("q", "k"), ("x+", "ks"), ("z", "s"), ("wh", "w")):
        w = re.sub(a, b, w)
    first = "a" if w[0] in "aeiouy@" else w[0]
    rest = re.sub(r"[aeiouy]", "", w[1:])
    rest = re.sub(r"(?<![aeiouy])h|h(?![aeiouy])|w(?![aeiouy])", "", rest)
    return re.sub(r"(.)\1+", r"\1", first + rest)


class _Tok:
    __slots__ = ("raw", "low", "start", "end")

    def __init__(self, m: re.Match[str]) -> None:
        self.raw, self.low, self.start, self.end = m.group(0), m.group(0).lower(), m.start(), m.end()


class NameWakeMatcher:
    """``match(text)`` gives (woke, the request), like ``WakeWordMatcher``."""

    def __init__(self, word: str) -> None:
        self.name = " ".join(word.split())
        parts = [ABBREVIATIONS.get(p, p) for p in re.split(r"[ -]", self.name.lower()) if p]
        self.parts = [p.replace("'", "") for p in parts]
        self.joined = "".join(self.parts)
        self.short = len(self.joined) <= 3

    # --- the name ---------------------------------------------------------------------------------------------
    def _word_is(self, said: str, part: str) -> bool:
        said = ABBREVIATIONS.get(said, said).replace("'", "")
        if said == part:
            return True
        if said in NEVER_NAME or len(said) < 2:
            return False
        if len(part) <= 3 or len(said) <= 3:  # short names: the same sound, or nothing
            return sound_key(said) == sound_key(part) and abs(len(said) - len(part)) <= 2
        return sound_key(said) == sound_key(part) or SequenceMatcher(None, said, part).ratio() >= 0.8

    def _span_at(self, toks: list[_Tok], i: int) -> int:
        """How many words from ``i`` on are the name as heard (0: not the name)."""
        low = [t.low.removesuffix("'s") if t.low.endswith("'s") and not self.joined.endswith("s") else t.low
               for t in toks]
        if low[i] == "basil":  # the app's own spelling of an addressed name (brand.heard)
            return 1
        n = len(self.parts)
        if n == 1 and i + 1 < len(toks) and len(self.joined) >= 3 and not toks[i].raw.endswith("'s"):
            # one name heard as two words ("Juni per", "May pull", "Eye vee"): tried first, so "Toby us" isn't "Toby"
            pair = (low[i] + low[i + 1]).replace("'", "")
            ratio = SequenceMatcher(None, pair, self.joined).ratio()
            alone = SequenceMatcher(None, low[i], self.joined).ratio()
            same_sound = sound_key(pair) == sound_key(self.joined) != sound_key(low[i])
            head = low[i][:len(self.joined)]
            starts_alike = low[i][0] == self.joined[0] and SequenceMatcher(None, head, self.joined[:len(head)]).ratio() >= 0.6
            if starts_alike and low[i] != self.joined and low[i + 1] not in NEVER_NAME - {"us", "her", "oh"} and (
                    (same_sound and ratio >= (0.75 if low[i] in NEVER_NAME else 0.6))
                    or (low[i] not in NEVER_NAME and ratio > alone and ratio >= 0.85)):
                return 2
        if i + n <= len(toks) and all(self._word_is(low[i + k], self.parts[k]) for k in range(n)):
            return n
        if n == 2 and i + 2 <= len(toks) and low[i] == self.parts[0] and SequenceMatcher(
                None, " ".join(low[i:i + 2]), " ".join(self.parts)).ratio() >= 0.85:
            return 2
        one = low[i].replace("'", "")
        if n == 2 and one not in NEVER_NAME and SequenceMatcher(None, one, self.joined).ratio() >= 0.85:
            return 1  # "Rubyjane", "Mistilly"
        return 0

    # --- the words around it ----------------------------------------------------------------------------------
    @staticmethod
    def _request(words: list[str], question: bool, loose: bool) -> bool:
        """Do these words ask the assistant for something? ``loose``: the name was set off by a greeting or a comma."""
        while words and words[0] in PAUSES - {"right", "now", "okay", "ok", "alright", "on"}:
            words = words[1:]
        if not words or all(w in YES_NO for w in words):
            return False
        first, second = words[0], words[1] if len(words) > 1 else ""
        domain = any(w in DOMAIN for w in words)
        if any(w in PERSON for w in words) and first not in STRONG:
            return False
        if first in ("please",) and len(words) > 1:
            return NameWakeMatcher._request(words[1:], question, loose)
        if first in AUX and second == "you":
            if first in ("can", "could", "will", "would"):
                return True
            return question and (domain or second in ("there",))  # "did you..." is mostly to a person
        if first in WH:
            return True
        if first in STRONG:
            return True
        if first in AUX and second in SUBJECTS:
            return question
        if first in WEAK and domain:
            return True
        if first in DOMAIN and len(words) <= 4:
            return True
        return loose and domain and len(words) <= 8

    def match(self, transcript: str) -> tuple[bool, str]:
        text = _ABBREV.sub(lambda m: m.group(1), heard(transcript or ""))
        toks = [_Tok(m) for m in _TOKEN.finditer(text)]
        i = 0
        while i < len(toks):
            span = self._span_at(toks, i)
            if not span:
                i += 1
                continue
            woke, rest = self._decide(text, toks, i, i + span)
            if woke:
                return True, rest
            i += span
        return False, text.strip()

    def _decide(self, text: str, toks: list[_Tok], i: int, j: int) -> tuple[bool, str]:
        if toks[j - 1].low.endswith("'s") and not self.joined.endswith("s"):
            return False, ""  # "Juniper's bike"
        before = text[:toks[i].start]
        if ":" in before or '"' in before or "\u201c" in before:
            return False, ""  # a message read out
        # the sentence the name is in, up to the name
        cut = max(before.rfind(c) for c in ".!?")
        clause = [t for t in toks[:i] if t.start > cut]
        clause_words = [t.low for t in clause]
        if any(w in REPORTED for w in clause_words):
            return False, ""
        after = text[toks[j - 1].end:]
        gap_after = after[:toks[j].start - toks[j - 1].end] if j < len(toks) else after
        set_off = bool(re.search(r"[,.!?;\u2026\u2014\u2013]|\s-\s|\.\.\.", gap_after))
        question = text.rstrip().endswith("?")
        greeted = bool(clause_words) and clause_words[-1] in GREETS
        at_start = all(w in PAUSES or w in GREETS for w in clause_words)
        if at_start:
            rest_text = after.lstrip(" ,.!?;:-\u2026\u2014\u2013")
            rest_toks = [t.low for t in toks[j:]]
            while rest_toks and rest_toks[0] in ("um", "umm", "uh", "uhh", "er", "erm", "hmm"):
                rest_toks = rest_toks[1:]
                rest_text = re.sub(r"^\W*[A-Za-z]+\W*", "", rest_text, count=1)
            if rest_toks and self._span_at(toks, j):  # "Juniper, Juniper, where did you go?"
                return False, ""
            if not rest_toks:
                return (greeted or not clause_words or bool(re.search(r"[?.!]\s*$", text))), ""
            nxt = toks[j]
            if not set_off and not greeted:
                # no comma and no "hey": the words straight after must ask for something ("Juniper is the door
                # locked?"), and not tell of the person ("Juniper said...", "Juniper Okafor", "Juniper Falls")
                if nxt.raw[0].isupper() and nxt.low != "i" and nxt.low not in STRONG | WH | AUX:
                    return False, ""
                if nxt.low not in STRONG | WH | AUX | DOMAIN and re.search(r"(?:ed|[^su]s)$", nxt.low):
                    return False, ""
                if nxt.low in ("and", "or", "too", "also", "says", "said", "was", "has", "had"):
                    return False, ""
            if self._request(rest_toks, question, set_off or greeted):
                return True, rest_text.strip()
            return False, ""
        # the name at the very end: "Lights off, Juniper." / "What time is it Juniper?"
        if j == len(toks) and not re.search(r"[A-Za-z0-9]", after):
            gap_before = text[toks[i - 1].end:toks[i].start] if i else ""
            comma = "," in gap_before
            if not comma and clause_words and clause_words[-1] in BEFORE_END:
                return False, ""
            words, stop = list(clause_words), toks[i].start
            if words and words[-1] in GREETS:  # "...can you check that, hey Juniper?"
                words, stop = words[:-1], clause[-1].start
            if not words:
                return False, ""
            if comma or words[0] in STRONG | WH or (words[0] in AUX and len(words) > 1 and words[1] in SUBJECTS):
                if self._request(words, question, False) and (comma or words[0] in STRONG | WH | AUX):
                    start = clause[0].start
                    return True, text[start:stop].rstrip(" ,-\u2014").strip()
        return False, ""

    def mentions(self, transcript: str) -> bool:
        """The name said somewhere that doesn't wake: talk about the assistant (or a person), not to be second-guessed."""
        text = heard(transcript or "")
        toks = [_Tok(m) for m in _TOKEN.finditer(_ABBREV.sub(lambda m: m.group(1), text))]
        return any(self._span_at(toks, i) for i in range(len(toks))) and not self.match(transcript)[0]
