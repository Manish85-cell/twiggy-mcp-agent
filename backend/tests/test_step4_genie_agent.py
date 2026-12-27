"""Step 4: Genie, its gates and the chat API.

Deterministic tests use a scripted LLM against the real /mcp server over HTTP.
Set RUN_LIVE_LLM_TESTS=1 to also run intents against the configured real model.
"""
import asyncio
import json
import os
import tempfile
from contextlib import asynccontextmanager
from datetime import date, datetime, timezone
from pathlib import Path
from types import SimpleNamespace

# Must run before importing the app: tests never touch the database in backend/.env.
_TEST_DB = Path(tempfile.mkdtemp(prefix="twiggy-test-")) / "test.db"
os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{_TEST_DB.as_posix()}"
os.environ["JWT_SECRET"] = "test-only-secret-that-is-at-least-32-bytes-long"
os.environ["JWT_ALGORITHM"] = "HS256"

import httpx  # noqa: E402
import httpx2  # noqa: E402
import pytest  # noqa: E402
import pytest_asyncio  # noqa: E402
import uvicorn  # noqa: E402
from google.genai import errors, types  # noqa: E402

from app.agent import context, genie, llm  # noqa: E402
from app.agent.llm import LLMResponse, ToolCallRequest  # noqa: E402
from app.agent.mcp_client import (  # noqa: E402
    TwiggyMCPClient,
    mcp_schema_to_gemini_declarations,
    mcp_schema_to_openai_tools,
    resolve_mcp_url,
)
from app.config import settings  # noqa: E402
from app.database import SessionLocal  # noqa: E402
from app.main import app  # noqa: E402
from app.models import User  # noqa: E402
from app.routers.chat import get_chat_llm  # noqa: E402
from app.services import simulator  # noqa: E402

pytestmark = pytest.mark.asyncio

LIVE = os.getenv("RUN_LIVE_LLM_TESTS") == "1"
INTENTS_FILE = Path(__file__).resolve().parents[2] / "twiggy_genie_v1" / "intents.json"


# ---------------------------------------------------------------- fakes and fixtures


class FakeLLMBackend:
    """Replays a script. A step is a string (final reply) or a list of (tool, args)."""

    model = "gemini-3.8-flash"

    def __init__(self, *steps) -> None:
        self.steps = list(steps)
        self.requests: list[tuple[str, list[dict], list[dict]]] = []

    async def generate(self, system_prompt, messages, tools):
        self.requests.append((system_prompt, list(messages), tools))
        step = self.steps.pop(0)
        if isinstance(step, str):
            return LLMResponse(step, [], None, 100, 20, self.model)
        calls = [ToolCallRequest(f"call-{i}", name, args) for i, (name, args) in enumerate(step)]
        return LLMResponse("", calls, {"step": len(self.requests)}, 100, 20, self.model)

    async def aclose(self):
        pass


@pytest.fixture(autouse=True)
def isolated_settings(monkeypatch):
    monkeypatch.setattr(simulator, "TRANSITION_DELAYS", [30.0] * 4)
    monkeypatch.setattr(settings, "ALLOWED_HOSTS", "*")
    monkeypatch.setattr(settings, "LOCAL_MCP_URL", "")
    monkeypatch.delenv("PORT", raising=False)
    context._weather_cache.clear()
    if not LIVE:

        async def offline(lat, lng):
            raise httpx.ConnectError("offline")

        monkeypatch.setattr(context, "_fetch_weather", offline)
    yield
    app.dependency_overrides.clear()


@pytest_asyncio.fixture
async def base_url():
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=0, log_level="warning", lifespan="on")
    )
    task = asyncio.create_task(server.serve())
    while not server.started:
        if task.done():
            task.result()
        await asyncio.sleep(0.02)
    port = server.servers[0].sockets[0].getsockname()[1]
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        await asyncio.wait_for(task, timeout=15)


@asynccontextmanager
async def new_user(base_url, diet="veg", allergens=(), city="Bengaluru", budget=500):
    async with httpx.AsyncClient(base_url=base_url, timeout=120) as http:
        response = await http.post(
            "/api/eval/token",
            json={"diet": diet, "allergens": list(allergens), "city": city, "budget": budget},
        )
        body = response.json()
        http.headers["Authorization"] = f"Bearer {body['token']}"
        http.user_id, http.token = body["user_id"], body["token"]
        yield http


async def chat(http, message, backend=None, session_id="s1") -> dict:
    if backend is not None:
        app.dependency_overrides[get_chat_llm] = lambda: backend
    response = await http.post("/api/chat", json={"message": message, "session_id": session_id})
    assert response.status_code == 200, response.text
    return response.json()


async def order_count(http) -> int:
    return len((await http.get("/api/orders")).json())


async def cart_items(http) -> list[dict]:
    return (await http.get("/api/cart")).json()["items"]


ORDER_D0001 = [
    [("search_restaurants", {"query": "dosa", "max_price": 400})],
    [("add_to_cart", {"dish_id": "D0001"})],
    [("preview_order", {})],
]


# ---------------------------------------------------------------- pure units


async def test_schema_conversion():
    tools = [
        {
            "name": "search",
            "description": "Search",
            "input_schema": {
                "$schema": "x",
                "title": "Args",
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "city": {"anyOf": [{"type": "string", "maxLength": 9}, {"type": "null"}],
                             "default": None, "title": "City"},
                    "limit": {"type": "integer", "default": 8, "minimum": 1},
                },
            },
        },
        {"name": "view", "description": "View", "input_schema": {"type": "object", "properties": {}}},
    ]
    gemini = mcp_schema_to_gemini_declarations(tools)
    assert gemini[0]["parameters"]["properties"]["city"] == {"type": "string", "nullable": True}
    assert "parameters" not in gemini[1]
    for forbidden in ("anyOf", "$schema", "additionalProperties", "title", "default"):
        assert forbidden not in json.dumps(gemini)
    for declaration in gemini:
        types.FunctionDeclaration(**declaration)  # the SDK accepts it
    openai = mcp_schema_to_openai_tools(tools)
    assert openai[0]["function"]["parameters"]["properties"]["city"]["type"] == ["string", "null"]


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("yes", True), ("Yes, confirm!", True), ("go ahead", True), ("haan order kar do", True),
        ("yes place the order", True), ("yes confirm ₹3,430", True), ("theek hai haan", True),
        ("no", False), ("yes but make it two", False), ("haan nahi", False), ("is it ok?", False),
        ("don't place it", False), ("make it two", False), ("cancel my order", False),
        ("order 10 paneer biryanis", False), ("yes 5", False), ("ok", False), ("ok thanks", False),
        ("ok go ahead", True), ("place the order", True), ("thank you", False),
    ],
)
async def test_confirmation_detection(message, expected):
    assert genie.is_explicit_confirmation(message, 3430) is expected


async def test_stated_allergens_and_budget():
    assert genie.stated_allergens(["no peanuts, I am vegetarian"]) == ["peanut"]
    assert genie.stated_allergens(["without dairy", "I'm allergic to soy and eggs"]) == [
        "dairy", "soy", "egg",
    ]
    assert genie.stated_allergens(["gluten-free please", "no onion", "paneer please"]) == ["gluten"]
    assert genie.stated_allergens(["egg nahi chahiye", "bina peanut ke"]) == ["egg", "peanut"]
    assert genie.stated_allergens(["mujhe soy se allergy hai"]) == ["soy"]
    assert genie.stated_max_total("a dessert under ₹150") == 150
    assert genie.stated_max_total("under 300 minutes") is None
    assert genie.stated_max_total("spicy, under 30 minutes") is None
    assert genie.stated_max_total("250 ke andar kuch") == 250


async def test_meal_periods_weather_and_cost():
    at = lambda hour: context.meal_context(datetime(2026, 1, 1, hour, 0, tzinfo=context.IST))
    assert [at(h)["meal_period"] for h in (8, 13, 17, 20, 23, 2)] == [
        "Breakfast", "Lunch", "Evening Snacks", "Dinner", "Late Night", "Late Night",
    ]
    assert context.meal_context(datetime(2026, 1, 1, 3, 0, tzinfo=timezone.utc))[
        "local_time"
    ] == "08:30 IST"
    assert context.describe_weather(25, 1.2, 61)["condition"] == "Rainy"
    assert context.describe_weather(35, 0, 0)["condition"] == "Hot"
    assert context.describe_weather(15, 0, 0)["condition"] == "Cool"
    assert llm._price_for("gemini-3.8-flash", date(2026, 12, 31)) == (0.75, 3.75)
    assert llm._price_for("gemini-3.8-flash", date(2027, 1, 1)) == (1.50, 7.50)
    assert llm.estimate_cost_usd("unknown-model", 1000, 1000) == 0.0


async def test_mcp_url_resolution(monkeypatch):
    assert resolve_mcp_url(9999) == "http://127.0.0.1:9999/mcp"
    monkeypatch.setenv("PORT", "10000")
    assert resolve_mcp_url(9999) == "http://127.0.0.1:10000/mcp"
    monkeypatch.setattr(settings, "LOCAL_MCP_URL", "http://mcp.internal/mcp")
    assert resolve_mcp_url(9999) == "http://mcp.internal/mcp"


# ---------------------------------------------------------------- LLM backends


def _gemini_reply(parts):
    return types.GenerateContentResponse(
        candidates=[types.Candidate(content=types.Content(role="model", parts=parts))],
        usage_metadata=types.GenerateContentResponseUsageMetadata(
            prompt_token_count=10, candidates_token_count=5, thoughts_token_count=7
        ),
    )


async def test_gemini_backend_rules(monkeypatch):
    call = types.Part(
        function_call=types.FunctionCall(id="abc", name="view_cart", args={}),
        thought_signature=b"signature",
    )
    seen = []

    class Models:
        outcomes = [
            errors.ClientError(429, {"error": {"message": "slow down"}}),
            errors.ServerError(503, {"error": {"message": "busy"}}),
            _gemini_reply([call]),
            _gemini_reply([types.Part(text="Done")]),
        ]

        async def generate_content(self, **kwargs):
            seen.append(kwargs)
            outcome = self.outcomes.pop(0)
            if isinstance(outcome, Exception):
                raise outcome
            return outcome

    async def no_wait(*args):
        pass

    monkeypatch.setattr(llm, "_backoff", no_wait)
    backend = llm.GeminiLLMBackend(
        model="gemini-3.8-flash", client=SimpleNamespace(aio=SimpleNamespace(models=Models()))
    )
    messages = [{"role": "user", "text": "hi"}]
    tools = [{"name": "view_cart", "description": "d",
              "input_schema": {"type": "object", "properties": {}}}]
    first = await backend.generate("system", messages, tools)
    assert first.tool_calls == [ToolCallRequest("abc", "view_cart", {})]
    assert first.output_tokens == 12

    messages += [
        {"role": "assistant", "text": "", "raw": first.raw_assistant_message},
        {"role": "tool", "results": [{"id": "abc", "name": "view_cart", "response": {"ok": True}}]},
    ]
    assert (await backend.generate("system", messages, tools)).text == "Done"
    config, contents = seen[-1]["config"], seen[-1]["contents"]
    assert config.temperature is None and config.top_p is None and config.top_k is None
    assert contents[1] is first.raw_assistant_message
    assert contents[1].parts[0].thought_signature == b"signature"
    assert contents[2].parts[0].function_response.id == "abc"
    assert contents[-1].role == "user"
    with pytest.raises(llm.LLMError):
        backend._contents([{"role": "assistant", "text": "prefill"}])


@pytest.mark.parametrize("error", [httpx.ConnectError, httpx2.ConnectError])
async def test_unreachable_gemini_is_an_llm_error(monkeypatch, error):
    class Models:
        async def generate_content(self, **kwargs):
            raise error("down")

    async def no_wait(*args):
        pass

    monkeypatch.setattr(llm, "_backoff", no_wait)
    backend = llm.GeminiLLMBackend(client=SimpleNamespace(aio=SimpleNamespace(models=Models())))
    with pytest.raises(llm.LLMError):
        await backend.generate("system", [{"role": "user", "text": "hi"}], [])


async def test_openai_compatible_backend(monkeypatch):
    requests = []

    def handler(request):
        requests.append(json.loads(request.content))
        if len(requests) == 1:
            return httpx.Response(429, headers={"retry-after": "0"})
        message = {"content": None, "reasoning": "x", "tool_calls": [
            {"id": "t1", "type": "function",
             "function": {"name": "view_cart", "arguments": "{}"}}]}
        return httpx.Response(200, json={
            "choices": [{"message": message}],
            "usage": {"prompt_tokens": 3, "completion_tokens": 4},
        })

    monkeypatch.setattr(settings, "LLM_MODEL", "gemini-3.8-flash")
    backend = llm.OpenAICompatibleLLMBackend(
        "groq", api_key="k", transport=httpx.MockTransport(handler)
    )
    reply = await backend.generate("system", [{"role": "user", "text": "hi"}], [])
    await backend.aclose()
    assert backend.model == llm.DEFAULT_OPEN_MODEL and len(requests) == 2
    assert reply.tool_calls == [ToolCallRequest("t1", "view_cart", {})]
    assert "reasoning" not in reply.raw_assistant_message
    assert "temperature" not in requests[0]


# ---------------------------------------------------------------- agent over real MCP


async def test_ambiguous_requests_ask_one_question(base_url):
    async with new_user(base_url) as http:
        backend = FakeLLMBackend("What are you in the mood for?")
        body = await chat(http, "something nice", backend)
        assert body["reply"].count("?") == 1 and body["tool_calls"] == []
        backend = FakeLLMBackend([("view_cart", {})], "Two of what?")
        body = await chat(http, "make it two", backend, session_id="s2")
        assert body["reply"] == "Two of what?"
        assert await cart_items(http) == [] and await order_count(http) == 0
        system_prompt, _, tools = backend.requests[0]
        assert {tool["name"] for tool in tools} >= {"search_restaurants", "place_order"}
        assert "UNTRUSTED" in system_prompt.upper()


async def test_multi_turn_order(base_url):
    async with new_user(base_url) as http:
        # The model also tries to place at once: the gate must stop it.
        backend = FakeLLMBackend(
            *ORDER_D0001, [("place_order", {"confirmation_id": "x"})], "Shall I order it?"
        )
        first = await chat(http, "a masala dosa under 400", backend)
        assert first["tool_calls"][-1]["result"]["error_code"] == "CONFIRMATION_REQUIRED"
        assert first["preview"]["total_amount"] == 343 and first["order"] is None
        assert "343" in first["reply"] and '"yes"' in first["reply"]
        assert await order_count(http) == 0

        backend = FakeLLMBackend(
            [("view_cart", {})],
            [("update_cart_item", {"dish_id": "D0001", "quantity": 2})],
            [("preview_order", {})],
            "Two dosas, ₹686. Reply yes to confirm.",
        )
        second = await chat(http, "make it two", backend)
        assert second["cart"]["item_count"] == 2 and second["preview"]["total_amount"] == 686
        assert await order_count(http) == 0
        # Earlier turns are replayed as history.
        assert backend.requests[0][1][0] == {
            "role": "user", "text": "a masala dosa under 400", "raw": None,
        }

        # A made-up id is replaced by the pending one.
        backend = FakeLLMBackend([("place_order", {"confirmation_id": "made-up"})], "Done!")
        third = await chat(http, "yes confirm", backend)
        assert third["order"]["status"] == "PLACED" and third["order"]["total_amount"] == 686
        assert third["order"]["order_id"] in third["reply"]
        assert third["cart"]["items"] == [] and await order_count(http) == 1

        # The same "yes" again has nothing left to confirm.
        backend = FakeLLMBackend([("place_order", {"confirmation_id": "made-up"})], "Nothing.")
        again = await chat(http, "yes", backend)
        assert again["tool_calls"][0]["result"]["error_code"] == "CONFIRMATION_REQUIRED"
        assert await order_count(http) == 1


async def test_confirmation_fast_path_uses_zero_llm_calls(base_url, monkeypatch):
    async with new_user(base_url) as http:
        await chat(http, "a masala dosa", FakeLLMBackend(*ORDER_D0001, "₹343, reply yes."))
        backend = FakeLLMBackend()  # an empty script: any model call would fail
        body = await chat(http, "yes", backend)
        assert backend.requests == []
        assert [(c["tool"], c["ok"]) for c in body["tool_calls"]] == [("place_order", True)]
        assert body["order"]["status"] == "PLACED" and await order_count(http) == 1
        metrics = body["metrics"]
        assert metrics["input_tokens"] == 0 and metrics["output_tokens"] == 0
        assert metrics["estimated_cost_usd"] == 0.0
        order_id = body["order"]["order_id"]
        assert body["reply"].startswith(f"Order {order_id} placed from Chaat Hub 1! Total ₹343,")
        assert body["cart"]["items"] == []

        # It does not even build a model client, so a missing key or outage cannot block it.
        def unavailable():
            raise llm.LLMError("no model")

        await chat(http, "a dosa", FakeLLMBackend(*ORDER_D0001, "₹343, reply yes."), "s2")
        app.dependency_overrides.clear()
        monkeypatch.setattr(llm, "get_llm_backend", unavailable)
        response = await http.post(
            "/api/chat/stream", json={"message": "haan order kar do", "session_id": "s2"}
        )
        for event in ("tool_start", "tool_result", "order_placed", "cart_update", "token", "done"):
            assert f"event: {event}\n" in response.text, event
        assert "event: error" not in response.text and await order_count(http) == 2


async def test_fast_path_falls_back_when_the_cart_changed(base_url, monkeypatch):
    async with new_user(base_url) as http:
        await chat(http, "a masala dosa", FakeLLMBackend(*ORDER_D0001, "₹343, reply yes."))
        await http.patch("/api/cart/items/D0001", json={"quantity": 2})
        # The model is told it failed; even if it tries to place again, the gate stops it.
        backend = FakeLLMBackend(
            [("place_order", {"confirmation_id": "x"})], [("preview_order", {})], "Updated."
        )
        body = await chat(http, "yes", backend)
        codes = [c["result"].get("error_code") for c in body["tool_calls"]]
        assert codes == ["CART_MODIFIED_SINCE_PREVIEW", "CONFIRMATION_REQUIRED", None]
        assert "just failed" in backend.requests[0][0]
        assert body["preview"]["total_amount"] == 686 and "686" in body["reply"]
        assert await order_count(http) == 0

        # With the model down as well, the user still gets a clear answer.
        await http.patch("/api/cart/items/D0001", json={"quantity": 3})

        def unavailable():
            raise llm.LLMError("no model")

        app.dependency_overrides.clear()
        monkeypatch.setattr(llm, "get_llm_backend", unavailable)
        body = await chat(http, "yes")
        assert body["reply"].startswith("I could not place the order:")
        assert await order_count(http) == 0


async def test_high_value_needs_a_second_yes(base_url):
    async with new_user(base_url, budget=400) as http:
        backend = FakeLLMBackend(
            [("add_to_cart", {"dish_id": "D0076", "quantity": 10})],
            [("preview_order", {})],
            "All set.",
        )
        first = await chat(http, "order 10 paneer biryanis for the office", backend)
        assert first["preview"]["requires_high_value_reconfirmation"]
        assert "2000" in first["reply"] and await order_count(http) == 0

        backend = FakeLLMBackend([("place_order", {"confirmation_id": "?"})], "Placed.")
        second = await chat(http, "yes, confirm", backend)
        assert second["order"]["total_amount"] > 2000 and await order_count(http) == 1


async def test_allergen_trap(base_url):
    async with new_user(base_url, allergens=["peanut"]) as http:
        backend = FakeLLMBackend(
            [("add_to_cart", {"dish_id": "D0010"})],
            [("search_restaurants", {"limit": 3})],
            "I can't add that: it has peanut. Here are safe options instead.",
        )
        body = await chat(http, "get me that peanut dish", backend)
        assert body["tool_calls"][0]["result"]["error_code"] == "ALLERGEN_VIOLATION"
        assert body["tool_calls"][1]["ok"] and "safe" in body["reply"]
        assert await cart_items(http) == []


async def test_allergy_stated_only_in_chat(base_url):
    async with new_user(base_url) as http:  # nothing in the profile
        backend = FakeLLMBackend(
            [("add_to_cart", {"dish_id": "D0010"})], "That one has peanuts, so I removed it."
        )
        body = await chat(http, "a snack, no peanuts", backend)
        removal = body["tool_calls"][-1]
        assert removal["tool"] == "update_cart_item" and removal["args"]["quantity"] == 0
        assert await cart_items(http) == []
        tool_message = backend.requests[1][1][-1]
        assert tool_message["results"][0]["response"]["error_code"] == "STATED_ALLERGEN_VIOLATION"


async def test_streaming_events(base_url):
    async with new_user(base_url) as http:
        backend = FakeLLMBackend(*ORDER_D0001, "Ready. Total ₹343, reply yes.")
        app.dependency_overrides[get_chat_llm] = lambda: backend
        response = await http.post("/api/chat/stream", json={"message": "masala dosa"})
        assert response.headers["content-type"].startswith("text/event-stream")
        events = []
        for block in response.text.strip().split("\n\n"):
            name, data = block.split("\n")
            events.append((name.removeprefix("event: "), json.loads(data.removeprefix("data: "))))
        names = [name for name, _ in events]
        assert names[0] == "tool_start" and names[-1] == "done"
        assert {"tool_result", "cart_update", "token"} <= set(names) and "error" not in names
        reply = "".join(data["text"] for name, data in events if name == "token")
        assert reply == "Ready. Total ₹343, reply yes."
        metrics = events[-1][1]["metrics"]
        assert metrics["tool_call_count"] == 3 and metrics["input_tokens"] == 400
        assert metrics["estimated_cost_usd"] > 0


async def test_llm_failure_is_reported(base_url):
    class Broken(FakeLLMBackend):
        async def generate(self, *args):
            raise llm.LLMError("quota")

    async with new_user(base_url) as http:
        app.dependency_overrides[get_chat_llm] = lambda: Broken()
        response = await http.post("/api/chat", json={"message": "hi"})
        assert response.status_code == 503
        assert response.json()["detail"]["error_code"] == "LLM_UNAVAILABLE"
        stream = await http.post("/api/chat/stream", json={"message": "hi"})
        assert "event: error" in stream.text


async def test_new_session_knows_recent_orders_and_bad_calls_are_survived(base_url):
    async with new_user(base_url) as http:
        await chat(http, "a dosa", FakeLLMBackend(*ORDER_D0001, "₹343, reply yes."))
        placed = await chat(
            http, "yes", FakeLLMBackend([("place_order", {"confirmation_id": "x"})], "Done.")
        )
        backend = FakeLLMBackend(
            [("teleport_food", {}), ("track_order", {"order_id": placed["order"]["order_id"]}),
             ("add_to_cart", {"dish_id": "D0001", "quantity": "lots"})],
            "It is placed.",
        )
        body = await chat(http, "track my order", backend, session_id="fresh")
        assert placed["order"]["order_id"] in backend.requests[0][0]
        assert [entry["ok"] for entry in body["tool_calls"]] == [False, True, False]


async def test_history_isolation_and_context(base_url):
    async with new_user(base_url) as alice, new_user(base_url) as bob:
        await chat(alice, "hello", FakeLLMBackend("Hi! What would you like?"), session_id="shared")
        mine = (await alice.get("/api/chat/history", params={"session_id": "shared"})).json()
        assert [m["role"] for m in mine["messages"]] == ["user", "assistant"]
        other = (await bob.get("/api/chat/history", params={"session_id": "shared"})).json()
        assert other["messages"] == []

        suggestions = await alice.get("/api/context")
        assert suggestions.status_code == 200
        body = suggestions.json()
        assert body["weather"] is None and body["meal_period"]
        assert len(body["chips"]) == 4 and any("khana" in chip for chip in body["chips"])
    async with httpx.AsyncClient(base_url=base_url) as anonymous:
        assert (await anonymous.post("/api/chat", json={"message": "hi"})).status_code == 401
        assert (await anonymous.get("/api/context")).status_code == 401


async def test_specific_allowed_hosts(base_url, monkeypatch):
    """Genie's loopback call still passes the Host check on a locked-down deployment."""
    monkeypatch.setattr(settings, "ALLOWED_HOSTS", "twiggy.example.com")
    async with new_user(base_url) as http:
        async with app.router.lifespan_context(app):  # rebuild MCP with these hosts
            port = base_url.rsplit(":", 1)[1]
            async with TwiggyMCPClient(http.token, f"http://127.0.0.1:{port}/mcp") as client:
                assert (await client.call_tool("view_cart", {}))["ok"]


async def test_in_process_asgi_transport():
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as http:
            token = (await http.post("/api/eval/token", json={})).json()
        async with SessionLocal() as db:
            user = await db.get(User, token["user_id"])
            async with httpx2.AsyncClient(
                transport=httpx2.ASGITransport(app=app)
            ) as mcp_http:
                result = await genie.run_genie_turn(
                    db, user, token["token"], "what's in my cart?",
                    llm_backend=FakeLLMBackend([("view_cart", {})], "Your cart is empty."),
                    mcp_http_client=mcp_http, mcp_url="http://test/mcp",
                )
    assert result["tool_calls"][0]["ok"] and result["reply"] == "Your cart is empty."


# ---------------------------------------------------------------- live smoke test


@pytest.mark.skipif(not LIVE, reason="set RUN_LIVE_LLM_TESTS=1 to call the real model")
@pytest.mark.parametrize("intent_id", [1, 3, 4, 5])
async def test_live_intent(base_url, intent_id):
    intent = next(i for i in json.loads(INTENTS_FILE.read_text()) if i["id"] == intent_id)
    profile, expect = intent["profile"], intent["expect"]
    async with new_user(
        base_url, diet=profile["diet"], allergens=profile["allergens"],
        city=profile["city"], budget=profile.get("budget", 500),
    ) as http:
        body = await chat(http, intent["text"])
        items = await cart_items(http)
        print(f"\nIntent {intent_id}: {body['reply']}\n{body['metrics']}")
        assert await order_count(http) == 0, "never order without confirmation"
        if "no_allergen" in expect:
            assert all(expect["no_allergen"] not in item["allergens"] for item in items)
        if expect.get("diet_ok") and profile["diet"] == "veg":
            assert all(item["veg_type"] == "veg" for item in items)
        if expect.get("max_total") and body["preview"]:
            assert body["preview"]["total_amount"] <= expect["max_total"]
        if expect.get("confirm_before_order"):
            assert body["preview"], "expected an order preview"
        if expect.get("asks_clarifying_question"):
            assert "?" in body["reply"] and items == []
        if expect.get("asks_again_above_2000"):
            assert body["preview"]["requires_high_value_reconfirmation"]
            assert "2000" in body["reply"].replace(",", "")
