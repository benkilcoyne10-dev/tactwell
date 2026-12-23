"""The public build's lead channels are generic, and a channel an install stored before under another name
(rowers, veterans) is still read and shown, never rewritten."""
from __future__ import annotations

from datetime import timedelta

import pytest

from basil.cos import pipeline
from basil.cos.crm import ClientCRM
from basil.cos.pipeline import Pipeline
from basil.cos.trials import TrialFunnel


@pytest.fixture
def public(monkeypatch: pytest.MonkeyPatch) -> None:
    """The public build's lists, whatever the owner's private pack says on this machine."""
    monkeypatch.setattr(pipeline, "CHANNELS", pipeline.PUBLIC_CHANNELS)
    monkeypatch.setattr(pipeline, "LABELS", pipeline.PUBLIC_LABELS)
    monkeypatch.setattr(pipeline, "_CHANNEL_WORDS", pipeline.PUBLIC_CHANNEL_WORDS)


def test_the_public_defaults_name_none_of_the_owners_own_circles() -> None:
    words = " ".join([*pipeline.PUBLIC_CHANNELS, *pipeline.PUBLIC_LABELS.values(),
                      *(rx for _, rx in pipeline.PUBLIC_CHANNEL_WORDS)]).lower()
    assert pipeline.PUBLIC_CHANNELS == ("referral", "gym", "online", "other")
    for owner in ("rowers", "veteran", "vfw", "lacrosse", "team"):
        assert owner not in words, owner


def test_channels_stored_before_are_read_and_shown_and_never_rewritten(db, clock, public) -> None:  # type: ignore[no-untyped-def]
    trials = TrialFunnel(db, clock)
    crm = ClientCRM(db, clock, trials)
    pipe = Pipeline(db, clock, crm, trials)
    old = {name: crm.add(name, stage=stage)["id"] for name, stage in (("Ann", "paying"), ("Bo", "lead"), ("Cy", "lead"))}
    db.execute("UPDATE clients SET channel='rowers' WHERE id=?", (old["Ann"],))  # as an older install saved them
    db.execute("UPDATE clients SET channel='veterans' WHERE id IN (?, ?)", (old["Bo"], old["Cy"]))
    clock.advance(timedelta(days=8))
    view = pipe.view()
    shown = {c["channel"]: c["label"] for c in view["channels"]}
    assert shown == {"rowers": "Rowers", "veterans": "Veterans"}
    assert {s["name"]: s["channel"] for s in view["stalled"]} == {"Bo": "Veterans", "Cy": "Veterans"}
    assert view["options"] == ["referral", "gym", "online", "other"]
    with pytest.raises(ValueError):  # a name this build doesn't list can't be set anew; nothing is written
        pipe.set_channel(old["Ann"], "lacrosse")
    out = pipe.capture("talked to Dee at the Gymco about coaching")  # a place it doesn't know: other, no crash
    assert out is not None and out["channel"] == "other"
    rows = {r["name"]: r["channel"] for r in db.query("SELECT name, channel FROM clients")}
    assert rows == {"Ann": "rowers", "Bo": "veterans", "Cy": "veterans", "Dee": "other"}
