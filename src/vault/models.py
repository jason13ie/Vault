"""Core data models for Vault memory system."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class MemoryType(str, Enum):
    """Types of memories that Vault can store."""

    FACT = "fact"  # Discrete facts about the user or world ("I live in NYC")
    NOTE = "note"  # Longer-form notes or documents
    PREFERENCE = "preference"  # User preferences ("I prefer dark mode")
    CONVERSATION = "conversation"  # Conversation summaries
    TODO = "todo"  # Tasks and reminders
    ENTITY = "entity"  # People, places, projects the user mentions


class Memory(BaseModel):
    """A single memory unit stored in Vault."""

    id: str = Field(default_factory=lambda: uuid.uuid4().hex[:12])
    memory_type: MemoryType
    content: str
    summary: str | None = None
    tags: list[str] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)
    embedding: list[float] | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    access_count: int = 0
    importance: float = 0.5  # 0.0 to 1.0, used for memory prioritization

    def touch(self) -> None:
        """Update access time and count."""
        self.access_count += 1
        self.updated_at = datetime.now(timezone.utc)


class ConversationMessage(BaseModel):
    """A single message in a conversation."""

    role: str  # "user", "assistant", "system"
    content: str
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class Conversation(BaseModel):
    """A conversation session with the assistant."""

    id: str = Field(default_factory=lambda: uuid.uuid4().hex[:12])
    messages: list[ConversationMessage] = Field(default_factory=list)
    summary: str | None = None
    started_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    ended_at: datetime | None = None


class SearchResult(BaseModel):
    """A memory search result with relevance score."""

    memory: Memory
    score: float  # 0.0 to 1.0 relevance score
    match_reason: str = ""
