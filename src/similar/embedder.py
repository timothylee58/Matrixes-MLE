"""CPU-only embedding backends. No paid services or unstable Python hash()."""

import hashlib
import math
import re
from typing import Protocol

DIMENSIONS = 384


class Embedder(Protocol):
    model_id: str

    def embed(self, text: str) -> list[float] | None: ...


def validate(vector):
    if vector is None:
        return None
    if len(vector) != DIMENSIONS or not all(math.isfinite(x) for x in vector):
        raise ValueError("invalid embedding dimensions or values")
    norm = math.sqrt(sum(x * x for x in vector))
    return [float(x / norm) for x in vector] if norm else None


class HashEmbedder:
    model_id = "hash-blake2b-word-v1:384"

    def embed(self, text):
        values = [0.0] * DIMENSIONS
        for token in re.findall(r"\w+", text.casefold()):
            digest = hashlib.blake2b(token.encode(), digest_size=8).digest()
            index = int.from_bytes(digest[:4], "big") % DIMENSIONS
            values[index] += 1 if digest[4] % 2 else -1
        return validate(values)


class FastEmbedder:
    model_id = "BAAI/bge-small-en-v1.5:384"

    def __init__(self):
        from fastembed import TextEmbedding

        self.model = TextEmbedding(model_name="BAAI/bge-small-en-v1.5")

    def embed(self, text):
        if not text.strip():
            return None
        return validate(next(iter(self.model.embed([text]))).tolist())


def create_embedder(backend):
    if backend == "hash":
        return HashEmbedder()
    if backend == "fastembed":
        return FastEmbedder()
    raise ValueError("EMBEDDING_BACKEND must be hash or fastembed")
