"""The user's year-one goal is growing their name; the number Basil can read for real is how Tactwell is doing in public.

Stars, release downloads, open issues and new issues from strangers come from GitHub's public API (no sign-in, nothing about the user is sent),
at most every 3 hours. The last good reading is kept, so GitHub being down never shows as zero.
Once a day Hacker News's public search is asked for the word "tactwell"; only that word is sent.
Once a day the README's GitHub links are asked whether they still answer. Download links are compared with the
release's file list instead of being requested, so Basil never adds to the download count.
Once a day the public download page is read for the version it offers, to compare with the newest release.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import re
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import urljoin, urlsplit

from ..release import REPO

log = logging.getLogger(__name__)

API = f"https://api.github.com/repos/{REPO}"
KEY = "namegrowth.latest"
EVERY = timedelta(hours=3)
OWNER = REPO.split("/")[0]
HN = "https://hn.algolia.com/api/v1/search_by_date?query=tactwell&tags=(story,comment)&typoTolerance=false&hitsPerPage=20"
HN_KEY = "namegrowth.hn"
HN_EVERY = timedelta(days=1)
HISTORY = "namegrowth.history"  # {date: [stars, downloads]}, one row a day
KEEP_DAYS = 40
LINKS = "namegrowth.links"  # {at, fails: {url: checks failed in a row}, lost: [download links with no file]}
LINK_HOSTS = {"github.com", "raw.githubusercontent.com", f"{OWNER}.github.io"}
_LINK = re.compile(r"\]\(\s*<?([^)\s>]+)|(?:href|src)=[\"']([^\"']+)|(https://[^\s)\]<>\"'`]+)")
SITE = "https://tactwell.amplify.app/"
PAGE = "namegrowth.page"  # {at, offered, newest, misses: daily checks in a row where the two differed}
_OFFERED = re.compile(r"\bVersion (\d+\.\d+\.\d+)\b")
NEW_FOR = timedelta(days=3)  # how long a stranger's issue or reply stays on Today
AGAIN = "namegrowth.again"  # {card key: when it came back}; an unanswered one returns for one day, once
AGAIN_FOR = timedelta(days=1)
AGAIN_BY = timedelta(days=14)  # older than this when first seen unanswered, it stays gone
ASK = re.compile(r"^(?:how(?:'s| is| has) tactwell(?: (?:been )?doing| going)?|how many (?:downloads|stars) (?:does tactwell have|has tactwell got|for tactwell|on tactwell)"
                 r"|tactwell(?:'s)? (?:numbers|stats|downloads|stars))[?.! ]*$", re.IGNORECASE)


def _stranger(row: dict[str, Any]) -> bool:
    return row["user"]["login"] != OWNER and row["user"].get("type") != "Bot"


def _count(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


_WORDS = re.compile(r"[a-z][a-z0-9]{3,}")
_COMMON = frozenset("about after also does from have help here into just like more only please some than thank thanks that "
                    "their them then there these they this using want what when where which will with work would your "
                    "tactwell issue error".split())


def draft_reply(theirs: str, readme: str) -> str | None:
    """A reply made only of README text. A stranger's words pick the sections and never appear in the draft,
    so nothing they write can steer it. None when the README has nothing on the subject."""
    asked = set(_WORDS.findall(theirs.lower())) - _COMMON
    sections: list[tuple[str, list[str]]] = []
    fenced = False
    for line in readme.splitlines():
        fenced ^= line.lstrip().startswith("```")
        head = None if fenced else re.match(r"#{1,4}\s+(.+)", line)
        if head:
            sections.append((head.group(1).strip(), []))
        elif sections:
            sections[-1][1].append(line)
    scored = []
    for title, lines in sections:
        body = "\n".join(lines).strip()
        in_title = asked & set(_WORDS.findall(title.lower()))
        score = 3 * len(in_title) + len(asked & set(_WORDS.findall(body.lower())) - in_title)
        if body and score >= 3:
            scored.append((score, title, body))
    if not scored:
        return None
    _, title, body = max(scored, key=lambda x: x[0])
    if len(body) > 700:
        body = body[:700].rsplit("\n", 1)[0].rstrip() + "\n..."
    anchor = re.sub(r"[^\w\- ]", "", title.lower()).replace(" ", "-")
    return (f'Thanks for writing in. The README covers this under "{title}":\n\n{body}\n\n'
            f"https://github.com/{OWNER}/tactwell#{anchor}")


class NameGrowth:
    def __init__(self, db: Any, clock: Any, fetch: Any = None, head: Any = None, page: Any = None) -> None:
        self.db, self.clock, self.fetch = db, clock, fetch
        self.page = page or (None if fetch else self._page)
        self.head = head or (None if fetch else self._head)  # a faked fetch never reaches the real network
        self._task: asyncio.Task[None] | None = None

    async def _get(self, url: str) -> Any:
        import aiohttp

        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10),
                                         headers={"User-Agent": "basil-home-assistant"}) as s:
            async with s.get(url) as r:
                r.raise_for_status()
                return await r.json()

    async def _head(self, url: str) -> int:
        import aiohttp

        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10),
                                         headers={"User-Agent": "basil-home-assistant"}) as s:
            async with s.head(url, allow_redirects=True) as r:
                return r.status

    async def _page(self, url: str) -> str:
        import aiohttp

        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10),
                                         headers={"User-Agent": "basil-home-assistant"}) as s:
            async with s.get(url) as r:
                r.raise_for_status()
                return await r.text()

    def site(self) -> dict[str, Any]:
        try:
            data = json.loads(self.db.get_setting(PAGE, "") or "{}")
        except ValueError:
            return {}
        return data if isinstance(data, dict) else {}

    async def _site(self, now: datetime, releases: list[dict[str, Any]]) -> None:
        last = self.site()
        if self.page is None or (last and now - datetime.fromisoformat(last["at"]) < HN_EVERY):
            return
        versions = [m.group(0) for r in releases if not r.get("draft")
                    if (m := re.search(r"\d+\.\d+\.\d+", str(r.get("tag_name") or "")))]
        try:
            found = _OFFERED.search(await self.page(SITE))
        except Exception:  # noqa: BLE001 - offline: tried again with the next reading
            log.debug("name growth: no download page", exc_info=True)
            return
        if not (found and versions):  # a page with no version on it says nothing either way
            return
        newest = max(versions, key=lambda v: tuple(map(int, v.split("."))))
        misses = last.get("misses", 0) + 1 if found[1] != newest else 0
        self.db.set_setting(PAGE, json.dumps({"at": now.isoformat(), "offered": found[1], "newest": newest,
                                              "misses": misses}))

    def links(self) -> dict[str, Any]:
        try:
            data = json.loads(self.db.get_setting(LINKS, "") or "{}")
        except ValueError:
            return {}
        return data if isinstance(data, dict) else {}

    async def _links(self, now: datetime, releases: list[dict[str, Any]]) -> None:
        last = self.links()
        # a first failure is checked again at the next reading; everything else once a day
        if self.head is None or (last and 1 not in last.get("fails", {}).values()
                                 and now - datetime.fromisoformat(last["at"]) < HN_EVERY):
            return
        try:
            page = await (self.fetch or self._get)(API + "/readme")
            readme = base64.b64decode(page["content"]).decode("utf-8", "replace")
        except Exception:  # noqa: BLE001 - offline or rate-limited: the last answer stands
            log.debug("name growth: no README", exc_info=True)
            return
        repo = f"https://github.com/{OWNER}/tactwell"
        public = [r for r in releases if not r.get("draft")]
        assets = {a.get("browser_download_url") for r in public for a in r.get("assets", [])}
        stable = next((r for r in public if not r.get("prerelease")), {})
        assets |= {f"{repo}/releases/latest/download/{a.get('name')}" for a in stable.get("assets", [])}
        lost, fails, asked = [], {}, []
        if public and not public[0].get("assets"):
            lost.append(f"{repo}/releases")
        for found in _LINK.finditer(readme):
            target = next(g for g in found.groups() if g).rstrip(".,;:")
            url = urljoin(repo + "/blob/HEAD/", target).split("#")[0]
            parts = urlsplit(url)
            if parts.scheme != "https" or parts.hostname not in LINK_HOSTS or url in asked or url in lost:
                continue
            if "/releases/" in parts.path and "/download/" in parts.path:
                if url not in assets:
                    lost.append(url)
            elif len(asked) < 30:
                asked.append(url)
        for url in asked:
            before = last.get("fails", {}).get(url, 0)
            try:
                status = await self.head(url)
            except Exception:  # noqa: BLE001 - no answer at all says nothing about the link
                status = 0
            if status in (404, 410):
                fails[url] = before + 1
            elif not 200 <= status < 400 and before:
                fails[url] = before
        # a missing file is read from the release itself, but still has to be missing twice
        for url in lost:
            fails[url] = last.get("fails", {}).get(url, 0) + 1
        self.db.set_setting(LINKS, json.dumps({"at": now.isoformat(), "fails": fails, "lost": lost}))

    def latest(self) -> dict[str, Any] | None:
        try:
            data = json.loads(self.db.get_setting(KEY, "") or "null")
        except ValueError:
            return None
        return data if isinstance(data, dict) else None

    async def refresh(self) -> dict[str, Any] | None:
        now, last = self.clock.now(), self.latest()
        await self._mentions(now)
        if last and now - datetime.fromisoformat(last["at"]) < EVERY:
            return last
        get = self.fetch or self._get
        try:
            repo = await get(API)
            releases = await get(API + "/releases?per_page=100")
            issues = await get(API + "/issues?state=open&sort=created&per_page=30")
            comments = await get(API + "/issues/comments?sort=created&direction=desc&per_page=30")
            reading = {"at": now.isoformat(), "stars": int(repo["stargazers_count"]),
                       "open_issues": int(repo["open_issues_count"]),
                       "downloads": sum(int(a["download_count"]) for r in releases for a in r.get("assets", [])),
                       "strangers": [{"number": int(i["number"]), "user": str(i["user"]["login"])[:39],
                                      "title": " ".join(str(i["title"]).split())[:120], "created": i["created_at"],
                                      "pull": "pull_request" in i} for i in issues if _stranger(i)],
                       # What they wrote is never stored: only who, where and when.
                       "replies": [{"id": int(c["id"]), "number": int(c["issue_url"].rsplit("/", 1)[1]),
                                    "user": str(c["user"]["login"])[:39], "created": c["created_at"]}
                                   for c in comments if _stranger(c)],
                       # when the user last wrote on each thread (oldest first here, so the newest wins)
                       "answered": {c["issue_url"].rsplit("/", 1)[1]: c["created_at"]
                                    for c in reversed(comments) if c["user"]["login"] == OWNER}}
        except Exception:  # noqa: BLE001 - offline or rate-limited: yesterday's number stands
            log.debug("name growth: GitHub didn't answer", exc_info=True)
            return last
        await self._drafts(reading, issues, comments)
        await self._links(now, releases)
        await self._site(now, releases)
        self.db.set_setting(KEY, json.dumps(reading))
        days = self.history()
        days[now.date().isoformat()] = [reading["stars"], reading["downloads"]]
        self.db.set_setting(HISTORY, json.dumps(dict(sorted(days.items())[-KEEP_DAYS:])))
        return reading

    async def _drafts(self, reading: dict[str, Any], issues: list[dict[str, Any]], comments: list[dict[str, Any]]) -> None:
        """Adds a README-only draft to each stranger's issue and reply. Their text is read here and not kept."""
        if not (reading["strangers"] or reading["replies"]):
            return
        try:
            page = await (self.fetch or self._get)(API + "/readme")
            readme = base64.b64decode(page["content"]).decode("utf-8", "replace")
        except Exception:  # noqa: BLE001 - no README, no draft; the card still shows
            log.debug("name growth: no README for drafts", exc_info=True)
            return
        asked = {int(i["number"]): f"{i['title']} {i.get('body') or ''}" for i in issues}
        said = {int(c["id"]): str(c.get("body") or "") for c in comments}
        for rows, texts, key in ((reading["strangers"], asked, "number"), (reading["replies"], said, "id")):
            for row in rows:
                draft = draft_reply(texts.get(row[key], ""), readme)
                if draft and not row.get("pull"):
                    row["draft"] = draft

    def mentions(self) -> dict[str, Any]:
        try:
            data = json.loads(self.db.get_setting(HN_KEY, "") or "{}")
        except ValueError:
            return {}
        return data if isinstance(data, dict) else {}

    async def _mentions(self, now: datetime) -> None:
        last = self.mentions()
        if last and now - datetime.fromisoformat(last["at"]) < HN_EVERY:
            return
        try:
            data = await (self.fetch or self._get)(HN)
            hits = [{"id": int(h["objectID"]), "user": str(h["author"])[:39], "created": h["created_at"],
                     "title": " ".join(str(h.get("title") or "").split())[:120]} for h in data.get("hits", [])]
        except Exception:  # noqa: BLE001 - offline: tried again with the next GitHub reading
            log.debug("name growth: Hacker News didn't answer", exc_info=True)
            return
        self.db.set_setting(HN_KEY, json.dumps({"at": now.isoformat(), "hits": hits}))

    def history(self) -> dict[str, list[int]]:
        try:
            data = json.loads(self.db.get_setting(HISTORY, "") or "{}")
        except ValueError:
            return {}
        return data if isinstance(data, dict) else {}

    async def instant(self, text: str, person: bool) -> str | None:
        """"How's Tactwell doing?": the last reading and what changed, from disk, no network and no model."""
        if not ASK.match(text.strip().replace("\u2019", "'")):
            return None
        r = self.latest()
        if r is None:
            return "I haven't had an answer from GitHub yet, so I have no Tactwell numbers."
        now = self.clock.now()
        said = (f"Tactwell has {_count(r['stars'], 'star')}, {_count(r['downloads'], 'download')} and "
                f"{_count(r['open_issues'], 'open issue')} and pull requests.")
        days = self.history()
        week_ago = (now - timedelta(days=7)).date().isoformat()
        older = sorted(d for d in days if d < now.date().isoformat())
        if not older:
            said += " I started keeping daily numbers today, so there's no change to report yet."
        else:
            start = max((d for d in older if d <= week_ago), default=older[0])
            stars, downloads = r["stars"] - days[start][0], r["downloads"] - days[start][1]
            since = datetime.fromisoformat(start)
            label = "a week ago" if start == week_ago else f"{since:%b} {since.day}"
            said += (f" No change since {label}." if not (stars or downloads)
                     else f" Since {label}: {stars:+d} stars, {downloads:+d} downloads.")
        read = datetime.fromisoformat(r["at"])
        if now - read > timedelta(days=1):
            said += f" GitHub last answered {read:%b} {read.day}."
        return said

    def reading(self) -> dict[str, Any] | None:
        """The mission's metric: None until GitHub has answered once."""
        r = self.latest()
        if r is None:
            return None
        return {"value": r["stars"], "target": None, "source": "GitHub",
                "detail": f"{r['downloads']} downloads; {r['open_issues']} open issues and pull requests"}

    def heads_up(self, now: datetime) -> list[dict[str, Any]]:
        """A new issue, pull request or reply from someone else. A title is a stranger's writing, so it rides in its
        own field that only the screen shows: "text" is what reaches the model, the briefing and the voice."""
        def fresh(row: dict[str, Any]) -> bool:
            return now - datetime.fromisoformat(row["created"].replace("Z", "+00:00")) < NEW_FOR

        repo, out, latest = f"https://github.com/{OWNER}/tactwell", [], self.latest() or {}
        for i in filter(fresh, latest.get("strangers", [])):
            pull = i.get("pull")
            out.append({"key": f"github:issue:{i['number']}", "kind": "issue", "icon": "spark", "urgent": False,
                        "text": f"{i['user']} opened {'a pull request' if pull else 'an issue'} on Tactwell",
                        "title": i["title"], "url": f"{repo}/{'pull' if pull else 'issues'}/{i['number']}", "rank": 3,
                        **({"draft": i["draft"]} if i.get("draft") else {})})
        seen = set()
        for c in filter(fresh, latest.get("replies", [])):  # newest first: one card per person per thread
            if (c["user"], c["number"]) in seen:
                continue
            seen.add((c["user"], c["number"]))
            out.append({"key": f"github:comment:{c['id']}", "kind": "issue", "icon": "spark", "urgent": False,
                        "text": f"{c['user']} replied on Tactwell #{c['number']}",
                        "url": f"{repo}/issues/{c['number']}#issuecomment-{c['id']}", "rank": 3,
                        **({"draft": c["draft"]} if c.get("draft") else {})})
        for h in filter(fresh, self.mentions().get("hits", [])):
            card = {"key": f"hn:{h['id']}", "kind": "issue", "icon": "spark", "urgent": False,
                    "text": f"{h['user']} mentioned Tactwell on Hacker News",
                    "url": f"https://news.ycombinator.com/item?id={h['id']}", "rank": 3}
            if h["title"]:
                card["title"] = h["title"]
            out.append(card)
        out += self._again(now, latest)
        site = self.site()
        if site.get("misses", 0) >= 2:
            out.append({"key": f"github:page:{site['offered']}:{site['newest']}", "kind": "issue", "icon": "spark",
                        "urgent": False, "rank": 3, "url": SITE,
                        "text": f"The Tactwell download page offers {site['offered']}; the newest release is "
                                f"{site['newest']}"})
        links = self.links()
        for url, count in links.get("fails", {}).items():
            if count >= 2:
                text = ("The newest Tactwell release has no download attached" if url.endswith("/tactwell/releases")
                        else "A Tactwell download link points at a file no release has" if url in links.get("lost", [])
                        else "A Tactwell README link doesn't answer")
                out.append({"key": f"github:dead:{url}", "kind": "issue", "icon": "spark", "urgent": False,
                            "text": text, "url": url, "rank": 3})
        return out

    def _again(self, now: datetime, latest: dict[str, Any]) -> list[dict[str, Any]]:
        """A stranger's open issue or reply with nothing from the user after three days: one more day on Today."""
        answered = latest.get("answered")
        if answered is None:  # a reading from before this was recorded can't tell
            return []
        try:
            back = json.loads(self.db.get_setting(AGAIN, "") or "{}")
        except ValueError:
            back = {}
        open_ones = {i["number"] for i in latest.get("strangers", [])}
        rows = [(f"github:issue:{i['number']}:again", i, "question") for i in latest.get("strangers", [])]
        rows += [(f"github:comment:{c['id']}:again", c, "reply") for c in latest.get("replies", [])]
        out, seen = [], set()
        for key, row, what in rows:
            number, created = row["number"], row["created"]
            age = now - datetime.fromisoformat(created.replace("Z", "+00:00"))
            if (age < NEW_FOR or (key not in back and age > AGAIN_BY)
                    or answered.get(str(number), "") > created or (row["user"], number) in seen):
                continue
            seen.add((row["user"], number))
            if key not in back:
                back[key] = now.isoformat()
                self.db.set_setting(AGAIN, json.dumps(dict(list(back.items())[-200:])))
            if now - datetime.fromisoformat(back[key]) >= AGAIN_FOR:
                continue
            path = "pull" if row.get("pull") else "issues"
            out.append({"key": key, "kind": "issue", "icon": "spark", "urgent": False, "rank": 3,
                        "text": f"{row['user']}'s {what} on Tactwell #{number} has no answer from you yet",
                        "url": f"https://github.com/{OWNER}/tactwell/{path}/{number}",
                        **({"title": row["title"]} if number in open_ones and row.get("title") else {}),
                        **({"draft": row["draft"]} if row.get("draft") else {})})
        return out

    def start(self) -> None:
        async def loop() -> None:
            while True:
                try:
                    await self.refresh()
                except Exception:  # noqa: BLE001 - one bad reading must not end the loop
                    log.exception("name growth failed; trying again next time")
                await asyncio.sleep(EVERY.total_seconds() + 60)

        if self._task is None or self._task.done():
            self._task = asyncio.get_running_loop().create_task(loop())

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
