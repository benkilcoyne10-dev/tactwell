"""Local text embeddings: no network, no model download.

The default ``HashingEmbedder`` uses signed feature hashing over word unigrams,
word bigrams and character trigrams, then L2-normalises. It is fast, deterministic
and good at "same words / similar words" recall. If ``sentence-transformers`` is
installed and ``BASIL_EMBEDDER=sentence-transformers`` is set, a neural model is used.
"""
from __future__ import annotations

import hashlib
import math
import os
import re
from typing import Protocol

import numpy as np

_WORD = re.compile(r"[a-z0-9']+")
_STOP = frozenset("a an the and or of to in on at for is are was were be it this that my me i you".split())


class Embedder(Protocol):
    dim: int

    def embed(self, text: str) -> np.ndarray: ...


def _stem(word: str) -> str:
    for suffix in ("ingly", "edly", "ing", "ed", "es", "ly", "s"):
        if len(word) > len(suffix) + 2 and word.endswith(suffix):
            return word[: -len(suffix)]
    return word


class HashingEmbedder:
    def __init__(self, dim: int = 512) -> None:
        self.dim = dim

    def _features(self, text: str) -> list[tuple[str, float]]:
        words = [_stem(w) for w in _WORD.findall(text.lower()) if w not in _STOP]
        feats: list[tuple[str, float]] = [(f"w:{w}", 1.0) for w in words]
        feats += [(f"b:{a}_{b}", 0.7) for a, b in zip(words, words[1:])]
        for w in words:
            padded = f"#{w}#"
            feats += [(f"c:{padded[i:i + 3]}", 0.25) for i in range(len(padded) - 2)]
        return feats

    def embed(self, text: str) -> np.ndarray:
        vec = np.zeros(self.dim, dtype=np.float32)
        for feat, weight in self._features(text):
            digest = hashlib.blake2b(feat.encode(), digest_size=8).digest()
            index = int.from_bytes(digest[:4], "little") % self.dim
            sign = 1.0 if digest[4] & 1 else -1.0
            vec[index] += sign * weight
        norm = float(np.linalg.norm(vec))
        return vec / norm if norm > 0 else vec


class SentenceTransformerEmbedder:
    def __init__(self, model: str = "all-MiniLM-L6-v2") -> None:
        from sentence_transformers import SentenceTransformer  # optional dependency

        self._model = SentenceTransformer(model)
        self.dim = int(self._model.get_sentence_embedding_dimension())

    def embed(self, text: str) -> np.ndarray:
        vec = np.asarray(self._model.encode(text, normalize_embeddings=True), dtype=np.float32)
        return vec


def default_embedder() -> Embedder:
    if os.environ.get("BASIL_EMBEDDER", "").lower() == "sentence-transformers":
        return SentenceTransformerEmbedder(os.environ.get("BASIL_EMBEDDER_MODEL", "all-MiniLM-L6-v2"))
    return HashingEmbedder()


def cosine(a: np.ndarray, b: np.ndarray) -> float:
    denom = float(np.linalg.norm(a) * np.linalg.norm(b))
    if denom == 0 or math.isnan(denom):
        return 0.0
    return float(np.dot(a, b) / denom)
