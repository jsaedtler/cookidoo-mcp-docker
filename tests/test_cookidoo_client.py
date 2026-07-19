"""Tests for the Cookidoo access layer (CookidooClient).

The real login flow is not tested here (covered by e2e tests). The client is
constructed with stub objects for api, session and localization, and the raw
HTTP calls are intercepted with aioresponses.
"""

import asyncio
from types import SimpleNamespace

import aiohttp
import pytest
from aioresponses import aioresponses
from cookidoo_api import CookidooAuthException
from yarl import URL

from cookidoo_mcp.cookidoo_client import CookidooClient

BASE = "https://cookidoo.de"
LANG = "de-DE"
LOCALIZATION_URL = f"{BASE}/foundation/{LANG}"
CREATED_RECIPES_URL = f"{BASE}/created-recipes/{LANG}"


class _CompatClientResponse(aiohttp.ClientResponse):
    """Shim: aioresponses 0.7.9 omits stream_writer required by aiohttp >= 3.14."""

    def __init__(self, method, url, **kwargs):
        kwargs.setdefault("stream_writer", SimpleNamespace(output_size=0))
        super().__init__(method, url, **kwargs)


COMPAT = {"response_class": _CompatClientResponse}


@pytest.fixture
def no_sleep(monkeypatch):
    """Replace asyncio.sleep in the client module with an instant no-op."""

    async def instant_sleep(_seconds):
        return None

    monkeypatch.setattr("cookidoo_mcp.cookidoo_client.asyncio.sleep", instant_sleep)


class _StubApi:
    """Minimal stub of the cookidoo-api surface used by the raw HTTP layer."""

    def __init__(self) -> None:
        self.auth_data = SimpleNamespace(access_token="token-123")
        self.removed: list[str] = []

    async def remove_custom_recipe(self, recipe_id: str) -> None:
        self.removed.append(recipe_id)


@pytest.fixture
async def client():
    """A CookidooClient with injected stubs, no real login."""
    c = CookidooClient("user@example.com", "secret")
    c.localization = SimpleNamespace(
        country_code="de", language=LANG, url=LOCALIZATION_URL
    )
    c._session = aiohttp.ClientSession()
    c._api = _StubApi()
    yield c
    await c.close()


def _request_kwargs(mock, method, url):
    """Return the list of kwargs of all recorded calls for method and url."""
    return [call.kwargs for call in mock.requests[(method, URL(url))]]


async def test_create_custom_recipe_happy_path(client, no_sleep):
    payload = {"recipeContent": {"name": "Testrezept"}}
    with aioresponses() as m:
        m.post(CREATED_RECIPES_URL, payload={"recipeId": "r-1"}, **COMPAT)
        m.patch(f"{CREATED_RECIPES_URL}/r-1", status=204, **COMPAT)

        result = await client.create_custom_recipe("Testrezept", payload)

        post_kwargs = _request_kwargs(m, "POST", CREATED_RECIPES_URL)[0]
        assert post_kwargs["json"] == {"recipeName": "Testrezept"}
        assert post_kwargs["headers"]["Authorization"] == "Bearer token-123"
        assert post_kwargs["headers"]["Accept"] == "application/json"

        patch_kwargs = _request_kwargs(m, "PATCH", f"{CREATED_RECIPES_URL}/r-1")[0]
        assert patch_kwargs["json"] == payload
        assert patch_kwargs["headers"]["Authorization"] == "Bearer token-123"

    assert result == {
        "recipe_id": "r-1",
        "url": f"{CREATED_RECIPES_URL}/r-1",
    }


async def test_create_accepts_201_created(client, no_sleep):
    with aioresponses() as m:
        m.post(
            CREATED_RECIPES_URL, status=201, payload={"recipeId": "r-4"}, **COMPAT
        )
        m.patch(f"{CREATED_RECIPES_URL}/r-4", status=204, **COMPAT)

        result = await client.create_custom_recipe("X", {"recipeContent": {}})

    assert result["recipe_id"] == "r-4"


async def test_create_raises_auth_exception_on_401(client, no_sleep):
    with aioresponses() as m:
        m.post(CREATED_RECIPES_URL, status=401, body="expired", **COMPAT)

        with pytest.raises(CookidooAuthException):
            await client.create_custom_recipe("X", {"recipeContent": {}})


async def test_create_retries_patch_once_then_succeeds(client, no_sleep):
    with aioresponses() as m:
        m.post(CREATED_RECIPES_URL, payload={"recipeId": "r-2"}, **COMPAT)
        m.patch(f"{CREATED_RECIPES_URL}/r-2", status=500, **COMPAT)
        m.patch(f"{CREATED_RECIPES_URL}/r-2", status=200, **COMPAT)

        result = await client.create_custom_recipe("X", {"recipeContent": {}})

        assert len(_request_kwargs(m, "PATCH", f"{CREATED_RECIPES_URL}/r-2")) == 2
    assert result["recipe_id"] == "r-2"


async def test_create_raises_when_retry_exhausted(client, no_sleep):
    with aioresponses() as m:
        m.post(CREATED_RECIPES_URL, payload={"recipeId": "r-3"}, **COMPAT)
        m.patch(f"{CREATED_RECIPES_URL}/r-3", status=500, body="server error", **COMPAT)
        m.patch(f"{CREATED_RECIPES_URL}/r-3", status=500, body="server error", **COMPAT)

        with pytest.raises(RuntimeError) as excinfo:
            await client.create_custom_recipe("X", {"recipeContent": {}})

    assert "500" in str(excinfo.value)
    assert "server error" in str(excinfo.value)
    # The empty recipe created by the POST must not be left orphaned.
    assert client._api.removed == ["r-3"]


async def test_list_custom_recipes_normalizes_entries(client):
    body = {
        "items": [
            {
                "recipeId": "r-9",
                "recipeContent": {"name": "Gulasch", "totalTime": 5400},
            },
            {"recipeContent": {"totalTime": "PT30M"}},
            {},
        ]
    }
    with aioresponses() as m:
        m.get(CREATED_RECIPES_URL, payload=body, **COMPAT)

        recipes = await client.list_custom_recipes()

        get_kwargs = _request_kwargs(m, "GET", CREATED_RECIPES_URL)[0]
        assert get_kwargs["headers"]["Authorization"] == "Bearer token-123"

    assert recipes == [
        {
            "id": "r-9",
            "name": "Gulasch",
            "total_time": 5400,
            "url": f"{CREATED_RECIPES_URL}/r-9",
        },
        {"id": None, "name": None, "total_time": 1800, "url": None},
        {"id": None, "name": None, "total_time": None, "url": None},
    ]


async def test_api_property_requires_login():
    c = CookidooClient("user@example.com", "secret")
    with pytest.raises(RuntimeError):
        _ = c.api


async def test_ensure_login_logs_in_only_once(monkeypatch):
    c = CookidooClient("user@example.com", "secret")
    calls = 0

    async def fake_login():
        nonlocal calls
        calls += 1
        await asyncio.sleep(0)
        c._api = SimpleNamespace()

    monkeypatch.setattr(c, "login", fake_login)
    await asyncio.gather(c.ensure_login(), c.ensure_login(), c.ensure_login())
    assert calls == 1


async def test_invalidate_forces_fresh_login(monkeypatch):
    c = CookidooClient("user@example.com", "secret")
    calls = 0

    async def fake_login():
        nonlocal calls
        calls += 1
        c._api = SimpleNamespace()

    monkeypatch.setattr(c, "login", fake_login)
    await c.ensure_login()
    await c.invalidate()
    await c.ensure_login()
    assert calls == 2
