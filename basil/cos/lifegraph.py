"""Life graph: The user's people, coaching clients, missions, open loops and decisions linked to each other,
so "how is Dana connected?" opens one connected view instead of five separate lists.

Slice 1: the graph itself, built fresh from Basil's own stores on every ask (plain code, no model call,
read-only, nothing leaves the PC). Links and why each exists:
* a person or client named in an open loop or a decision (the loop's "who", or the name in its words)
* a person a mission names among its people
* an open loop or decision whose words serve a mission (the same matcher as "where did my hours go?")
* a coaching client and the coaching mission
``around(subject)`` returns the node, everything linked to it (grouped by kind, each with why), and the second ring:
what those link to, "via" the node between. Coaching clients are private: their names stay in the user's own views.
The HUD view is Basil → Links (GET /api/lifegraph). Projects are the user's project files; places are the house manual's rooms.
"""
from __future__ import annotations

import logging
import re
from collections import Counter
from typing import Any

from ..localpack import L, own
from .missionhours import classify

log = logging.getLogger(__name__)

KINDS = ("person", "client", "contact", "mission", "project", "place", "loop", "decision")
KIND_WORDS = {"person": ("person", "people"), "client": ("client", "clients"), "contact": ("contact", "contacts"),
              "mission": ("mission", "missions"), "project": ("project", "projects"), "place": ("room", "rooms"),
              "loop": ("open loop", "open loops"),
              "decision": ("decision", "decisions")}
# The user's own name in a title ("Letter ID request – Jamie Scott Smith") must never link Uncle Scott
_OWN: re.Pattern[str] | None = None


def set_own_name(name: str) -> None:
    """Tell the graph the user's name (as they gave it) so it is ignored inside a loop title."""
    global _OWN
    if fixed := own("lifegraph.own_name", ""):  # the private build: the owner's full and family names
        _OWN = re.compile(fixed, re.I)
        return
    words = [re.escape(w) for w in str(name or "").split()]
    _OWN = re.compile(r"\b" + r"\s+".join(words) + r"\b", re.I) if words else None


def _contact_label(who: str) -> str:
    """A loop's other party as a readable name: an email address becomes its name part ("alex.j.roe")."""
    who = " ".join(str(who or "").split())
    if "@" in who:
        who = who.split("@", 1)[0]
    return who[:60]

_ASK = re.compile(r"^(?:how is|how's|how are)\s+(?P<x>.+?)\s+(?:connected|linked|tied in)(?:\s+to\s+(?:everything|"
                  r"the rest|my life|anything))?$|^(?:show me|map|graph)\s+(?:the |my )?(?:connections|links|life graph)"
                  r"\s+(?:for|of|around)\s+(?P<y>.+)$|^what(?:'s| is) connected to\s+(?P<z>.+)$")


def graph_request(text: str) -> str | None:
    """The subject of 'how is X connected?' / 'what's connected to X?' / 'show me the connections for X', or None."""
    t = re.sub(r"^\s*(hey |ok |okay )?basil[, ]+", "", str(text).strip().lower()).rstrip("?.! ")
    m = _ASK.match(re.sub(r"\s+", " ", t))
    if not m:
        return None
    x = (m.group("x") or m.group("y") or m.group("z") or "").strip()
    x = re.sub(r"^(the|my)\s+", "", x).strip()
    return x if 0 < len(x.split()) <= 5 else None


def _names(label: str) -> list[str]:
    """The ways a person's name shows up in text: the full name, and the first name when it's 3+ letters."""
    full = " ".join(str(label).lower().split())
    out = [full] if full else []
    first = full.split(" ")[0] if full else ""
    if first and first != full and len(first) >= 3:
        out.append(first)
    return out


PEOPLE = ("person", "client", "contact")
# a capitalised word after a first name is another surname, unless it's only a day or month ("call Mike Monday")
_SURNAME = re.compile(r"\s+(?!(?:Mon|Tues|Wednes|Thurs|Fri|Satur|Sun)day\b|(?:January|February|March|April|May|June"
                      r"|July|August|September|October|November|December|Today|Tonight|Tomorrow|I)\b)[A-Z][a-z]+")


def _mentions(text: str, label: str, shared: frozenset[str] = frozenset()) -> bool:
    """A person's full name, or their first name when only one person has it and no other surname follows."""
    raw = " ".join((_OWN.sub(" ", str(text or "")) if _OWN else str(text or "")).split())
    t, full = raw.lower(), " ".join(str(label).lower().split())
    if t == full:
        return bool(full)
    for n in _names(label):
        for m in re.finditer(r"(?<![a-z])" + re.escape(n) + r"(?![a-z])", t):
            if " " in n or (n not in shared and not _SURNAME.match(raw, m.end())):
                return True
    return False


def _says(text: str, label: str) -> bool:
    """The whole name of a project or room in some words (never just its first word, unlike a person's)."""
    name = " ".join(str(label).lower().split())
    t = re.sub(r"\s+", " ", str(text or "").lower())
    return len(name) >= 3 and re.search(r"(?<![a-z])" + re.escape(name) + r"(?![a-z])", t) is not None


class LifeGraph:
    def __init__(self, people: Any = None, missions: Any = None, loops: Any = None, decisions: Any = None,
                 crm: Any = None, projects: Any = None, house: Any = None) -> None:
        self.people, self.missions, self.loops, self.decisions, self.crm = people, missions, loops, decisions, crm
        self.projects, self.house = projects, house

    # ----- reading the stores (one failing never sinks the graph)
    def _rows(self, what: str) -> list[dict[str, Any]]:
        try:
            if what == "person" and self.people is not None:
                return list(self.people.list())
            if what == "client" and self.crm is not None:
                return [c for c in self.crm.board().get("clients", []) if c.get("stage") != "lost"]
            if what == "mission" and self.missions is not None:
                return [m for m in self.missions.board().get("missions", [])
                        if m.get("state") in ("proposed", "active", None)]
            if what == "loop" and self.loops is not None:
                return list(self.loops.list("open"))
            if what == "decision" and self.decisions is not None:
                return list(self.decisions.recent(60))
            if what == "project" and self.projects is not None:
                return list(self.projects.list())
            if what == "place" and self.house is not None:  # the house manual's rooms
                return [r for r in self.house.by_room().get("rooms", []) if r.get("room") != "anywhere"]
        except Exception:  # noqa: BLE001
            log.debug("lifegraph: %s read failed", what, exc_info=True)
        return []

    def build(self) -> dict[str, Any]:
        """Every node and every link, each link with the reason it exists."""
        nodes: dict[str, dict[str, Any]] = {}
        edges: list[dict[str, str]] = []
        seen: set[tuple[str, str]] = set()

        def node(kind: str, key: Any, label: str, **extra: Any) -> str:
            nid = f"{kind}:{key}"
            if nid in nodes:  # the first spelling seen wins ("Jordan Lee", not a later "jordan lee")
                return nid
            nodes[nid] = {"id": nid, "kind": kind, "label": " ".join(str(label).split())[:120],
                          **{k: v for k, v in extra.items() if v not in (None, "")}}
            return nid

        def link(a: str, b: str, why: str) -> None:
            if a == b or (a, b) in seen or (b, a) in seen:
                return
            seen.add((a, b))
            edges.append({"a": a, "b": b, "why": why})

        people = [(node("person", p.get("id") or p.get("name"), p.get("name") or "", relation=p.get("relation")), p)
                  for p in self._rows("person") if p.get("name")]
        clients = [(node("client", c.get("id") or c.get("name"), c.get("name") or "", stage=c.get("stage")), c)
                   for c in self._rows("client") if c.get("name")]
        missions = self._rows("mission")
        mids = {str(m.get("id")): node("mission", m.get("id"), m.get("name") or str(m.get("id")),
                                       state=m.get("state"), status=m.get("status")) for m in missions if m.get("id")}
        named = people + clients
        fulls = {" ".join(str(p["name"]).lower().split()) for _, p in named}
        counts = Counter(f.split(" ")[0] for f in fulls if f)
        shared = frozenset(first for first, n in counts.items() if n > 1)

        for m in missions:
            mid = mids.get(str(m.get("id")))
            for nid, p in people:
                if mid and any(_mentions(str(v), p["name"], shared) or _mentions(p["name"], str(v), shared)
                               for v in m.get("people") or []):
                    link(nid, mid, "the mission names them")
        coaching = classify(L("acme coaching clients"), missions) if clients else None
        if coaching and coaching in mids:
            for nid, _ in clients:
                link(nid, mids[coaching], "a coaching client")

        titled: list[tuple[str, str, str]] = []  # (node, name, why): what a loop or decision can name in full
        for p in self._rows("project"):
            title = p.get("title") or p.get("slug") or ""
            pid = node("project", p.get("slug") or title, title)
            titled.append((pid, title, "names the project"))
            want = str(p.get("mission") or "").strip().lower()
            hit = next((str(m.get("id")) for m in missions
                        if want and want in (str(m.get("id")).lower(), str(m.get("name")).lower())), None)
            hit = hit or classify(title, missions)
            if hit and hit in mids:
                link(pid, mids[hit], "a project for the mission")
        home = next((mids[str(m.get("id"))] for m in missions if str(m.get("id")) in mids
                     and re.search(L(r"maple|home base"), str(m.get("name")), re.I)), None)
        for r in self._rows("place"):
            rid = node("place", r["room"], r["room"][:1].upper() + r["room"][1:])
            titled.append((rid, r["room"], "names the room"))
            if home:
                link(rid, home, "a room at home")

        for r in self._rows("loop"):
            words = f"{r.get('what') or ''} {r.get('who') or ''}"
            owe = "you owe" if r.get("direction") == "i_owe" else "owed to you" if r.get("direction") else ""
            lid = node("loop", r.get("id") or r.get("what"), r.get("what") or "", due=r.get("due"), direction=owe)
            with_known = False
            for nid, p in named:
                if _mentions(r.get("who") or "", p["name"], shared):
                    link(nid, lid, "the loop is with them")
                    with_known = True
                elif _mentions(r.get("what") or "", p["name"], shared):
                    link(nid, lid, "named in the loop")
            for tid, name, why in titled:
                if _says(r.get("what") or "", name):
                    link(tid, lid, why)
            who = _contact_label(r.get("who") or "")
            if who and not with_known:  # someone without a people card: still a node, so their loops link up
                link(node("contact", who.lower(), who), lid, "the loop is with them")
            hit = classify(words, missions)
            if hit and hit in mids:
                link(lid, mids[hit], "serves the mission")

        for r in self._rows("decision"):
            words = f"{r.get('what') or ''} {r.get('why') or ''} {r.get('topic') or ''}"
            did = node("decision", r.get("id") or r.get("what"), r.get("what") or "", day=r.get("day"))
            for nid, p in named:
                if _mentions(words, p["name"], shared):
                    link(nid, did, "named in the decision")
            for tid, name, why in titled:
                if _says(words, name):
                    link(tid, did, why)
            hit = classify(words, missions)
            if hit and hit in mids:
                link(did, mids[hit], "about the mission")

        return {"nodes": list(nodes.values()), "edges": edges}

    def overview(self, limit: int = 10) -> dict[str, Any]:
        """The graph's size by kind, and the people and missions with the most links, as places to start. Client
        names are never offered here: The user sees one only by asking."""
        g = self.build()
        links: dict[str, int] = {}
        for e in g["edges"]:
            for end in (e["a"], e["b"]):
                links[end] = links.get(end, 0) + 1
        kinds: dict[str, int] = {}
        for n in g["nodes"]:
            kinds[n["kind"]] = kinds.get(n["kind"], 0) + 1
        starts = sorted((n for n in g["nodes"] if n["kind"] in ("person", "contact", "mission", "project", "place")),
                        key=lambda n: (-links.get(n["id"], 0), KINDS.index(n["kind"]), n["label"].lower()))
        return {"nodes": len(g["nodes"]), "links": len(g["edges"]), "kinds": kinds,
                "starts": [{"label": n["label"], "kind": n["kind"], "links": links.get(n["id"], 0)}
                           for n in starts[:limit]]}

    # ----- one connected view
    def find(self, subject: str, graph: dict[str, Any]) -> dict[str, Any] | None:
        """The node a subject means: an exact label first, then a person's first name, then a label containing it."""
        s = " ".join(str(subject).lower().split())
        if not s:
            return None
        order = {k: i for i, k in enumerate(KINDS)}
        nodes = sorted(graph["nodes"], key=lambda n: order.get(n["kind"], 9))
        if not any(n["label"].lower() == s for n in nodes) and len(self.fits(s, graph)) > 1:
            return None  # two people share the first name: ask, never pick one
        for test in (lambda n: n["label"].lower() == s,
                     lambda n: n["kind"] in PEOPLE and n["label"].lower().split(" ")[0] == s,
                     lambda n: n["kind"] == "mission" and s in n["label"].lower(),
                     lambda n: re.search(r"(?<![a-z])" + re.escape(s) + r"(?![a-z])", n["label"].lower())):
            for n in nodes:
                if test(n):
                    return n
        return None

    @staticmethod
    def fits(subject: str, graph: dict[str, Any]) -> list[dict[str, Any]]:
        """The different people whose first name is ``subject``."""
        s = " ".join(str(subject).lower().split())
        return list({n["label"].lower(): n for n in graph["nodes"]
                     if n["kind"] in PEOPLE and n["label"].lower().split(" ")[0] == s}.values())

    def around(self, subject: str, limit: int = 6) -> dict[str, Any]:
        subject = " ".join(str(subject).split())[:60]
        if not subject:
            raise ValueError("who or what?")
        graph = self.build()
        center = self.find(subject, graph)
        totals = {"nodes": len(graph["nodes"]), "links": len(graph["edges"])}
        if center is None:
            two = self.fits(subject, graph)
            return {"subject": subject, "center": None, "linked": [], "second": [], "found": 0, **totals,
                    **({"which": [{"label": n["label"], "kind": n["kind"]} for n in two]} if len(two) > 1 else {})}
        by_id = {n["id"]: n for n in graph["nodes"]}
        adj: dict[str, list[tuple[str, str]]] = {}
        for e in graph["edges"]:
            adj.setdefault(e["a"], []).append((e["b"], e["why"]))
            adj.setdefault(e["b"], []).append((e["a"], e["why"]))
        first = adj.get(center["id"], [])
        first_ids = {i for i, _ in first}
        groups: list[dict[str, Any]] = []
        for kind in KINDS:
            items = [{**by_id[i], "why": why} for i, why in first if by_id[i]["kind"] == kind]
            if items:
                groups.append({"kind": kind, "count": len(items), "items": items[:limit]})
        second: dict[str, dict[str, Any]] = {}
        for i, _ in first:
            for j, _why in adj.get(i, []):
                if j != center["id"] and j not in first_ids and j not in second:
                    second[j] = {**by_id[j], "via": by_id[i]["label"]}
        ring2 = sorted(second.values(), key=lambda n: KINDS.index(n["kind"]) if n["kind"] in KINDS else 9)
        return {"subject": subject, "center": center, "linked": groups, "second": ring2[:limit * 2],
                "second_count": len(ring2), "found": len(first), **totals}


def _count(n: int, kind: str) -> str:
    one, many = KIND_WORDS.get(kind, (kind, kind + "s"))
    return f"{n} {one if n == 1 else many}"


def spoken(out: dict[str, Any]) -> str:
    """The instant answer, no model call: what the node links to, the first of each kind named, then the second ring."""
    c = out.get("center")
    two = out.get("which") or []
    if two:
        if any(n["kind"] == "client" for n in two):  # client names stay off speakers
            return f"More than one person fits {out['subject']}. Say the full name."
        return f"Which {out['subject']}: {' or '.join(n['label'] for n in two[:4])}?"
    if not c:
        return f"{out['subject'][:1].upper() + out['subject'][1:]} isn't in your life graph yet."
    name = c["label"]
    if not out["found"]:
        who = c["kind"] in ("person", "client", "contact")
        return f"{name} is in your life graph, but nothing links to {'them' if who else 'it'} yet."
    parts = []
    for g in out["linked"]:
        first = g["items"][0]["label"]
        if g["kind"] == "mission" and g["count"] == 1:
            parts.append(f"the {first} mission")
        elif g["kind"] == "client":
            parts.append(_count(g["count"], "client"))  # client names stay off speakers
        else:
            parts.append(f"{_count(g['count'], g['kind'])} (\"{first[:60]}\"{', and more' if g['count'] > 1 else ''})")
    line = f"{name} links to " + "; ".join(parts[:4]) + "."
    if out.get("second_count"):
        line += f" One step further: {out['second_count']} more through {out['second'][0]['via']}."
    return line


def register_lifegraph_tools(registry: Any, graph: LifeGraph) -> None:
    from ..skills.registry import Tool, obj_schema

    async def handle(a: dict[str, Any], c: Any) -> Any:
        try:
            out = graph.around(str(a.get("subject") or ""))
        except ValueError as exc:
            return {"error": str(exc)}
        return {**out, "spoken": spoken(out),
                "note": "Basil's own records only, linked by plain matching. Say what links and why; client names are "
                        "private to the user. If 'which' is given, ask which one he means; otherwise a null center "
                        "means it isn't in the life graph yet."}

    registry.register(Tool(
        "life_graph",
        "How a person, client, mission, project, room at home, open loop or decision is connected to the rest of the user's life: what links to it "
        "(and why) and what's one step further. Use for 'how is Dana connected?', 'what's connected to the coaching "
        "launch?', 'show me the connections for Nia'. For the facts about someone, use dossier.",
        obj_schema({"subject": {"type": "string"}}, ["subject"]), handle, category="memory"))
