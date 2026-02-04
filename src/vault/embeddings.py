"""Embedding providers for semantic memory search."""

from __future__ import annotations

import hashlib
import json
from abc import ABC, abstractmethod
from pathlib import Path

DEFAULT_CACHE_DIR = Path.home() / ".vault" / "embedding_cache"


class EmbeddingProvider(ABC):
    """Base class for embedding providers."""

    @abstractmethod
    def embed(self, text: str) -> list[float]:
        """Generate an embedding vector for the given text."""

    @abstractmethod
    def embed_batch(self, texts: list[str]) -> list[list[float]]:
        """Generate embeddings for a batch of texts."""

    @property
    @abstractmethod
    def dimension(self) -> int:
        """Return the dimensionality of the embeddings."""


class OpenAIEmbeddings(EmbeddingProvider):
    """OpenAI text-embedding-3-small embeddings."""

    def __init__(
        self,
        api_key: str | None = None,
        model: str = "text-embedding-3-small",
        cache_dir: Path | None = None,
    ) -> None:
        try:
            import openai
        except ImportError:
            raise ImportError("Install openai: pip install 'vault-assistant[openai]'")

        self._client = openai.OpenAI(api_key=api_key)
        self._model = model
        self._cache_dir = cache_dir or DEFAULT_CACHE_DIR
        self._cache_dir.mkdir(parents=True, exist_ok=True)

    @property
    def dimension(self) -> int:
        return 1536

    def embed(self, text: str) -> list[float]:
        cached = self._cache_get(text)
        if cached is not None:
            return cached
        response = self._client.embeddings.create(input=[text], model=self._model)
        vector = response.data[0].embedding
        self._cache_set(text, vector)
        return vector

    def embed_batch(self, texts: list[str]) -> list[list[float]]:
        results: list[list[float] | None] = [None] * len(texts)
        uncached_indices = []
        uncached_texts = []

        for i, text in enumerate(texts):
            cached = self._cache_get(text)
            if cached is not None:
                results[i] = cached
            else:
                uncached_indices.append(i)
                uncached_texts.append(text)

        if uncached_texts:
            response = self._client.embeddings.create(
                input=uncached_texts, model=self._model
            )
            for j, item in enumerate(response.data):
                idx = uncached_indices[j]
                results[idx] = item.embedding
                self._cache_set(uncached_texts[j], item.embedding)

        return [r for r in results if r is not None]

    def _cache_key(self, text: str) -> str:
        return hashlib.sha256(f"{self._model}:{text}".encode()).hexdigest()

    def _cache_get(self, text: str) -> list[float] | None:
        path = self._cache_dir / f"{self._cache_key(text)}.json"
        if path.exists():
            return json.loads(path.read_text())
        return None

    def _cache_set(self, text: str, vector: list[float]) -> None:
        path = self._cache_dir / f"{self._cache_key(text)}.json"
        path.write_text(json.dumps(vector))


class OllamaEmbeddings(EmbeddingProvider):
    """Local embeddings via Ollama (nomic-embed-text, etc.)."""

    def __init__(
        self,
        model: str = "nomic-embed-text",
        base_url: str = "http://localhost:11434",
    ) -> None:
        self._model = model
        self._base_url = base_url.rstrip("/")

    @property
    def dimension(self) -> int:
        # nomic-embed-text default
        return 768

    def embed(self, text: str) -> list[float]:
        import httpx

        response = httpx.post(
            f"{self._base_url}/api/embeddings",
            json={"model": self._model, "prompt": text},
            timeout=30.0,
        )
        response.raise_for_status()
        return response.json()["embedding"]

    def embed_batch(self, texts: list[str]) -> list[list[float]]:
        return [self.embed(text) for text in texts]


class DummyEmbeddings(EmbeddingProvider):
    """Deterministic dummy embeddings for testing (no API calls)."""

    def __init__(self, dimension: int = 128) -> None:
        self._dimension = dimension

    @property
    def dimension(self) -> int:
        return self._dimension

    def embed(self, text: str) -> list[float]:
        # Generate a deterministic pseudo-embedding from text hash
        h = hashlib.sha256(text.encode()).digest()
        raw = [b / 255.0 for b in h]
        # Repeat to fill dimension
        vector = (raw * (self._dimension // len(raw) + 1))[: self._dimension]
        # Normalize
        norm = sum(x * x for x in vector) ** 0.5
        if norm > 0:
            vector = [x / norm for x in vector]
        return vector

    def embed_batch(self, texts: list[str]) -> list[list[float]]:
        return [self.embed(text) for text in texts]
