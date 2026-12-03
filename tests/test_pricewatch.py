"""The free price watch: Shopify and Apple refurbished parsing, hits under the bar pushed once, no model calls."""
from __future__ import annotations

import json
from typing import Any

import pytest

from basil.cos import pricewatch as pw
from basil.skills.registry import ToolContext, ToolRegistry


def shopify(*products: dict[str, Any]) -> str:
    return json.dumps({"products": list(products)})


def product(title: str, handle: str, *variants: tuple[int, str, str, bool]) -> dict[str, Any]:
    return {"title": title, "handle": handle,
            "variants": [{"id": i, "title": t, "price": p, "available": a} for i, t, p, a in variants]}


EVO = product("GMKtec EVO-X2 AMD Ryzen™ AI Max+ 395 AI Mini PC", "evo-x2",
              (1, "128GB RAM + 1TB SSD / US", "3499.99", True), (2, "64GB RAM + 1TB SSD / US", "1999.99", True))
MS = product("MINISFORUM MS-S1 MAX 395 - 128GB Max AI Compute Edition", "ms-s1-max",
             (3, "AMD Ryzen™ AI Max+ 395 / 128GB RAM + 2TB SSD / US", "3959.00", True))
MIXED = product("ACEMAGIC M1A PRO + AMD Ryzen AI MAX + 395/Intel® Core™ i9-13900HK", "m1a",
                (4, "US / AMD Ryzen AI MAX + 395 / 128GB RAM +0GB SSD", "2999.00", True),
                (5, "US / Intel Core i9-13900HK / 128GB RAM", "899.00", True))
GONE = product("Beelink GTR9 Pro AMD Ryzen™ AI Max+ 395 Processor", "gtr9",
               (6, "128GB LPDDR5x-8000 memory (soldered) + 2TB SSD / US", "2199.00", False))
OTHER = product("Some Mini PC Intel N100", "n100", (7, "16GB / 512GB", "199.00", True))
NAS = product("MINISFORUM N5 MAX AI NAS", "n5-max",  # live false match 2026-11-27: 128 GB of storage, 64 GB of RAM
              (8, "AMD Ryzen™ AI Max+ 395 / 64GB LPDDR5x + 128GB OS Storage / US", "2399.00", True))


def apple(*tiles: dict[str, Any]) -> str:
    return "<script>window.REFURB_GRID_BOOTSTRAP = " + json.dumps({"tiles": list(tiles)}) + ";\n</script>"


def tile(title: str, memory: str, price: str, model: str = "macstudio") -> dict[str, Any]:
    return {"title": title, "partNumber": f"P-{price}", "productDetailsUrl": f"/shop/product/{price}?fnode=x",
            "filters": {"dimensions": {"tsMemorySize": memory, "refurbClearModel": model}},
            "price": {"currentPrice": {"raw_amount": price}}}


def test_shopify_keeps_only_in_stock_128gb_strix_halo() -> None:
    offers = pw.shopify_offers("S", "https://s.test", json.loads(shopify(EVO, MS, MIXED, GONE, OTHER, NAS)))
    assert [(o["key"], o["price"]) for o in offers] == [("S:1", 3499.99), ("S:3", 3959.0), ("S:4", 2999.0)]
    assert offers[0]["url"] == "https://s.test/products/evo-x2?variant=1"


def test_apple_keeps_only_big_mac_studios() -> None:
    html = apple(tile("Refurbished Mac Studio Apple M2 Ultra Chip", "128gb", "2499.00"),
                 tile("Refurbished Mac Studio Apple M4 Max Chip", "36gb", "1699.00"),
                 tile("Refurbished Studio Display", "", "1489.00", "display"),
                 tile("Refurbished MacBook Pro", "128gb", "3999.00", "macbookpro"))
    offers = pw.apple_offers(html)
    assert [(o["item"], o["price"]) for o in offers] == [("Refurbished Mac Studio Apple M2 Ultra Chip (128 GB)", 2499.0)]
    assert offers[0]["url"] == "https://www.apple.com/shop/product/2499.00"
    with pytest.raises(ValueError):
        pw.apple_offers("<html>no grid</html>")


def make(db, clock, pages: dict[str, Any], pinged: list[str]) -> pw.PriceWatch:  # type: ignore[no-untyped-def]
    async def fetch(url: str) -> str:
        for key, page in pages.items():
            if url.startswith(key):
                if isinstance(page, Exception):
                    raise page
                return page() if callable(page) else page
        raise RuntimeError("HTTP 404")

    async def notify(text: str) -> None:
        pinged.append(text)

    return pw.PriceWatch(db, clock, notify=notify, fetch=fetch)


async def test_a_hit_under_the_bar_pings_once_and_again_only_when_cheaper(db, clock) -> None:  # type: ignore[no-untyped-def]
    pinged: list[str] = []
    prices = {"now": "2499.00"}
    pages = {"https://www.gmktec.com": shopify(EVO), "https://store.minisforum.com": RuntimeError("HTTP 403"),
             "https://www.apple.com": lambda: apple(tile("Refurbished Mac Studio Apple M1 Ultra Chip", "128gb",
                                                         prices["now"]))}
    watch = make(db, clock, pages, pinged)
    first = await watch.check()
    assert first["new_hits"] == 1 and len(pinged) == 1
    assert pinged[0].startswith("Price watch: Refurbished Mac Studio Apple M1 Ultra Chip (128 GB) for $2,499 at "
                                "Apple refurbished, under your $2,590 bar.")
    assert first["cheapest"]["price"] == 2499.0 and first["offers"] == 2
    assert "Minisforum" in first["errors"] and "Beelink" in first["errors"]  # a failing store waits for next time
    assert (await watch.check())["new_hits"] == 0 and len(pinged) == 1  # the same listing doesn't ping twice
    prices["now"] = "2299.00"
    assert (await watch.check())["new_hits"] == 1 and "$2,299" in pinged[-1]  # cheaper: worth a second ping


async def test_nothing_under_the_bar_stays_quiet_and_the_bar_is_owners(db, clock) -> None:  # type: ignore[no-untyped-def]
    pinged: list[str] = []
    watch = make(db, clock, {"https://www.gmktec.com": shopify(EVO)}, pinged)
    out = await watch.check()
    assert out["new_hits"] == 0 and pinged == [] and out["cheapest"]["price"] == 3499.99
    reg = ToolRegistry()
    pw.register_pricewatch_tools(reg, watch)
    refused = json.loads((await reg.execute("price_watch", {"bar_usd": 4000}, ToolContext(source="scheduler"))).content)
    assert "only the user" in refused["error"] and watch.bar() == pw.DEFAULT_BAR
    raised = json.loads((await reg.execute("price_watch", {"bar_usd": 3600, "check_now": True},
                                           ToolContext(source="chat"))).content)
    assert raised["bar_usd"] == 3600 and raised["new_hits"] == 1 and "EVO-X2" in pinged[0]
    assert "Framework and eBay" in raised["not_watched"]
    with pytest.raises(ValueError):
        watch.set_bar(5)


def test_storage_after_memory_is_not_a_big_machine() -> None:
    from basil.cos.pricewatch import shopify_offers

    def found(label: str) -> int:
        data = {"products": [{"title": "Ryzen AI Max+ 395 mini PC, up to 128GB", "handle": "x",
                              "variants": [{"title": label, "available": True, "price": "1799.00"}]}]}
        return len(shopify_offers("S", "https://s.invalid", data))

    assert found("64GB+512GB") == 0 and found("64GB+1TB") == 0 and found("128GB+2TB") == 1
