"""WAV helpers and a simple energy-based voice activity detector."""
from __future__ import annotations

import io
import wave
import time
from dataclasses import dataclass, field
from typing import Any

import numpy as np


def pcm_to_wav(samples: np.ndarray, rate: int = 16000) -> bytes:
    """float32 [-1, 1] or int16 mono samples -> 16-bit WAV bytes."""
    data = np.asarray(samples)
    if data.dtype != np.int16:
        data = (np.clip(data.astype(np.float32), -1.0, 1.0) * 32767).astype(np.int16)
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        wav.writeframes(data.tobytes())
    return buffer.getvalue()


def wav_to_pcm(data: bytes) -> tuple[np.ndarray, int]:
    """WAV bytes -> (float32 mono samples, sample rate)."""
    with wave.open(io.BytesIO(data), "rb") as wav:
        rate = wav.getframerate()
        channels = wav.getnchannels()
        width = wav.getsampwidth()
        frames = wav.readframes(wav.getnframes())
    if width == 2:
        samples = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0
    elif width == 4:
        samples = np.frombuffer(frames, dtype=np.int32).astype(np.float32) / 2147483648.0
    elif width == 1:
        samples = (np.frombuffer(frames, dtype=np.uint8).astype(np.float32) - 128) / 128.0
    else:
        raise ValueError(f"unsupported sample width {width}")
    if channels > 1:
        samples = samples.reshape(-1, channels).mean(axis=1)
    return samples, rate


# Silence ahead of a clip played on a speaker that has gone quiet. The station's speakerphone (USB or Bluetooth) is woken by
# the clip's own first samples and swallows them: the start of Basil's first sentence went missing (Dec 11: "First
# half of his first sentence is cut off a lot"). The PC's speakerphone has a stream that stays open for the same reason
# (StandingStream in hal/simulator.py, with the same 0.25 s lead plus its buffer); a clip sent away can't keep one.
COLD_LEAD_S = 0.4


def lead_silence(wav: bytes, seconds: float = COLD_LEAD_S) -> bytes:
    """The WAV clip with ``seconds`` of silence ahead of it. Anything that isn't a WAV goes out as it came."""
    try:
        with wave.open(io.BytesIO(wav), "rb") as src:
            params, frames = src.getparams(), src.readframes(src.getnframes())
        out = io.BytesIO()
        with wave.open(out, "wb") as dst:
            dst.setparams(params)
            dst.writeframes(bytes(int(params.framerate * seconds) * params.nchannels * params.sampwidth) + frames)
        return out.getvalue()
    except (wave.Error, EOFError, ValueError):
        return wav


def resample(samples: np.ndarray, rate: int, target: int = 16000) -> np.ndarray:
    if rate == target or len(samples) == 0:
        return samples.astype(np.float32)
    duration = len(samples) / rate
    count = int(round(duration * target))
    old = np.linspace(0, duration, num=len(samples), endpoint=False)
    new = np.linspace(0, duration, num=count, endpoint=False)
    return np.interp(new, old, samples).astype(np.float32)


def rms(samples: np.ndarray) -> float:
    if len(samples) == 0:
        return 0.0
    return float(np.sqrt(np.mean(np.square(samples.astype(np.float32)))))


def is_wav(data: bytes) -> bool:
    return len(data) > 12 and data[:4] == b"RIFF" and data[8:12] == b"WAVE"


_LONG_TAKE_UNTIL = 0.0
LONG_TAKE_PAUSE_MS, LONG_TAKE_MAX_S = 3000, 90.0


def long_take(seconds: float) -> None:
    """For this long (0 ends it), a clip may run to 90 s and thinking pauses don't end it: a dictated entry."""
    global _LONG_TAKE_UNTIL
    _LONG_TAKE_UNTIL = time.monotonic() + seconds if seconds else 0.0


@dataclass
class EnergyVAD:
    """Segment a live stream into utterances: speech starts above ``start_rms`` and ends
    after ``silence_ms`` below ``stop_rms``."""

    rate: int = 16000
    frame_ms: int = 30
    start_rms: float = 0.02
    stop_rms: float = 0.012
    silence_ms: int = 700
    min_speech_ms: int = 300
    max_speech_s: float = 15.0
    # Optional end-of-turn check (Smart Turn). At ``silence_ms`` it's asked whether the speaker
    # finished; if not, listening continues until ``max_hold_ms`` of silence.
    end_of_turn: Any = None
    max_hold_ms: int = 2500
    # Optional "is this a voice?" check per frame (Silero VAD, voice/turns.py): a clip starts only on a voice, and a
    # loud frame that isn't one (the song by the desk) counts as part of the pause that ends the turn (Dec 7).
    voice_check: Any = None
    # Audio kept from just before speech crossed ``start_rms``: a soft first word ("Hey Ba-" across the room on the speakerphone) starts under the line, and without it the utterance began mid-"Basil". 0 keeps none.
    pre_roll_ms: int = 0
    # Steady background (Spotify on the main speaker, a fan) lifts both lines with it: speech starts at ``floor_start``
    # times the room's own level and ends under ``floor_stop`` times it, the room's level being the quiet end (20th
    # percentile) of the last ``floor_ms`` before speech. Music at 0.03 never fell under the fixed 0.012, so
    # every clip ran to the cap and an answer took 20 s. 0 keeps the fixed lines only.
    floor_start: float = 1.8
    floor_stop: float = 1.25
    floor_ms: int = 2000
    _recent: list[float] = field(default_factory=list)
    _stop_line: float = 0.0

    def floor(self) -> float:
        """The room's own level: the quiet end of the last couple of seconds outside speech."""
        return float(np.percentile(self._recent, 20)) if self._recent else 0.0

    def lines(self) -> tuple[float, float]:
        """Where speech starts and where it ends right now, given the room's level."""
        f = self.floor() if self.floor_start > 0 else 0.0
        return max(self.start_rms, f * self.floor_start), max(self.stop_rms, f * self.floor_stop)
    _pre: list[np.ndarray] = field(default_factory=list)
    _rest: np.ndarray = field(default_factory=lambda: np.zeros(0, dtype=np.float32))  # less than a frame: next call's
    _buffer: list[np.ndarray] = field(default_factory=list)
    _asked_at: int = 0
    _speaking: bool = False
    _silence: int = 0
    _speech_ms: int = 0

    @property
    def frame_len(self) -> int:
        return int(self.rate * self.frame_ms / 1000)

    def feed(self, chunk: np.ndarray) -> list[np.ndarray]:
        """Feed audio; returns any utterances that just finished."""
        done: list[np.ndarray] = []
        chunk = np.asarray(chunk, dtype=np.float32).reshape(-1)
        # every frame counted as frame_ms must be that long: a 100 ms mic block used to count as 120 (a 10 ms tail
        # counted as 30), so a long sentence was cut at 12.5 s instead of 15
        chunk = np.concatenate([self._rest, chunk])
        whole = len(chunk) - len(chunk) % self.frame_len
        self._rest = chunk[whole:].copy()
        for start in range(0, whole, self.frame_len):
            frame = chunk[start:start + self.frame_len]
            level = rms(frame)
            voice = True if self.voice_check is None else bool(self.voice_check(frame))  # every frame: it keeps state
            if not self._speaking:
                start_line, stop_line = self.lines()
                self._recent.append(level)
                if len(self._recent) * self.frame_ms > self.floor_ms:
                    self._recent.pop(0)
                if level >= start_line and voice:
                    self._speaking = True
                    self._stop_line = stop_line  # the room's level from before he spoke holds for the utterance
                    self._buffer = [*self._pre, frame]
                    self._pre = []
                    self._silence = 0
                    self._speech_ms = self.frame_ms
                elif self.pre_roll_ms > 0:
                    self._pre.append(frame)
                    if len(self._pre) * self.frame_ms > self.pre_roll_ms:
                        self._pre.pop(0)
                continue
            self._buffer.append(frame)
            self._speech_ms += self.frame_ms
            if self.floor_start > 0 and self._speech_ms > 2 * self.floor_ms:
                # this long without a pause is likelier the room (music that started mid-silence) than a question:
                # the end line follows what's being heard now, so the recording can still end
                self._recent.append(level)
                if len(self._recent) * self.frame_ms > self.floor_ms:
                    self._recent.pop(0)
                self._stop_line = max(self._stop_line, self.floor() * self.floor_stop)
            if level < (self._stop_line or self.stop_rms) or not voice:
                self._silence += self.frame_ms
            else:
                self._silence = 0
                self._asked_at = 0
            long = time.monotonic() < _LONG_TAKE_UNTIL
            finished = self._speech_ms >= (LONG_TAKE_MAX_S if long else self.max_speech_s) * 1000
            if long:
                finished = finished or self._silence >= LONG_TAKE_PAUSE_MS
            elif not finished and self._silence >= self.silence_ms:
                if self.end_of_turn is None or self._silence >= self.max_hold_ms:
                    finished = True
                elif self._asked_at == 0 or self._silence - self._asked_at >= 500:
                    self._asked_at = self._silence
                    finished = bool(self.end_of_turn(np.concatenate(self._buffer)))
            if finished:
                speech = np.concatenate(self._buffer)
                if self._speech_ms - self._silence >= self.min_speech_ms:
                    done.append(speech)
                self._speaking = False
                self._buffer = []
                self._asked_at = 0
        return done

    @property
    def speaking(self) -> bool:
        return self._speaking
