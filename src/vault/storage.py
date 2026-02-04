"""SQLite-based persistent memory storage for Vault."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Sequence

from vault.models import Memory, MemoryType, SearchResult

DEFAULT_DB_PATH = Path.home() / ".vault" / "memory.db"

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS memories (
    id TEXT PRIMARY KEY,
    memory_type TEXT NOT NULL,
    content TEXT NOT NULL,
    summary TEXT,
    tags TEXT NOT NULL DEFAULT '[]',
    metadata TEXT NOT NULL DEFAULT '{}',
    embedding BLOB,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    access_count INTEGER NOT NULL DEFAULT 0,
    importance REAL NOT NULL DEFAULT 0.5
);

CREATE INDEX IF NOT EXISTS idx_memories_type ON memories(memory_type);
CREATE INDEX IF NOT EXISTS idx_memories_created ON memories(created_at);
CREATE INDEX IF NOT EXISTS idx_memories_importance ON memories(importance DESC);
CREATE INDEX IF NOT EXISTS idx_memories_updated ON memories(updated_at DESC);

CREATE VIRTUAL TABLE IF NOT EXISTS memories_fts USING fts5(
    id UNINDEXED,
    content,
    summary,
    tags
);

CREATE TABLE IF NOT EXISTS conversations (
    id TEXT PRIMARY KEY,
    messages TEXT NOT NULL DEFAULT '[]',
    summary TEXT,
    started_at TEXT NOT NULL,
    ended_at TEXT
);

CREATE TABLE IF NOT EXISTS schema_version (
    version INTEGER PRIMARY KEY
);
"""

CURRENT_SCHEMA_VERSION = 1


class MemoryStore:
    """SQLite-backed memory storage with full-text search."""

    def __init__(self, db_path: Path | str | None = None) -> None:
        self.db_path = Path(db_path) if db_path else DEFAULT_DB_PATH
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn: sqlite3.Connection | None = None
        self._init_db()

    @property
    def conn(self) -> sqlite3.Connection:
        if self._conn is None:
            self._conn = sqlite3.connect(str(self.db_path))
            self._conn.row_factory = sqlite3.Row
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA foreign_keys=ON")
        return self._conn

    def _init_db(self) -> None:
        """Initialize database schema."""
        cursor = self.conn.cursor()
        cursor.executescript(SCHEMA_SQL)

        # Check/set schema version
        cursor.execute("SELECT version FROM schema_version LIMIT 1")
        row = cursor.fetchone()
        if row is None:
            cursor.execute(
                "INSERT INTO schema_version (version) VALUES (?)",
                (CURRENT_SCHEMA_VERSION,),
            )
        self.conn.commit()

    def save(self, memory: Memory) -> Memory:
        """Save a memory to the store. Upserts if id already exists."""
        memory.updated_at = datetime.now(timezone.utc)

        embedding_blob = None
        if memory.embedding:
            embedding_blob = json.dumps(memory.embedding).encode()

        self.conn.execute(
            """
            INSERT INTO memories (id, memory_type, content, summary, tags, metadata,
                                  embedding, created_at, updated_at, access_count, importance)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                content=excluded.content,
                summary=excluded.summary,
                tags=excluded.tags,
                metadata=excluded.metadata,
                embedding=excluded.embedding,
                updated_at=excluded.updated_at,
                access_count=excluded.access_count,
                importance=excluded.importance
            """,
            (
                memory.id,
                memory.memory_type.value,
                memory.content,
                memory.summary,
                json.dumps(memory.tags),
                json.dumps(memory.metadata),
                embedding_blob,
                memory.created_at.isoformat(),
                memory.updated_at.isoformat(),
                memory.access_count,
                memory.importance,
            ),
        )

        # Update FTS index
        self.conn.execute("DELETE FROM memories_fts WHERE id = ?", (memory.id,))
        self.conn.execute(
            "INSERT INTO memories_fts (id, content, summary, tags) VALUES (?, ?, ?, ?)",
            (memory.id, memory.content, memory.summary or "", " ".join(memory.tags)),
        )

        self.conn.commit()
        return memory

    def get(self, memory_id: str) -> Memory | None:
        """Retrieve a memory by ID."""
        cursor = self.conn.execute("SELECT * FROM memories WHERE id = ?", (memory_id,))
        row = cursor.fetchone()
        if row is None:
            return None
        return self._row_to_memory(row)

    def delete(self, memory_id: str) -> bool:
        """Delete a memory by ID. Returns True if deleted."""
        cursor = self.conn.execute("DELETE FROM memories WHERE id = ?", (memory_id,))
        self.conn.execute("DELETE FROM memories_fts WHERE id = ?", (memory_id,))
        self.conn.commit()
        return cursor.rowcount > 0

    def list_memories(
        self,
        memory_type: MemoryType | None = None,
        limit: int = 50,
        offset: int = 0,
        order_by: str = "updated_at DESC",
    ) -> list[Memory]:
        """List memories with optional type filter."""
        allowed_orders = {
            "updated_at DESC",
            "created_at DESC",
            "importance DESC",
            "access_count DESC",
            "created_at ASC",
        }
        if order_by not in allowed_orders:
            order_by = "updated_at DESC"

        query = f"SELECT * FROM memories"
        params: list = []

        if memory_type:
            query += " WHERE memory_type = ?"
            params.append(memory_type.value)

        query += f" ORDER BY {order_by} LIMIT ? OFFSET ?"
        params.extend([limit, offset])

        cursor = self.conn.execute(query, params)
        return [self._row_to_memory(row) for row in cursor.fetchall()]

    def text_search(self, query: str, limit: int = 20) -> list[SearchResult]:
        """Full-text search across memories."""
        # Escape FTS5 special characters
        safe_query = query.replace('"', '""')
        fts_query = f'"{safe_query}"'

        cursor = self.conn.execute(
            """
            SELECT m.*, rank
            FROM memories_fts fts
            JOIN memories m ON fts.id = m.id
            WHERE memories_fts MATCH ?
            ORDER BY rank
            LIMIT ?
            """,
            (fts_query, limit),
        )

        results = []
        for row in cursor.fetchall():
            memory = self._row_to_memory(row)
            # FTS5 rank is negative (lower = better match), normalize to 0-1
            raw_rank = abs(row["rank"])
            score = 1.0 / (1.0 + raw_rank)
            results.append(
                SearchResult(memory=memory, score=score, match_reason="text match")
            )
        return results

    def semantic_search(
        self, query_embedding: list[float], limit: int = 10, threshold: float = 0.3
    ) -> list[SearchResult]:
        """Search memories by embedding similarity (cosine similarity)."""
        cursor = self.conn.execute(
            "SELECT * FROM memories WHERE embedding IS NOT NULL"
        )

        results: list[SearchResult] = []
        for row in cursor.fetchall():
            memory = self._row_to_memory(row)
            if memory.embedding is None:
                continue
            score = _cosine_similarity(query_embedding, memory.embedding)
            if score >= threshold:
                results.append(
                    SearchResult(
                        memory=memory, score=score, match_reason="semantic similarity"
                    )
                )

        results.sort(key=lambda r: r.score, reverse=True)
        return results[:limit]

    def hybrid_search(
        self,
        query: str,
        query_embedding: list[float] | None = None,
        limit: int = 10,
        text_weight: float = 0.4,
        semantic_weight: float = 0.6,
    ) -> list[SearchResult]:
        """Combined text + semantic search with score fusion."""
        text_results = self.text_search(query, limit=limit * 2)

        # Build score map: memory_id -> (text_score, semantic_score, memory)
        score_map: dict[str, dict] = {}
        for r in text_results:
            score_map[r.memory.id] = {
                "text": r.score,
                "semantic": 0.0,
                "memory": r.memory,
            }

        if query_embedding:
            sem_results = self.semantic_search(
                query_embedding, limit=limit * 2, threshold=0.2
            )
            for r in sem_results:
                if r.memory.id in score_map:
                    score_map[r.memory.id]["semantic"] = r.score
                else:
                    score_map[r.memory.id] = {
                        "text": 0.0,
                        "semantic": r.score,
                        "memory": r.memory,
                    }

        results = []
        for mid, scores in score_map.items():
            combined = (
                scores["text"] * text_weight + scores["semantic"] * semantic_weight
            )
            reasons = []
            if scores["text"] > 0:
                reasons.append("text match")
            if scores["semantic"] > 0:
                reasons.append("semantic similarity")
            results.append(
                SearchResult(
                    memory=scores["memory"],
                    score=combined,
                    match_reason=" + ".join(reasons),
                )
            )

        results.sort(key=lambda r: r.score, reverse=True)
        return results[:limit]

    def count(self, memory_type: MemoryType | None = None) -> int:
        """Count memories, optionally filtered by type."""
        if memory_type:
            cursor = self.conn.execute(
                "SELECT COUNT(*) FROM memories WHERE memory_type = ?",
                (memory_type.value,),
            )
        else:
            cursor = self.conn.execute("SELECT COUNT(*) FROM memories")
        return cursor.fetchone()[0]

    def tag_search(self, tags: Sequence[str], limit: int = 20) -> list[Memory]:
        """Find memories that have any of the specified tags."""
        results = []
        for row in self.conn.execute("SELECT * FROM memories ORDER BY updated_at DESC"):
            memory = self._row_to_memory(row)
            if any(tag in memory.tags for tag in tags):
                results.append(memory)
                if len(results) >= limit:
                    break
        return results

    def close(self) -> None:
        """Close the database connection."""
        if self._conn:
            self._conn.close()
            self._conn = None

    def _row_to_memory(self, row: sqlite3.Row) -> Memory:
        """Convert a database row to a Memory object."""
        embedding = None
        if row["embedding"]:
            embedding = json.loads(row["embedding"])

        return Memory(
            id=row["id"],
            memory_type=MemoryType(row["memory_type"]),
            content=row["content"],
            summary=row["summary"],
            tags=json.loads(row["tags"]),
            metadata=json.loads(row["metadata"]),
            embedding=embedding,
            created_at=datetime.fromisoformat(row["created_at"]),
            updated_at=datetime.fromisoformat(row["updated_at"]),
            access_count=row["access_count"],
            importance=row["importance"],
        )


def _cosine_similarity(a: list[float], b: list[float]) -> float:
    """Compute cosine similarity between two vectors."""
    if len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    norm_a = sum(x * x for x in a) ** 0.5
    norm_b = sum(x * x for x in b) ** 0.5
    if norm_a == 0 or norm_b == 0:
        return 0.0
    return dot / (norm_a * norm_b)
