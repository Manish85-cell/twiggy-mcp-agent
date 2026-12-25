"""Genie's client for the /mcp server, plus tool schema conversion for LLMs.

The MCP SDK (2.x) speaks HTTP through httpx2, so a custom client must be an
httpx2.AsyncClient (for tests: httpx2.ASGITransport).
"""
import json
import os
import time
from contextlib import asynccontextmanager
from typing import Any
from urllib.parse import urlsplit

import httpx2
from mcp.client.session import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.shared.exceptions import MCPError

from app.config import settings

_LOOPBACK = {"127.0.0.1", "localhost", "::1"}
MCP_TIMEOUT_SECONDS = 30.0


def resolve_mcp_url(server_port: int | None = None) -> str:
    """LOCAL_MCP_URL, else this process on PORT / the port the request arrived on."""
    if settings.LOCAL_MCP_URL:
        return settings.LOCAL_MCP_URL
    port = os.getenv("PORT") or server_port or settings.PORT
    return f"http://127.0.0.1:{port}/mcp"


def _headers_for(url: str, token: str) -> dict[str, str]:
    headers = {"Authorization": f"Bearer {token}"}
    hosts = [h.strip() for h in settings.ALLOWED_HOSTS.split(",") if h.strip()]
    # A loopback call must still pass the server's Host check on a deployment.
    if urlsplit(url).hostname in _LOOPBACK and hosts and "*" not in hosts:
        headers["Host"] = hosts[0].split("://")[-1].rstrip("/").replace(":*", "")
    return headers


class TwiggyMCPClient:
    def __init__(
        self,
        token: str,
        mcp_url: str | None = None,
        http_client: httpx2.AsyncClient | None = None,
    ) -> None:
        self.url = mcp_url or resolve_mcp_url()
        self._token = token
        self._http_client = http_client
        self._context = None
        self._session: ClientSession | None = None

    @asynccontextmanager
    async def _connect(self):
        headers = _headers_for(self.url, self._token)
        owned = self._http_client is None
        # trust_env=False: never send a user's token through an environment proxy.
        client = self._http_client or httpx2.AsyncClient(
            timeout=MCP_TIMEOUT_SECONDS, trust_env=False
        )
        previous = {name: client.headers.get(name) for name in headers}
        client.headers.update(headers)
        try:
            async with streamable_http_client(self.url, http_client=client) as streams:
                async with ClientSession(streams[0], streams[1]) as session:
                    await session.initialize()
                    self._session = session
                    yield self
        finally:
            self._session = None
            if owned:
                await client.aclose()
            else:
                for name, value in previous.items():
                    if value is None:
                        client.headers.pop(name, None)
                    else:
                        client.headers[name] = value

    async def __aenter__(self) -> "TwiggyMCPClient":
        self._context = self._connect()
        return await self._context.__aenter__()

    async def __aexit__(self, exc_type, exc, traceback) -> bool | None:
        return await self._context.__aexit__(exc_type, exc, traceback)

    async def list_tools(self) -> list[dict]:
        result = await self._session.list_tools()
        return [
            {
                "name": tool.name,
                "description": tool.description or "",
                "input_schema": tool.input_schema,
            }
            for tool in result.tools
        ]

    async def call_tool(self, name: str, arguments: dict) -> dict:
        started = time.perf_counter()
        try:
            response = await self._session.call_tool(name, arguments)
        except MCPError as exc:  # e.g. the model invented a tool name
            response = None
            result = {"ok": False, "error_code": "INVALID_TOOL_CALL", "message": str(exc)[:500]}
        duration_ms = int((time.perf_counter() - started) * 1000)
        if response is not None:
            result = response.structured_content
        if response is not None and (response.is_error or not isinstance(result, dict)):
            text = " ".join(getattr(block, "text", "") for block in response.content)
            try:
                result = json.loads(text)
            except ValueError:
                result = None
            if response.is_error or not isinstance(result, dict):
                result = {"ok": False, "error_code": "INVALID_TOOL_CALL", "message": text[:500]}
        # Drop nulls: they are noise for the model and the UI.
        result = {key: value for key, value in result.items() if value is not None}
        ok = bool(result.get("ok"))
        return {
            "tool": name,
            "args": arguments,
            "result": result,
            "ok": ok,
            "duration_ms": duration_ms,
            "summary": summarize_result(name, result),
        }


def summarize_result(name: str, result: dict) -> str:
    if not result.get("ok"):
        return result.get("message") or result.get("error_code") or "Tool call failed"
    if name == "search_restaurants":
        return f"Found {result.get('count', 0)} restaurant(s)"
    if name == "get_menu":
        restaurant = result.get("restaurant", {}).get("name", "restaurant")
        return f"Loaded {len(result.get('dishes', []))} dishes from {restaurant}"
    if name in ("add_to_cart", "update_cart_item", "clear_cart", "view_cart"):
        return f"Cart: {result.get('item_count', 0)} item(s), ₹{result.get('total_amount', 0)}"
    if name == "preview_order":
        return f"Preview ready: ₹{result.get('total_amount')}, ETA {result.get('eta_minutes')} min"
    return f"Order {result.get('order_id')}: {result.get('status')}"


# ---------------------------------------------------------------- schema conversion


def _clean_schema(schema: dict, definitions: dict, *, openai: bool) -> dict:
    """Keep only the JSON Schema subset that Gemini and OpenAI-style APIs accept."""
    if "$ref" in schema:
        target = definitions.get(schema["$ref"].rsplit("/", 1)[-1], {})
        schema = target | {k: v for k, v in schema.items() if k != "$ref"}

    nullable = False
    variants = schema.get("anyOf") or schema.get("oneOf")
    if variants:
        real = [v for v in variants if v.get("type") != "null"]
        nullable = len(real) != len(variants)
        outer = {k: v for k, v in schema.items() if k not in ("anyOf", "oneOf")}
        schema = (real[0] if real else {"type": "string"}) | outer

    cleaned: dict[str, Any] = {}
    kind = schema.get("type") or ("object" if "properties" in schema else "string")
    if isinstance(kind, list):
        nullable = nullable or "null" in kind
        kind = next((k for k in kind if k != "null"), "string")
    cleaned["type"] = kind
    for key in ("description", "enum", "minimum", "maximum"):
        if key in schema:
            cleaned[key] = schema[key]
    if kind == "object":
        cleaned["properties"] = {
            name: _clean_schema(prop, definitions, openai=openai)
            for name, prop in schema.get("properties", {}).items()
        }
        if schema.get("required"):
            cleaned["required"] = list(schema["required"])
    if kind == "array":
        cleaned["items"] = _clean_schema(schema.get("items", {}), definitions, openai=openai)
    if nullable:
        if openai:
            cleaned["type"] = [kind, "null"]
        else:
            cleaned["nullable"] = True
    return cleaned


def _parameters(tool: dict, *, openai: bool) -> dict:
    schema = tool.get("input_schema") or {"type": "object", "properties": {}}
    return _clean_schema(schema, schema.get("$defs", {}), openai=openai)


def mcp_schema_to_gemini_declarations(tools: list[dict]) -> list[dict]:
    declarations = []
    for tool in tools:
        declaration = {"name": tool["name"], "description": tool["description"]}
        parameters = _parameters(tool, openai=False)
        if parameters.get("properties"):
            declaration["parameters"] = parameters
        declarations.append(declaration)
    return declarations


def mcp_schema_to_openai_tools(tools: list[dict]) -> list[dict]:
    return [
        {
            "type": "function",
            "function": {
                "name": tool["name"],
                "description": tool["description"],
                "parameters": _parameters(tool, openai=True),
            },
        }
        for tool in tools
    ]
