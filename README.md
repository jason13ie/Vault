# Vault

> **ARCHIVED 2026-07-20.** One-off experiment (single commit, 2026-02-04) exploring persistent assistant memory as a SQLite/embeddings Python CLI. The problem it targets is solved in practice by the OpenClaw workspace memory system, which is live and in daily use; nothing references this repo. Kept for reference — the hybrid FTS5 + embedding search design may be worth mining later.

An open-source personal assistant with persistent memory. Vault remembers things about you across conversations, giving your AI assistant long-term context about your life, work, and preferences.

## Features

- **Persistent Memory** — Facts, preferences, entities, and notes are stored locally in SQLite
- **Hybrid Search** — Full-text search + semantic (embedding-based) search for memory retrieval
- **Automatic Memory Extraction** — LLM-powered extraction of memorable information from conversations
- **Pluggable LLM Backends** — OpenAI, Anthropic Claude, or local models via Ollama
- **Pluggable Embeddings** — OpenAI, Ollama, or dummy embeddings for testing
- **Privacy-First** — All data stored locally on your machine
- **Rich CLI** — Interactive chat with slash commands for memory management

## Quick Start

```bash
# Install
pip install -e .

# Initialize (set up LLM provider, etc.)
vault init

# Start chatting
vault chat
```

## Configuration

Vault stores its config at `~/.vault/config.json`. Run `vault init` to set it up interactively, or edit the file directly:

```json
{
  "llm": {
    "provider": "openai",
    "model": "gpt-4o-mini",
    "temperature": 0.7
  },
  "embedding": {
    "provider": "openai",
    "model": "text-embedding-3-small"
  },
  "memory": {
    "db_path": "~/.vault/memory.db",
    "auto_memorize": true,
    "max_context_memories": 10
  },
  "user_name": "User",
  "assistant_name": "Vault"
}
```

### Using with Ollama (fully local)

```json
{
  "llm": {
    "provider": "ollama",
    "model": "llama3.1"
  },
  "embedding": {
    "provider": "ollama",
    "model": "nomic-embed-text"
  }
}
```

## CLI Commands

### Chat Mode

```bash
vault chat
```

In chat mode, use slash commands:

| Command | Description |
|---------|-------------|
| `/memories [type]` | List stored memories |
| `/remember <text>` | Manually save a memory |
| `/forget <id>` | Delete a memory |
| `/search <query>` | Search memories |
| `/stats` | Memory statistics |
| `/clear` | Clear chat history (keeps memories) |
| `/save` | Force extract memories from conversation |
| `/quit` | Exit |

### Direct Commands

```bash
# Save a memory
vault remember "I'm allergic to peanuts" --type fact --tags "health,food"

# Search memories
vault search "allergies" --limit 5

# List all memories
vault memories

# View stats
vault stats
```

## Architecture

```
src/vault/
├── models.py          # Core data models (Memory, Conversation, etc.)
├── storage.py         # SQLite storage with FTS5 full-text search
├── embeddings.py      # Embedding providers (OpenAI, Ollama, Dummy)
├── llm.py             # LLM providers (OpenAI, Anthropic, Ollama)
├── memory_manager.py  # High-level memory management & extraction
├── assistant.py       # Memory-augmented conversation engine
├── config.py          # Configuration management
└── cli.py             # Rich CLI interface
```

### How Memory Works

1. **Storage**: Memories are stored in SQLite with FTS5 indexes for fast text search
2. **Embeddings**: Each memory gets an embedding vector for semantic search
3. **Hybrid Search**: Queries use both text matching and embedding similarity
4. **Auto-Extraction**: Every few conversation turns, the LLM extracts new memories
5. **Context Injection**: Relevant memories are injected into the system prompt

## Development

```bash
# Install dev dependencies
pip install -e ".[dev]"

# Run tests
pytest

# Lint
ruff check src/ tests/
```

## License

MIT
