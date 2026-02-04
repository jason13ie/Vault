"""Tests for Vault data models."""

from vault.models import Conversation, ConversationMessage, Memory, MemoryType, SearchResult


def test_memory_creation():
    mem = Memory(memory_type=MemoryType.FACT, content="User lives in NYC")
    assert mem.memory_type == MemoryType.FACT
    assert mem.content == "User lives in NYC"
    assert mem.importance == 0.5
    assert mem.access_count == 0
    assert mem.id  # auto-generated
    assert mem.created_at is not None


def test_memory_touch():
    mem = Memory(memory_type=MemoryType.FACT, content="test")
    original_updated = mem.updated_at
    mem.touch()
    assert mem.access_count == 1
    assert mem.updated_at >= original_updated

    mem.touch()
    assert mem.access_count == 2


def test_memory_types():
    for mem_type in MemoryType:
        mem = Memory(memory_type=mem_type, content=f"test {mem_type.value}")
        assert mem.memory_type == mem_type


def test_memory_with_tags_and_metadata():
    mem = Memory(
        memory_type=MemoryType.ENTITY,
        content="Alice is the user's manager",
        tags=["work", "people"],
        metadata={"entity_type": "person", "name": "Alice"},
    )
    assert "work" in mem.tags
    assert mem.metadata["name"] == "Alice"


def test_conversation_message():
    msg = ConversationMessage(role="user", content="Hello!")
    assert msg.role == "user"
    assert msg.content == "Hello!"
    assert msg.timestamp is not None


def test_conversation():
    conv = Conversation()
    assert conv.messages == []
    assert conv.started_at is not None
    assert conv.ended_at is None


def test_search_result():
    mem = Memory(memory_type=MemoryType.FACT, content="test")
    result = SearchResult(memory=mem, score=0.85, match_reason="text match")
    assert result.score == 0.85
    assert result.match_reason == "text match"
