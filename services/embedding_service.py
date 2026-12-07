# services/embedding_service.py
import hashlib
import logging
import math
import os
import re
from typing import List, Optional

import httpx

TOKEN_RE = re.compile(r"[a-z0-9_]{2,}")


class EmbeddingService:
    """Generate and compare L2-normalized text embeddings with offline deterministic fallback."""

    def __init__(
        self,
        embedding_api_url: Optional[str] = None,
        api_key: Optional[str] = None,
        embedding_dim: int = 256,
    ) -> None:
        if embedding_dim <= 0:
            raise ValueError("embedding_dim must be positive")
        self.embedding_api_url = embedding_api_url or os.getenv("EMBEDDING_API_URL")
        self.api_key = api_key or os.getenv("EMBEDDING_API_KEY")
        self.embedding_dim = embedding_dim
        self.use_local_model = not bool(self.embedding_api_url)

    def _hash_embed(self, text: str) -> List[float]:
        vec = [0.0] * self.embedding_dim
        lowered = text.lower()
        tokens = TOKEN_RE.findall(lowered)
        features = list(tokens)
        compact = re.sub(r"\s+", " ", lowered).strip()
        if len(compact) >= 3:
            features.extend(compact[i : i + 3] for i in range(min(len(compact) - 2, 4096)))
        if not features:
            features = [lowered[:64]]
        for feat in features:
            digest = hashlib.blake2b(feat.encode("utf-8"), digest_size=8).digest()
            idx = int.from_bytes(digest[:4], "little") % self.embedding_dim
            sign = 1.0 if (digest[4] & 1) == 0 else -1.0
            vec[idx] += sign
        norm = math.sqrt(sum(v * v for v in vec))
        if norm == 0.0:
            return vec
        return [v / norm for v in vec]

    async def get_embedding(self, text: str) -> List[float]:
        """Generate embedding vector for non-empty text."""
        if not text or not text.strip():
            raise ValueError("Cannot generate embedding for empty text")

        if self.use_local_model:
            return self._hash_embed(text)

        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        async with httpx.AsyncClient(timeout=15.0) as client:
            response = await client.post(
                str(self.embedding_api_url),
                json={"input": text, "model": "text-embedding-3-small"},
                headers=headers,
            )
            if response.status_code != 200:
                error_text = response.text
                logging.error("Embedding API error: %s", error_text)
                raise RuntimeError(
                    f"Embedding API returned {response.status_code}: {error_text}"
                )
            result = response.json()
            return [float(x) for x in result["data"][0]["embedding"]]

    def compute_similarity(
        self, embedding1: List[float], embedding2: List[float]
    ) -> float:
        """Compute cosine similarity in [0.0, 1.0] safely without zero-division."""
        if not embedding1 or not embedding2:
            return 0.0
        length = min(len(embedding1), len(embedding2))
        dot = sum(embedding1[i] * embedding2[i] for i in range(length))
        norm1 = math.sqrt(sum(embedding1[i] * embedding1[i] for i in range(length)))
        norm2 = math.sqrt(sum(embedding2[i] * embedding2[i] for i in range(length)))
        if norm1 == 0.0 or norm2 == 0.0:
            return 0.0
        similarity = dot / (norm1 * norm2)
        return float(max(0.0, min(1.0, similarity)))

    def find_relevant_excerpt(
        self, text: str, query: str, window_size: int = 200
    ) -> str:
        """Find the most relevant excerpt from text based on query similarity."""
        if not text:
            return ""
        if len(text) <= window_size or not query.strip():
            return text

        step = max(1, window_size // 2)
        chunks = [
            text[i : i + window_size]
            for i in range(0, len(text) - window_size + 1, step)
        ]
        if not chunks or chunks[-1] != text[-window_size:]:
            chunks.append(text[-window_size:])

        query_vec = self._hash_embed(query)
        best_chunk = chunks[0]
        best_score = -1.0
        for chunk in chunks:
            score = self.compute_similarity(query_vec, self._hash_embed(chunk))
            if score > best_score:
                best_score = score
                best_chunk = chunk
        return best_chunk
