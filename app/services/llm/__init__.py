from __future__ import annotations

import logging

from app.core.config import Settings
from app.services.llm.base import Decision, IntentResult, LLMClient
from app.services.llm.mock import MockLLM
from app.services.llm.openai import OpenAICompatibleLLM

logger = logging.getLogger(__name__)

__all__ = ["Decision", "IntentResult", "LLMClient", "MockLLM", "build_llm"]


def build_llm(settings: Settings) -> LLMClient:
    if settings.llm_provider == "openai" and settings.llm_api_key:
        return OpenAICompatibleLLM(
            api_key=settings.llm_api_key,
            base_url=settings.llm_base_url,
            model=settings.llm_model,
            timeout=settings.llm_timeout_seconds,
        )
    if settings.llm_provider == "openai" and not settings.llm_api_key:
        if settings.env == "prod":
            raise RuntimeError(
                "TP_LLM_API_KEY is required when TP_LLM_PROVIDER=openai in production"
            )
        logger.warning("llm_api_key missing; falling back to MockLLM")
    return MockLLM()
