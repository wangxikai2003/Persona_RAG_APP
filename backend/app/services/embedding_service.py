from __future__ import annotations

import hashlib
from typing import Any, List

import httpx

from app.core.settings import settings


class EmbeddingService:
    """Embedding service with DeepInfra-first strategy.

    - If DeepInfra config is available, call remote embedding endpoint.
    - Otherwise fallback to deterministic local vectors (for development/tests).
    """

    def __init__(self) -> None:
        self.api_key = settings.deepinfra_api_key
        self.base_url = settings.deepinfra_embedding_base_url
        self.model = settings.deepinfra_embedding_model

    def embed_texts(self, texts: List[str]) -> List[List[float]]:
        if self._remote_available():
            try:
                return self._remote_embed(texts)
            except Exception:
                return [self._local_embed(text) for text in texts]
        return [self._local_embed(text) for text in texts]

    def _remote_available(self) -> bool:
        return bool(self.api_key and self.base_url and self.model)

    def _remote_embed(self, texts: List[str]) -> List[List[float]]:
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.api_key}",
        }
        payload: dict[str, Any] = {"model": self.model, "input": texts}
        with httpx.Client(timeout=60.0) as client:
            response = client.post(self.base_url, headers=headers, json=payload)
            response.raise_for_status()
            result = response.json()
        data = sorted(result["data"], key=lambda x: x.get("index", 0))
        return [item["embedding"] for item in data]

    def _local_embed(self, text: str) -> List[float]:
        digest = hashlib.sha256(text.encode("utf-8")).digest()
        # 16-d deterministic vector in [0,1].
        return [digest[i] / 255.0 for i in range(16)]
