"""Tests for Vault memory manager."""

import pytest

from vault.config import VaultConfig
from vault.embeddings import DummyEmbeddings
from vault.memory_manager import MemoryManager, _format_age
from vault.models import MemoryType
from vault.storage import MemoryStore
from datetime import datetime, timedelta, timezone


class FakeLLM:
    """Fake LLM for testing memory extraction."""

    def __init__(self, response: str = "[]"):
        self.response = response
        self.calls: list[list[dict]] = []

    def chat(self, messages, temperature=None, max_tokens=None):
        self.calls.append(messages)
        return self.response

    def chat_stream(self, messages, temperature=None, max_tokens=None):
        self.calls.append(messages)
        yield self.response


@pytest.fixture
def manager(tmp_path):
    """Create a memory manager with test components."""
    store = MemoryStore(db_path=tmp_path / "test.db")
    llm = FakeLLM()
    embeddings = DummyEmbeddings(dimension=32)
    config = VaultConfig()
    mgr = MemoryManager(store, llm, embeddings, config)
    yield mgr
    store.close()


def test_remember(manager: MemoryManager):
    mem = manager.remember("User likes coffee", MemoryType.PREFERENCE, ["food"])
    assert mem.content == "User likes coffee"
    assert mem.memory_type == MemoryType.PREFERENCE
    assert "food" in mem.tags
    assert mem.embedding is not None


def test_recall(manager: MemoryManager):
    manager.remember("User lives in NYC", MemoryType.FACT, ["location"])
    manager.remember("User works at Acme", MemoryType.FACT, ["work"])

    results = manager.recall("where does the user live")
    assert len(results) > 0


def test_recall_with_type_filter(manager: MemoryManager):
    manager.remember("User likes Python", MemoryType.PREFERENCE)
    manager.remember("User lives in NYC", MemoryType.FACT)

    results = manager.recall("user", memory_type=MemoryType.PREFERENCE)
    assert all(r.memory.memory_type == MemoryType.PREFERENCE for r in results)


def test_forget(manager: MemoryManager):
    mem = manager.remember("temporary", MemoryType.NOTE)
    assert manager.forget(mem.id) is True
    assert manager.store.get(mem.id) is None


def test_extract_memories(tmp_path):
    response = """[
        {"type": "fact", "content": "User is a software engineer", "importance": 0.7, "tags": ["work"]},
        {"type": "preference", "content": "User prefers dark mode", "importance": 0.5, "tags": ["ui"]}
    ]"""
    store = MemoryStore(db_path=tmp_path / "test.db")
    llm = FakeLLM(response=response)
    embeddings = DummyEmbeddings(dimension=32)
    config = VaultConfig()
    mgr = MemoryManager(store, llm, embeddings, config)

    extracted = mgr.extract_memories("user: I'm a software engineer and I prefer dark mode")
    assert len(extracted) == 2
    assert extracted[0].content == "User is a software engineer"
    assert extracted[1].content == "User prefers dark mode"
    store.close()


def test_extract_memories_with_code_fence(tmp_path):
    response = """```json
[
    {"type": "fact", "content": "User has a cat", "importance": 0.5, "tags": ["pets"]}
]
```"""
    store = MemoryStore(db_path=tmp_path / "test.db")
    llm = FakeLLM(response=response)
    embeddings = DummyEmbeddings(dimension=32)
    config = VaultConfig()
    mgr = MemoryManager(store, llm, embeddings, config)

    extracted = mgr.extract_memories("user: I have a cat")
    assert len(extracted) == 1
    store.close()


def test_extract_memories_handles_invalid_json(tmp_path):
    store = MemoryStore(db_path=tmp_path / "test.db")
    llm = FakeLLM(response="not valid json at all")
    embeddings = DummyEmbeddings(dimension=32)
    config = VaultConfig()
    mgr = MemoryManager(store, llm, embeddings, config)

    extracted = mgr.extract_memories("some conversation")
    assert len(extracted) == 0
    store.close()


def test_build_context(manager: MemoryManager):
    manager.remember("User is a Python developer", MemoryType.FACT)
    manager.remember("User lives in San Francisco", MemoryType.FACT)

    context = manager.build_context("Tell me about the user")
    assert "Python developer" in context or "San Francisco" in context


def test_get_stats(manager: MemoryManager):
    manager.remember("fact1", MemoryType.FACT)
    manager.remember("fact2", MemoryType.FACT)
    manager.remember("pref1", MemoryType.PREFERENCE)

    stats = manager.get_stats()
    assert stats["total"] == 3
    assert stats["fact"] == 2
    assert stats["preference"] == 1


def test_format_age():
    now = datetime.now(timezone.utc)
    assert _format_age(now) == "just now"
    assert "m ago" in _format_age(now - timedelta(minutes=5))
    assert "h ago" in _format_age(now - timedelta(hours=3))
    assert "d ago" in _format_age(now - timedelta(days=10))
    assert "mo ago" in _format_age(now - timedelta(days=60))
    assert "y ago" in _format_age(now - timedelta(days=400))
