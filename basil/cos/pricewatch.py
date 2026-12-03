"""Free price watch: Basil checks a few store pages with plain code, no model calls, and says something only
when a machine fit to be his home brain is listed at or under the user's bar.

The user stopped Sage's daily hunt for cost ($5.28 a round) and said yes to this instead (2026-11-27). What it reads,
each a public page that answers plain HTTP from the user's PC:

* Four mini-PC stores that run on Shopify (GMKtec, Minisforum, Beelink, ACEMAGIC): their ``/products.json``
  lists every product with each variant's price and whether it's in stock.
* Apple's refurbished Mac store: the page carries its grid as JSON, with each Mac's memory size.

What it can't read, and doesn't try to get around: Framework's store and eBay refuse automated requests (403),
and Facebook Marketplace needs a login. Those stay with the user.

A qualifying machine: an AMD Ryzen AI Max (Strix Halo) box with 128 GB or more, or a Mac Studio with 128 GB or
more (either runs gpt-oss-120b). A hit is one in stock at or under the bar (default $2,590, about 25% under
the Framework Desktop's $3,449). Each hit goes to the user's phone once ("Deal found", quiet hours and flights
apply), and again only if its price drops further. Checked every 6 hours; a store that fails just waits for
the next check.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from typing import Any, Awaitable, Callable

log = logging.getLogger(__name__)

UA = "Mozilla/5.0 (compatible; BasilPriceWatch/1.0; personal price check)"
INTERVAL_S = 6 * 3600
FIRST_CHECK_S = 120.0
DEFAULT_BAR = 2590.0
BAR_KEY = "pricewatch.bar"
STATE_KEY = "pricewatch.state"

SHOPIFY_STORES: dict[str, str] = {
    "GMKtec": "https://www.gmktec.com",
    "Minisforum": "https://store.minisforum.com",
    "Beelink": "https://www.bee-link.com",
    "ACEMAGIC": "https://acemagic.com",
}
APPLE_REFURB = "https://www.apple.com/shop/refurbished/mac/mac-studio"
NOT_WATCHED = "Framework and eBay refuse automated checks, and Facebook Marketplace needs a login"

STRIX_HALO = re.compile(r"ryzen\W*(?:tm\W*|™\W*)?ai\W*max|\bai\W*max\W*\+?\W*[34]\d5\b", re.I)
# 128 GB+ of memory, not of storage ("64GB LPDDR5x + 128GB OS Storage" is a 64 GB NAS)
BIG_MEMORY = re.compile(r"\b(128|192|256|512)\s?gb\b(?!\s*(?:os\b|ssd|storage|emmc|rom\b|nvme|m\.2|hdd|disk))", re.I)
SMALL_MEMORY = re.compile(r"\b(4|8|12|16|24|32|48|64|96)\s?gb\s*(?:ram|lpddr|ddr|memory|unified)", re.I)
INTEL = re.compile(r"\bintel\b|\bcore\W*(?:ultra|i\d)\b", re.I)
GRID = re.compile(r"window\.REFURB_GRID_BOOTSTRAP\s*=\s*(\{.*?\});\s*(?:\n|</script>)", re.S)

Fetch = Callable[[str], Awaitable[str]]

# Single items the user asked to watch, read from the product page's own schema.org data (JSON-LD), each with its bar.
ITEMS: list[dict[str, Any]] = [
    # The user 2026-11-27 ("price watch."): $95.99 on Black Friday, the year's low $82.49, so the bar sits near it
    {"key": "reolink-doorbell-poe", "name": "Reolink Video Doorbell PoE", "store": "Reolink",
     "url": "https://reolink.com/us/product/reolink-video-doorbell/", "bar": 85.0},
]
ITEM_BARS_KEY = "pricewatch.item_bars"
LD_JSON = re.compile(r"<script[^>]+application/ld\+json[^>]*>(.*?)</script>", re.S | re.I)


def _walk(data: Any) -> Any:
    yield data
    if isinstance(data, list):
        for x in data:
            yield from _walk(x)
    elif isinstance(data, dict) and isinstance(data.get("@graph"), list):
        yield from _walk(data["@graph"])


def ld_offer(html: str) -> dict[str, Any] | None:
    """The first schema.org Product offer on a page: its price and whether it's in stock (None when unsaid)."""
    for block in LD_JSON.findall(html):
        try:
            data = json.loads(block.strip())
        except json.JSONDecodeError:
            continue
        for node in _walk(data):
            if not isinstance(node, dict):
                continue
            kinds = node.get("@type")
            if "Product" not in (kinds if isinstance(kinds, list) else [kinds]):
                continue
            offers = node.get("offers")
            for offer in offers if isinstance(offers, list) else [offers]:
                if not isinstance(offer, dict):
                    continue
                try:
                    price = float(str(offer.get("price") or offer.get("lowPrice")).replace(",", ""))
                except (TypeError, ValueError):
                    continue
                avail = str(offer.get("availability") or "")
                return {"name": str(node.get("name") or ""), "price": price,
                        "in_stock": ("InStock" in avail or "PreOrder" in avail) if avail else None}
    return None


async def http_get(url: str) -> str:
    import aiohttp

    timeout = aiohttp.ClientTimeout(total=25)
    async with aiohttp.ClientSession(timeout=timeout, headers={"User-Agent": UA}) as session:
        async with session.get(url) as resp:
            if resp.status != 200:
                raise RuntimeError(f"HTTP {resp.status}")
            return await resp.text()


def shopify_offers(store: str, base: str, data: dict[str, Any]) -> list[dict[str, Any]]:
    """In-stock variants with 128 GB or more of a Strix Halo product, from a Shopify ``products.json``."""
    out: list[dict[str, Any]] = []
    for p in data.get("products") or []:
        title = " ".join(str(p.get("title") or "").split())
        for v in p.get("variants") or []:
            label = " ".join(str(v.get("title") or "").split())
            # the chip can be named in the variant ("MS-S1 MAX 395" / "AMD Ryzen AI Max+ 395 / 128GB"); a product
            # sold with an Intel option too is judged by the variant
            strix = STRIX_HALO.search(label) or (STRIX_HALO.search(title) and not INTEL.search(label))
            first = re.search(r"\b(\d{1,4})\s?(gb|tb)\b", label, re.I)  # a variant names its memory before storage
            if first and first[2].lower() == "gb" and int(first[1]) < 128:
                continue
            if not strix or not BIG_MEMORY.search(f"{label} {title}") or SMALL_MEMORY.search(label) \
                    or not v.get("available"):
                continue
            try:
                price = float(v.get("price"))
            except (TypeError, ValueError):
                continue
            out.append({"store": store, "item": f"{title} ({label})"[:160], "price": price,
                        "url": f"{base}/products/{p.get('handle')}?variant={v.get('id')}",
                        "key": f"{store}:{v.get('id')}"})
    return out


def apple_offers(html: str) -> list[dict[str, Any]]:
    """Refurbished Mac Studios with 128 GB or more, from Apple's refurbished grid."""
    m = GRID.search(html)
    if not m:
        raise ValueError("Apple's refurbished grid wasn't on the page")
    out: list[dict[str, Any]] = []
    for t in json.loads(m.group(1)).get("tiles") or []:
        dims = (t.get("filters") or {}).get("dimensions") or {}
        title = " ".join(str(t.get("title") or "").split())
        if "mac studio" not in title.lower() and dims.get("refurbClearModel") != "macstudio":
            continue
        if "display" in title.lower():
            continue
        memory = re.match(r"(\d+)", str(dims.get("tsMemorySize") or ""))
        if not memory or int(memory.group(1)) < 128:
            continue
        try:
            price = float(((t.get("price") or {}).get("currentPrice") or {}).get("raw_amount"))
        except (TypeError, ValueError):
            continue
        out.append({"store": "Apple refurbished", "item": f"{title} ({memory.group(1)} GB)"[:160], "price": price,
                    "url": "https://www.apple.com" + str(t.get("productDetailsUrl") or "").split("?")[0],
                    "key": f"apple:{t.get('partNumber')}"})
    return out


class PriceWatch:
    def __init__(self, db: Any, clock: Any, notify: Callable[[str], Awaitable[Any]] | None = None,
                 fetch: Fetch | None = None) -> None:
        self.db = db
        self.clock = clock
        self.notify = notify
        self.fetch: Fetch = fetch or http_get
        self._task: asyncio.Task[Any] | None = None
        self._checking = asyncio.Lock()

    # ------------------------------------------------------------------ settings and state
    def bar(self) -> float:
        try:
            return float(self.db.get_setting(BAR_KEY, "") or DEFAULT_BAR)
        except (TypeError, ValueError):
            return DEFAULT_BAR

    def set_bar(self, usd: float) -> float:
        usd = float(usd)
        if not 500 <= usd <= 20000:
            raise ValueError("the bar is a price between $500 and $20,000")
        self.db.set_setting(BAR_KEY, f"{usd:.2f}")
        return usd

    def item_bars(self) -> dict[str, float]:
        try:
            saved = json.loads(self.db.get_setting(ITEM_BARS_KEY, "{}") or "{}")
        except json.JSONDecodeError:
            saved = {}
        return {it["key"]: float(saved.get(it["key"], it["bar"])) for it in ITEMS}

    def set_item_bar(self, which: str, usd: float) -> dict[str, Any]:
        """The user changes one item's bar ("doorbell", or the item's key)."""
        words = str(which or "").strip().lower()
        it = next((i for i in ITEMS if words and (words in i["key"] or words in i["name"].lower())), None)
        if it is None:
            raise ValueError("no watched item matches that; watched: " + ", ".join(i["name"] for i in ITEMS))
        usd = float(usd)
        if not 5 <= usd <= 20000:
            raise ValueError("an item's bar is between $5 and $20,000")
        try:
            saved = json.loads(self.db.get_setting(ITEM_BARS_KEY, "{}") or "{}")
        except json.JSONDecodeError:
            saved = {}
        saved[it["key"]] = usd
        self.db.set_setting(ITEM_BARS_KEY, json.dumps(saved))
        return {"item": it["name"], "bar_usd": usd}

    async def _items(self, errors: dict[str, str]) -> list[dict[str, Any]]:
        bars = self.item_bars()
        seen: list[dict[str, Any]] = []
        for it in ITEMS:
            try:
                offer = ld_offer(await self.fetch(it["url"]))
            except Exception as exc:  # noqa: BLE001 - waits for the next check
                errors[it["name"]] = f"{type(exc).__name__}: {str(exc)[:120]}"
                continue
            if offer is None:
                errors[it["name"]] = "no price on the page"
                continue
            seen.append({"key": it["key"], "store": it["store"], "item": it["name"], "price": offer["price"],
                         "url": it["url"], "bar": bars[it["key"]], "in_stock": offer["in_stock"]})
        return seen

    def state(self) -> dict[str, Any]:
        try:
            data = json.loads(self.db.get_setting(STATE_KEY, "{}") or "{}")
        except json.JSONDecodeError:
            data = {}
        return data if isinstance(data, dict) else {}

    def status(self) -> dict[str, Any]:
        s = self.state()
        return {"bar_usd": self.bar(), "last_check": s.get("last_check"), "watched": s.get("watched", []),
                "cheapest": s.get("cheapest"), "offers": s.get("offers", 0), "errors": s.get("errors", {}),
                "hits": s.get("hits", []), "items": s.get("items", []), "item_bars": self.item_bars(),
                "not_watched": NOT_WATCHED, "every_hours": INTERVAL_S / 3600}

    # ------------------------------------------------------------------ checking
    async def _offers(self) -> tuple[list[dict[str, Any]], dict[str, str], list[str]]:
        offers: list[dict[str, Any]] = []
        errors: dict[str, str] = {}
        watched: list[str] = []
        for store, base in SHOPIFY_STORES.items():
            watched.append(store)
            try:
                offers += shopify_offers(store, base, json.loads(await self.fetch(f"{base}/products.json?limit=250")))
            except Exception as exc:  # noqa: BLE001 - a store that fails waits for the next check
                errors[store] = f"{type(exc).__name__}: {str(exc)[:120]}"
        watched.append("Apple refurbished")
        try:
            offers += apple_offers(await self.fetch(APPLE_REFURB))
        except Exception as exc:  # noqa: BLE001
            errors["Apple refurbished"] = f"{type(exc).__name__}: {str(exc)[:120]}"
        return offers, errors, watched

    async def check(self) -> dict[str, Any]:
        """One pass over every store. Pushes only for a new hit (or a hit whose price dropped)."""
        async with self._checking:  # "check now" during the timed pass waits, so a hit is told once
            return await self._check()

    async def _check(self) -> dict[str, Any]:
        offers, errors, watched = await self._offers()
        items = await self._items(errors)
        bar = self.bar()
        state = self.state()
        told: dict[str, float] = {k: float(v) for k, v in (state.get("told") or {}).items()}
        hits = sorted((o for o in offers if o["price"] <= bar), key=lambda o: o["price"])
        fresh = [h for h in hits if h["key"] not in told or h["price"] < told[h["key"]] - 1]
        item_hits = [i for i in items if i["price"] <= i["bar"] and i["in_stock"] is not False
                     and (i["key"] not in told or i["price"] < told[i["key"]] - 0.5)]
        for hit in item_hits:  # each watched item gets its own line: these are separate things the user wants
            if self.notify is None:
                break
            try:
                await self.notify(f"Price watch: {hit['item']} for ${hit['price']:,.2f} at {hit['store']}, under your "
                                  f"${hit['bar']:,.0f} bar. {hit['url']}")
                told[hit["key"]] = hit["price"]
            except Exception:  # noqa: BLE001 - tried again next check
                log.exception("telling the user about a watched item failed")
        state["items"] = items
        cheapest = min(offers, key=lambda o: o["price"]) if offers else None
        state.update({"last_check": self.clock.now().isoformat(timespec="minutes"), "watched": watched,
                      "offers": len(offers), "errors": errors, "hits": hits[:5],
                      "cheapest": {k: cheapest[k] for k in ("store", "item", "price", "url")} if cheapest else None})
        if fresh and self.notify is not None:
            best = fresh[0]
            more = f" ({len(fresh) - 1} more on the watch list)" if len(fresh) > 1 else ""
            text = (f"Price watch: {best['item']} for ${best['price']:,.0f} at {best['store']}, under your "
                    f"${bar:,.0f} bar{more}. {best['url']}")
            try:
                await self.notify(text)
                for h in fresh:
                    told[h["key"]] = h["price"]
            except Exception:  # noqa: BLE001 - tried again next check
                log.exception("telling the user about a price-watch hit failed")
        state["told"] = told
        self.db.set_setting(STATE_KEY, json.dumps(state, default=str))
        return {**self.status(), "new_hits": len(fresh), "new_item_hits": len(item_hits)}

    # ------------------------------------------------------------------ the loop
    async def _loop(self, first: float, interval: float) -> None:
        await asyncio.sleep(first)
        while True:
            started = time.monotonic()
            try:
                await self.check()
            except Exception:  # noqa: BLE001
                log.exception("price watch check failed")
            await asyncio.sleep(max(60.0, interval - (time.monotonic() - started)))

    def start(self, first: float = FIRST_CHECK_S, interval: float = INTERVAL_S) -> None:
        if self._task is None:
            self._task = asyncio.get_running_loop().create_task(self._loop(first, interval), name="pricewatch")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
            self._task = None


def register_pricewatch_tools(registry: Any, watch: PriceWatch) -> None:
    from ..skills.registry import Tool, obj_schema

    async def price_watch(a: dict[str, Any], c: Any) -> Any:
        owner = getattr(c, "source", "") in ("chat", "voice", "hud", "hud_button", "user", "cli", "console")
        if a.get("bar_usd") is not None or a.get("item_bar_usd") is not None:
            if not owner:
                return {"error": "only the user sets the bar"}
            try:
                if a.get("bar_usd") is not None:
                    watch.set_bar(float(a["bar_usd"]))
                if a.get("item_bar_usd") is not None:
                    watch.set_item_bar(str(a.get("item") or ""), float(a["item_bar_usd"]))
            except (TypeError, ValueError) as exc:
                return {"error": str(exc)}
        out = await watch.check() if a.get("check_now") else watch.status()
        return {**out, "note": "Free: plain page checks every 6 hours, no model calls. Say what's watched and the "
                               "cheapest qualifying machine; the user buys anything himself."}

    tool = Tool("price_watch", "the user's free price watch: Basil's future home brain (a 128 GB AMD Ryzen AI Max box or "
                "a 128 GB+ Mac Studio) across the stores it can read, plus single items he asked for (the Reolink "
                "Video Doorbell PoE), every 6 hours, pushed to his phone when one drops under its bar. check_now "
                "runs a check now; bar_usd changes the brain-box bar, and item + item_bar_usd one item's bar, only "
                "when the user says so.",
                obj_schema({"check_now": {"type": "boolean"},
                            "bar_usd": {"type": "number", "minimum": 500, "maximum": 20000},
                            "item": {"type": "string", "description": "e.g. doorbell"},
                            "item_bar_usd": {"type": "number", "minimum": 5, "maximum": 20000}}),
                price_watch, category="info", timeout_s=120)
    registry.register(tool)
