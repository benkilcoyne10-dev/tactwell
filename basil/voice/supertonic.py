"""The Supertonic voice (version 1, English), run on this PC with onnxruntime.

The model is Supertone's, under the BigScience Open RAIL-M license, which has use restrictions. Tactwell doesn't ship
it: ``python -m basil voice-download`` shows the terms and, on a yes, fetches the files from Supertone's own page on
Hugging Face. Every file is checked against the SHA-256 recorded here. The inference steps follow Supertone's MIT
sample code.
"""
from __future__ import annotations

import asyncio
import hashlib
import io
import json
import logging
import math
import re
import threading
import unicodedata
import urllib.request
import wave
from pathlib import Path
from typing import Any, Callable

log = logging.getLogger("basil.voice.supertonic")

REVISION = "b6856d033f622c63ea29441795be266a1133e227"
SOURCE = "https://huggingface.co/Supertone/supertonic"
BIG = {  # file -> (bytes, SHA-256) at REVISION
    "LICENSE": (15007, "0d944a9110fed9a9602d60e0423a272903e7bd21ab060490774efc77c2275e9f"),
    "onnx/duration_predictor.onnx": (1500789, "b861580c56a0cba2a2b82aa697ecb3c5a163c3240c60a0ddfac369d21d054092"),
    "onnx/text_encoder.onnx": (27348373, "ba0c8ea74aeb5df00d21a89b8d47c71317f47120232e3deef95024dba37dbd88"),
    "onnx/tts.json": (8645, "4dac5f986698a3ace9a97ea2545d43f6c8ba120d25e005f8c905128281be9b6d"),
    "onnx/unicode_indexer.json": (262134, "0c3800ba4fb1fc760c9070eb43a0ad5a68279ec165742591a68ea3edca452978"),
    "onnx/vector_estimator.onnx": (132471364, "b3f82ecd2e9decc4e2236048b03628a1c1d5f14a792ba274a59b7325107aa6a6"),
    "onnx/vocoder.onnx": (101405066, "19bd51f47a186069c752403518a40f7ea4c647455056d2511f7249691ecddf7c"),
}
STYLES = {  # the ten built-in voices
    "F1": (420622, "1450bcad84a2790eaf73f85e763dd5bae7c399f55d692c4835cf4f7686b5a10f"),
    "F2": (420905, "47c8d44445ef8ac8aae8ef5806feca21903483cbd4f1232e405184a40520a549"),
    "F3": (420019, "93d17bf5e967d11b9119877bab9e3c6a43350f9146a8db265abba102f29cdb36"),
    "F4": (420646, "325d8da46877089a67b7dfe1e59d04133d1f883754670af6b612a64b5ea697f2"),
    "F5": (420080, "72fd8e30dc65d2ad18a4bfdc48c925b5635219c1cb09a93096a81707bd2f695e"),
    "M1": (421053, "273c9ba6582d2e00383d8fbe2f5d660d86e8fba849c91ff695384d1a6e2e02f1"),
    "M2": (421027, "26898a9ec3de1b5bf8cc3f6cbf41930543ca0403f2201e12aad849691ff315dd"),
    "M3": (420483, "208b4f6d66ce68a1067602aa7e71b20d98d74a981ba14bdaa5df4df2c40e4068"),
    "M4": (420577, "733eec0e79cfd8e506368cdad0e863cf581d172caa31b9d412be613fd8649120"),
    "M5": (420456, "f0c80d2f423f8a916cf3a92ee4356d63622265a9ab34ea79994eb7f751d2d245"),
}
FILES = {**BIG, **{f"voice_styles/{name}.json": row for name, row in STYLES.items()}}
SIZE = sum(size for size, _ in FILES.values())
TERMS = f"""The Supertonic voice is made by Supertone and is not part of Tactwell.
License: BigScience Open RAIL-M. It is free, including commercial use, but it forbids some uses (Attachment A of the
license: among others, breaking the law, harming people, impersonating someone without consent, and passing off
machine speech as human where that deceives). If you pass the model on, those restrictions go with it.
Read it: {SOURCE}/blob/{REVISION}/LICENSE
Download: {SIZE / 1e6:.0f} MB from {SOURCE}, saved on this PC. It also needs: pip install onnxruntime"""
STEPS = 5  # denoising steps, as in Supertone's example
MAX_CHARS = 300
PUNCT = {"–": "-", "‑": "-", "—": "-", "_": " ", "“": '"', "”": '"', "‘": "'", "’": "'",
         "´": "'", "`": "'", "[": " ", "]": " ", "|": " ", "/": " ", "#": " ", "→": " ", "←": " "}


def ready(folder: str | Path) -> bool:
    """Every file there at its full size (the hash was checked when it arrived) and onnxruntime installed."""
    import importlib.util

    root = Path(folder)
    try:
        complete = all((root / name).stat().st_size == size for name, (size, _) in FILES.items())
    except OSError:
        return False
    return complete and importlib.util.find_spec("onnxruntime") is not None


def download(folder: str | Path, *, opener: Callable[..., Any] = urllib.request.urlopen,
             progress: Callable[[str], None] = lambda name: None) -> None:
    """Fetch what is missing. A file is kept only when its size and SHA-256 match."""
    root = Path(folder)
    for name, (size, digest) in FILES.items():
        target = root / name
        if target.is_file() and target.stat().st_size == size:
            continue
        progress(name)
        target.parent.mkdir(parents=True, exist_ok=True)
        part = target.with_name(target.name + ".part")
        seen, got = hashlib.sha256(), 0
        try:
            request = urllib.request.Request(f"{SOURCE}/resolve/{REVISION}/{name}", headers={"User-Agent": "tactwell"})
            with opener(request, timeout=300) as reply, part.open("wb") as out:
                while chunk := reply.read(1 << 20):
                    got += len(chunk)
                    if got > size:
                        break
                    seen.update(chunk)
                    out.write(chunk)
            if got != size or seen.hexdigest() != digest:
                raise RuntimeError(f"{name} didn't arrive as expected, so it was thrown away")
            part.replace(target)
        finally:
            part.unlink(missing_ok=True)


def tidy(text: str) -> str:
    text = unicodedata.normalize("NFKD", text)
    for old, new in PUNCT.items():
        text = text.replace(old, new)
    text = text.replace("@", " at ").replace("e.g.,", "for example, ").replace("i.e.,", "that is, ")
    text = re.sub(r" ([,.!?;:'])", r"\1", re.sub(r"\s+", " ", text)).strip()
    if text and not re.search(r"[.!?;:,'\")}\]…]$", text):
        text += "."
    return text


def chunks(text: str, limit: int = MAX_CHARS) -> list[str]:
    """Sentences packed up to ``limit``; one longer than that is cut at a space."""
    out: list[str] = []
    for sentence in re.split(r"(?<=[.!?])\s+", text.strip()):
        while len(sentence) > limit:
            cut = sentence.rfind(" ", 0, limit)
            cut = cut if cut > 0 else limit
            out.append(sentence[:cut])
            sentence = sentence[cut:].strip()
        if not sentence:
            continue
        if out and len(out[-1]) + 1 + len(sentence) <= limit:
            out[-1] += " " + sentence
        else:
            out.append(sentence)
    return out


class SupertonicTTS:
    name = "supertonic"

    def __init__(self, folder: str | Path, voice: str = "M1", speed: float = 1.0) -> None:
        self.folder = Path(folder)
        self.voice = voice if voice in STYLES else "M1"
        self.speed = speed
        self._loaded: dict[str, Any] | None = None
        self._lock = threading.Lock()

    def _load(self) -> dict[str, Any]:
        if self._loaded is None:
            import numpy as np
            import onnxruntime as ort  # type: ignore[import-not-found]

            onnx = self.folder / "onnx"
            config = json.loads((onnx / "tts.json").read_text(encoding="utf-8"))
            style = json.loads((self.folder / "voice_styles" / f"{self.voice}.json").read_text(encoding="utf-8"))
            self._loaded = {
                "indexer": json.loads((onnx / "unicode_indexer.json").read_text(encoding="utf-8")),
                "rate": int(config["ae"]["sample_rate"]),
                "chunk": int(config["ae"]["base_chunk_size"]) * int(config["ttl"]["chunk_compress_factor"]),
                "channels": int(config["ttl"]["latent_dim"]) * int(config["ttl"]["chunk_compress_factor"]),
                **{key: np.asarray(style[key]["data"], dtype=np.float32).reshape(style[key]["dims"])
                   for key in ("style_ttl", "style_dp")},
                **{name: ort.InferenceSession(str(onnx / f"{name}.onnx"), providers=["CPUExecutionProvider"])
                   for name in ("duration_predictor", "text_encoder", "vector_estimator", "vocoder")},
            }
        return self._loaded

    def _speak(self, model: dict[str, Any], text: str) -> Any:
        """One chunk to samples in -1..1."""
        import numpy as np

        table = model["indexer"]
        ids = [i for c in text if ord(c) < len(table) and (i := table[ord(c)]) >= 0]
        if not ids:
            return np.zeros(0, dtype=np.float32)
        text_ids = np.array([ids], dtype=np.int64)
        mask = np.ones((1, 1, len(ids)), dtype=np.float32)
        seconds = model["duration_predictor"].run(
            None, {"text_ids": text_ids, "style_dp": model["style_dp"], "text_mask": mask})[0]
        samples = int(float(seconds[0]) / (1.05 * max(0.5, self.speed)) * model["rate"])
        length = max(1, math.ceil(samples / model["chunk"]))
        encoded = model["text_encoder"].run(
            None, {"text_ids": text_ids, "style_ttl": model["style_ttl"], "text_mask": mask})[0]
        latent = np.random.randn(1, model["channels"], length).astype(np.float32)
        latent_mask = np.ones((1, 1, length), dtype=np.float32)
        for step in range(STEPS):
            latent = model["vector_estimator"].run(None, {
                "noisy_latent": latent, "text_emb": encoded, "style_ttl": model["style_ttl"], "text_mask": mask,
                "latent_mask": latent_mask, "current_step": np.array([step], dtype=np.float32),
                "total_step": np.array([STEPS], dtype=np.float32)})[0]
        return model["vocoder"].run(None, {"latent": latent})[0].reshape(-1)[:samples]

    def _synth(self, text: str) -> bytes:
        import numpy as np

        with self._lock:
            model = self._load()
            pause = np.zeros(int(0.3 * model["rate"]), dtype=np.float32)
            parts: list[Any] = []
            for piece in chunks(tidy(text)):
                parts += [pause, self._speak(model, tidy(piece))] if parts else [self._speak(model, tidy(piece))]
        sound = np.concatenate(parts) if parts else pause
        pcm = (np.clip(sound, -1.0, 1.0) * 32767).astype(np.int16)
        buf = io.BytesIO()
        with wave.open(buf, "wb") as wav:
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(model["rate"])
            wav.writeframes(pcm.tobytes())
        return buf.getvalue()

    async def synthesize(self, text: str) -> tuple[bytes, str]:
        return await asyncio.to_thread(self._synth, text), "audio/wav"
