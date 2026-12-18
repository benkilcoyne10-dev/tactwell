"""Hold-to-confirm works with a screen reader without losing the gate; the orb's quick actions work by keyboard."""

import re
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / "hud" / "src" / "components"


def test_a_screen_reader_needs_two_presses_and_a_pointer_still_has_to_hold() -> None:
    src = (SRC / "HoldButton.tsx").read_text(encoding="utf-8")
    assert "e.detail !== 0) return" in src  # a mouse or finger click never confirms
    assert "if (armed) { stand_down(); onConfirm(); return; }" in src and "setArmed(true)" in src
    assert "onBlur={() => { cancel(); stand_down(); }}" in src  # moving away drops a half-done confirm
    assert src.count("e.preventDefault(); cancel()") == 1  # releasing Space doesn't also count as a click
    assert src.count("onConfirm();") == 2  # the full hold, or the second press: no third way in


def test_quick_actions_open_close_and_take_focus_from_the_keyboard() -> None:
    src = (SRC / "RadialMenu.tsx").read_text(encoding="utf-8")
    assert "Quick actions" in src and "aria-expanded={open}" in src
    assert 'e.key === "Escape"' in src and "first.current?.focus()" in src and "trigger.current?.focus()" in src


def test_every_cover_holds_focus_through_one_hook() -> None:
    for name in ("Sheet", "NotificationDrawer", "CommandPalette", "GuestCurtain"):
        src = (SRC / f"{name}.tsx").read_text(encoding="utf-8")
        assert "useModalFocus(" in src and "ref={box}" in src, name
    hook = (SRC / "useModalFocus.ts").read_text(encoding="utf-8")
    assert 'e.key !== "Tab"' in hook and "back.focus(" in hook
    curtain = (SRC / "GuestCurtain.tsx").read_text(encoding="utf-8")
    assert 'useModalFocus(face !== "off" && face !== "chip")' in curtain  # no Escape out of guest mode


def test_a_button_that_lights_up_when_chosen_says_so() -> None:
    """A highlighted chip is only visible; a screen reader needs the state too."""
    silent = []
    for path in SRC.glob("*.tsx"):
        if path.name == "Console.tsx":  # the live audio session's file
            continue
        lines = path.read_text(encoding="utf-8").splitlines()
        for i, line in enumerate(lines):
            # the attribute may sit on one of the next two lines of the same tag
            if "<button" in line and '? "chip-glow"' in line and "aria-" not in "".join(lines[i:i + 3]):
                silent.append(f"{path.name}: {line.strip()[:90]}")
    assert silent == []


def test_the_command_list_says_which_row_is_highlighted_and_keeps_it_in_view() -> None:
    code = (SRC / "CommandPalette.tsx").read_text(encoding="utf-8")
    for part in ('role="combobox"', "aria-activedescendant=", 'role="listbox"', 'role="option"',
                 "aria-selected={i === sel}", "scrollIntoView"):
        assert part in code, part


def test_waiting_and_unseen_marks_are_more_than_a_colour() -> None:
    app = (SRC.parent / "App.tsx").read_text(encoding="utf-8")
    assert app.count("waiting on you</span>") == 3  # side bar, bottom bar, More sheet
    drawer = (SRC / "NotificationDrawer.tsx").read_text(encoding="utf-8")
    assert "`Notifications, ${unseen} unseen`" in drawer and 'className="sr-only">New:' in drawer


def test_no_field_is_named_by_its_example_text() -> None:
    for path in SRC.glob("*.tsx"):
        code = path.read_text(encoding="utf-8")
        examples = set(re.findall(r'placeholder="e\.g\.,? ([^"]+)"', code))
        assert not examples & set(re.findall(r'aria-label="([^"]+)"', code)), path.name
