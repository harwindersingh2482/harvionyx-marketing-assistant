"""Text embeddings and similarity search over SQLite-stored vectors.

Default: a deterministic feature-hashing embedder (offline, zero downloads). Set
EMBEDDINGS_PROVIDER=fastembed (and `pip install fastembed`) for semantic embeddings.
Vectors are stored as float32 BLOBs; brute-force cosine search is fast for tens of
thousands of rows, which is far beyond a single brand's content history.
"""

from __future__ import annotations

import hashlib
import logging
import re
from functools import lru_cache

import numpy as np

from app.config import get_settings

DIM = 384
_TOKEN = re.compile(r"[a-z0-9]+")
_STOP = {
    "the", "a", "an", "and", "or", "of", "to", "in", "on", "for", "with", "is", "are", "how",
    "what", "why", "your", "you", "this", "that", "it", "be", "from", "at", "by", "as", "we",
    "our", "can", "will", "about", "into", "new", "vs",
}


def _tokens(text: str) -> list[str]:
    words = [w for w in _TOKEN.findall((text or "").lower()) if w not in _STOP and len(w) > 1]
    stems = [w[:-1] if w.endswith("s") and len(w) > 3 else w for w in words]
    return stems + [f"{a}_{b}" for a, b in zip(stems, stems[1:], strict=False)]


class HashingEmbedder:
    name = "hashing"

    def embed(self, texts: list[str]) -> np.ndarray:
        out = np.zeros((len(texts), DIM), dtype=np.float32)
        for row, text in enumerate(texts):
            for tok in _tokens(text):
                h = int.from_bytes(hashlib.blake2b(tok.encode(), digest_size=8).digest(), "little")
                weight = 0.6 if "_" in tok else 1.0
                out[row, h % DIM] += weight if (h >> 63) & 1 else -weight
        norms = np.linalg.norm(out, axis=1, keepdims=True)
        norms[norms == 0] = 1.0
        return out / norms


class FastEmbedEmbedder:  # pragma: no cover - optional heavy dependency
    name = "fastembed"

    def __init__(self) -> None:
        from fastembed import TextEmbedding

        self.model = TextEmbedding("BAAI/bge-small-en-v1.5")

    def embed(self, texts: list[str]) -> np.ndarray:
        vecs = np.array(list(self.model.embed(texts)), dtype=np.float32)
        norms = np.linalg.norm(vecs, axis=1, keepdims=True)
        norms[norms == 0] = 1.0
        return vecs / norms


@lru_cache
def get_embedder():
    if get_settings().embeddings_provider == "fastembed":
        try:
            return FastEmbedEmbedder()
        except Exception as exc:  # noqa: BLE001 - fall back to offline embedder
            logging.getLogger(__name__).warning("fastembed unavailable, using hashing embedder: %s", exc)
    return HashingEmbedder()


def embed_text(text: str) -> bytes:
    return get_embedder().embed([text])[0].astype(np.float32).tobytes()


def to_vector(blob: bytes | None) -> np.ndarray | None:
    if not blob:
        return None
    return np.frombuffer(blob, dtype=np.float32)


def cosine(a: bytes | None, b: bytes | None) -> float:
    va, vb = to_vector(a), to_vector(b)
    if va is None or vb is None or va.shape != vb.shape:
        return 0.0
    return float(np.dot(va, vb))


def most_similar(
    query: bytes, candidates: list[tuple[int, bytes | None]], threshold: float, top_k: int = 10
) -> list[tuple[int, float]]:
    """Return [(id, similarity)] above threshold, best first."""
    q = to_vector(query)
    rows = [(cid, to_vector(blob)) for cid, blob in candidates]
    rows = [(cid, v) for cid, v in rows if v is not None and q is not None and v.shape == q.shape]
    if not rows or q is None:
        return []
    matrix = np.stack([v for _, v in rows])
    sims = matrix @ q
    order = np.argsort(-sims)
    result = [(rows[i][0], float(sims[i])) for i in order if sims[i] >= threshold]
    return result[:top_k]
