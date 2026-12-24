"""Step 1: seeding, authentication, profile and the eval-token contract."""
import os
import tempfile
import uuid
from pathlib import Path

# Must run before importing the app: tests never touch the database in backend/.env.
_TEST_DB = Path(tempfile.mkdtemp(prefix="twiggy-test-")) / "test.db"
os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{_TEST_DB.as_posix()}"
os.environ["JWT_SECRET"] = "test-only-secret-that-is-at-least-32-bytes-long"
os.environ["JWT_ALGORITHM"] = "HS256"

import pytest  # noqa: E402
from httpx import ASGITransport, AsyncClient  # noqa: E402

from app.database import SessionLocal  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Dish, Restaurant  # noqa: E402
from app.seed import seed_database  # noqa: E402


@pytest.fixture
async def client():
    async with app.router.lifespan_context(app):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as http:
            yield http


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def test_health_and_seeded_ids(client):
    response = await client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "restaurants": 120, "dishes": 3000}

    async with SessionLocal() as session:
        restaurant = await session.get(Restaurant, "R001")
        dish = await session.get(Dish, "D0001")
    assert restaurant is not None and restaurant.name == "Chaat Hub 1"
    assert dish is not None and dish.name == "Mysore Masala Dosa"
    assert dish.restaurant_id == "R001"

    assert await seed_database() is False  # seeding again is a no-op


async def test_signup_login_and_profile(client):
    email = f"asha-{uuid.uuid4().hex}@example.com"
    signup = await client.post(
        "/api/auth/signup",
        json={"email": email, "password": "s3cret-pass", "name": "Asha"},
    )
    assert signup.status_code == 201, signup.text
    assert signup.json()["token"]
    assert "password_hash" not in signup.json()["user"]

    duplicate = await client.post(
        "/api/auth/signup",
        json={"email": email.upper(), "password": "s3cret-pass", "name": "Asha"},
    )
    assert duplicate.status_code == 409

    wrong = await client.post("/api/auth/login", json={"email": email, "password": "nope-nope"})
    assert wrong.status_code == 401

    login = await client.post("/api/auth/login", json={"email": email, "password": "s3cret-pass"})
    assert login.status_code == 200, login.text
    headers = _bearer(login.json()["token"])

    profile = await client.get("/api/profile", headers=headers)
    assert profile.status_code == 200
    assert profile.json()["city"] == "Bengaluru"

    update = await client.put(
        "/api/profile",
        headers=headers,
        json={"city": "pune", "diet": "Vegetarian", "allergens": ["Tree Nuts", "soya"]},
    )
    assert update.status_code == 200, update.text
    body = update.json()
    assert body["city"] == "Pune"
    assert (body["lat"], body["lng"]) == (18.5204, 73.8567)
    assert body["address"] == "Koregaon Park Lane 5, Pune"
    assert body["diet"] == "veg"
    assert body["allergens"] == ["tree_nut", "soy"]

    persisted = await client.get("/api/profile", headers=headers)
    assert persisted.json() == body

    assert (await client.get("/api/profile")).status_code == 401
    assert (await client.get("/api/profile", headers=_bearer("junk"))).status_code == 401


async def test_eval_token_contract(client):
    response = await client.post(
        "/api/eval/token",
        json={"diet": "jain", "allergens": ["peanuts", "dairy"], "city": "Mumbai", "budget": 400},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body) == {"token", "user_id", "profile"}
    assert body["profile"]["diet"] == "jain"
    assert body["profile"]["allergens"] == ["peanut", "dairy"]
    assert body["profile"]["city"] == "Mumbai"
    assert body["profile"]["default_budget"] == 400
    assert body["profile"]["is_eval_user"] is True

    profile = await client.get("/api/profile", headers=_bearer(body["token"]))
    assert profile.status_code == 200
    assert profile.json()["id"] == body["user_id"]


async def test_eval_users_are_isolated(client):
    first = await client.post("/api/eval/token", json={})
    second = await client.post("/api/eval/token")
    assert first.status_code == second.status_code == 200
    assert first.json()["user_id"] != second.json()["user_id"]
    assert first.json()["token"] != second.json()["token"]
    assert first.json()["profile"]["email"] != second.json()["profile"]["email"]
    assert first.json()["profile"]["diet"] == "veg"
    assert first.json()["profile"]["default_budget"] == 500
