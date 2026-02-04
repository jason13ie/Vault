"""Core assistant with memory-augmented conversations."""

from __future__ import annotations

from typing import Generator

from vault.config import VaultConfig
from vault.llm import LLMProvider
from vault.memory_manager import MemoryManager
from vault.models import ConversationMessage

SYSTEM_PROMPT = """\
You are {assistant_name}, a personal AI assistant with persistent memory. \
You remember things about the user across conversations.

Key behaviors:
- Use your memories naturally in conversation — don't explicitly say "according to my memory" \
unless the user asks about what you remember.
- If you learn new information about the user, acknowledge it naturally.
- Be concise, helpful, and personable.
- When the user corrects a memory, accept the correction gracefully.
- You can reference past conversations and known preferences to give more personalized help.
{extra}

The user's name is {user_name}.

{memory_context}"""


class Assistant:
    """Memory-augmented conversational assistant."""

    def __init__(
        self,
        llm: LLMProvider,
        memory_manager: MemoryManager,
        config: VaultConfig | None = None,
    ) -> None:
        self.llm = llm
        self.memory = memory_manager
        self.config = config or VaultConfig()
        self.history: list[ConversationMessage] = []
        self._turn_count = 0

    def chat(self, user_input: str) -> str:
        """Send a message and get a response (non-streaming)."""
        self.history.append(ConversationMessage(role="user", content=user_input))

        messages = self._build_messages(user_input)
        response = self.llm.chat(messages)

        self.history.append(ConversationMessage(role="assistant", content=response))
        self._turn_count += 1

        # Extract memories periodically
        self._maybe_extract_memories()

        return response

    def chat_stream(self, user_input: str) -> Generator[str, None, None]:
        """Send a message and stream the response."""
        self.history.append(ConversationMessage(role="user", content=user_input))

        messages = self._build_messages(user_input)
        full_response = []

        for token in self.llm.chat_stream(messages):
            full_response.append(token)
            yield token

        response_text = "".join(full_response)
        self.history.append(
            ConversationMessage(role="assistant", content=response_text)
        )
        self._turn_count += 1

        self._maybe_extract_memories()

    def _build_messages(self, current_input: str) -> list[dict[str, str]]:
        """Build the message list with system prompt and memory context."""
        memory_context = self.memory.build_context(current_input)

        system = SYSTEM_PROMPT.format(
            assistant_name=self.config.assistant_name,
            user_name=self.config.user_name,
            memory_context=memory_context,
            extra=self.config.system_prompt_extra,
        )

        messages: list[dict[str, str]] = [{"role": "system", "content": system}]

        # Add conversation history (keep last N turns to manage context)
        max_history = 20
        history_slice = self.history[-(max_history * 2) :]
        for msg in history_slice:
            messages.append({"role": msg.role, "content": msg.content})

        return messages

    def _maybe_extract_memories(self) -> None:
        """Extract memories from recent conversation turns."""
        if not self.config.memory.auto_memorize:
            return
        # Extract every 3 turns
        if self._turn_count % 3 != 0:
            return

        # Get last few turns for extraction
        recent = self.history[-6:]
        conversation_text = "\n".join(
            f"{msg.role}: {msg.content}" for msg in recent
        )
        self.memory.extract_memories(conversation_text)

    def clear_history(self) -> None:
        """Clear conversation history (memories persist)."""
        self.history.clear()
        self._turn_count = 0

    def force_extract_memories(self) -> int:
        """Force memory extraction from the full conversation."""
        if not self.history:
            return 0
        conversation_text = "\n".join(
            f"{msg.role}: {msg.content}" for msg in self.history
        )
        extracted = self.memory.extract_memories(conversation_text)
        return len(extracted)
