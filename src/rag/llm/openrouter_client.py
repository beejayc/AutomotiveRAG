"""OpenRouter generative LLM client factory and structured invocation helpers."""

from __future__ import annotations

from typing import Any, Literal, TypeVar

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI
from pydantic import BaseModel

from rag.config import RagSettings

ModelTier = Literal["planner", "drafter", "fast"]
T = TypeVar("T", bound=BaseModel)

DEFAULT_OPENROUTER_REFERER = "https://autosafety-intelligence.vercel.app"
DEFAULT_OPENROUTER_TITLE = "AutoSafety Intelligence"


class LLMInvocationError(RuntimeError):
    """Raised when an OpenRouter structured LLM call fails."""


def resolve_openrouter_model(settings: RagSettings, tier: ModelTier) -> str:
    """Resolve the configured OpenRouter model string for a given tier."""
    tier_map: dict[ModelTier, str] = {
        "planner": settings.openrouter_planner_model,
        "drafter": settings.openrouter_drafter_model,
        "fast": settings.openrouter_fast_model,
    }
    if tier not in tier_map:
        raise ValueError(f"Unsupported OpenRouter tier={tier!r}")
    return tier_map[tier]


def build_openrouter_llm(
    settings: RagSettings,
    tier: ModelTier,
    *,
    temperature: float = 0.0,
    max_tokens: int | None = None,
    timeout: float = 60.0,
    referer: str = DEFAULT_OPENROUTER_REFERER,
    app_title: str = DEFAULT_OPENROUTER_TITLE,
) -> ChatOpenAI:
    """Construct a tiered ``ChatOpenAI`` client targeting OpenRouter."""
    if settings.openrouter_api_key is None or not settings.openrouter_api_key.get_secret_value().strip():
        raise ValueError(
            "OPENROUTER_API_KEY is required to build an OpenRouter LLM client."
        )

    model_name = resolve_openrouter_model(settings, tier)
    kwargs: dict[str, Any] = {
        "model": model_name,
        "api_key": settings.openrouter_api_key.get_secret_value(),
        "base_url": settings.openrouter_base_url,
        "temperature": temperature,
        "timeout": timeout,
        "default_headers": {
            "HTTP-Referer": referer,
            "X-Title": app_title,
        },
    }
    if max_tokens is not None:
        kwargs["max_tokens"] = max_tokens

    return ChatOpenAI(**kwargs)


def _coerce_structured_output(result: Any, schema_cls: type[T]) -> T:
    if isinstance(result, schema_cls):
        return result
    if isinstance(result, dict):
        return schema_cls.model_validate(result)
    raise LLMInvocationError(
        f"Expected {schema_cls.__name__} from structured output, got {type(result).__name__}"
    )


def invoke_structured(
    llm: Any,
    schema_cls: type[T],
    system_prompt: str,
    user_prompt: str,
) -> T:
    """Invoke a LangChain chat model with Pydantic structured output (sync)."""
    messages = [
        SystemMessage(content=system_prompt),
        HumanMessage(content=user_prompt),
    ]
    try:
        structured_llm = llm.with_structured_output(schema_cls)
        raw = structured_llm.invoke(messages)
        return _coerce_structured_output(raw, schema_cls)
    except LLMInvocationError:
        raise
    except Exception as exc:
        raise LLMInvocationError(
            f"Structured LLM invocation failed for {schema_cls.__name__}: {exc}"
        ) from exc


async def ainvoke_structured(
    llm: Any,
    schema_cls: type[T],
    system_prompt: str,
    user_prompt: str,
) -> T:
    """Invoke a LangChain chat model with Pydantic structured output (async)."""
    messages = [
        SystemMessage(content=system_prompt),
        HumanMessage(content=user_prompt),
    ]
    try:
        structured_llm = llm.with_structured_output(schema_cls)
        raw = await structured_llm.ainvoke(messages)
        return _coerce_structured_output(raw, schema_cls)
    except LLMInvocationError:
        raise
    except Exception as exc:
        raise LLMInvocationError(
            f"Async structured LLM invocation failed for {schema_cls.__name__}: {exc}"
        ) from exc
