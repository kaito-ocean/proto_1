"""Model-provider interface. Ollama implements it today; another local engine could later,
without changing the chat code."""

from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any, Protocol


class LLMError(Exception):
    """An error with a message that is safe and useful to show the user."""


@dataclass
class ChatChunk:
    content: str = ""
    thinking: str = ""
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    done: bool = False


@dataclass
class ModelOptions:
    model: str
    base_url: str
    temperature: float = 0.7
    max_tokens: int = 2048
    context_length: int = 8192
    think: bool = False
    keep_alive: str = "30m"  # how long Ollama keeps the model loaded after a request


class LLMProvider(Protocol):
    def stream_chat(self, messages: list[dict], opts: ModelOptions,
                    tools: list[dict] | None = None) -> AsyncIterator[ChatChunk]: ...
    async def list_models(self, base_url: str) -> list[dict]: ...
    async def version(self, base_url: str) -> str: ...
    async def aclose(self) -> None: ...
