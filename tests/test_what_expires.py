""""What expires soon?" reads filed papers and key dates, nothing guessed."""

from datetime import timedelta

from basil.tools import documents
from basil.tools.documents import asks_expiry, expiry_answer


def test_what_expires_soon(monkeypatch, clock) -> None:  # type: ignore[no-untyped-def]
    today = clock.now().date()
    papers = [(today + timedelta(days=20), "documents/insurance card.pdf"),
              (today - timedelta(days=1), "documents/old permit.pdf"),
              (today + timedelta(days=200), "documents/passport.pdf")]
    monkeypatch.setattr(documents, "_expiry_dates", lambda w, d: papers)
    dates = [{"date": (today + timedelta(days=5)).isoformat(), "title": "Domain expires"},
             {"date": (today + timedelta(days=3)).isoformat(), "title": "Haircut"}]
    for q in ("what expires soon?", "Basil, what's expiring", "is anything about to expire"):
        assert asks_expiry(q)
    said = expiry_answer(None, None, "what expires soon", today, dates)  # type: ignore[arg-type]
    assert said and said.startswith("Domain expires, ") and "insurance card.pdf" in said
    assert "Haircut" not in said and "permit" not in said and "passport" not in said
    monkeypatch.setattr(documents, "_expiry_dates", lambda w, d: [])
    empty = expiry_answer(None, None, "what expires soon", today)  # type: ignore[arg-type]
    assert empty == "Nothing in your filed papers or key dates expires in the next 90 days."
    assert not asks_expiry("what expires in my fridge")


def test_what_papers_are_on_file(monkeypatch, clock) -> None:  # type: ignore[no-untyped-def]
    today = clock.now().date()
    monkeypatch.setattr(documents, "_files", lambda w: [])
    assert asks_expiry("what papers do you have on file?")
    assert expiry_answer(None, None, "list my documents", today) == "No papers on file yet."  # type: ignore[arg-type]
    monkeypatch.setattr(documents, "_files", lambda w: [(f"documents/p{i}.pdf", None) for i in range(7)])
    said = expiry_answer(None, None, "how many documents do you have", today)  # type: ignore[arg-type]
    assert said == "7 papers on file: p0.pdf, p1.pdf, p2.pdf, p3.pdf, p4.pdf, and 2 more."
    assert not asks_expiry("what documents do you have to sign")
