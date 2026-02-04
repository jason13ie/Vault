"""Configuration management for Vault."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

DEFAULT_CONFIG_PATH = Path.home() / ".vault" / "config.json"


class LLMConfig(BaseModel):
    """Configuration for the LLM provider."""

    provider: str = "openai"  # "openai", "anthropic", "ollama"
    model: str = "gpt-4o-mini"
    api_key: str | None = None
    base_url: str | None = None
    temperature: float = 0.7
    max_tokens: int = 2048


class EmbeddingConfig(BaseModel):
    """Configuration for the embedding provider."""

    provider: str = "openai"  # "openai", "ollama", "dummy"
    model: str = "text-embedding-3-small"
    api_key: str | None = None
    base_url: str | None = None


class MemoryConfig(BaseModel):
    """Configuration for memory behavior."""

    db_path: str = str(Path.home() / ".vault" / "memory.db")
    auto_memorize: bool = True  # Automatically extract memories from conversations
    max_context_memories: int = 10  # Max memories to inject into context
    importance_threshold: float = 0.3  # Min importance to keep in long-term memory


class VaultConfig(BaseModel):
    """Top-level Vault configuration."""

    llm: LLMConfig = Field(default_factory=LLMConfig)
    embedding: EmbeddingConfig = Field(default_factory=EmbeddingConfig)
    memory: MemoryConfig = Field(default_factory=MemoryConfig)
    user_name: str = "User"
    assistant_name: str = "Vault"
    system_prompt_extra: str = ""

    @classmethod
    def load(cls, path: Path | str | None = None) -> VaultConfig:
        """Load config from file, creating defaults if needed."""
        config_path = Path(path) if path else DEFAULT_CONFIG_PATH
        if config_path.exists():
            data = json.loads(config_path.read_text())
            return cls.model_validate(data)
        config = cls()
        config.save(config_path)
        return config

    def save(self, path: Path | str | None = None) -> None:
        """Save config to file."""
        config_path = Path(path) if path else DEFAULT_CONFIG_PATH
        config_path.parent.mkdir(parents=True, exist_ok=True)
        config_path.write_text(self.model_dump_json(indent=2))

    def update(self, **kwargs: Any) -> None:
        """Update config fields."""
        for key, value in kwargs.items():
            if hasattr(self, key):
                setattr(self, key, value)
