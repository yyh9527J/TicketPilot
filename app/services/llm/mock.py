from __future__ import annotations

import re
from typing import Any

from app.services.llm.base import Decision, IntentResult

_ORDER_RE = re.compile(
    r"(?:订单号|订单编号|订单|order(?:\s*(?:id|no\.?|number))?)\s*[:：#]?\s*([A-Za-z0-9][A-Za-z0-9_-]{3,})",
    re.IGNORECASE,
)
_STANDALONE_ORDER_RE = re.compile(r"(?<![A-Za-z0-9])([A-Z]{1,3}\d{4,8})(?![A-Za-z0-9])")


def extract_order_no(text: str) -> str | None:
    match = _ORDER_RE.search(text or "") or _STANDALONE_ORDER_RE.search(text or "")
    return match.group(1) if match else None


def _last_result(tool_results: list[dict[str, Any]], tool: str) -> dict[str, Any] | None:
    for result in reversed(tool_results):
        if result.get("tool") == tool:
            return result
    return None


class MockLLM:
    """Deterministic rule-based LLM used offline, in tests, and for demos."""

    name = "mock"

    async def classify(self, question: str, history: list[dict[str, str]]) -> IntentResult:
        text = (question or "").lower()
        if any(
            k in text
            for k in ("投诉", "差评", "太差", "生气", "人工", "转客服", "complaint", "manager")
        ):
            return IntentResult("complaint", 0.9, "zh", "complaint keywords")
        if any(
            k in text
            for k in ("退款", "退货", "退钱", "能退", "要退", "退订", "退单", "refund", "return")
        ) or re.search(r"退(?:\s|$)", text):
            return IntentResult("refund", 0.9, "zh", "refund keywords")
        if any(k in text for k in ("工单", "建单", "提交问题", "登记", "ticket", "bug", "故障")):
            return IntentResult("ticket", 0.85, "zh", "ticket keywords")
        if any(
            k in text for k in ("订单", "物流", "快递", "发货", "order", "tracking", "shipping")
        ):
            return IntentResult("order", 0.85, "zh", "order keywords")
        if any(k in text for k in ("你好", "hello", "hi", "在吗")):
            return IntentResult("other", 0.6, "zh", "greeting")
        return IntentResult("faq", 0.6, "zh", "default faq")

    async def decide(
        self,
        *,
        question: str,
        intent: IntentResult,
        context: list[dict[str, Any]],
        tool_results: list[dict[str, Any]],
        history: list[dict[str, str]],
        available_tools: list[dict[str, Any]],
    ) -> Decision:
        order_no = extract_order_no(question)
        names = {tool["name"] for tool in available_tools}

        if intent.intent == "order":
            if order_no and "get_order" in names:
                result = _last_result(tool_results, "get_order")
                if result is None:
                    return Decision(
                        "tool_call",
                        tool_name="get_order",
                        tool_args={"order_id": order_no},
                        confidence=0.9,
                        reason="need order status",
                    )
                if result.get("ok"):
                    data = result.get("data") or {}
                    return Decision(
                        "answer",
                        answer=(
                            f"订单 {data.get('order_no', order_no)} 当前状态为 {data.get('status', '未知')}，"
                            f"金额 {data.get('amount_cents', 0) / 100:.2f} 元。"
                            "如需进一步处理，请告诉我。"
                        ),
                        confidence=0.9,
                        reason="order status from tool",
                    )
                return Decision(
                    "answer",
                    answer="没有查询到该订单，请核对订单号后再试。",
                    confidence=0.8,
                    reason="order not found",
                )
            if context:
                return self._faq_answer(context, prefix="根据知识库：")
            return Decision(
                "escalate", escalation_reason="用户询问订单但未提供可识别的订单号", confidence=0.6
            )

        if intent.intent == "refund":
            if order_no and "check_refund_eligibility" in names:
                result = _last_result(tool_results, "check_refund_eligibility")
                if result is None:
                    return Decision(
                        "tool_call",
                        tool_name="check_refund_eligibility",
                        tool_args={"order_id": order_no},
                        confidence=0.9,
                        reason="need refund eligibility",
                    )
                if result.get("ok"):
                    data = result.get("data") or {}
                    if data.get("eligible"):
                        return Decision(
                            "answer",
                            answer=(
                                f"订单 {order_no} 符合退款条件（{data.get('reason', '在售后期限内')}）。"
                                "退款需由人工客服确认后执行，我已记录您的诉求，请稍候。"
                            ),
                            confidence=0.85,
                            reason="eligible per tool",
                        )
                    return Decision(
                        "answer",
                        answer=f"订单 {order_no} 暂不符合自助退款条件：{data.get('reason', '不满足退款规则')}。可转人工进一步处理。",
                        confidence=0.8,
                    )
                return Decision(
                    "answer", answer="没有查询到该订单，请核对订单号后再试。", confidence=0.8
                )
            if context:
                return self._faq_answer(context, prefix="关于退款政策：")
            return Decision("answer", answer="请提供订单号，我帮您核对退款条件。", confidence=0.7)

        if intent.intent == "ticket":
            if not order_no and "create_ticket" in names:
                result = _last_result(tool_results, "create_ticket")
                if result is None:
                    subject = question.strip()[:60] or "用户提交的问题"
                    return Decision(
                        "tool_call",
                        tool_name="create_ticket",
                        tool_args={
                            "subject": subject,
                            "description": question,
                            "priority": "normal",
                        },
                        confidence=0.8,
                        reason="create ticket requires approval",
                    )
                if result.get("ok"):
                    data = result.get("data") or {}
                    return Decision(
                        "answer",
                        answer=f"已为您提交建单申请，等待人工审核（申请编号 {data.get('action_id', '')[:8]}）。",
                        confidence=0.8,
                    )
                return Decision(
                    "answer", answer="建单申请提交失败，请稍后重试或转人工。", confidence=0.5
                )
            return Decision(
                "answer",
                answer="请描述具体问题（例如订单号、故障现象），我会为您创建工单。",
                confidence=0.6,
            )

        if intent.intent == "complaint":
            return Decision(
                "escalate",
                escalation_reason="用户表达投诉/不满，需要人工客服跟进",
                confidence=0.9,
                reason="complaint detected",
            )

        if intent.intent == "other":
            return Decision(
                "answer",
                answer=(
                    "您好，我是 TicketPilot 智能客服，可以帮您查询订单、退款政策、"
                    "发票和物流，也可以为您转人工。请直接描述您的问题。"
                ),
                confidence=0.7,
                reason="greeting or small talk",
            )

        if context:
            return self._faq_answer(context, prefix="根据知识库：")

        return Decision("escalate", escalation_reason="知识库中没有找到可靠答案", confidence=0.4)

    def _faq_answer(self, context: list[dict[str, Any]], prefix: str = "") -> Decision:
        parts = []
        for index, block in enumerate(context[:2], start=1):
            content = (block.get("content") or "").strip().replace("\n", " ")
            if len(content) > 280:
                content = content[:280] + "…"
            parts.append(f"[{index}] {content}")
        answer = prefix + "\n".join(parts)
        return Decision(
            "answer", answer=answer, confidence=0.7, reason="grounded in knowledge context"
        )
