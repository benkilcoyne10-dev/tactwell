"""Wake word matching on the transcript.

The word is the assistant's name. For any name but Basil, ``heard`` has already written an addressed name as "Basil",
and it wakes only when that exact word starts a sentence, alone or after "hey" or "ok" (the user's rule, Dec 3):
none of the Basil spellings, near misses, mid-sentence or herb rules below apply.

Whisper spells "Basil" (BAH-zil) many ways, so the matcher accepts Basil, Bazil, Bahzil,
Bazel, Basel, "Bah zil" and close fuzzy matches, optionally after "hey", "okay" or "hi".
"""
from __future__ import annotations

import re
from difflib import SequenceMatcher

from ..brand import heard

DEFAULT_VARIANTS = ("basil", "bazil", "bahzil", "bazel", "basel", "bazzil", "bahsil", "bazille", "basile")
PREFIXES = {"hey", "hi", "okay", "ok", "yo", "hello", "oi"}
FILLERS = {"um", "umm", "uh", "uhh", "er", "erm"}  # "Um, hey Basil, …" (ChatGPT's C2 real wakes, Dec 1)
TURNS = {"but", "then", "actually", "and", "so", "now", "well"}  # "…but hey basil, list my tasks" (C8, Dec 1)
# real words close enough to pass the fuzzy match, never heard for the user's "Basil" in the logs (Nov 30)
NOT_NAMES = {"brazil", "hazel", "basin", "base", "bases", "basis", "baste", "bastes", "basted", "bezel", "bailey",
             "bail", "bails", "babel", "basie", "basie'll", "vasil", "vasily", "vassil"}
# Dec 1: the false-wake test, Gemini's R6 and ChatGPT's C1 near misses ("Hey, baste it", "Okay, Vasil, your serve")
# "Basil plants hate the cold": the herb, not him, when one of these follows a bare "basil" with no comma between
HERB_WORDS = {"and", "plant", "plants", "leaf", "leaves", "pesto", "seeds", "sauce", "oil", "grows"}
# ...and someone called Basil, talked about: one of these, or a surname, right after a bare "Basil" with no comma
THIRD_PERSON = {"is", "was", "has", "had", "says", "said", "played", "plays", "owns", "owned", "and"}


def _tokens(text: str) -> list[str]:
    return re.findall(r"[a-z']+", text.lower())


class WakeWordMatcher:
    def __init__(self, word: str = "basil", variants: tuple[str, ...] = DEFAULT_VARIANTS,
                 fuzz: float = 0.8, search_tokens: int = 4) -> None:
        self.basil = word.lower() == "basil"
        self._named = re.compile(r"\b(?:basil|%s)\b" % r"[\s-]+".join(map(re.escape, re.split(r"[ -]", word.lower()))), re.I)
        self.variants = tuple(dict.fromkeys((word.lower(), *variants))) if self.basil else ("basil",)
        self.fuzz = fuzz
        self.search_tokens = search_tokens

    def is_wake(self, token: str) -> bool:
        token = token.strip("'")
        if token in self.variants:
            return True
        if not self.basil or token in NOT_NAMES:
            return False
        return any(SequenceMatcher(None, token, v).ratio() >= self.fuzz for v in self.variants) and len(token) >= 4

    def mentions(self, transcript: str) -> bool:
        """A chosen name said somewhere that doesn't wake: talk about the assistant, never to be second-guessed."""
        return not self.basil and bool(self._named.search(heard(transcript))) and not self.match(transcript)[0]

    def _starts_a_sentence(self, transcript: str) -> tuple[bool, str]:
        words = transcript.split()
        bare = [re.sub(r"[^a-z']", "", w.lower()) for w in words]
        for i in range(len(words)):
            if i and words[i - 1][-1] not in ".!?":
                continue
            j = i + 1 if bare[i] in ("hey", "ok", "okay") else i
            if j >= len(words) or bare[j].strip("'") != "basil":
                continue
            nxt = words[j + 1] if j + 1 < len(words) else ""
            # "Tactwell is the name of…": talked about, not to
            if (j == i and words[j][-1].isalpha() and nxt
                    and (bare[j + 1] in THIRD_PERSON or (nxt[0].isupper() and bare[j + 1] != "i"))):
                continue
            rest = " ".join(words[j + 1:]).lstrip(",.!? ").strip()
            return True, rest or " ".join(words[:i]).strip()
        return False, transcript.strip()

    def match(self, transcript: str) -> tuple[bool, str]:
        """Return (heard_wake_word, the rest of the sentence after it)."""
        transcript = heard(transcript)
        if not self.basil:
            return self._starts_a_sentence(transcript)
        words = re.findall(r"\S+", transcript.strip())
        tokens = [_tokens(w) for w in words]
        flat: list[tuple[int, str]] = [(i, t) for i, parts in enumerate(tokens) for t in parts]
        for pos, (word_index, token) in enumerate(flat[: self.search_tokens + 1]):
            if token.endswith("'s"):
                continue  # "Basil's voice is way better": talk about him (false-wake test, Dec 1)
            candidates = [(token, word_index)]
            if self.basil and pos + 1 < len(flat) and len(token) <= 3:  # "bah zil" split in two; not "base is" (Dec 1)
                candidates.append((token + flat[pos + 1][1], flat[pos + 1][0]))
            for candidate, last_index in candidates:
                joined = last_index != word_index
                # two pieces joined must spell a variant, not just resemble one ("Okay, Baz will defend", Dec 1)
                if joined and candidate not in self.variants:
                    continue
                if self.is_wake(candidate):
                    before = [t for _, t in flat[:pos]]
                    after = flat[pos + 1][1] if pos + 1 < len(flat) else ""
                    if self.basil and not before and after in HERB_WORDS and words[word_index][-1].isalpha():
                        continue
                    # "Basil Rathbone played…", "Basil is the name of…": someone called Basil, talked about (C1, Dec 1)
                    nxt = words[word_index + 1] if word_index + 1 < len(words) else ""
                    if (not before and words[word_index][-1].isalpha() and nxt
                            and (after in THIRD_PERSON or (nxt[0].isupper() and after != "i"))):
                        continue
                    # "Could you, Basil, …": his name set off by commas mid-sentence is said to him (C2, Dec 1)
                    k = word_index - 1  # ...or "Could you, hey Basil, …"
                    if k > 0 and words[k].lower() in PREFIXES:
                        k -= 1
                    vocative = self.basil and k >= 0 and words[k].endswith(",") and words[last_index].endswith(",")
                    if all(t in PREFIXES or t in FILLERS or t == "wait" or (len(t) <= 4 and "basil".startswith(t))
                           for t in before) or vocative:  # ...and a restart: "Hey Bas... Basil, …" (C2)
                        rest = " ".join(words[last_index + 1:]).lstrip(",.!? ").strip()
                        return True, rest
        # "…the kitchen is dark, hey Basil, turn on the lights" / "…can you check that, Hey Basil?": "hey basil" after
        # a clause, anywhere in the sentence (ChatGPT's C2 hard wakes, Dec 1). What follows it is the request; with
        # nothing after it, what came before is.
        # (a dash is a clause break too: "One sec—Hey Basil, …"; and a capital "Hey" mid-sentence: "Ah, and Hey Basil")
        words = re.sub(r"\s*[—–]\s*|\s+-+\s+", ", ", transcript.strip()).split()
        for i in range(1, len(words) - 1):
            name = re.sub(r"[^a-z]", "", words[i + 1].lower())
            if ((words[i - 1][-1] in ",.!?:;" or words[i].startswith("Hey") or words[i - 1].lower() in TURNS)
                    and re.sub(r"[^a-z]", "", words[i].lower()) in PREFIXES and name in self.variants):
                rest = " ".join(words[i + 2:]).lstrip(",.!? ").strip()
                return True, rest or " ".join(words[:i]).rstrip(",.!? ").strip()
        return False, transcript.strip()
