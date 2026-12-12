from __future__ import annotations

import asyncio
import json
import random
import re
from dataclasses import dataclass
from typing import Any

import httpx
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import SecretStr

from app.core.config import get_settings
from app.core.exceptions import ExternalProviderError
from app.core.logging import get_logger

logger = get_logger(__name__)


@dataclass
class LlmMetadata:
    provider: str
    model: str
    configured: bool


@dataclass
class ClassifiedLlmError:
    error_type: str
    status_code: int
    user_message: str
    retryable: bool
    is_daily_quota: bool
    retry_after_seconds: float | None = None


def estimate_tokens(text: str) -> int:
    """Fast conservative token estimator (~3.8 chars/token for mixed academic/JSON text)."""
    if not text:
        return 0
    return max(1, (len(text) + 3) // 4)


def deduplicate_context_lines(text: str) -> str:
    """Remove duplicate consecutive or repeated long boilerplate lines to save prompt tokens."""
    if not text:
        return ""
    seen: set[str] = set()
    kept: list[str] = []
    prev_norm: str | None = None
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            kept.append("")
            prev_norm = None
            continue
        # Keep page markers and short headings even if repeated by section
        if re.match(r"^\[Page \d+\]$", stripped):
            kept.append(stripped)
            prev_norm = None
            continue
        norm = re.sub(r"\s+", " ", stripped.lower())
        if norm == prev_norm or (len(norm) > 100 and norm in seen):
            continue
        prev_norm = norm
        seen.add(norm)
        kept.append(line)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(kept)).strip()


def trim_to_token_budget(text: str, max_tokens: int) -> str:
    """Trim text cleanly to fit within an input token budget."""
    max_chars = max(500, max_tokens * 4)
    if len(text) <= max_chars:
        return text
    return text[:max_chars] + "\n...[truncated to fit token budget]"


def strip_reasoning_blocks(raw_text: str) -> str:
    """Remove <think>...</think> reasoning tags if emitted by reasoning models."""
    cleaned = re.sub(r"<think>.*?</think>", "", raw_text, flags=re.DOTALL | re.IGNORECASE)
    return cleaned.strip()


def extract_json_object(raw_text: str) -> dict[str, Any]:
    """Extract and parse a JSON object from LLM output, handling markdown fences."""
    cleaned = strip_reasoning_blocks(raw_text)
    fence_match = re.search(r"```(?:json)?\s*(\{.*\})\s*```", cleaned, flags=re.DOTALL)
    if fence_match:
        cleaned = fence_match.group(1)
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start == -1 or end <= start:
        raise ValueError("LLM response did not contain a valid JSON object.")
    candidate = cleaned[start : end + 1]
    return json.loads(candidate)


def _extract_retry_after_seconds(err_text: str, exc: Exception) -> float | None:
    # Check HTTP response headers if attached by httpx/groq SDK
    resp = getattr(exc, "response", None)
    if resp is not None:
        headers = getattr(resp, "headers", None) or {}
        raw_ra = headers.get("retry-after") or headers.get("Retry-After")
        if raw_ra:
            try:
                return max(0.5, float(raw_ra))
            except ValueError:
                pass

    # Groq error body often contains "Please try again in 4m32.1s" or "in 18.5s"
    m = re.search(r"try again in\s+(?:(\d+)m)?(\d+(?:\.\d+)?)s", err_text, flags=re.IGNORECASE)
    if m:
        mins = int(m.group(1) or 0)
        secs = float(m.group(2))
        return (mins * 60.0) + secs
    return None


def classify_llm_exception(exc: Exception, provider: str, model: str) -> ClassifiedLlmError:
    """Centralized classification for Groq/Ollama errors without leaking raw API payloads or keys."""
    msg = str(exc)
    lowered = msg.lower()
    retry_after = _extract_retry_after_seconds(msg, exc)

    if "401" in lowered or "invalid api key" in lowered or "unauthorized" in lowered or "authentication" in lowered:
        return ClassifiedLlmError(
            error_type="invalid_key",
            status_code=401,
            user_message="Configured LLM API credentials were rejected. Please check server configuration.",
            retryable=False,
            is_daily_quota=False,
        )

    if "model_not_found" in lowered or "does not exist" in lowered or "decommissioned" in lowered or "invalid model" in lowered:
        return ClassifiedLlmError(
            error_type="invalid_model",
            status_code=400,
            user_message=f"Configured model '{model}' is unavailable on {provider}.",
            retryable=False,
            is_daily_quota=False,
        )

    is_429 = "429" in lowered or "rate_limit" in lowered or "rate limit" in lowered or "quota" in lowered
    if is_429:
        if "tokens per day" in lowered or "tpd" in lowered or "daily" in lowered:
            return ClassifiedLlmError(
                error_type="tpd_exhausted",
                status_code=429,
                user_message=(
                    f"The configured {provider} provider ({model}) has reached its daily token usage limit (TPD). "
                    "Please retry later or configure an alternative/fallback model."
                ),
                retryable=False,
                is_daily_quota=True,
                retry_after_seconds=retry_after,
            )
        if "tokens per minute" in lowered or "tpm" in lowered:
            return ClassifiedLlmError(
                error_type="tpm_exhausted",
                status_code=429,
                user_message=(
                    f"The configured {provider} provider ({model}) temporarily exceeded its tokens-per-minute limit."
                ),
                retryable=True,
                is_daily_quota=False,
                retry_after_seconds=retry_after,
            )
        if "requests per minute" in lowered or "rpm" in lowered:
            return ClassifiedLlmError(
                error_type="rpm_exhausted",
                status_code=429,
                user_message=f"The configured {provider} provider temporarily exceeded its requests-per-minute limit.",
                retryable=True,
                is_daily_quota=False,
                retry_after_seconds=retry_after,
            )
        return ClassifiedLlmError(
            error_type="rate_limit",
            status_code=429,
            user_message=f"The configured {provider} provider is temporarily rate-limited. Please retry shortly.",
            retryable=True,
            is_daily_quota=False,
            retry_after_seconds=retry_after,
        )

    if "context_length" in lowered or ("token" in lowered and "exceed" in lowered) or "too large" in lowered:
        return ClassifiedLlmError(
            error_type="token_limit",
            status_code=413,
            user_message=f"Document excerpt exceeded the input token limit for model '{model}'.",
            retryable=False,
            is_daily_quota=False,
        )

    if "timeout" in lowered or "timed out" in lowered:
        return ClassifiedLlmError(
            error_type="timeout",
            status_code=504,
            user_message=f"The {provider} request timed out before completing.",
            retryable=True,
            is_daily_quota=False,
        )

    if any(code in lowered for code in ("500", "502", "503", "internal server error", "bad gateway", "service unavailable")):
        status_code = 503 if "503" in lowered else 502 if "502" in lowered else 500
        return ClassifiedLlmError(
            error_type="upstream_server_error",
            status_code=status_code,
            user_message=f"The {provider} service returned a temporary server error (HTTP {status_code}).",
            retryable=True,
            is_daily_quota=False,
        )

    if any(tok in lowered for tok in ("connection", "connecterror", "network", "dns", "ssl")):
        return ClassifiedLlmError(
            error_type="network",
            status_code=502,
            user_message=f"Unable to reach {provider} due to a network error.",
            retryable=True,
            is_daily_quota=False,
        )

    return ClassifiedLlmError(
        error_type="provider_error",
        status_code=502,
        user_message=f"LLM generation failed on {provider} ({model}).",
        retryable=False,
        is_daily_quota=False,
    )


class LlmProviderManager:
    """
    Flexible LLM provider abstraction supporting Groq (with optional fallback model) and local Ollama.
    Centralizes rate-limit, TPD/TPM/RPM, timeout, network, and invalid-model handling.
    """

    def __init__(self) -> None:
        self.settings = get_settings()

    def get_active_metadata(self) -> LlmMetadata:
        provider = self.settings.llm_provider.lower().strip()
        if provider == "groq":
            return LlmMetadata(
                provider="groq",
                model=self.settings.groq_model,
                configured=bool(self.settings.groq_api_key.strip()),
            )
        if provider == "ollama":
            return LlmMetadata(
                provider="ollama",
                model=self.settings.ollama_model,
                configured=bool(self.settings.ollama_base_url.strip()),
            )
        return LlmMetadata(provider=provider or "unconfigured", model="", configured=False)

    def create_chat_model(
        self,
        *,
        temperature: float = 0.1,
        max_tokens: int | None = None,
        model_override: str | None = None,
    ) -> BaseChatModel:
        provider = self.settings.llm_provider.lower().strip()
        effective_max_tokens = max_tokens or self.settings.llm_max_output_tokens

        if provider == "groq":
            if not self.settings.groq_api_key.strip():
                raise ExternalProviderError(
                    "groq",
                    "GROQ_API_KEY is not configured. Set GROQ_API_KEY or switch LLM_PROVIDER=ollama.",
                    status_code=503,
                    error_type="unconfigured",
                )
            from langchain_groq import ChatGroq

            return ChatGroq(
                api_key=SecretStr(self.settings.groq_api_key),
                model=model_override or self.settings.groq_model,
                temperature=temperature,
                max_tokens=effective_max_tokens,
                timeout=self.settings.llm_timeout_seconds,
                max_retries=0,  # Managed centrally by LlmProviderManager
                stop_sequences=None,
            )

        if provider == "ollama":
            from langchain_ollama import ChatOllama

            return ChatOllama(
                base_url=self.settings.ollama_base_url,
                model=model_override or self.settings.ollama_model,
                temperature=temperature,
            )

        raise ExternalProviderError(
            "llm",
            f"Unsupported or unconfigured LLM_PROVIDER '{self.settings.llm_provider}'. "
            "Configure 'groq' or 'ollama'.",
            status_code=503,
            error_type="unconfigured",
        )

    async def _invoke_with_retries(
        self,
        *,
        provider: str,
        model_name: str,
        system_prompt: str,
        user_prompt: str,
        temperature: float,
        max_tokens: int,
        max_retries: int,
    ) -> tuple[str, LlmMetadata]:
        model = self.create_chat_model(
            temperature=temperature,
            max_tokens=max_tokens,
            model_override=model_name,
        )
        meta = LlmMetadata(provider=provider, model=model_name, configured=True)

        for attempt in range(max_retries + 1):
            try:
                response = await model.ainvoke(
                    [
                        SystemMessage(content=system_prompt),
                        HumanMessage(content=user_prompt),
                    ]
                )
                content = response.content if isinstance(response.content, str) else str(response.content)
                cleaned = strip_reasoning_blocks(content)
                if not cleaned:
                    raise ExternalProviderError(
                        provider,
                        f"Model '{model_name}' returned an empty response.",
                        status_code=502,
                        error_type="empty_response",
                    )
                return cleaned, meta
            except ExternalProviderError:
                raise
            except Exception as exc:
                classified = classify_llm_exception(exc, provider, model_name)
                logger.warning(
                    "llm_invocation_attempt_failed",
                    provider=provider,
                    model=model_name,
                    attempt=attempt + 1,
                    error_type=classified.error_type,
                    status_code=classified.status_code,
                    retryable=classified.retryable,
                    is_daily_quota=classified.is_daily_quota,
                )

                # Never repeatedly retry daily TPD exhaustion or non-recoverable errors
                if classified.retryable and attempt < max_retries:
                    if classified.retry_after_seconds is not None and classified.retry_after_seconds <= 15.0:
                        delay = classified.retry_after_seconds + random.uniform(0.1, 0.4)
                    else:
                        delay = (1.25 * (2**attempt)) + random.uniform(0.1, 0.6)
                    await asyncio.sleep(min(delay, 12.0))
                    continue

                raise ExternalProviderError(
                    provider,
                    classified.user_message,
                    status_code=classified.status_code,
                    error_type=classified.error_type,
                    retry_after_seconds=classified.retry_after_seconds,
                    is_daily_quota=classified.is_daily_quota,
                ) from exc

        raise ExternalProviderError(provider, "LLM generation failed after bounded retries.", status_code=502)

    async def generate(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.1,
        max_tokens: int | None = None,
        max_retries: int = 2,
    ) -> tuple[str, LlmMetadata]:
        meta = self.get_active_metadata()
        effective_max_tokens = max_tokens or self.settings.llm_max_output_tokens
        clean_user_prompt = deduplicate_context_lines(user_prompt)

        logger.debug(
            "llm_generate_request",
            provider=meta.provider,
            model=meta.model,
            estimated_input_tokens=estimate_tokens(system_prompt + clean_user_prompt),
            max_output_tokens=effective_max_tokens,
        )

        try:
            return await self._invoke_with_retries(
                provider=meta.provider,
                model_name=meta.model,
                system_prompt=system_prompt,
                user_prompt=clean_user_prompt,
                temperature=temperature,
                max_tokens=effective_max_tokens,
                max_retries=max_retries,
            )
        except ExternalProviderError as exc:
            fallback_model = self.settings.groq_fallback_model.strip()
            if (
                meta.provider == "groq"
                and fallback_model
                and fallback_model != meta.model
                and exc.error_type in ("tpd_exhausted", "tpm_exhausted", "invalid_model", "rate_limit")
            ):
                logger.info(
                    "llm_fallback_model_invoked",
                    primary_model=meta.model,
                    fallback_model=fallback_model,
                    reason=exc.error_type,
                )
                return await self._invoke_with_retries(
                    provider=meta.provider,
                    model_name=fallback_model,
                    system_prompt=system_prompt,
                    user_prompt=clean_user_prompt,
                    temperature=temperature,
                    max_tokens=effective_max_tokens,
                    max_retries=1,
                )
            raise

    async def generate_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.1,
        max_tokens: int | None = None,
    ) -> tuple[dict[str, Any], LlmMetadata]:
        """Generate and parse strict JSON output, with one automatic repair attempt on malformed JSON."""
        effective_max_tokens = max_tokens or self.settings.llm_max_output_tokens
        raw, meta = await self.generate(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            temperature=temperature,
            max_tokens=effective_max_tokens,
        )
        try:
            return extract_json_object(raw), meta
        except Exception as first_err:
            logger.warning(
                "llm_json_parse_retry",
                provider=meta.provider,
                model=meta.model,
                error=str(first_err),
            )
            repair_prompt = (
                "The previous response was not valid JSON. Convert and fix ONLY the JSON formatting "
                "without changing or inventing any factual content. Return valid JSON only:\n\n"
                f"{raw[:12000]}"
            )
            repaired, meta = await self.generate(
                system_prompt="You repair malformed JSON into valid JSON. Output JSON only.",
                user_prompt=repair_prompt,
                temperature=0.0,
                max_tokens=effective_max_tokens,
            )
            try:
                return extract_json_object(repaired), meta
            except Exception as second_err:
                raise ExternalProviderError(
                    meta.provider,
                    f"Model '{meta.model}' failed to produce valid structured JSON: {second_err}",
                    status_code=502,
                    error_type="invalid_json",
                ) from second_err

    async def test_connection(self) -> dict[str, Any]:
        meta = self.get_active_metadata()
        if not meta.configured:
            return {
                "ok": False,
                "provider": meta.provider,
                "model": meta.model,
                "message": "Provider credentials or endpoint not configured.",
            }
        if meta.provider == "ollama":
            try:
                async with httpx.AsyncClient(timeout=5.0) as client:
                    resp = await client.get(f"{self.settings.ollama_base_url.rstrip('/')}/api/tags")
                return {
                    "ok": resp.status_code == 200,
                    "provider": "ollama",
                    "model": meta.model,
                    "message": "Ollama reachable" if resp.status_code == 200 else f"HTTP {resp.status_code}",
                }
            except Exception as exc:
                return {"ok": False, "provider": "ollama", "model": meta.model, "message": str(exc)}

        try:
            reply, _ = await self.generate(
                system_prompt="Reply with OK.",
                user_prompt="Health check",
                temperature=0.0,
                max_tokens=32,
                max_retries=0,
            )
            return {"ok": bool(reply), "provider": meta.provider, "model": meta.model, "message": "Connected"}
        except Exception as exc:
            return {"ok": False, "provider": meta.provider, "model": meta.model, "message": str(exc)}
