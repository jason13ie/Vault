"""Tests for Vault memory storage."""

import tempfile
from pathlib import Path

import pytest

from vault.models import Memory, MemoryType
from vault.storage import MemoryStore


@pytest.fixture
def store(tmp_path):
    """Create a temporary memory store."""
    db_path = tmp_path / "test_memory.db"
    s = MemoryStore(db_path=db_path)
    yield s
    s.close()


def test_save_and_get(store: MemoryStore):
    mem = Memory(memory_type=MemoryType.FACT, content="User lives in NYC")
    saved = store.save(mem)
    assert saved.id == mem.id

    retrieved = store.get(mem.id)
    assert retrieved is not None
    assert retrieved.content == "User lives in NYC"
    assert retrieved.memory_type == MemoryType.FACT


def test_save_with_embedding(store: MemoryStore):
    embedding = [0.1, 0.2, 0.3, 0.4, 0.5]
    mem = Memory(
        memory_type=MemoryType.FACT,
        content="test embedding",
        embedding=embedding,
    )
    store.save(mem)

    retrieved = store.get(mem.id)
    assert retrieved is not None
    assert retrieved.embedding is not None
    assert len(retrieved.embedding) == 5
    assert abs(retrieved.embedding[0] - 0.1) < 1e-6


def test_delete(store: MemoryStore):
    mem = Memory(memory_type=MemoryType.FACT, content="to delete")
    store.save(mem)
    assert store.get(mem.id) is not None

    result = store.delete(mem.id)
    assert result is True
    assert store.get(mem.id) is None

    # Delete non-existent
    result = store.delete("nonexistent")
    assert result is False


def test_list_memories(store: MemoryStore):
    for i in range(5):
        store.save(Memory(memory_type=MemoryType.FACT, content=f"fact {i}"))
    for i in range(3):
        store.save(Memory(memory_type=MemoryType.PREFERENCE, content=f"pref {i}"))

    all_mems = store.list_memories()
    assert len(all_mems) == 8

    facts = store.list_memories(memory_type=MemoryType.FACT)
    assert len(facts) == 5

    prefs = store.list_memories(memory_type=MemoryType.PREFERENCE)
    assert len(prefs) == 3


def test_list_memories_pagination(store: MemoryStore):
    for i in range(10):
        store.save(Memory(memory_type=MemoryType.FACT, content=f"fact {i}"))

    page1 = store.list_memories(limit=5, offset=0)
    assert len(page1) == 5

    page2 = store.list_memories(limit=5, offset=5)
    assert len(page2) == 5

    # No overlap
    ids1 = {m.id for m in page1}
    ids2 = {m.id for m in page2}
    assert ids1.isdisjoint(ids2)


def test_text_search(store: MemoryStore):
    store.save(Memory(memory_type=MemoryType.FACT, content="User lives in New York City"))
    store.save(Memory(memory_type=MemoryType.FACT, content="User works as a software engineer"))
    store.save(Memory(memory_type=MemoryType.PREFERENCE, content="User prefers Python"))

    results = store.text_search("software engineer")
    assert len(results) >= 1
    assert any("software" in r.memory.content for r in results)


def test_text_search_no_results(store: MemoryStore):
    store.save(Memory(memory_type=MemoryType.FACT, content="User lives in NYC"))
    results = store.text_search("quantum physics")
    assert len(results) == 0


def test_semantic_search(store: MemoryStore):
    # Save memories with embeddings
    store.save(
        Memory(
            memory_type=MemoryType.FACT,
            content="User lives in NYC",
            embedding=[1.0, 0.0, 0.0],
        )
    )
    store.save(
        Memory(
            memory_type=MemoryType.FACT,
            content="User works at Google",
            embedding=[0.0, 1.0, 0.0],
        )
    )

    # Query close to first memory
    results = store.semantic_search([0.9, 0.1, 0.0], threshold=0.5)
    assert len(results) >= 1
    assert results[0].memory.content == "User lives in NYC"


def test_tag_search(store: MemoryStore):
    store.save(
        Memory(
            memory_type=MemoryType.FACT,
            content="User lives in NYC",
            tags=["location", "personal"],
        )
    )
    store.save(
        Memory(
            memory_type=MemoryType.FACT,
            content="User works at Acme",
            tags=["work", "career"],
        )
    )

    results = store.tag_search(["work"])
    assert len(results) == 1
    assert results[0].content == "User works at Acme"

    results = store.tag_search(["personal", "work"])
    assert len(results) == 2


def test_count(store: MemoryStore):
    assert store.count() == 0

    store.save(Memory(memory_type=MemoryType.FACT, content="f1"))
    store.save(Memory(memory_type=MemoryType.PREFERENCE, content="p1"))
    store.save(Memory(memory_type=MemoryType.FACT, content="f2"))

    assert store.count() == 3
    assert store.count(MemoryType.FACT) == 2
    assert store.count(MemoryType.PREFERENCE) == 1
    assert store.count(MemoryType.TODO) == 0


def test_upsert(store: MemoryStore):
    mem = Memory(memory_type=MemoryType.FACT, content="original")
    store.save(mem)

    mem.content = "updated"
    store.save(mem)

    retrieved = store.get(mem.id)
    assert retrieved is not None
    assert retrieved.content == "updated"
    assert store.count() == 1  # No duplicate


def test_hybrid_search(store: MemoryStore):
    store.save(
        Memory(
            memory_type=MemoryType.FACT,
            content="User enjoys hiking in the mountains",
            embedding=[1.0, 0.0, 0.0],
        )
    )
    store.save(
        Memory(
            memory_type=MemoryType.FACT,
            content="User is allergic to peanuts",
            embedding=[0.0, 1.0, 0.0],
        )
    )

    # Hybrid should find text match
    results = store.hybrid_search("hiking", query_embedding=[0.8, 0.1, 0.1])
    assert len(results) >= 1
