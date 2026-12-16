"""Shared runtime exceptions and generation request/result data structures."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


class RuntimeError_(RuntimeError):
    """Base error surfaced by the local inference runtime."""


class LoadError(RuntimeError_):
    """The requested model or inference server could not be loaded."""


class GenerationError(RuntimeError_):
    """A generation request failed after the runtime was loaded."""


@dataclass(slots=True)
class GenParams:
    thinking: bool = False
    temperature: float = 0.7
    top_p: float = 0.9
    top_k: int = 20
    presence_penalty: float = 0.0
    max_tokens: int = 4096
    tools: list[dict[str, Any]] | None = None


@dataclass(slots=True)
class StreamDelta:
    kind: str
    text: str = ""
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    finish_reason: str = ""
    timings: dict[str, Any] = field(default_factory=dict)
