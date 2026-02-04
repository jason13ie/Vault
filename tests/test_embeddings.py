"""Tests for Vault embedding providers."""

from vault.embeddings import DummyEmbeddings


def test_dummy_embeddings_dimension():
    emb = DummyEmbeddings(dimension=128)
    assert emb.dimension == 128


def test_dummy_embeddings_vector_length():
    emb = DummyEmbeddings(dimension=64)
    vector = emb.embed("hello world")
    assert len(vector) == 64


def test_dummy_embeddings_deterministic():
    emb = DummyEmbeddings()
    v1 = emb.embed("test input")
    v2 = emb.embed("test input")
    assert v1 == v2


def test_dummy_embeddings_different_inputs():
    emb = DummyEmbeddings()
    v1 = emb.embed("hello")
    v2 = emb.embed("world")
    assert v1 != v2


def test_dummy_embeddings_normalized():
    emb = DummyEmbeddings()
    vector = emb.embed("test")
    norm = sum(x * x for x in vector) ** 0.5
    assert abs(norm - 1.0) < 1e-6


def test_dummy_embeddings_batch():
    emb = DummyEmbeddings()
    texts = ["hello", "world", "test"]
    vectors = emb.embed_batch(texts)
    assert len(vectors) == 3
    assert all(len(v) == emb.dimension for v in vectors)
