"""The Cast lookup against a stand-in speaker on this machine; no multicast leaves a test."""
from __future__ import annotations

import socket
import struct
import threading

from basil import discover


def answer(*txt: bytes) -> bytes:
    """A reply as a speaker sends it: the question repeated, then a TXT record whose name points back to it."""
    data = b"".join(bytes([len(t)]) + t for t in txt)
    asked = discover.query()
    return (struct.pack("!6H", 0, 0x8400, 1, 1, 0, 0) + asked[12:]
            + b"\xc0\x0c" + struct.pack("!2HIH", 16, 1, 120, len(data)) + data)


def test_names_come_from_the_txt_record_and_are_cleaned() -> None:
    assert discover.friendly_names(answer(b"id=abc", b"fn=Kitchen speaker")) == ["Kitchen speaker"]
    assert discover.friendly_names(answer(b"fn=Bad\x00\x1bname" + b"x" * 200)) == ["Badname" + "x" * 53]


def test_junk_and_questions_give_nothing() -> None:
    good = answer(b"fn=Den")
    for junk in (b"", b"\x00" * 5, discover.query(), good[:20], good[:-30], b"\xff" * 64):
        assert discover.friendly_names(junk) == []


def test_a_speaker_that_answers_is_listed_once() -> None:
    speaker = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    speaker.bind(("127.0.0.1", 0))
    speaker.settimeout(5)

    def reply() -> None:
        asked, who = speaker.recvfrom(9000)
        assert asked == discover.query()
        for _ in range(2):
            speaker.sendto(answer(b"fn=Den"), who)

    thread = threading.Thread(target=reply)
    thread.start()
    try:
        assert discover.cast_speakers(1.0, speaker.getsockname(), ["127.0.0.1"]) == ["Den"]
    finally:
        thread.join(5)
        speaker.close()


def test_silence_gives_an_empty_list() -> None:
    quiet = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    quiet.bind(("127.0.0.1", 0))
    try:
        assert discover.cast_speakers(0.3, quiet.getsockname(), ["127.0.0.1"]) == []
    finally:
        quiet.close()
