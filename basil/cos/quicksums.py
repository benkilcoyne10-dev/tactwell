""""What's double 45?", "5 foot 11 in centimeters", "how many tablespoons in a cup": sums said out loud."""
from __future__ import annotations

import math
import re
from decimal import ROUND_HALF_UP, Decimal
from fractions import Fraction

_N = r"\d+(?:,\d{3})*(?:\.\d+)?"
_ASK = r"^(?:what(?:'s| is)|how much is|calculate|convert) "
_TIMES = {"double": 2.0, "twice": 2.0, "triple": 3.0, "a third of": 1 / 3, "one third of": 1 / 3,
          "a quarter of": 1 / 4, "one quarter of": 1 / 4, "a fourth of": 1 / 4, "two thirds of": 2 / 3,
          "three quarters of": 3 / 4,
          "a fifth of": 1 / 5, "one fifth of": 1 / 5, "a tenth of": 1 / 10, "one tenth of": 1 / 10}
_SCALE = re.compile(_ASK + rf"(?P<how>{'|'.join(_TIMES)}) (?P<n>{_N})$", re.I)
_HEIGHT = re.compile(_ASK + r"(?P<ft>[1-8]) ?(?:foot|feet|ft|') ?(?P<in>1[01]|\d)(?: inches| inch|\")?"
                     r" (?:in|to|into) (?P<to>centimeters|cm|meters|inches)$", re.I)
_REMAINDER = re.compile(_ASK + rf"the remainder (?:of|when you divide) (?P<a>{_N}) (?:divided )?by (?P<b>{_N})$", re.I)
_MOD = re.compile(_ASK + r"(?P<a>\d{1,12}) (?:mod|modulo) (?P<b>\d{1,12})$", re.I)
_FACTORIAL = re.compile(_ASK + r"(?P<n>\d{1,2}) factorial$", re.I)
_PRIME = re.compile(r"^is (?P<n>\d{1,9}) (?:a )?prime(?: number)?$", re.I)  # nine digits: trial division stays instant
_ROUND = re.compile(rf"^round (?P<n>{_N})(?: to the nearest (?P<to>whole number|ten|hundred|thousand)| to (?P<dp>[1-6]) decimals?(?: places?)?)?$", re.I)
_TO = {"ten": 10, "hundred": 100, "thousand": 1000}
_CUBE = re.compile(_ASK + rf"the cube root of (?P<n>{_N})$", re.I)
_DOZEN = re.compile(_ASK + rf"(?P<n>{_N}|half a|a) dozen$", re.I)
# each unit in the smallest of its family: teaspoons for the kitchen, seconds for time
_KITCHEN = {"teaspoon": 1, "tablespoon": 3, "cup": 48}
_CLOCK = {"second": 1, "minute": 60, "hour": 3600, "day": 86400, "week": 7 * 86400}  # no year: 365 or 366 is the model's to explain
_UNIT = "|".join([*_KITCHEN, *_CLOCK])
_HOW_MANY = re.compile(rf"^how many (?P<small>{_UNIT})s (?:are (?:there )?)?(?:in|is) (?P<n>{_N}|half an?|an?|one) (?P<big>{_UNIT})s?$", re.I)
_HALF_IN = re.compile(_ASK + rf"(?P<n>half an?) (?P<big>{_UNIT}) (?:in|to|into) (?P<small>{_UNIT})s$", re.I)
# "what's my pace if I run 3 miles in 24 minutes", "pace for 5k in 27:30"
_PACE = re.compile(r"^what(?:'s| is) (?:my |the )?pace (?:if i (?:run|ran|do|did) |for )"
                   rf"(?P<d>{_N}) ?(?P<unit>miles?|k|km|kilometers?) in "
                   r"(?:(?P<min>\d{1,3})(?::(?P<sec>[0-5]\d))?(?: minutes?)?)$", re.I)
# "how much is 12 an hour for 40 hours": pay before tax
_PAY = re.compile(rf"^(?:what(?:'s| is)|how much is) \$?(?P<rate>{_N})(?: dollars| bucks)? (?:an|per) hour "
                  rf"(?:for|times) (?P<hours>{_N}) hours?$", re.I)
# "how long to drive 200 miles at 70", "what's 100 miles at 65 miles an hour"
_DRIVE = re.compile(rf"^(?:how long (?:(?:is it|does it take|will it take) )?to (?:drive|go) |what(?:'s| is) )(?P<d>{_N}) miles "
                    rf"at (?P<mph>{_N})(?: ?mph| miles (?:an|per) hour)?$", re.I)
# "how much is 20 an hour a year", "what is 60000 a year per hour", "12 dollars a month for a year"
_YEARLY = re.compile(_ASK + rf"\$?(?P<v>{_N})(?: dollars| bucks)? (?P<per>an hour|per hour|a month|per month) "
                     r"(?:a|per|for a|in a) year$", re.I)
_HOURLY = re.compile(_ASK + rf"\$?(?P<v>{_N})(?: dollars| bucks)? (?:a|per) year (?:an|per) hour$", re.I)
_FULL_TIME = 40 * 52  # hours in a full-time year, said out loud in the reply
_SPEED = re.compile(_ASK + rf"(?:the |my )?average speed (?:if i (?:drive|drove|go) |for )(?P<d>{_N}) miles "
                    rf"in (?P<h>{_N}) hours?$", re.I)
# "average of 7 8 and 12": without "what's" or commas, so the list may be split by spaces alone
_AVERAGE = re.compile(rf"^(?:(?:what(?:'s| is) )?(?:the )?)?(?:average|mean) of (?P<list>{_N}(?:(?:,? and |, | ){_N}){{1,19}})$", re.I)
_MILES = re.compile(r"^what(?:'s| is) (?P<min>\d{1,2})(?::(?P<sec>[0-5]\d))?[ -]minute miles? for "
                    rf"(?P<d>{_N}) miles?$", re.I)


# "what letter comes after q", "what's the 5th letter of the alphabet"
_ABC = "abcdefghijklmnopqrstuvwxyz"
_NEXT_LETTER = re.compile(r"^what(?: letter)?(?:'s| is| comes) (?:right )?(?P<way>after|before) (?:the letter )?(?P<l>[a-z])"
                          r"(?P<in> in the alphabet)?$", re.I)
_NTH_LETTER = re.compile(r"^what(?:'s| is) the (?P<n>\d{1,2})(?:st|nd|rd|th) letter (?:of|in) the alphabet$", re.I)


def _letter(text: str) -> str | None:
    m = _NEXT_LETTER.match(text)
    # "what comes after a" alone could be a plan: it needs "letter" or "in the alphabet"
    if m and (m.group("in") or "letter" in text.lower()):
        i = _ABC.index(m.group("l").lower()) + (1 if m.group("way").lower() == "after" else -1)
        return f"{_ABC[i].upper()}." if 0 <= i < 26 else None
    m = _NTH_LETTER.match(text)
    if m and 1 <= int(m.group("n")) <= 26:
        return f"{_ABC[int(m.group('n')) - 1].upper()}."
    return None


_BAKERS = re.compile(r"^(?:what(?:'s| is)|how (?:many|much) is) (?:in )?a baker's dozen$", re.I)
_TAX = re.compile(rf"^(?:what(?:'s| is)|how much is) (?P<pct>\d{{1,2}}(?:\.\d+)?) ?(?:%|percent) (?:sales )?tax on \$?(?P<n>{_N})(?: dollars| bucks)?$", re.I)
_ZEROS = re.compile(r"^how many zero(?:e)?s (?:are (?:there )?)?(?:in|does) (?:a |one )?(?P<n>hundred|thousand|million|billion|trillion)(?: have)?$", re.I)
_ZERO_COUNT = {"hundred": 2, "thousand": 3, "million": 6, "billion": 9, "trillion": 12}
_SIDE_COUNT = {"triangle": 3, "square": 4, "rectangle": 4, "pentagon": 5, "hexagon": 6, "heptagon": 7,
               "octagon": 8, "nonagon": 9, "decagon": 10, "dodecagon": 12}
_SIDES = re.compile(rf"^how many sides (?:does (?:a|an) |are (?:there )?(?:on|in) (?:a|an) )(?P<shape>{'|'.join(_SIDE_COUNT)})(?: have)?$", re.I)
_ROMAN = re.compile(r"^what(?:'s| is) (?:(?P<a>\d{1,4}) in roman numerals?|the roman numerals? for (?P<b>\d{1,4}))$", re.I)


_POWER = re.compile(rf"^(?:what(?:'s| is)|how much is|calculate) (?P<n>{_N}) to the (?P<p>second|third|fourth|fifth|sixth) power$", re.I)
_POWERS = {"second": 2, "third": 3, "fourth": 4, "fifth": 5, "sixth": 6}
_FLOZ = re.compile(r"^how many (?:ml|milliliters?|millilitres?) (?:are (?:there )?)?(?:in|is) (?:a|an|one) fluid ounce$", re.I)


def _roman(n: int) -> str:
    out = ""
    for value, mark in ((1000, "M"), (900, "CM"), (500, "D"), (400, "CD"), (100, "C"), (90, "XC"), (50, "L"),
                        (40, "XL"), (10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I")):
        times, n = divmod(n, value)
        out += mark * times
    return out


def _facts(text: str) -> str | None:
    if _FLOZ.match(text):
        return "About 29.57."
    if (m := _POWER.match(text)) and (base := float(m.group("n").replace(",", ""))) <= 1000:  # bigger is no use out loud
        v = base ** _POWERS[m.group("p").lower()]
        return f"{'That' + chr(39) + 's' if abs(round(v, 2) - v) < 1e-9 else 'About'} {_show(v)}."
    if _BAKERS.match(text):
        return "13."
    if m := _ZEROS.match(text):
        return f"{_ZERO_COUNT[m.group('n').lower()]}."
    if m := _SIDES.match(text):
        return f"{_SIDE_COUNT[m.group('shape').lower()]}."
    if m := _ROMAN.match(text):
        n = int(m.group("a") or m.group("b"))
        return f"{_roman(n)}." if 0 < n < 4000 else None
    if m := _TAX.match(text):
        price = float(m.group("n").replace(",", ""))
        tax = int(price * float(m.group("pct")) + .5 + 1e-9) / 100  # half a cent goes up
        return f"${tax:,.2f} tax, ${price + tax:,.2f} total."
    return None


def _show(v: float) -> str:
    return f"{v:,.2f}".rstrip("0").rstrip(".")


# "area of a 10 by 12 room", "next even number after 7", "3 at 10 dollars each", "count to ten", "count down from 5"
_AREA = re.compile(rf"^(?:what(?:'s| is) the (?:area|square footage) of (?:a |an )?|how many square feet (?:is|are|in) (?:a |an )?)"
                   rf"(?P<w>{_N}) (?:by|x) (?P<l>{_N})(?: (?:foot|feet))?(?: room)?$", re.I)
_PARITY = re.compile(r"^what(?:'s| is) the next (?P<kind>even|odd) number after (?P<n>\d{1,12})$", re.I)
_EACH = re.compile(rf"^(?:what(?:'s| is)|how much (?:is|are)) (?P<n>\d{{1,6}}) (?:for|at) \$?(?P<p>{_N})(?: dollars| bucks)? (?:each|apiece|a piece)$", re.I)
_AFTER = re.compile(r"^what(?:'s| is) (?P<m>\d{1,3}) minutes (?P<way>from|after|before) (?P<h>1[0-2]|[1-9]):(?P<mm>[0-5]\d)$", re.I)
_COUNT = re.compile(r"^count (?P<down>down from|to) (?P<n>\d{1,2}|ten|twenty)$", re.I)
_RACE = re.compile(r"^how far is a (?P<half>half )?marathon$", re.I)
# "what's 70 percent of 200 pounds" (the unit stays), "what's 1 and a half times 180"
_OF_UNIT = re.compile(rf"^(?:what(?:'s| is) )?(?P<p>{_N}) ?(?:%|percent) of (?P<n>{_N}) (?P<unit>pounds|lbs|miles|minutes|hours|calories|grams)$", re.I)
_AND_HALF = re.compile(rf"^(?:what(?:'s| is) )(?P<w>\d{{1,3}}|one|two|three) and a half times (?P<n>{_N})$", re.I)
# food label arithmetic, not advice
_MACRO = re.compile(rf"^(?:how many calories (?:are (?:there )?)?(?:in|is) )(?P<g>{_N}) ?(?:grams|g) (?:of )?(?P<m>protein|carbs|carbohydrates|fat)$", re.I)
_PER_GRAM = {"protein": 4, "carbs": 4, "carbohydrates": 4, "fat": 9}
_WHOLE = {"one": 1, "two": 2, "three": 3}


def _more(text: str) -> str | None:
    if m := _OF_UNIT.match(text):
        v = float(m["p"].replace(",", "")) * float(m["n"].replace(",", "")) / 100
        return f"That's {_show(v)} {m['unit'].lower().replace('lbs', 'pounds')}."
    if m := _AND_HALF.match(text):
        times = _WHOLE.get(m["w"].lower()) or int(m["w"])
        return f"{_show((times + 0.5) * float(m['n'].replace(',', '')))}."
    if m := _MACRO.match(text):
        g, macro = float(m["g"].replace(",", "")), m["m"].lower()
        return f"{_show(g)} grams of {macro} is about {_show(g * _PER_GRAM[macro])} calories."
    if m := _AREA.match(text):
        return f"{_show(float(m['w'].replace(',', '')) * float(m['l'].replace(',', '')))} square feet."
    if m := _PARITY.match(text):
        n = int(m["n"]) + 1
        return f"{n + (n % 2 != (m['kind'].lower() == 'odd')):,}."
    if m := _EACH.match(text):
        return f"That's ${int(m['n']) * float(m['p'].replace(',', '')):,.2f}."
    if m := _AFTER.match(text):
        step = -int(m["m"]) if m["way"].lower() == "before" else int(m["m"])
        hour, minute = divmod((int(m["h"]) % 12 * 60 + int(m["mm"]) + step) % 720, 60)
        return f"{hour or 12}:{minute:02d}."
    if m := _COUNT.match(text):
        n = {"ten": 10, "twenty": 20}.get(m["n"].lower()) or int(m["n"])
        numbers = range(n, 0, -1) if m["down"].lower() != "to" else range(1, n + 1)
        return ", ".join(map(str, numbers)) + "." if 1 < n <= 20 else None
    if m := _RACE.match(text):
        return "13.1 miles, about 21.1 kilometers." if m["half"] else "26.2 miles, about 42.2 kilometers."
    return None


# "what percent of 80 is 20", "three eighths as a percent", "percent change from 50 to 65"
_PERCENT_OF = re.compile(rf"^what percent(?:age)? of (?P<b>{_N}) is (?P<a>{_N})$", re.I)
_PARTS = {"half": 2, "halves": 2, "third": 3, "quarter": 4, "fourth": 4, "fifth": 5, "sixth": 6, "eighth": 8, "tenth": 10}
_WORDS = {w: n for n, w in enumerate("one two three four five six seven eight nine".split(), 1)}
_FRACTION = re.compile(rf"^what(?:'s| is) (?:(?P<a>\d{{1,4}}) (?:over|divided by) (?P<b>\d{{1,4}})|(?P<top>{'|'.join(_WORDS)}|a|[1-9])[ -](?P<part>{'|'.join(_PARTS)})s?)"
                       r" as a (?P<as>decimal|percent(?:age)?)$", re.I)
_AS_FRACTION = re.compile(r"^what(?:'s| is) (?P<v>0?\.\d{1,4}) as a fraction$", re.I)
_CHANGE = re.compile(rf"^what(?:'s| is) the percent(?:age)? (?:change|increase|decrease|difference) from (?P<a>{_N}) to (?P<b>{_N})$", re.I)
_TIP_ON = re.compile(rf"^(?:what(?:'s| is) a (?:good |fair |normal )?)?tip (?:on|for) \$?(?P<v>{_N})(?: dollars| bucks)?$", re.I)
_OPPOSITE = re.compile(r"^(?:what(?:'s| is) the opposite (?:direction )?of|which way is (?:the )?opposite (?:of )?) ?(?P<d>north|south|east|west)$", re.I)
_SAID = {"how many states are there": "50.",
         "how many yards in a football field": "100 between the goal lines, 120 with the end zones.",
         "how many months have 31 days": "Seven: January, March, May, July, August, October and December."}


_SPLIT_SAID = re.compile(rf"^what(?:'s| is) (?:\$(?P<a>{_N})|(?P<b>{_N}) (?:dollars|bucks)) split (?P<n>[2-9]|[1-9]\d) ways$", re.I)


def _shares(text: str) -> str | None:
    if m := _SPLIT_SAID.match(text):
        total, n = float((m["a"] or m["b"]).replace(",", "")), int(m["n"])
        each = round(total / n, 2)
        return f"{'' if abs(each * n - total) < 0.001 else 'About '}${each:,.2f} each."
    if said := _SAID.get(text.lower()):
        return said
    if m := _PERCENT_OF.match(text):
        a, b = (float(m[k].replace(",", "")) for k in "ab")
        return f"{_show(a / b * 100)}%." if b else None
    if m := _FRACTION.match(text):
        top = float(m["a"]) if m["a"] else float(m["top"]) if m["top"].isdigit() else _WORDS.get(m["top"].lower(), 1)
        bottom = int(m["b"]) if m["b"] else _PARTS[m["part"].lower()]
        if not bottom:
            return None
        v, mark = (top / bottom, "") if m["as"].lower() == "decimal" else (top / bottom * 100, "%")
        said = f"{v:,.4f}".rstrip("0").rstrip(".")
        return f"{'' if abs(float(said.replace(',', '')) - v) < 1e-9 else 'About '}{said}{mark}."
    if m := _AS_FRACTION.match(text):
        part = Fraction(m["v"])
        return f"That's {part.numerator}/{part.denominator}."
    if m := _CHANGE.match(text):
        a, b = (float(m[k].replace(",", "")) for k in "ab")
        return f"{'Up' if b >= a else 'Down'} {_show(abs(b - a) / a * 100)}%." if a else None
    if m := _TIP_ON.match(text):
        v = float(m["v"].replace(",", ""))
        return f"18 percent is ${v * .18:,.2f}, 20 percent is ${v * .2:,.2f}."
    if m := _OPPOSITE.match(text):
        return {"north": "South.", "south": "North.", "east": "West.", "west": "East."}[m["d"].lower()]
    return None


# recipe scaling: "half of 3/4 cup", "double 1 and a half teaspoons"
_CUT = {"half": 2, "third": 3, "quarter": 4, "fourth": 4}
_SCOOPS = {"a": 1, "one": 1, "two": 2, "three": 3}
_CUTS = r"(?:half|third|quarter|fourth)"
_RECIPE = re.compile(rf"^(?:what(?:'s| is) |how much is )?(?P<how>half|a third|double|triple)(?: of)? "
                   rf"(?:(?P<top>\d)/(?P<bottom>[2-8])|(?P<some>a|one|two|three) (?P<part>{_CUTS})s?(?: of an?)?"
                   rf"|(?P<whole>\d{{1,2}}|one|two|three|an?)(?: and (?:a (?P<and>{_CUTS})|(?P<at>\d)/(?P<ab>[2-8])))?) "
                   r"(?P<unit>cup|tablespoon|teaspoon|pound|ounce)s?$", re.I)


# kitchen facts that don't change: egg times, rice water, safe meat temperatures (USDA)
_EGG = re.compile(r"^how long (?:does it take )?(?:to |do i )?(?:(?P<a>hard|soft)[ -]?)?boil (?:an |a )?eggs?(?: for)?$", re.I)
_RICE = re.compile(r"^how much water (?:do i (?:need|use) |should i (?:use|put in) )?(?:for|with|to) (?P<n>[1-6]|one|two|three|a) cups? of (?:(?P<kind>white|brown) )?rice$", re.I)
_MEAT = re.compile(r"^(?:what (?:temperature|temp) (?:should|does|do i cook) |what(?:'s| is) the safe (?:temperature|temp) (?:for|of) )"
                   r"(?P<meat>chicken|turkey|ground beef|a burger|pork|steak|fish)(?: (?:be(?: cooked to)?|to|need to (?:be|reach)))?$", re.I)
_SAFE = {"chicken": 165, "turkey": 165, "ground beef": 160, "a burger": 160, "pork": 145, "steak": 145, "fish": 145}


def _cook(text: str) -> str | None:
    if m := _EGG.match(text):
        if (m["a"] or "").lower() == "soft":
            return "About 6 minutes in boiling water, then into cold water."
        return "About 10 to 12 minutes for hard boiled, then into cold water."
    if m := _RICE.match(text):
        cups = _SCOOPS.get(m["n"].lower()) or int(m["n"])
        brown = (m["kind"] or "").lower() == "brown"
        water = cups * (2.5 if brown else 2)
        return f"About {water:g} cups of water for {'brown' if brown else 'white'} rice."
    if m := _MEAT.match(text):
        meat = m["meat"].lower()
        rest = ", then rest it 3 minutes" if meat in ("pork", "steak") else ""
        return f"{_SAFE[meat]} degrees Fahrenheit inside{rest}."
    if not (m := _RECIPE.match(text)):
        return None
    g = {k: v.lower() for k, v in m.groupdict().items() if v}
    if "0" in (g.get("bottom"), g.get("ab")):
        return None
    if "top" in g:
        amount = Fraction(int(g["top"]), int(g["bottom"]))
    elif "part" in g:
        amount = Fraction(_SCOOPS[g["some"]], _CUT[g["part"]])
    else:
        amount = Fraction(_SCOOPS.get(g["whole"]) or int(g["whole"]))
        if "and" in g:
            amount += Fraction(1, _CUT[g["and"]])
        elif "at" in g:
            amount += Fraction(int(g["at"]), int(g["ab"]))
    amount *= {"half": Fraction(1, 2), "a third": Fraction(1, 3), "double": 2, "triple": 3}[g["how"]]
    if not amount or amount.denominator > 16:  # no measuring cup for that: the model can round it
        return None
    whole, rest = divmod(amount.numerator, amount.denominator)
    shown = " and ".join(x for x in (str(whole) if whole else "", f"{rest}/{amount.denominator}" if rest else "") if x)
    return f"That's {shown} {g['unit']}{'s' if amount > 1 else ''}."


# percent on top, whole-number facts and a few shapes
_UP_DOWN = re.compile(_ASK + rf"(?:(?P<p>{_N}) ?(?:%|percent) (?P<way>more|less) than (?P<n>{_N})|(?P<n2>{_N}) (?P<sign>plus|minus) (?P<p2>{_N}) ?(?:%|percent))$", re.I)
_BY = re.compile(rf"^(?P<way>increase|decrease|raise|reduce) (?P<n>{_N}) by (?P<p>{_N}) ?(?:%|percent)$", re.I)
_EVEN = re.compile(r"^is (?P<n>\d{1,12}) (?:an )?(?P<kind>even|odd)(?: number)?$", re.I)
_NEXT_PRIME = re.compile(_ASK + r"the next prime(?: number)? after (?P<n>\d{1,9})$", re.I)
_FACTORS = re.compile(r"^what (?:are|is) (?:all )?the factors of (?P<n>[1-9]\d{0,5})$", re.I)
_GCF_LCM = re.compile(rf"^(?:what(?:'s| is) )?(?:the )?(?P<kind>greatest common (?:factor|divisor)|least common multiple|gcf|gcd|lcm) "
                      r"(?:of )?(?P<a>[1-9]\d{0,5}) (?:and|&) (?P<b>[1-9]\d{0,5})$", re.I)
_BASE = re.compile(_ASK + r"(?:(?P<bin>[01]{2,16}) (?:in|from) binary|(?P<dec>\d{1,6}) (?:in|to|into) (?P<to>binary|hex|hexadecimal))(?: in decimal| to decimal)?$", re.I)
_CIRCLE = re.compile(rf"^(?:{_ASK[1:]})?(?:the )?(?P<kind>area|circumference) of a circle (?:with )?(?:a )?(?P<by>radius|diameter)(?: of)? (?P<v>{_N})$", re.I)
_PERIMETER = re.compile(rf"^(?:{_ASK[1:]})?(?:the )?perimeter of a (?P<a>{_N}) (?:by|x) (?P<b>{_N})(?: foot| feet)?(?: room| rectangle)?$", re.I)
_CUBIC = re.compile(rf"^how many (?P<kind>cubic feet|cubic yards|square yards) (?:is|are|in) (?:a )?(?P<a>{_N}) (?:by|x) (?P<b>{_N})(?: (?:by|x) (?P<c>{_N}))?$", re.I)


def _is_prime(v: int) -> bool:
    return v > 1 and all(v % d for d in range(2, math.isqrt(v) + 1))


def _figures(text: str) -> str | None:
    def num(v: str) -> float:
        return float(v.replace(",", ""))

    if m := _UP_DOWN.match(text):
        base, p = num(m["n"] or m["n2"]), num(m["p"] or m["p2"])
        down = (m["way"] or m["sign"]).lower() in ("less", "minus")
        return f"That's {_show(base * (100 - p if down else 100 + p) / 100)}."
    if m := _BY.match(text):
        down = m["way"].lower() in ("decrease", "reduce")
        return f"That's {_show(num(m['n']) * (100 - num(m['p']) if down else 100 + num(m['p'])) / 100)}."
    if m := _EVEN.match(text):
        kind = "odd" if int(m["n"]) % 2 else "even"
        return f"{'Yes' if kind == m['kind'].lower() else 'No'}, {m['n']} is {kind}."
    if m := _NEXT_PRIME.match(text):
        v = int(m["n"]) + 1
        while not _is_prime(v):
            v += 1
        return f"That's {v:,}."
    if m := _FACTORS.match(text):
        n = int(m["n"])
        low = [d for d in range(1, math.isqrt(n) + 1) if not n % d]
        found = sorted({*low, *(n // d for d in low)})
        return ", ".join(map(str, found)) + "." if len(found) <= 24 else None
    if m := _GCF_LCM.match(text):
        a, b = int(m["a"]), int(m["b"])
        return f"That's {(math.lcm if m['kind'].lower() in ('lcm', 'least common multiple') else math.gcd)(a, b):,}."
    if m := _BASE.match(text):
        if m["bin"]:
            return f"That's {int(m['bin'], 2):,}."
        v = int(m["dec"])
        return f"That's {v:b} in binary." if m["to"].lower() == "binary" else f"That's {v:X} in hex."
    if m := _CIRCLE.match(text):
        r = num(m["v"]) / (2 if m["by"].lower() == "diameter" else 1)
        return f"About {_show(math.pi * r * r if m['kind'].lower() == 'area' else 2 * math.pi * r)}."
    if m := _PERIMETER.match(text):
        return f"That's {_show(2 * (num(m['a']) + num(m['b'])))} feet."
    if m := _CUBIC.match(text):
        kind = m["kind"].lower()
        if (kind == "square yards") == bool(m["c"]):
            return None
        total = num(m["a"]) * num(m["b"]) * (num(m["c"]) if m["c"] else 1)  # sides are taken as feet
        total /= {"cubic feet": 1, "cubic yards": 27, "square yards": 9}[kind]
        return f"{'That' + chr(39) + 's' if abs(round(total, 2) - total) < 1e-9 else 'About'} {_show(total)} {kind}."
    return None


# clock spans, US time zones and the order of the week: nothing here needs today's date
_WEEK = "monday tuesday wednesday thursday friday saturday sunday".split()
_NEXT_DAY = re.compile(rf"^what(?: day)?(?: comes| is|'s) (?P<way>after|before) (?P<d>{'|'.join(_WEEK)})$", re.I)
_ZONES = {"eastern": 0, "central": -1, "mountain": -2, "pacific": -3}
_ZONE = re.compile(_ASK + rf"(?P<h>1[0-2]|[1-9])(?::(?P<m>[0-5]\d))? ?(?P<ap>[ap])\.?m\.? (?P<a>{'|'.join(_ZONES)})(?: time)? (?:in|to) (?P<b>{'|'.join(_ZONES)})(?: time)?$", re.I)
_SPAN = r"(?=\d)(?:(\d{1,3}) hours?)?(?: and | )?(?:(\d{1,4}) minutes?)?"
_ADD_SPANS = re.compile(_ASK + rf"{_SPAN} (?P<sign>plus|minus) {_SPAN}$", re.I)
_SECONDS = re.compile(r"^how long (?:is|are) (?P<n>\d{2,7}) seconds$", re.I)
_AGE_IN = re.compile(r"^how old will i be in (?P<y>(?:19|20)\d\d) if i (?:was|am) born in (?P<b>(?:19|20)\d\d)$", re.I)


def _length(seconds: int) -> str:
    hours, rest = divmod(seconds, 3600)
    parts = zip((hours, *divmod(rest, 60)), ("hour", "minute", "second"))
    said = [f"{n:,} {word}{'' if n == 1 else 's'}" for n, word in parts if n]
    return " ".join(said) or "0 minutes"


def _clocks(text: str) -> str | None:
    if m := _NEXT_DAY.match(text):
        step = 1 if m["way"].lower() == "after" else -1
        return f"{_WEEK[(_WEEK.index(m['d'].lower()) + step) % 7].capitalize()}."
    if m := _ZONE.match(text):
        hour = int(m["h"]) % 12 + (12 if m["ap"].lower() == "p" else 0)
        hour += _ZONES[m["b"].lower()] - _ZONES[m["a"].lower()]
        day = " the next day" if hour > 23 else " the day before" if hour < 0 else ""
        hour %= 24
        return f"{hour % 12 or 12}:{m['m'] or '00'} {'AM' if hour < 12 else 'PM'} {m['b'].capitalize()}{day}."
    if m := _ADD_SPANS.match(text):
        h1, m1, sign, h2, m2 = m.groups()
        a, b = (int(h or 0) * 60 + int(mm or 0) for h, mm in ((h1, m1), (h2, m2)))
        total = a - b if sign.lower() == "minus" else a + b
        return f"{_length(total * 60)}." if total >= 0 else None
    if m := _SECONDS.match(text):
        return f"{_length(int(m['n']))}."
    if (m := _AGE_IN.match(text)) and (age := int(m["y"]) - int(m["b"])) > 0:
        return f"{age - 1} or {age}, depending on whether your birthday has passed."
    return None


def answer(text: str) -> str | None:
    """The reply, or None when this isn't one of these."""
    text = text.replace("’", "'").rstrip(" .!?")
    if said := _letter(text) or _facts(text) or _more(text) or _shares(text) or _cook(text) or _figures(text) or _clocks(text):
        return said
    m = _SCALE.match(text)
    if m:
        v = float(m.group("n").replace(",", "")) * _TIMES[m.group("how").lower()]
        exact = abs(round(v, 2) - v) < 1e-9
        return f"{'That' + chr(39) + 's' if exact else 'About'} {_show(v)}."
    m = _REMAINDER.match(text)
    if m:
        a, b = (float(m.group(k).replace(",", "")) for k in "ab")
        return f"The remainder is {_show(a % b)}." if b else None
    m = _MOD.match(text)
    if m:
        a, b = int(m.group("a")), int(m.group("b"))
        return f"That's {a % b:,}." if b else None
    m = _FACTORIAL.match(text)
    if m and int(m.group("n")) <= 17:  # past 17 the digits are no use out loud
        return f"That's {math.factorial(int(m.group('n'))):,}."
    m = _PRIME.match(text)
    if m:
        v = int(m.group("n"))
        by = next((d for d in range(2, math.isqrt(v) + 1) if not v % d), None) if v > 1 else None
        if by:
            return f"No, {v:,} is {by:,} times {v // by:,}."
        return f"Yes, {v:,} is prime." if v > 1 else f"No, {v} isn't prime."
    m = _ROUND.match(text)
    if m and m.group("dp"):
        step = Decimal(1).scaleb(-int(m.group("dp")))
        return f"That's {Decimal(m.group('n').replace(',', '')).quantize(step, ROUND_HALF_UP):,f}."
    if m:
        step = _TO.get((m.group("to") or "").lower(), 1)
        # halves go up, as taught in school: round() would send 2.5 to 2
        return f"That's {int(float(m.group('n').replace(',', '')) / step + .5) * step:,}."
    m = _CUBE.match(text)
    if m:
        root = math.cbrt(float(m.group("n").replace(",", "")))
        exact = abs(round(root, 2) - root) < 1e-9
        return f"{'That' + chr(39) + 's' if exact else 'About'} {_show(root)}."
    m = _DOZEN.match(text)
    if m:
        said = m.group("n").lower()
        n = 0.5 if said == "half a" else 1.0 if said == "a" else float(said.replace(",", ""))
        return f"That's {_show(n * 12)}."
    m = _HEIGHT.match(text)
    if m:
        feet, inches, to = int(m.group("ft")), int(m.group("in")), m.group("to").lower()
        total = feet * 12 + inches
        value, unit = ((total, "inches") if to == "inches" else
                       (total * 0.0254, "meters") if to == "meters" else (total * 2.54, "centimeters"))
        return f"{feet} foot {inches} is {_show(value)} {unit}."
    m = _PAY.match(text)
    if m:
        pay = float(m.group("rate").replace(",", "")) * float(m.group("hours").replace(",", ""))
        return f"${pay:,.2f} before tax."
    m = _YEARLY.match(text)
    if m:
        v, hourly = float(m.group("v").replace(",", "")), m.group("per").lower().endswith("hour")
        note = " at 40 hours a week" if hourly else ""
        return f"${v * (_FULL_TIME if hourly else 12):,.2f} a year{note}{', before tax' if hourly else ''}."
    m = _HOURLY.match(text)
    if m:
        return f"${float(m.group('v').replace(',', '')) / _FULL_TIME:,.2f} an hour at 40 hours a week, before tax."
    m = _SPEED.match(text)
    if m:
        miles, hours = (float(m.group(k).replace(",", "")) for k in ("d", "h"))
        return f"{_show(miles / hours)} miles an hour." if hours else None
    m = _DRIVE.match(text)
    if m:
        miles, mph = (float(m.group(k).replace(",", "")) for k in ("d", "mph"))
        if not mph or not miles:
            return None
        hours, minutes = divmod(round(miles / mph * 60), 60)
        said = [f"{n:,} {word}{'' if n == 1 else 's'}" for n, word in ((hours, "hour"), (minutes, "minute")) if n]
        return f"About {' '.join(said) or 'under a minute'}."
    m = _AVERAGE.match(text)
    if m:
        values = [float(v.replace(",", "")) for v in re.findall(_N, m.group("list"))]
        return f"That's {_show(sum(values) / len(values))}."
    m = _MILES.match(text)
    if m:
        total = round((int(m.group("min")) * 60 + int(m.group("sec") or 0)) * float(m.group("d").replace(",", "")))
        minutes, seconds = divmod(total, 60)
        return f"That's {minutes}:{seconds:02d} total."
    m = _PACE.match(text)
    if m:
        distance = float(m.group("d").replace(",", ""))
        seconds = int(m.group("min")) * 60 + int(m.group("sec") or 0)
        if not distance or not seconds:
            return None
        minutes, rest = divmod(round(seconds / distance), 60)
        per = "mile" if m.group("unit").lower().startswith("mi") else "kilometer"
        return f"{minutes}:{rest:02d} per {per}."
    m = _HOW_MANY.match(text) or _HALF_IN.match(text)
    if m:
        small, big, said = m.group("small").lower(), m.group("big").lower(), m.group("n").lower()
        for family in (_KITCHEN, _CLOCK):
            if small in family and big in family and family[small] < family[big]:
                half = said.startswith("half")
                n = 0.5 if half else 1.0 if said in ("a", "an", "one") else float(said.replace(",", ""))
                total = n * family[big] / family[small]
                asked = f"{said.capitalize()} {big}" if half else f"{_show(n)} {big}{'' if n == 1 else 's'}"
                return f"{asked} is {_show(total)} {small}s."
    return None
