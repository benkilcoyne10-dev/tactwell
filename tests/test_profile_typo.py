"""A typo in the hand-edited seed profile is logged and ignored, never a failed start."""
from basil.memory.profile import load_profile


def test_a_yaml_typo_is_ignored(tmp_path) -> None:  # type: ignore[no-untyped-def]
    file = tmp_path / "profile.yaml"
    file.write_text("name: The user\n  dog: [unclosed\n", encoding="utf-8")
    assert load_profile(file) == {}
