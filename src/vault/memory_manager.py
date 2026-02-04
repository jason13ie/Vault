"""High-level memory management for Vault.

Handles automatic memory extraction, importance scoring, and context building.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone

from vault.config import VaultConfig
from vault.embeddings import DummyEmbeddings, EmbeddingProvider
from vault.llm import LLMProvider
from vault.models import Memory, MemoryType, SearchResult
from vault.storage import MemoryStore

EXTRACTION_PROMPT = """\
You are a memory extraction system. Analyze the conversation and extract important \
information worth remembering about the user. Focus on:

1. **Facts**: Personal details, life events, relationships (e.g., "User lives in NYC", "User has a dog named Max")
2. **Preferences**: Likes, dislikes, communication style (e.g., "User prefers Python over JavaScript")
3. **Entities**: People, projects, places mentioned (e.g., "Alice is User's manager at Acme Corp")
4. **Todos**: Tasks or commitments mentioned (e.g., "User needs to submit report by Friday")

For each memory, provide:
- type: one of "fact", "preference", "entity", "todo"
- content: the memory text (clear, standalone statement)
- importance: 0.0 to 1.0 (how important is this to remember?)
- tags: relevant keywords

Respond with a JSON array of memories. If there's nothing worth remembering, return [].

Example output:
[
  {{"type": "fact", "content": "User is a software engineer at Acme Corp", "importance": 0.7, "tags": ["work", "career"]}},
  {{"type": "preference", "content": "User prefers using Vim as their editor", "importance": 0.5, "tags": ["tools", "editor"]}}
]

Conversation to analyze:
{conversation}

Respond ONLY with the JSON array, no other text."""

IMPORTANCE_DECAY_FACTOR = 0.99  # Per-day importance decay


class MemoryManager:
    """Manages memory lifecycle: extraction, storage, retrieval, and context building."""

    def __init__(
        self,
        store: MemoryStore,
        llm: LLMProvider,
        embeddings: EmbeddingProvider | None = None,
        config: VaultConfig | None = None,
    ) -> None:
        self.store = store
        self.llm = llm
        self.embeddings = embeddings or DummyEmbeddings()
        self.config = config or VaultConfig()

    def remember(
        self,
        content: str,
        memory_type: MemoryType = MemoryType.FACT,
        tags: list[str] | None = None,
        importance: float = 0.5,
    ) -> Memory:
        """Manually store a memory."""
        embedding = self.embeddings.embed(content)

        memory = Memory(
            memory_type=memory_type,
            content=content,
            tags=tags or [],
            embedding=embedding,
            importance=importance,
        )
        return self.store.save(memory)

    def recall(
        self,
        query: str,
        limit: int | None = None,
        memory_type: MemoryType | None = None,
    ) -> list[SearchResult]:
        """Search memories using hybrid search."""
        limit = limit or self.config.memory.max_context_memories

        try:
            query_embedding = self.embeddings.embed(query)
        except Exception:
            query_embedding = None

        results = self.store.hybrid_search(
            query=query, query_embedding=query_embedding, limit=limit
        )

        # Filter by type if specified
        if memory_type:
            results = [r for r in results if r.memory.memory_type == memory_type]

        # Touch accessed memories
        for result in results:
            result.memory.touch()
            self.store.save(result.memory)

        return results

    def forget(self, memory_id: str) -> bool:
        """Delete a specific memory."""
        return self.store.delete(memory_id)

    def extract_memories(self, conversation_text: str) -> list[Memory]:
        """Use LLM to extract memories from a conversation."""
        if not self.config.memory.auto_memorize:
            return []

        prompt = EXTRACTION_PROMPT.format(conversation=conversation_text)
        response = self.llm.chat(
            [{"role": "user", "content": prompt}],
            temperature=0.1,
        )

        # Parse response
        try:
            # Strip markdown code fences if present
            text = response.strip()
            if text.startswith("```"):
                text = text.split("\n", 1)[1]
                if text.endswith("```"):
                    text = text[:-3]
                text = text.strip()
            memories_data = json.loads(text)
        except (json.JSONDecodeError, IndexError):
            return []

        extracted = []
        for item in memories_data:
            if not isinstance(item, dict) or "content" not in item:
                continue

            mem_type_str = item.get("type", "fact")
            try:
                mem_type = MemoryType(mem_type_str)
            except ValueError:
                mem_type = MemoryType.FACT

            importance = float(item.get("importance", 0.5))
            tags = item.get("tags", [])

            # Check for duplicates
            existing = self.store.text_search(item["content"], limit=3)
            is_duplicate = any(r.score > 0.8 for r in existing)
            if is_duplicate:
                continue

            memory = self.remember(
                content=item["content"],
                memory_type=mem_type,
                tags=tags if isinstance(tags, list) else [],
                importance=importance,
            )
            extracted.append(memory)

        return extracted

    def build_context(self, query: str) -> str:
        """Build a memory context string for injection into LLM prompts."""
        results = self.recall(query)

        if not results:
            return ""

        lines = ["## Relevant memories about the user:\n"]
        for i, result in enumerate(results, 1):
            mem = result.memory
            age = _format_age(mem.created_at)
            lines.append(
                f"{i}. [{mem.memory_type.value}] {mem.content} "
                f"(remembered {age}, relevance: {result.score:.0%})"
            )

        return "\n".join(lines)

    def get_stats(self) -> dict:
        """Get memory statistics."""
        stats = {"total": self.store.count()}
        for mem_type in MemoryType:
            stats[mem_type.value] = self.store.count(mem_type)
        return stats


def _format_age(dt: datetime) -> str:
    """Format a datetime as a human-readable age string."""
    now = datetime.now(timezone.utc)
    delta = now - dt
    days = delta.days
    if days == 0:
        hours = delta.seconds // 3600
        if hours == 0:
            minutes = delta.seconds // 60
            return f"{minutes}m ago" if minutes > 0 else "just now"
        return f"{hours}h ago"
    if days < 30:
        return f"{days}d ago"
    if days < 365:
        return f"{days // 30}mo ago"
    return f"{days // 365}y ago"
