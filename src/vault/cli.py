"""Command-line interface for Vault personal assistant."""

from __future__ import annotations

import sys

import click
from rich.console import Console
from rich.markdown import Markdown
from rich.panel import Panel
from rich.table import Table

from vault.config import VaultConfig
from vault.embeddings import DummyEmbeddings, OllamaEmbeddings, OpenAIEmbeddings
from vault.llm import create_llm
from vault.memory_manager import MemoryManager
from vault.models import MemoryType
from vault.storage import MemoryStore
from vault.wing.cli import wing as wing_group

console = Console()


def _build_components(config: VaultConfig):
    """Build all components from config."""
    store = MemoryStore(db_path=config.memory.db_path)
    llm = create_llm(config.llm)

    # Build embeddings
    emb_provider = config.embedding.provider
    if emb_provider == "openai":
        embeddings = OpenAIEmbeddings(
            api_key=config.embedding.api_key,
            model=config.embedding.model,
        )
    elif emb_provider == "ollama":
        embeddings = OllamaEmbeddings(
            model=config.embedding.model,
            base_url=config.embedding.base_url or "http://localhost:11434",
        )
    else:
        embeddings = DummyEmbeddings()

    memory_mgr = MemoryManager(store, llm, embeddings, config)
    return store, llm, embeddings, memory_mgr


@click.group()
@click.option("--config", "-c", "config_path", default=None, help="Path to config file")
@click.pass_context
def main(ctx: click.Context, config_path: str | None) -> None:
    """Vault - Your personal assistant with persistent memory."""
    ctx.ensure_object(dict)
    ctx.obj["config_path"] = config_path


@main.command()
@click.pass_context
def chat(ctx: click.Context) -> None:
    """Start an interactive chat session."""
    config = VaultConfig.load(ctx.obj.get("config_path"))
    store, llm, embeddings, memory_mgr = _build_components(config)

    from vault.assistant import Assistant

    assistant = Assistant(llm, memory_mgr, config)

    console.print(
        Panel(
            f"[bold green]{config.assistant_name}[/] is ready. "
            f"Type your message, or use a command:\n"
            f"  [dim]/memories[/]  - View your memories\n"
            f"  [dim]/remember[/]  - Manually save a memory\n"
            f"  [dim]/forget[/]    - Delete a memory\n"
            f"  [dim]/stats[/]     - Memory statistics\n"
            f"  [dim]/clear[/]     - Clear chat history\n"
            f"  [dim]/save[/]      - Force extract memories now\n"
            f"  [dim]/quit[/]      - Exit",
            title="Vault",
            border_style="green",
        )
    )

    while True:
        try:
            user_input = console.input(f"\n[bold blue]{config.user_name}>[/] ").strip()
        except (KeyboardInterrupt, EOFError):
            console.print("\n[dim]Goodbye![/]")
            break

        if not user_input:
            continue

        # Handle commands
        if user_input.startswith("/"):
            _handle_command(user_input, assistant, memory_mgr, store, config)
            continue

        # Stream response
        console.print(f"\n[bold green]{config.assistant_name}>[/] ", end="")
        try:
            for token in assistant.chat_stream(user_input):
                console.print(token, end="", highlight=False)
            console.print()  # Newline after response
        except Exception as e:
            console.print(f"\n[red]Error: {e}[/]")

    store.close()


def _handle_command(
    command: str,
    assistant,
    memory_mgr: MemoryManager,
    store: MemoryStore,
    config: VaultConfig,
) -> None:
    """Handle slash commands in chat."""
    parts = command.split(maxsplit=1)
    cmd = parts[0].lower()
    arg = parts[1] if len(parts) > 1 else ""

    if cmd == "/quit" or cmd == "/exit":
        assistant.force_extract_memories()
        console.print("[dim]Saving memories and exiting...[/]")
        store.close()
        sys.exit(0)

    elif cmd == "/memories":
        _show_memories(store, arg)

    elif cmd == "/remember":
        if not arg:
            console.print("[yellow]Usage: /remember <something to remember>[/]")
            return
        memory = memory_mgr.remember(arg)
        console.print(f"[green]Remembered:[/] {memory.content} [dim](id: {memory.id})[/]")

    elif cmd == "/forget":
        if not arg:
            console.print("[yellow]Usage: /forget <memory_id>[/]")
            return
        if memory_mgr.forget(arg):
            console.print(f"[green]Forgot memory {arg}[/]")
        else:
            console.print(f"[red]Memory {arg} not found[/]")

    elif cmd == "/search":
        if not arg:
            console.print("[yellow]Usage: /search <query>[/]")
            return
        results = memory_mgr.recall(arg)
        if not results:
            console.print("[dim]No matching memories found.[/]")
            return
        table = Table(title="Search Results")
        table.add_column("ID", style="dim")
        table.add_column("Type")
        table.add_column("Content")
        table.add_column("Score")
        for r in results:
            table.add_row(
                r.memory.id,
                r.memory.memory_type.value,
                r.memory.content[:80],
                f"{r.score:.0%}",
            )
        console.print(table)

    elif cmd == "/stats":
        stats = memory_mgr.get_stats()
        table = Table(title="Memory Statistics")
        table.add_column("Type", style="bold")
        table.add_column("Count", justify="right")
        table.add_row("Total", str(stats["total"]))
        for mem_type in MemoryType:
            count = stats.get(mem_type.value, 0)
            if count > 0:
                table.add_row(mem_type.value, str(count))
        console.print(table)

    elif cmd == "/clear":
        assistant.clear_history()
        console.print("[dim]Chat history cleared. Memories are preserved.[/]")

    elif cmd == "/save":
        count = assistant.force_extract_memories()
        console.print(f"[green]Extracted {count} new memories from conversation.[/]")

    elif cmd == "/help":
        console.print(
            Panel(
                "/memories [type]  - List memories (optional: fact, note, preference, entity, todo)\n"
                "/remember <text>  - Save a memory manually\n"
                "/forget <id>      - Delete a memory by ID\n"
                "/search <query>   - Search your memories\n"
                "/stats            - Show memory statistics\n"
                "/clear            - Clear chat history (keeps memories)\n"
                "/save             - Force extract memories from conversation\n"
                "/quit             - Exit Vault",
                title="Commands",
                border_style="blue",
            )
        )
    else:
        console.print(f"[yellow]Unknown command: {cmd}. Type /help for commands.[/]")


def _show_memories(store: MemoryStore, type_filter: str = "") -> None:
    """Display memories in a table."""
    mem_type = None
    if type_filter:
        try:
            mem_type = MemoryType(type_filter.strip())
        except ValueError:
            console.print(
                f"[yellow]Unknown type: {type_filter}. "
                f"Valid: {', '.join(t.value for t in MemoryType)}[/]"
            )
            return

    memories = store.list_memories(memory_type=mem_type, limit=30)

    if not memories:
        console.print("[dim]No memories found.[/]")
        return

    table = Table(title="Memories")
    table.add_column("ID", style="dim", max_width=12)
    table.add_column("Type", max_width=12)
    table.add_column("Content", max_width=60)
    table.add_column("Tags", style="cyan", max_width=20)
    table.add_column("Importance", justify="right", max_width=10)

    for mem in memories:
        table.add_row(
            mem.id,
            mem.memory_type.value,
            mem.content[:60] + ("..." if len(mem.content) > 60 else ""),
            ", ".join(mem.tags) if mem.tags else "",
            f"{mem.importance:.0%}",
        )
    console.print(table)


@main.command()
@click.argument("text")
@click.option("--type", "-t", "mem_type", default="fact", help="Memory type")
@click.option("--importance", "-i", default=0.5, help="Importance (0.0-1.0)")
@click.option("--tags", default="", help="Comma-separated tags")
@click.pass_context
def remember(
    ctx: click.Context,
    text: str,
    mem_type: str,
    importance: float,
    tags: str,
) -> None:
    """Save a memory directly from the command line."""
    config = VaultConfig.load(ctx.obj.get("config_path"))
    _, _, _, memory_mgr = _build_components(config)

    tag_list = [t.strip() for t in tags.split(",") if t.strip()] if tags else []

    try:
        memory_type = MemoryType(mem_type)
    except ValueError:
        console.print(f"[red]Invalid type: {mem_type}[/]")
        return

    memory = memory_mgr.remember(text, memory_type, tag_list, importance)
    console.print(f"[green]Saved:[/] {memory.content} [dim](id: {memory.id})[/]")


@main.command()
@click.argument("query")
@click.option("--limit", "-n", default=10, help="Max results")
@click.pass_context
def search(ctx: click.Context, query: str, limit: int) -> None:
    """Search your memories."""
    config = VaultConfig.load(ctx.obj.get("config_path"))
    _, _, _, memory_mgr = _build_components(config)

    results = memory_mgr.recall(query, limit=limit)

    if not results:
        console.print("[dim]No matching memories found.[/]")
        return

    table = Table(title=f"Search: {query}")
    table.add_column("ID", style="dim")
    table.add_column("Type")
    table.add_column("Content")
    table.add_column("Score", justify="right")
    table.add_column("Reason", style="dim")

    for r in results:
        table.add_row(
            r.memory.id,
            r.memory.memory_type.value,
            r.memory.content[:60],
            f"{r.score:.0%}",
            r.match_reason,
        )
    console.print(table)


@main.command()
@click.pass_context
def memories(ctx: click.Context) -> None:
    """List all stored memories."""
    config = VaultConfig.load(ctx.obj.get("config_path"))
    store = MemoryStore(db_path=config.memory.db_path)
    _show_memories(store)
    store.close()


@main.command()
@click.pass_context
def stats(ctx: click.Context) -> None:
    """Show memory statistics."""
    config = VaultConfig.load(ctx.obj.get("config_path"))
    store, llm, embeddings, memory_mgr = _build_components(config)

    stats_data = memory_mgr.get_stats()
    table = Table(title="Vault Memory Statistics")
    table.add_column("Metric", style="bold")
    table.add_column("Value", justify="right")
    table.add_row("Total Memories", str(stats_data["total"]))
    for mem_type in MemoryType:
        count = stats_data.get(mem_type.value, 0)
        table.add_row(f"  {mem_type.value}", str(count))

    console.print(table)
    store.close()


@main.command()
@click.pass_context
def init(ctx: click.Context) -> None:
    """Initialize Vault configuration."""
    config_path = ctx.obj.get("config_path")
    config = VaultConfig()

    console.print("[bold]Setting up Vault[/]\n")

    # User name
    name = console.input("Your name [User]: ").strip()
    if name:
        config.user_name = name

    # LLM provider
    console.print("\nLLM Provider options: openai, anthropic, ollama")
    provider = console.input("LLM provider [openai]: ").strip().lower()
    if provider in ("openai", "anthropic", "ollama"):
        config.llm.provider = provider

    if provider == "ollama":
        model = console.input("Ollama model [llama3.1]: ").strip()
        if model:
            config.llm.model = model
        config.embedding.provider = "ollama"
        config.embedding.model = "nomic-embed-text"
    elif provider == "anthropic":
        config.llm.model = "claude-sonnet-4-20250514"

    # Embedding provider
    if provider != "ollama":
        console.print("\nEmbedding options: openai, ollama, dummy")
        emb = console.input("Embedding provider [openai]: ").strip().lower()
        if emb in ("openai", "ollama", "dummy"):
            config.embedding.provider = emb

    config.save(config_path)
    console.print(f"\n[green]Config saved![/] Run [bold]vault chat[/] to start.")


main.add_command(wing_group)


if __name__ == "__main__":
    main()
