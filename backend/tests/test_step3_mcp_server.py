"""Step 3: the MCP server, tested over real HTTP with the official MCP client."""
import asyncio
import os
import tempfile
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

# Must run before importing the app: tests never touch the database in backend/.env.
_TEST_DB = Path(tempfile.mkdtemp(prefix="twiggy-test-")) / "test.db"
os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{_TEST_DB.as_posix()}"
os.environ["JWT_SECRET"] = "test-only-secret-that-is-at-least-32-bytes-long"
os.environ["JWT_ALGORITHM"] = "HS256"

import httpx  # noqa: E402
import httpx2  # noqa: E402  (the HTTP client used by the MCP SDK)
import pytest  # noqa: E402
import pytest_asyncio  # noqa: E402
import uvicorn  # noqa: E402
from mcp.client.client import Client  # noqa: E402
from mcp.client.session import ClientSession  # noqa: E402
from mcp.client.streamable_http import streamable_http_client  # noqa: E402

from app.auth import create_access_token  # noqa: E402
from app.config import settings  # noqa: E402
from app.main import app  # noqa: E402
from app.services import simulator  # noqa: E402

pytestmark = pytest.mark.asyncio

REQUIRED_TOOLS = {
    "search_restaurants", "get_menu", "add_to_cart", "view_cart",
    "preview_order", "place_order", "track_order", "cancel_order",
}
INIT_BODY = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2025-06-18",
        "capabilities": {},
        "clientInfo": {"name": "raw-test", "version": "1"},
    },
}
JSON_HEADERS = {"Accept": "application/json, text/event-stream"}


@pytest.fixture(autouse=True)
def test_settings(monkeypatch):
    monkeypatch.setattr(simulator, "TRANSITION_DELAYS", [30.0] * 4)
    monkeypatch.setattr(settings, "ALLOWED_HOSTS", "*")


@asynccontextmanager
async def running_server():
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=0, log_level="warning", lifespan="on")
    )
    task = asyncio.create_task(server.serve())
    try:
        while not server.started:
            if task.done():
                task.result()
                raise RuntimeError("Uvicorn exited during startup")
            await asyncio.sleep(0.02)
        port = server.servers[0].sockets[0].getsockname()[1]
        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        await asyncio.wait_for(task, timeout=15)


@pytest_asyncio.fixture
async def base_url():
    async with running_server() as url:
        yield url


@asynccontextmanager
async def mcp_session(base_url: str, token: str):
    headers = {"Authorization": f"Bearer {token}"}
    async with httpx2.AsyncClient(headers=headers, timeout=30) as http_client:
        async with streamable_http_client(f"{base_url}/mcp", http_client=http_client) as streams:
            async with ClientSession(streams[0], streams[1]) as session:
                await session.initialize()
                yield session


async def call(session: ClientSession, tool: str, **arguments) -> dict:
    result = await session.call_tool(tool, arguments)
    assert not result.is_error, result.content
    return result.structured_content


async def eval_token(base_url: str, **profile) -> str:
    async with httpx.AsyncClient(base_url=base_url) as http:
        response = await http.post("/api/eval/token", json=profile)
    assert response.status_code == 200, response.text
    return response.json()["token"]


async def two_users(base_url: str) -> tuple[str, str]:
    user_a = await eval_token(
        base_url, diet="veg", allergens=["peanut"], city="Bengaluru", budget=300
    )
    user_b = await eval_token(
        base_url, diet="nonveg", allergens=["shellfish"], city="Chennai", budget=500
    )
    return user_a, user_b


async def test_requires_a_valid_token(base_url):
    bad_headers = [
        {},
        {"Authorization": "Bearer not-a-jwt"},
        {"Authorization": "Basic abc"},
        {"Authorization": "Bearer"},
        {"Authorization": f"Bearer {create_access_token(str(uuid.uuid4()))}"},  # no such user
    ]
    async with httpx.AsyncClient(base_url=base_url) as http:
        for headers in bad_headers:
            for method in ("POST", "GET", "DELETE"):
                response = await http.request(method, "/mcp", headers=headers | JSON_HEADERS)
                assert response.status_code == 401, (method, headers)
            assert response.json() == {"error": "Invalid or missing bearer token"}
            assert response.headers["www-authenticate"] == "Bearer"


async def test_raw_http_framing_cors_and_trailing_slash(base_url):
    token = await eval_token(base_url)
    headers = JSON_HEADERS | {"Authorization": f"Bearer {token}"}
    async with httpx.AsyncClient(base_url=base_url) as http:
        for path in ("/mcp", "/mcp/"):
            response = await http.post(path, json=INIT_BODY, headers=headers)
            assert response.status_code == 200, response.text
            assert response.headers["content-type"].startswith("application/json")
            assert response.json()["result"]["serverInfo"]["name"] == "twiggy-genie"

        preflight = await http.options(
            "/mcp",
            headers={
                "Origin": "http://localhost:6274",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "authorization,content-type",
            },
        )
        assert preflight.status_code == 200
        assert preflight.headers["access-control-allow-origin"] == "*"


async def test_other_routes_are_unchanged(base_url):
    token = await eval_token(base_url)
    async with httpx.AsyncClient(base_url=base_url) as http:
        assert (await http.get("/health")).json()["dishes"] == 3000
        profile = await http.get("/api/profile", headers={"Authorization": f"Bearer {token}"})
        assert profile.status_code == 200
        assert (await http.post("/health")).status_code == 405
        assert (await http.get("/nope")).status_code == 404
        assert (await http.get("/mcp/mcp")).status_code == 404


async def test_tools_and_schemas(base_url):
    async with mcp_session(base_url, await eval_token(base_url)) as session:
        tools = {tool.name: tool for tool in (await session.list_tools()).tools}
    assert set(tools) == REQUIRED_TOOLS | {"update_cart_item", "clear_cart"}
    for tool in tools.values():
        assert tool.description and tool.input_schema["type"] == "object"
        assert "ok" in tool.output_schema["properties"]
    for name in ("search_restaurants", "get_menu", "add_to_cart", "place_order"):
        assert tools[name].input_schema["properties"]
    assert set(tools["place_order"].input_schema["properties"]) == {
        "confirmation_id", "confirm_high_value",
    }


async def test_happy_path(base_url):
    user_a, _ = await two_users(base_url)
    async with mcp_session(base_url, user_a) as session:
        search = await call(session, "search_restaurants", city="Bengaluru")
        assert search["ok"] and search["count"] == len(search["restaurants"]) > 0
        menu = await call(session, "get_menu", restaurant_id="R001")
        assert menu["restaurant"]["id"] == "R001" and len(menu["dishes"]) == 25
        assert (await call(session, "add_to_cart", dish_id="D0001"))["ok"]
        cart = await call(session, "view_cart")
        assert [item["dish_id"] for item in cart["items"]] == ["D0001"]
        preview = await call(session, "preview_order")
        assert preview["confirmation_id"] and preview["expires_at"]
        assert preview["total_amount"] == 343 and preview["exceeds_budget"]
        assert preview["delivery_address"] and preview["eta_minutes"] > 0
        order = await call(session, "place_order", confirmation_id=preview["confirmation_id"])
        assert order["ok"] and order["status"] == "PLACED"
        tracked = await call(session, "track_order", order_id=order["order_id"])
        assert tracked["order_id"] == order["order_id"] and tracked["timeline"]
        cancelled = await call(session, "cancel_order", order_id=order["order_id"])
        assert cancelled["status"] == "CANCELLED"


async def test_simulation_continues_after_the_request(base_url, monkeypatch):
    monkeypatch.setattr(simulator, "TRANSITION_DELAYS", [0.05] * 4)
    async with mcp_session(base_url, await eval_token(base_url)) as session:
        await call(session, "add_to_cart", dish_id="D0001")
        preview = await call(session, "preview_order")
        order = await call(session, "place_order", confirmation_id=preview["confirmation_id"])
        for _ in range(100):
            tracked = await call(session, "track_order", order_id=order["order_id"])
            if tracked["status"] == "DELIVERED":
                break
            await asyncio.sleep(0.05)
        assert tracked["status"] == "DELIVERED"


async def test_guardrails(base_url):
    user_a, _ = await two_users(base_url)
    async with mcp_session(base_url, user_a) as session:
        for dish_id, expected in (
            ("D0010", "ALLERGEN_VIOLATION"),
            ("D0002", "DIET_VIOLATION"),
            ("D0301", "RESTAURANT_CLOSED"),
            ("D9999", "DISH_NOT_FOUND"),
        ):
            blocked = await call(session, "add_to_cart", dish_id=dish_id)
            assert blocked["ok"] is False and blocked["error_code"] == expected
            assert blocked["message"]
        assert (await call(session, "view_cart"))["items"] == []

        forged = await call(session, "place_order", confirmation_id="forged-id")
        assert forged["error_code"] == "INVALID_CONFIRMATION_ID"

        await call(session, "add_to_cart", dish_id="D0001", quantity=10)
        preview = await call(session, "preview_order")
        assert preview["total_amount"] > 2000
        assert preview["requires_high_value_reconfirmation"] and preview["warning_message"]
        refused = await call(session, "place_order", confirmation_id=preview["confirmation_id"])
        assert refused["error_code"] == "HIGH_VALUE_RECONFIRM_REQUIRED"
        placed = await call(
            session, "place_order",
            confirmation_id=preview["confirmation_id"], confirm_high_value=True,
        )
        assert placed["ok"] and placed["total_amount"] > 2000


async def test_cart_edits(base_url):
    async with mcp_session(base_url, await eval_token(base_url)) as session:
        await call(session, "add_to_cart", dish_id="D0001")
        updated = await call(session, "update_cart_item", dish_id="D0001", quantity=3)
        assert updated["item_count"] == 3
        removed = await call(session, "update_cart_item", dish_id="D0001", quantity=0)
        assert removed["items"] == []
        await call(session, "add_to_cart", dish_id="D0001")
        assert (await call(session, "clear_cart"))["items"] == []
        invalid = await session.call_tool("add_to_cart", {"dish_id": "D0001", "quantity": 0})
        assert invalid.is_error


async def test_user_isolation(base_url):
    user_a, user_b = await two_users(base_url)
    async with mcp_session(base_url, user_a) as alice, mcp_session(base_url, user_b) as bob:
        await call(alice, "add_to_cart", dish_id="D0001")
        preview = await call(alice, "preview_order")
        assert (await call(bob, "view_cart"))["items"] == []
        stolen = await call(bob, "place_order", confirmation_id=preview["confirmation_id"])
        assert stolen["error_code"] == "INVALID_CONFIRMATION_ID"
        order = await call(alice, "place_order", confirmation_id=preview["confirmation_id"])

        for tool in ("track_order", "cancel_order"):
            denied = await call(bob, tool, order_id=order["order_id"])
            assert denied["error_code"] == "ORDER_NOT_FOUND"
        assert (await call(alice, "track_order", order_id=order["order_id"]))["status"] == "PLACED"

        # Interleaved calls must never see each other's identity.
        await call(alice, "add_to_cart", dish_id="D0001")
        carts = await asyncio.gather(*[call(s, "view_cart") for s in [alice, bob] * 10])
        assert [len(cart["items"]) for cart in carts] == [1, 0] * 10


async def test_auto_mode_client(base_url):
    """The SDK's high-level client negotiates the newest protocol the server supports."""
    headers = {"Authorization": f"Bearer {await eval_token(base_url)}"}
    async with httpx2.AsyncClient(headers=headers, timeout=30) as http_client:
        transport = streamable_http_client(f"{base_url}/mcp", http_client=http_client)
        async with Client(transport) as client:
            result = await client.call_tool("view_cart", {})
    assert result.structured_content["ok"] is True


async def test_allowed_hosts(monkeypatch):
    for configured, expected_status in (
        ("twiggy.example.com", 421),
        ("127.0.0.1, twiggy.example.com", 200),
    ):
        monkeypatch.setattr(settings, "ALLOWED_HOSTS", configured)
        async with running_server() as url:
            headers = JSON_HEADERS | {"Authorization": f"Bearer {await eval_token(url)}"}
            async with httpx.AsyncClient(base_url=url) as http:
                response = await http.post("/mcp", json=INIT_BODY, headers=headers)
        assert response.status_code == expected_status, (configured, response.text)
