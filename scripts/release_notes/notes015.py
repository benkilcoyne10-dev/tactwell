"""0.1.5 release notes draft, built only from the PR titles in notes015.json, with a checker.

    python notes015.py check     # runs every rule, prints problems, exit 1 if any
    python notes015.py render    # rewrites NOTES-0.1.5.md, SOURCES.md and CHECK-0.1.5.md in this folder

Rules the checker enforces:
- every line names the PR titles it comes from, and every PR title is used;
- every content word in a line appears in those titles (after simple word endings are removed),
  apart from a short list of glue words, so nothing is claimed beyond the titles;
- no AI or tool credit lines, no hype words, no exclamation marks, no PR numbers in the notes;
- the app's name appears at most once per file, and only inside a NAME block.
"""
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SOURCE = os.path.join(HERE, "notes015.json")
APP = "Tact" + "well"
NAME_OPEN, NAME_CLOSE = "<!-- BEGIN NAME -->", "<!-- END NAME -->"

GLUE = set("""a an the is are was be it its and or if when you your don't do not too also so this that
these those in on of for to from with by as at app assistant new now who what""".split())
IRREGULAR = {"said": "say", "says": "say", "updated": "update", "updates": "update", "offered": "offer",
             "refused": "refuse", "tests": "test", "tools": "tool", "models": "model", "asks": "ask",
             "starts": "start", "picks": "pick", "reaches": "reach", "returns": "return", "runs": "run",
             "tabs": "tab", "steps": "step"}
CREDIT = re.compile(r"(?i)\b(?:AI|A\.I\.|Claude|GPT|LLM|co-authored|generated (?:by|with)|written by|"
                    r"powered by|assisted by|copilot)\b|\U0001F916")
HYPE = re.compile(r"(?i)\b(?:amazing|awesome|blazing|revolutionary|seamless(?:ly)?|powerful|massive|huge|"
                  r"faster|better|improved|best|great|exciting|incredible|robust|fixed|bug)\b")


def stem(word):
    w = word.lower().strip(".,'’:;()")
    w = re.sub(r"'s$", "", w)
    if w in IRREGULAR:
        return IRREGULAR[w]
    for end in ("ing", "ed", "es", "s"):
        if len(w) > 4 and w.endswith(end) and not w.endswith("ss"):
            return w[:-len(end)]
    return w


def words(text):
    return [w for w in re.split(r"[^A-Za-z0-9.'{}]+|(?<!\d)\.|\.(?!\d)|-", text) if w]


def load(path=SOURCE):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def all_lines(data):
    yield "summary", data["summary"]
    for sec in data["sections"]:
        for line in sec["lines"]:
            yield sec["title"], line


def check(data):
    problems = []
    titles = data["pr_titles"]
    used = set()
    for where, line in all_lines(data):
        text, src = line.get("text", ""), line.get("from", [])
        tag = "%s: %r" % (where, text[:40])
        if not src:
            problems.append("%s names no PR title" % tag)
            continue
        missing = [s for s in src if s not in titles]
        if missing:
            problems.append("%s names unknown PR %s" % (tag, ", ".join(missing)))
            continue
        used.update(src)
        allowed = {stem(w) for s in src for w in words(titles[s])}
        extra = [w for w in words(text) if stem(w) not in allowed and w.lower() not in GLUE]
        if extra:
            problems.append("%s says more than its titles: %s" % (tag, ", ".join(extra)))
        if "!" in text:
            problems.append("%s has an exclamation mark" % tag)
        if re.search(r"#\d+|\bPR\b", text):
            problems.append("%s has a PR number" % tag)
        if CREDIT.search(text):
            problems.append("%s has a credit line" % tag)
        if HYPE.search(text):
            problems.append("%s has a hype word" % tag)
        if len(text.split()) > 20:
            problems.append("%s is over 20 words" % tag)
    unused = sorted(set(titles) - used, key=int)
    if unused:
        problems.append("PR titles not used: %s" % ", ".join(unused))
    if not re.fullmatch(r"\d+\.\d+\.\d+", data.get("version", "")):
        problems.append("version should look like 0.1.5")
    if data.get("date") not in ("{DATE}",) and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", data.get("date", "")):
        problems.append("date should be {DATE} or YYYY-MM-DD")
    return problems


def check_name_rule(text):
    """The app's name: at most once in a file, and only inside a NAME block."""
    hits = [m.start() for m in re.finditer(APP, text)]
    if len(hits) > 1:
        return "the app name appears %d times" % len(hits)
    for pos in hits:
        before = text.rfind(NAME_OPEN, 0, pos)
        close = text.rfind(NAME_CLOSE, 0, pos)
        after = text.find(NAME_CLOSE, pos)
        if before == -1 or close > before or after == -1:
            return "the app name is outside a NAME block"
    return None


def _fill(text, data):
    return text.replace(data["app_placeholder"], APP)


def render_notes(data):
    out = ["# Version %s" % data["version"], "", "Released %s" % data["date"], "", data["summary"]["text"], ""]
    for sec in data["sections"]:
        out += ["## %s" % sec["title"], ""]
        for line in sec["lines"]:
            if data["app_placeholder"] in line["text"]:
                out += [NAME_OPEN, "- " + _fill(line["text"], data), NAME_CLOSE]
            else:
                out.append("- " + line["text"])
        out.append("")
    return "\n".join(out)


def render_sources(data):
    out = ["# Where each line of the 0.1.5 notes comes from", "",
           "The notes were written from these PR titles only. The code behind them was not read.",
           "{APP} in a title stands for the app's name.", "",
           "| PR | Title (as given) | Used in |", "|---|---|---|"]
    use = {}
    for where, line in all_lines(data):
        for s in line["from"]:
            use.setdefault(s, []).append(where)
    rows = []
    for pr in sorted(data["pr_titles"], key=int):
        title = data["pr_titles"][pr]
        places = ", ".join(dict.fromkeys(use.get(pr, [])))           # first-seen order, no repeats
        rows.append("| #%s | %s | %s |" % (pr, title, places))
    return "\n".join(out + rows) + "\n"


CHECKS = {
    "45": "On a clean Windows Sandbox, run the release download once and confirm setup needs no other step.",
    "46": "Leave two app tabs open, install the update, and confirm both tabs show the new version.",
    "44a": "Open the app in the browser used before the update and confirm it gets the update.",
    "39": "Install 0.1.4, update to 0.1.5, and confirm the install count question shows once and only once.",
    "47": "Go offline, ask for a tool that was not offered, and confirm it does not run.",
    "41": "Go offline, ask for something a tool refuses, and confirm the reply says it was refused.",
    "44b": "With a local model, ask for a reminder with no time and confirm it asks when.",
    "48": "Run the uninstall script from PowerShell and confirm the exit code matches the script's (0 on success).",
    "40": "Run the new feedback and install count tests and confirm they pass.",
}


def render_check(data):
    out = ["# Before publishing 0.1.5", "",
           "Do each step on the release build. Cut or change any line whose step fails. Fill in {DATE}.", ""]
    keys = ["45", "46", "44a", "39", "47", "41", "44b", "48", "40"]
    for k in keys:
        out.append("- [ ] " + CHECKS[k])
    return "\n".join(out) + "\n"


def render_all(data, folder=HERE):
    files = {"NOTES-0.1.5.md": render_notes(data), "SOURCES.md": render_sources(data),
             "CHECK-0.1.5.md": render_check(data)}
    for name, text in files.items():
        bad = check_name_rule(text)
        if bad:
            raise ValueError("%s: %s" % (name, bad))
        with open(os.path.join(folder, name), "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
    return files


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    data = load()
    if argv == ["check"]:
        problems = check(data)
        n = sum(1 for _ in all_lines(data))
        for p in problems:
            print("- " + p)
        print("%d lines, %d PR titles: %d problem(s)" % (n, len(data["pr_titles"]), len(problems)))
        return 1 if problems else 0
    if argv == ["render"]:
        if check(data):
            print("Fix the problems first (python notes015.py check).")
            return 1
        for name in render_all(data):
            print("wrote " + name)
        return 0
    print("usage: python notes015.py check|render")
    return 2


if __name__ == "__main__":
    sys.exit(main())
