from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

Intent = Literal["faq", "order", "refund", "ticket", "complaint", "other"]
Action = Literal["answer", "tool_call", "escalate"]


@dataclass(slots=True)
class IntentResult:
    intent: Intent
    confidence: float = 0.5
    language: str = "zh"
    reason: str = ""


@dataclass(slots=True)
class Decision:
    action: Action
    answer: str | None = None
    tool_name: str | None = None
    tool_args: dict[str, Any] = field(default_factory=dict)
    escalation_reason: str | None = None
    confidence: float = 0.5
    reason: str = ""


class LLMClient(Protocol):
    name: str

    async def classify(self, question: str, history: list[dict[str, str]]) -> IntentResult: ...

    async def decide(
        self,
        *,
        question: str,
        intent: IntentResult,
        context: list[dict[str, Any]],
        tool_results: list[dict[str, Any]],
        history: list[dict[str, str]],
        available_tools: list[dict[str, Any]],
    ) -> Decision: ...
