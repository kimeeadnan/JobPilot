"""Provider-agnostic LLM wrapper.

Tools only ever call two methods:
    client.complete(prompt, system=...)            -> str
    client.structured(prompt, Schema, system=...)  -> Schema instance

Each provider subclass implements one private method, `_generate`. That is the
only provider-specific code, so swapping Gemini for OpenAI/Ollama later means
adding one small class, not touching the tools.
"""

from __future__ import annotations

import logging
import re
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import TypeVar

from pydantic import BaseModel, ValidationError

from jobpilot.config import ConfigError, Settings, get_settings
from jobpilot.llm import prompts

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)


class LLMError(Exception):
    """The LLM could not be reached or gave no usable answer. The message is safe to show to users."""


class StructuredOutputError(LLMError):
    """The LLM kept returning output that failed schema validation."""


@dataclass
class LLMResponse:
    text: str
    input_tokens: int = 0
    output_tokens: int = 0


@dataclass
class Usage:
    """Running totals, used later for the cost/speed metrics in the eval."""

    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    seconds: float = 0.0


class LLMClient(ABC):
    def __init__(self, model: str, max_retries: int = 2) -> None:
        self.model = model
        self.max_retries = max_retries
        self.usage = Usage()

    @abstractmethod
    def _generate(self, prompt: str, *, system: str | None, json_mode: bool, temperature: float) -> LLMResponse:
        """Send one request to the provider. Subclasses implement this."""

    def _call(self, prompt: str, *, system: str | None, json_mode: bool, temperature: float) -> str:
        start = time.perf_counter()
        resp = self._generate(prompt, system=system, json_mode=json_mode, temperature=temperature)
        elapsed = time.perf_counter() - start

        self.usage.calls += 1
        self.usage.input_tokens += resp.input_tokens
        self.usage.output_tokens += resp.output_tokens
        self.usage.seconds += elapsed
        logger.debug(
            "LLM call model=%s in=%d out=%d %.2fs", self.model, resp.input_tokens, resp.output_tokens, elapsed
        )
        return resp.text

    def complete(self, prompt: str, *, system: str | None = None, temperature: float = 0.0) -> str:
        """Free-text answer (e.g. a score explanation or cover letter)."""
        text = self._call(prompt, system=system, json_mode=False, temperature=temperature).strip()
        if not text:
            raise LLMError("The model returned an empty answer.")
        return text

    def structured(
        self,
        prompt: str,
        schema: type[T],
        *,
        system: str | None = None,
        temperature: float = 0.0,
    ) -> T:
        """Return a validated `schema` instance.

        If the model returns invalid JSON or JSON that fails validation, we
        send the error back and ask it to fix its answer, up to max_retries times.
        """
        base_prompt = f"{prompt}\n\n{prompts.json_instructions(schema)}"
        current_prompt = base_prompt
        last_error: ValidationError | None = None

        for attempt in range(self.max_retries + 1):
            raw = self._call(current_prompt, system=system, json_mode=True, temperature=temperature)
            try:
                return schema.model_validate_json(_strip_code_fences(raw))
            except ValidationError as err:
                last_error = err
                logger.warning("Invalid %s output (attempt %d): %s", schema.__name__, attempt + 1, err)
                current_prompt = base_prompt + "\n\n" + prompts.RETRY_TEMPLATE.format(previous=raw, errors=err)

        raise StructuredOutputError(
            f"{schema.__name__} still invalid after {self.max_retries + 1} attempts: {last_error}"
        )


def _strip_code_fences(text: str) -> str:
    """Some models wrap JSON in ```json ... ``` even when told not to."""
    text = text.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1] if "\n" in text else ""
        if text.rstrip().endswith("```"):
            text = text.rstrip()[:-3]
    return text.strip()


RATE_LIMIT_RETRIES = 3
RETRYABLE_CODES = {429, 500, 502, 503, 504}
REQUEST_TIMEOUT_SECONDS = 120  # the SDK default is to wait forever
MAX_RATE_LIMIT_WAIT = 90.0  # told to wait longer than this -> give up and say so
DEFAULT_RETRY_SECONDS = 20.0
OVERLOAD_BACKOFF_SECONDS = 5.0  # 5s, 10s, 20s
NETWORK_RETRIES = 1
NETWORK_BACKOFF_SECONDS = 2.0


def _retry_delay(message: str) -> float:
    """Free-tier 429 errors say e.g. 'Please retry in 11.3s'. Use that, plus a small buffer."""
    found = re.search(r"retry in ([\d.]+)s", message)
    return float(found.group(1)) + 1 if found else DEFAULT_RETRY_SECONDS


def _is_network_error(err: Exception) -> bool:
    """Timeouts, DNS failures, dropped connections. Matched by name because the SDK may use
    either httpx or httpx2, whose classes are unrelated."""
    return any(c.__name__ == "TransportError" for c in type(err).__mro__)


def _friendly_api_error(code: int, message: str, model: str) -> str:
    if code in (401, 403) or "API key" in message:
        return "Gemini rejected the API key. Check GEMINI_API_KEY."
    if code == 404:
        return f"Gemini model {model!r} is not available. Set GEMINI_MODEL to a current model."
    if code == 429:
        return "Gemini quota used up. Wait a while (daily limits reset at midnight Pacific time) and try again."
    if code >= 500:
        return f"Gemini is overloaded or down (error {code}). Try again in a few minutes."
    return f"Gemini error {code}: {message}"


class GeminiClient(LLMClient):
    def __init__(self, api_key: str, model: str, max_retries: int = 2) -> None:
        super().__init__(model, max_retries)
        from google import genai  # imported here so tests don't need the SDK configured
        from google.genai import types

        self._types = types
        # v1beta is required for system_instruction (the v1 endpoint rejects it).
        self._client = genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(api_version="v1beta", timeout=REQUEST_TIMEOUT_SECONDS * 1000),
        )

    def _generate(self, prompt: str, *, system: str | None, json_mode: bool, temperature: float) -> LLMResponse:
        from google.genai import errors

        config = self._types.GenerateContentConfig(
            system_instruction=system,
            temperature=temperature,
            response_mime_type="application/json" if json_mode else "text/plain",
        )
        for attempt in range(RATE_LIMIT_RETRIES + 1):
            try:
                resp = self._client.models.generate_content(model=self.model, contents=prompt, config=config)
                break
            except errors.APIError as err:
                # 429 = rate limit, 5xx = Gemini overloaded. Both are temporary, so wait and retry.
                # A daily quota won't come back in seconds, so don't wait for that one.
                wait = _retry_delay(str(err)) if err.code == 429 else OVERLOAD_BACKOFF_SECONDS * 2**attempt
                daily = err.code == 429 and "PerDay" in str(err)
                give_up = err.code not in RETRYABLE_CODES or daily or wait > MAX_RATE_LIMIT_WAIT
                if give_up or attempt == RATE_LIMIT_RETRIES:
                    raise LLMError(_friendly_api_error(err.code, err.message or str(err), self.model)) from err
                logger.warning("Gemini error %s, waiting %.0fs (retry %d)", err.code, wait, attempt + 1)
                time.sleep(wait)
            except Exception as err:
                if not _is_network_error(err):
                    raise
                if attempt >= NETWORK_RETRIES:
                    raise LLMError("Could not reach Gemini. Check your internet connection and try again.") from err
                logger.warning("Network error %s (retry %d)", type(err).__name__, attempt + 1)
                time.sleep(NETWORK_BACKOFF_SECONDS)
        meta = resp.usage_metadata
        return LLMResponse(
            text=resp.text or "",
            input_tokens=(meta.prompt_token_count or 0) if meta else 0,
            output_tokens=(meta.candidates_token_count or 0) if meta else 0,
        )


def get_client(settings: Settings | None = None) -> LLMClient:
    """Build the client for the provider chosen in .env (LLM_PROVIDER)."""
    settings = settings or get_settings()

    if settings.llm_provider == "gemini":
        if not settings.gemini_api_key:
            raise ConfigError("GEMINI_API_KEY is not set. Copy .env.example to .env and add your key.")
        return GeminiClient(settings.gemini_api_key, settings.gemini_model, settings.llm_max_retries)

    raise ConfigError(f"No client for provider {settings.llm_provider!r}")
