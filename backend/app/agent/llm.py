"""LLM backends with manual tool calling: Gemini, Groq and OpenRouter.

Neutral message format passed to a backend:
  {"role": "user", "text": str}
  {"role": "assistant", "text": str, "raw": <provider message or None>}
  {"role": "tool", "results": [{"id": str | None, "name": str, "response": dict}]}
"""
import asyncio
import json
import logging
import random
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from typing import Any, Protocol

import httpx
import httpx2
from google import genai
from google.genai import errors, types

from app.agent.mcp_client import mcp_schema_to_gemini_declarations, mcp_schema_to_openai_tools
from app.config import settings

logger = logging.getLogger(__name__)

MAX_RETRIES = 4
RETRYABLE_STATUS = {429, 500, 502, 503, 504}
MAX_RETRY_DELAY_SECONDS = 30.0
REQUEST_TIMEOUT_SECONDS = 60.0

OPENAI_COMPATIBLE = {
    "groq": ("https://api.groq.com/openai/v1/chat/completions", "GROQ_API_KEY"),
    "openrouter": ("https://openrouter.ai/api/v1/chat/completions", "OPENROUTER_API_KEY"),
}
# Used when LLM_PROVIDER is switched but LLM_MODEL still names a Gemini model.
DEFAULT_OPEN_MODEL = "openai/gpt-oss-120b"


class LLMError(Exception):
    """The model could not be reached or returned nothing usable."""


@dataclass
class ToolCallRequest:
    id: str | None
    name: str
    args: dict = field(default_factory=dict)


@dataclass
class LLMResponse:
    text: str
    tool_calls: list[ToolCallRequest]
    raw_assistant_message: Any
    input_tokens: int
    output_tokens: int
    model: str


class LLMBackend(Protocol):
    model: str

    async def generate(
        self, system_prompt: str, messages: list[dict], tools: list[dict]
    ) -> LLMResponse: ...

    async def aclose(self) -> None: ...


# USD per 1M tokens (input, output), list prices checked December 2026.
_PRICES: dict[str, tuple[float, float]] = {
    "gemini-helium": (1.50, 7.50),
    "gemini-3.5-flash-lite": (0.30, 2.50),
    "gemini-3.1-flash-lite": (0.25, 1.50),
    "gemini-2.5-flash-lite": (0.10, 0.40),
    "openai/gpt-oss-120b": (0.15, 0.60),
    "openai/gpt-oss-20b": (0.075, 0.30),
    "llama-3.3-70b-versatile": (0.59, 0.79),
    "llama-3.1-8b-instant": (0.05, 0.08),
}
# Introductory pricing that changes on 1 January 2027.
_INTRO_MODELS = {"gemini-3.8-flash", "gemini-3.6-flash"}
_INTRO_ENDS = date(2027, 1, 1)


def _price_for(model: str, today: date | None = None) -> tuple[float, float] | None:
    name = model.lower().removeprefix("models/").removeprefix("google/")
    if name in _INTRO_MODELS:
        today = today or datetime.now(timezone.utc).date()
        return (0.75, 3.75) if today < _INTRO_ENDS else (1.50, 7.50)
    return _PRICES.get(name)


def is_priced(model: str) -> bool:
    return _price_for(model) is not None


def estimate_cost_usd(model: str, input_tokens: int, output_tokens: int) -> float:
    """Paid-tier list price; ignores caching discounts. Unknown models return 0.0."""
    price = _price_for(model)
    if price is None:
        return 0.0
    return round((input_tokens * price[0] + output_tokens * price[1]) / 1_000_000, 6)


async def _backoff(attempt: int, suggested: float | None = None) -> None:
    delay = suggested if suggested is not None else 2.0**attempt + random.uniform(0, 0.5)
    await asyncio.sleep(min(delay, MAX_RETRY_DELAY_SECONDS))


def _suggested_delay(details: Any) -> float | None:
    """Read Google's RetryInfo hint, e.g. "retryDelay": "17s"."""
    match = re.search(r"retryDelay['\"]?\s*:\s*['\"](\d+(?:\.\d+)?)s", str(details))
    return float(match.group(1)) if match else None


class GeminiLLMBackend:
    def __init__(self, model: str | None = None, client: Any = None) -> None:
        self.model = model or settings.LLM_MODEL
        if client is None:
            if not settings.GEMINI_API_KEY:
                raise LLMError("GEMINI_API_KEY is not set in backend/.env")
            client = genai.Client(
                api_key=settings.GEMINI_API_KEY,
                http_options=types.HttpOptions(timeout=int(REQUEST_TIMEOUT_SECONDS * 1000)),
            )
        self._client = client

    @staticmethod
    def _contents(messages: list[dict]) -> list:
        contents = []
        for message in messages:
            if message["role"] == "user":
                contents.append(
                    types.Content(role="user", parts=[types.Part.from_text(text=message["text"])])
                )
            elif message["role"] == "assistant":
                if message.get("raw") is not None:
                    # The exact object the model returned, thought signatures included.
                    contents.append(message["raw"])
                elif message.get("text"):
                    contents.append(
                        types.Content(
                            role="model", parts=[types.Part.from_text(text=message["text"])]
                        )
                    )
            else:
                parts = [
                    types.Part(
                        function_response=types.FunctionResponse(
                            id=result.get("id"), name=result["name"], response=result["response"]
                        )
                    )
                    for result in message["results"]
                ]
                contents.append(types.Content(role="user", parts=parts))
        if not messages or messages[-1]["role"] == "assistant":
            raise LLMError("A request must end with a user or tool message")
        return contents

    async def generate(
        self, system_prompt: str, messages: list[dict], tools: list[dict]
    ) -> LLMResponse:
        # No temperature / top_p / top_k: Gemini 3.x deprecates them.
        config = types.GenerateContentConfig(
            system_instruction=system_prompt,
            tools=[types.Tool(function_declarations=mcp_schema_to_gemini_declarations(tools))]
            if tools
            else None,
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
        )
        contents = self._contents(messages)
        input_tokens = output_tokens = 0
        for attempt in range(MAX_RETRIES + 1):
            try:
                response = await self._client.aio.models.generate_content(
                    model=self.model, contents=contents, config=config
                )
            except errors.APIError as exc:
                if exc.code in RETRYABLE_STATUS and attempt < MAX_RETRIES:
                    logger.warning("Gemini %s; retry %d", exc.code, attempt + 1)
                    await _backoff(attempt, _suggested_delay(exc.details))
                    continue
                raise LLMError(f"Gemini request failed ({exc.code}): {exc.message}") from exc
            except (httpx.TransportError, httpx2.TransportError) as exc:
                # google-genai may use either HTTP library underneath.
                if attempt < MAX_RETRIES:
                    await _backoff(attempt)
                    continue
                raise LLMError(f"Gemini is unreachable: {exc}") from exc

            usage = response.usage_metadata
            if usage is not None:
                input_tokens += usage.prompt_token_count or 0
                # Thinking tokens are billed as output.
                output_tokens += (usage.candidates_token_count or 0) + (
                    usage.thoughts_token_count or 0
                )
            candidate = response.candidates[0] if response.candidates else None
            content = candidate.content if candidate else None
            parts = (content.parts or []) if content else []
            calls = [
                ToolCallRequest(
                    id=p.function_call.id,
                    name=p.function_call.name,
                    args=dict(p.function_call.args or {}),
                )
                for p in parts
                if p.function_call
            ]
            text = "".join(p.text for p in parts if p.text and not p.thought).strip()
            if calls or text:
                return LLMResponse(text, calls, content, input_tokens, output_tokens, self.model)
            reason = candidate.finish_reason if candidate else "no candidate"
            if attempt < MAX_RETRIES:
                logger.warning("Empty Gemini response (%s); retry %d", reason, attempt + 1)
                await _backoff(attempt, 0.5)
                continue
            raise LLMError(f"Gemini returned an empty response ({reason})")
        raise LLMError("Gemini request failed")

    async def aclose(self) -> None:
        close = getattr(getattr(self._client, "aio", None), "aclose", None)
        if close is not None:
            await close()


class OpenAICompatibleLLMBackend:
    def __init__(
        self,
        provider: str,
        model: str | None = None,
        api_key: str | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.url, key_name = OPENAI_COMPATIBLE[provider]
        configured = model or settings.LLM_MODEL
        self.model = (
            DEFAULT_OPEN_MODEL if configured.startswith("gemini") else configured
        )
        key = api_key or getattr(settings, key_name)
        if not key:
            raise LLMError(f"{key_name} is not set in backend/.env")
        self._client = httpx.AsyncClient(
            headers={"Authorization": f"Bearer {key}"},
            timeout=REQUEST_TIMEOUT_SECONDS,
            transport=transport,
        )

    @staticmethod
    def _messages(system_prompt: str, messages: list[dict]) -> list[dict]:
        converted = [{"role": "system", "content": system_prompt}]
        for message in messages:
            if message["role"] == "user":
                converted.append({"role": "user", "content": message["text"]})
            elif message["role"] == "assistant":
                converted.append(
                    message.get("raw") or {"role": "assistant", "content": message["text"]}
                )
            else:
                converted.extend(
                    {
                        "role": "tool",
                        "tool_call_id": result.get("id"),
                        "content": json.dumps(result["response"], ensure_ascii=False),
                    }
                    for result in message["results"]
                )
        return converted

    async def generate(
        self, system_prompt: str, messages: list[dict], tools: list[dict]
    ) -> LLMResponse:
        body: dict[str, Any] = {
            "model": self.model,
            "messages": self._messages(system_prompt, messages),
        }
        if tools:
            body["tools"] = mcp_schema_to_openai_tools(tools)
        for attempt in range(MAX_RETRIES + 1):
            try:
                response = await self._client.post(self.url, json=body)
            except httpx.TransportError as exc:
                if attempt < MAX_RETRIES:
                    await _backoff(attempt)
                    continue
                raise LLMError(f"LLM provider is unreachable: {exc}") from exc

            # Groq reports a malformed tool call as a 400; a second try usually works.
            retryable = response.status_code in RETRYABLE_STATUS or (
                response.status_code == 400 and "tool_use_failed" in response.text
            )
            if retryable and attempt < MAX_RETRIES:
                try:
                    suggested = float(response.headers["retry-after"])
                except (KeyError, ValueError):
                    suggested = None
                await _backoff(attempt, suggested)
                continue
            if response.status_code != 200:
                raise LLMError(
                    f"LLM request failed ({response.status_code}): {response.text[:300]}"
                )

            data = response.json()
            try:
                message = data["choices"][0]["message"]
            except (KeyError, IndexError) as exc:
                raise LLMError("LLM returned no choices") from exc
            calls = []
            for call in message.get("tool_calls") or []:
                try:
                    args = json.loads(call["function"].get("arguments") or "{}")
                except ValueError:
                    args = {}
                calls.append(
                    ToolCallRequest(call["id"], call["function"]["name"], args or {})
                )
            raw = {"role": "assistant", "content": message.get("content")}
            if message.get("tool_calls"):
                raw["tool_calls"] = message["tool_calls"]
            usage = data.get("usage") or {}
            return LLMResponse(
                (message.get("content") or "").strip(),
                calls,
                raw,
                usage.get("prompt_tokens", 0),
                usage.get("completion_tokens", 0),
                self.model,
            )
        raise LLMError("LLM request failed")

    async def aclose(self) -> None:
        await self._client.aclose()


def get_llm_backend() -> LLMBackend:
    provider = settings.LLM_PROVIDER.strip().lower()
    if provider == "gemini":
        return GeminiLLMBackend()
    if provider in OPENAI_COMPATIBLE:
        return OpenAICompatibleLLMBackend(provider)
    raise LLMError(f"Unknown LLM_PROVIDER '{settings.LLM_PROVIDER}'")
