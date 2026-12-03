"""Single watched items (the Reolink doorbell): the product page's own schema.org price, a bar per item, one push."""
from __future__ import annotations

import json
from typing import Any

import pytest

from basil.cos import pricewatch as pw
from basil.skills.registry import ToolContext, ToolRegistry

URL = "https://reolink.com/us/product/reolink-video-doorbell/"


def page(price: str = "95.99", availability: str = "https://schema.org/InStock", wrap: str = "plain") -> str:
    product: dict[str, Any] = {"@type": "Product", "name": "Reolink Video Doorbell PoE",
                               "offers": {"@type": "Offer", "price": price, "priceCurrency": "USD",
                                          "availability": availability}}
    if wrap == "list":
        product["offers"] = [product["offers"]]
    data: Any = {"@context": "https://schema.org", "@graph": [{"@type": "WebPage"}, product]} if wrap == "graph" \
        else product
    return ('<html><script type="application/ld+json">{"@type": "Organization", "name": "Reolink"}</script>'
            f'<script type="application/ld+json">{json.dumps(data)}</script></html>')


def test_the_page_price_is_read() -> None:
    assert pw.ld_offer(page()) == {"name": "Reolink Video Doorbell PoE", "price": 95.99, "in_stock": True}
    assert pw.ld_offer(page(wrap="list"))["price"] == 95.99
    assert pw.ld_offer(page(wrap="graph"))["price"] == 95.99
    assert pw.ld_offer(page(availability="https://schema.org/OutOfStock"))["in_stock"] is False
    assert pw.ld_offer(page(availability=""))["in_stock"] is None
    assert pw.ld_offer("<html>no data</html>") is None


async def test_the_doorbell_pings_under_its_bar_once(db, clock) -> None:  # type: ignore[no-untyped-def]
    current = {"html": page("95.99")}
    pinged: list[str] = []

    async def fetch(url: str) -> str:
        if url == URL:
            return current["html"]
        raise RuntimeError("HTTP 404")  # the other stores don't matter here

    async def notify(text: str) -> None:
        pinged.append(text)

    watch = pw.PriceWatch(db, clock, notify=notify, fetch=fetch)
    out = await watch.check()
    assert out["new_item_hits"] == 0 and pinged == []  # $95.99 is over the $85 bar
    assert out["items"][0]["price"] == 95.99 and out["item_bars"]["reolink-doorbell-poe"] == 85.0
    current["html"] = page("82.49")
    assert (await watch.check())["new_item_hits"] == 1
    assert pinged == [f"Price watch: Reolink Video Doorbell PoE for $82.49 at Reolink, under your $85 bar. {URL}"]
    assert (await watch.check())["new_item_hits"] == 0  # the same price doesn't ping twice
    current["html"] = page("79.00")
    assert (await watch.check())["new_item_hits"] == 1 and "$79.00" in pinged[-1]  # cheaper again: worth a ping
    current["html"] = page("59.00", availability="https://schema.org/OutOfStock")
    assert (await watch.check())["new_item_hits"] == 0  # a price you can't buy isn't a deal
    current["html"] = "<html>redesigned page</html>"
    out = await watch.check()
    assert out["errors"]["Reolink Video Doorbell PoE"] == "no price on the page" and len(pinged) == 2


async def test_only_owner_moves_an_items_bar(db, clock) -> None:  # type: ignore[no-untyped-def]
    async def fetch(url: str) -> str:
        return page("95.99") if url == URL else "{}"

    watch = pw.PriceWatch(db, clock, fetch=fetch)
    reg = ToolRegistry()
    pw.register_pricewatch_tools(reg, watch)
    refused = json.loads((await reg.execute("price_watch", {"item": "doorbell", "item_bar_usd": 100},
                                            ToolContext(source="scheduler"))).content)
    assert "only the user" in refused["error"] and watch.item_bars()["reolink-doorbell-poe"] == 85.0
    ok = json.loads((await reg.execute("price_watch", {"item": "doorbell", "item_bar_usd": 99, "check_now": True},
                                       ToolContext(source="chat"))).content)
    assert ok["item_bars"]["reolink-doorbell-poe"] == 99.0 and ok["items"][0]["price"] == 95.99
    with pytest.raises(ValueError):
        watch.set_item_bar("toaster", 50)
