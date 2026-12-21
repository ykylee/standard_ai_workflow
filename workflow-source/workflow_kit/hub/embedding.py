"""Optional OpenAI-compatible E5 embedding client for knowledge retrieval."""

from __future__ import annotations

import hashlib
import json
import math
import os
import urllib.error
import urllib.request
from collections import OrderedDict

_CACHE: OrderedDict[tuple[str, str, str], list[float]] = OrderedDict()
_CACHE_LIMIT = 4096


def configured() -> bool:
    return bool(os.environ.get("WORKFLOW_HUB_EMBEDDING_URL", "").strip())


def _embed(texts: list[str]) -> list[list[float]]:
    base = os.environ.get("WORKFLOW_HUB_EMBEDDING_URL", "").strip().rstrip("/")
    if not base or not texts:
        return []
    model = os.environ.get("WORKFLOW_HUB_EMBEDDING_MODEL", "exp-models/dragonkue-KoEn-E5-Tiny")
    request = urllib.request.Request(
        base + "/v1/embeddings",
        data=json.dumps({"model": model, "input": texts}).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=8) as response:
        payload = json.loads(response.read(8 * 1024 * 1024))
    if not isinstance(payload, dict):
        raise ValueError("invalid embedding response")
    rows = payload.get("data")
    if not isinstance(rows, list) or len(rows) != len(texts):
        raise ValueError("embedding response count mismatch")
    vectors: list[list[float]] = []
    if not all(isinstance(row, dict) for row in rows):
        raise ValueError("invalid embedding response item")
    ordered = sorted(rows, key=lambda item: item.get("index", -1))
    for index, row in enumerate(ordered):
        if row.get("index") != index:
            raise ValueError("invalid embedding response indices")
        vector = row.get("embedding")
        if not isinstance(vector, list) or len(vector) != 384 or index >= len(texts):
            raise ValueError("expected 384 dimensional E5-Tiny vectors")
        values = [float(value) for value in vector]
        if not all(math.isfinite(value) for value in values):
            raise ValueError("non-finite embedding value")
        norm = math.sqrt(sum(value * value for value in values))
        if norm == 0:
            raise ValueError("zero-length embedding")
        values = [value / norm for value in values]
        vectors.append(values)
    return vectors


def rank(query: str, documents: list[tuple[str, str]]) -> list[tuple[str, float]]:
    """Return cosine scores for (stable key, text) documents; failures are fail-open."""
    if not configured() or not documents:
        return []
    model = os.environ.get("WORKFLOW_HUB_EMBEDDING_MODEL", "exp-models/dragonkue-KoEn-E5-Tiny")
    base = os.environ["WORKFLOW_HUB_EMBEDDING_URL"].strip().rstrip("/")
    normalized_documents = [(key, text[:5000]) for key, text in documents]
    keys = [
        (base, model, hashlib.sha256(text.encode()).hexdigest()) for _, text in normalized_documents
    ]
    missing = [
        (cache_key, text)
        for (cache_key, (_, text)) in zip(keys, normalized_documents, strict=True)
        if cache_key not in _CACHE
    ]
    try:
        for offset in range(0, len(missing), 32):
            batch = missing[offset : offset + 32]
            vectors = _embed(["passage: " + text for _, text in batch])
            for cache_key, vector in zip((key for key, _ in batch), vectors, strict=True):
                _CACHE[cache_key] = vector
                _CACHE.move_to_end(cache_key)
        qvec = _embed(["query: " + query[:1500]])[0]
        result = []
        for (key, _), cache_key in zip(documents, keys, strict=True):
            vector = _CACHE[cache_key]
            score = sum(a * b for a, b in zip(qvec, vector, strict=True))
            result.append((key, score))
        while len(_CACHE) > _CACHE_LIMIT:
            _CACHE.popitem(last=False)
        return result
    except (OSError, ValueError, KeyError, TypeError, urllib.error.URLError, json.JSONDecodeError):
        return []
