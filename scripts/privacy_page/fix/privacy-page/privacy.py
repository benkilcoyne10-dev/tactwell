"""Privacy page: render PRIVACY.md and CHECK.md from page.json, and check them.

python privacy.py check            rules below; exit 1 on any problem
python privacy.py render [--check] write PRIVACY.md and CHECK.md (or compare)
"""
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
BANNED = ["fully private", "completely private", "100%", "military-grade", "bank-level", "guaranteed",
          "unhackable", "zero risk", "totally secure", "we take your privacy seriously", "anonymized"]
MAX_PARA_WORDS = 45
MAX_GRADE = 8.0
SECTIONS = ["What stays on your PC", "What can leave your PC, and when", "No telemetry",
            "About cloud models", "How to delete everything"]


def load(name="page.json"):
    with open(os.path.join(HERE, name), encoding="utf-8") as f:
        return json.load(f)


def data_map():
    return load(os.path.join("data", "data-map.json"))


def syllables(word):
    w = re.sub(r"[^a-z]", "", word.lower())
    if not w:
        return 0
    n = len(re.findall(r"[aeiouy]+", w))
    if w.endswith("e") and not w.endswith(("le", "ee", "ye")) and n > 1:
        n -= 1
    return max(1, n)


def grade(text):
    sents = [s for s in re.split(r"[.!?]+(?:\s|$)", text) if s.strip()]
    ws = re.findall(r"[A-Za-z']+", text)
    if not ws or not sents:
        return 0.0
    return 0.39 * len(ws) / len(sents) + 11.8 * sum(syllables(w) for w in ws) / len(ws) - 15.59


def clean(t):
    return re.sub(r"\s*\[P\d+\]", "", t).replace("{NAME}", "Ash")


def paragraphs(page):
    for key in ("intro", "telemetry", "cloud", "delete"):
        for i, t in enumerate(page[key], 1):
            yield f"{key} #{i}", t


def check(page, dmap=None):
    dmap = dmap or data_map()
    p = []
    cats = {c["id"]: c for c in dmap["categories"]}
    listed = [s["category"] for s in page["stays"]]
    for c in cats:
        if c not in listed:
            p.append(f"data map category '{c}' is missing from What stays")
    for c in listed:
        if c not in cats:
            p.append(f"What stays lists '{c}', which is not in the data map")
    for i, row in enumerate(page["leaves"], 1):
        for k in ("what", "when", "to", "claim"):
            if not row.get(k):
                p.append(f"leaves #{i}: no '{k}'")
    for where, t in paragraphs(page):
        c = clean(t)
        n = len(c.split())
        if n > MAX_PARA_WORDS:
            p.append(f"{where}: {n} words (max {MAX_PARA_WORDS})")
        g = grade(c)
        if g > MAX_GRADE:
            p.append(f"{where}: reading grade {g:.1f} (max {MAX_GRADE})")
    every = json.dumps(page).lower()
    for b in BANNED:
        if b in every:
            p.append(f"banned phrase '{b}'")
    if "!" in json.dumps(page):
        p.append("exclamation mark")
    used = set(re.findall(r"\[(P\d+)\]", json.dumps(page))) | {r.get("claim") for r in page["leaves"]}
    for cid in page["claims"]:
        if cid not in used:
            p.append(f"claim {cid} is never used")
    for cid in used:
        if cid and cid not in page["claims"]:
            p.append(f"unknown claim {cid}")
    if not any("telemetry" in t.lower() for t in page["telemetry"]):
        p.append("telemetry section does not say telemetry")
    if not any("cloud" in t.lower() and "can't remove" in t.lower() for t in page["delete"]):
        p.append("delete steps must say deleting locally can't undo what a cloud model got")
    return p


def render_page(page, dmap=None):
    dmap = dmap or data_map()
    label = {s["category"]: s["label"] for s in page["stays"]}
    o = [f"# {page['title']}", ""]
    o += [clean(t).replace("Ash", "{NAME}") + "\n" for t in page["intro"]]
    o += [f"## {SECTIONS[0]}", "", "| What | Removed by Remove everything |", "|---|---|"]
    for c in dmap["categories"]:
        o.append(f"| {label[c['id']]} | {'yes' if c['default'] else 'only if you also pick Settings'} |")
    o += ["", "All of it is kept in the folder the app is installed in, on this PC.", "",
          f"## {SECTIONS[1]}", "", "| What | When | Where it goes |", "|---|---|---|"]
    for r in page["leaves"]:
        o.append(f"| {r['what']} | {r['when']} | {r['to']} |")
    o += ["", f"## {SECTIONS[2]}", ""] + [clean(t).replace("Ash", "{NAME}") + "\n" for t in page["telemetry"]]
    o += [f"## {SECTIONS[3]}", ""] + [clean(t).replace("Ash", "{NAME}") + "\n" for t in page["cloud"]]
    o += [f"## {SECTIONS[4]}", ""]
    o += [f"{i}. {clean(t).replace('Ash', '{NAME}')}" for i, t in enumerate(page["delete"], 1)]
    return "\n".join(o) + "\n"


def render_check(page, dmap=None):
    dmap = dmap or data_map()
    o = ["# Check before publishing the privacy page", "",
         "Every line below is Not verified. Check each on the release build and change the page where it fails.", "",
         "## Claims", ""]
    o += [f"- [ ] {cid}: {t}" for cid, t in page["claims"].items()]
    o += ["", "## Where each kind of data is kept (from the data map, for checking only)", ""]
    for c in dmap["categories"]:
        o.append(f"- [ ] {c['id']}: " + ", ".join(c["paths"]))
    o += ["", "Paths follow the one data layout (D12-2 LAYOUT.md): user data sits beside app in the install folder.",
          "Installs that have not had a safe update yet keep it inside app, so each category lists both places.",
          "The page itself shows no paths; it says \"the folder the app is installed in\"."]
    return "\n".join(o) + "\n"


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    page = load()
    if not argv or argv[0] == "check":
        probs = check(page)
        for x in probs:
            print(x)
        print(f"{len(page['stays'])} kept, {len(page['leaves'])} can leave, {len(page['delete'])} delete steps, "
              f"{len(page['claims'])} claims: {len(probs)} problem(s)")
        return 1 if probs else 0
    if argv[0] == "render":
        outs = {"PRIVACY.md": render_page(page), "CHECK.md": render_check(page)}
        if "--check" in argv:
            stale = [n for n, t in outs.items() if not os.path.exists(os.path.join(HERE, n))
                     or open(os.path.join(HERE, n), encoding="utf-8").read() != t]
            print("up to date" if not stale else "out of date: " + ", ".join(stale))
            return 1 if stale else 0
        for n, t in outs.items():
            with open(os.path.join(HERE, n), "w", encoding="utf-8") as f:
                f.write(t)
        print("wrote PRIVACY.md, CHECK.md")
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main())
