"""LLM provider abstraction for Vault."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Generator

from vault.config import LLMConfig


class LLMProvider(ABC):
    """Base class for LLM providers."""

    @abstractmethod
    def chat(
        self,
        messages: list[dict[str, str]],
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> str:
        """Send messages and get a response."""

    @abstractmethod
    def chat_stream(
        self,
        messages: list[dict[str, str]],
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> Generator[str, None, None]:
        """Send messages and stream the response token by token."""


class OpenAIProvider(LLMProvider):
    """OpenAI-compatible LLM provider (works with OpenAI, OpenRouter, etc.)."""

    def __init__(self, config: LLMConfig) -> None:
        try:
            import openai
        except ImportError:
            raise ImportError("Install openai: pip install openai")

        kwargs: dict = {}
        if config.api_key:
            kwargs["api_key"] = config.api_key
        if config.base_url:
            kwargs["base_url"] = config.base_url

        self._client = openai.OpenAI(**kwargs)
        self._model = config.model
        self._temperature = config.temperature
        self._max_tokens = config.max_tokens

    def chat(
        self,
        messages: list[dict[str, str]],
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> str:
        response = self._client.chat.completions.create(
            model=self._model,
            messages=messages,  # type: ignore[arg-type]
            temperature=temperature or self._temperature,
            max_tokens=max_tokens or self._max_tokens,
        )
        return response.choices[0].message.content or ""

    def chat_stream(
        self,
        messages: list[dict[str, str]],
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> Generator[str, None, None]:
        stream = self._client.chat.completions.create(
            model=self._model,
            messages=messages,  # type: ignore[arg-type]
            temperature=temperature or self._temperature,
            max_tokens=max_tokens or self._max_tokens,
            stream=True,
        )
        for chunk in stream:
            if chunk.choices and chunk.choices[0].delta.content:
                yield chunk.choices[0].delta.content


class AnthropicProvider(LLMProvider):
    """Anthropic Claude provider."""

    def __init__(self, config: LLMConfig) -> None:
        try:
            import anthropic
        except ImportError:
            raise ImportError("Install anthropic: pip install anthropic")

        kwargs: dict = {}
        if config.api_key:
            kwargs["api_key"] = config.api_key

        self._client = anthropic.Anthropic(**kwargs)
        self._model = config.model or "claude-sonnet-4-20250514"
        self._temperature = config.temperature
        self._max_tokens = config.max_tokens

    def chat(
        self,
        messages: list[dict[str, str]],
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> str:
        # Separate system message from conversation
        system = ""
        conversation = []
        for msg in messages:
            if msg["role"] == "system":
                system = msg["content"]
            else:
                conversation.append(msg)

        response = self._client.messages.create(
            model=self._model,
            system=system,
            messages=conversation,  # type: ignore[arg-type]
            temperature=temperature or self._temperature,
            max_tokens=max_tokens or self._max_tokens,
        )
        return response.content[0].text

    def chat_stream(
        self,
        messages: list[dict[str, str]],
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> Generator[str, None, None]:
        system = ""
        conversation = []
        for msg in messages:
            if msg["role"] == "system":
                system = msg["content"]
            else:
                conversation.append(msg)

        with self._client.messages.stream(
            model=self._model,
            system=system,
            messages=conversation,  # type: ignore[arg-type]
            temperature=temperature or self._temperature,
            max_tokens=max_tokens or self._max_tokens,
        ) as stream:
            for text in stream.text_stream:
                yield text


class OllamaProvider(LLMProvider):
    """Ollama local model provider."""

    def __init__(self, config: LLMConfig) -> None:
        self._model = config.model or "llama3.1"
        self._base_url = (config.base_url or "http://localhost:11434").rstrip("/")
        self._temperature = config.temperature
        self._max_tokens = config.max_tokens

    def chat(
        self,
        messages: list[dict[str, str]],
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> str:
        import httpx

        response = httpx.post(
            f"{self._base_url}/api/chat",
            json={
                "model": self._model,
                "messages": messages,
                "stream": False,
                "options": {
                    "temperature": temperature or self._temperature,
                    "num_predict": max_tokens or self._max_tokens,
                },
            },
            timeout=120.0,
        )
        response.raise_for_status()
        return response.json()["message"]["content"]

    def chat_stream(
        self,
        messages: list[dict[str, str]],
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> Generator[str, None, None]:
        import httpx

        with httpx.stream(
            "POST",
            f"{self._base_url}/api/chat",
            json={
                "model": self._model,
                "messages": messages,
                "stream": True,
                "options": {
                    "temperature": temperature or self._temperature,
                    "num_predict": max_tokens or self._max_tokens,
                },
            },
            timeout=120.0,
        ) as response:
            import json

            for line in response.iter_lines():
                if line:
                    data = json.loads(line)
                    if "message" in data and "content" in data["message"]:
                        yield data["message"]["content"]


def create_llm(config: LLMConfig) -> LLMProvider:
    """Factory function to create an LLM provider from config."""
    providers = {
        "openai": OpenAIProvider,
        "anthropic": AnthropicProvider,
        "ollama": OllamaProvider,
    }
    provider_cls = providers.get(config.provider)
    if provider_cls is None:
        raise ValueError(
            f"Unknown LLM provider: {config.provider}. "
            f"Available: {', '.join(providers.keys())}"
        )
    return provider_cls(config)
