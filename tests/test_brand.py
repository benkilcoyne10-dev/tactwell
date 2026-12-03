from basil import brand
from basil.brain.persona import build_system_prompt


def test_single_name_point_feeds_persona_and_wake_default(monkeypatch):
    from basil.config import Settings

    assert brand.IDENT == brand.NAME.lower()
    assert f"You are {brand.NAME}" in brand.said(build_system_prompt("Sam"))
    assert Settings.from_env({}).wake_word == brand.IDENT
