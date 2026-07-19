"""Integration tests for the Cookidoo MCP server via the in-memory client."""

import pytest
from cookidoo_api import CookidooAuthException, CookidooException
from fastmcp import Client
from fastmcp.exceptions import ToolError

from cookidoo_mcp import server
from cookidoo_mcp.guidance import RECIPE_GUIDE
from cookidoo_mcp.server import mcp, set_client


class FakeApi:
    """Stub of the cookidoo-api surface used by the server, recording calls."""

    def __init__(self) -> None:
        self.calls: list[tuple] = []
        self.fail = False
        self.fail_auth_once = False

    async def remove_custom_recipe(self, custom_recipe_id: str) -> None:
        if self.fail:
            raise CookidooException("backend unavailable")
        if self.fail_auth_once:
            self.fail_auth_once = False
            raise CookidooAuthException("session expired")
        self.calls.append(("remove_custom_recipe", custom_recipe_id))

    async def add_additional_items(
        self, additional_item_names: list[str]
    ) -> list[dict]:
        self.calls.append(("add_additional_items", additional_item_names))
        return [
            {"id": f"item-{index}", "name": name, "is_owned": False}
            for index, name in enumerate(additional_item_names)
        ]


class FakeCookidooClient:
    """Server-side fake replacing CookidooClient in the tools."""

    def __init__(self) -> None:
        self.api = FakeApi()
        self.created: list[tuple[str, dict]] = []
        self.closed = False
        self.invalidated = False

    async def ensure_login(self) -> None:
        pass

    async def close(self) -> None:
        self.closed = True

    async def invalidate(self) -> None:
        self.invalidated = True

    async def create_custom_recipe(self, name: str, payload: dict) -> dict:
        self.created.append((name, payload))
        return {
            "recipe_id": "r-1",
            "url": "https://cookidoo.de/created-recipes/de-DE/r-1",
        }

    async def list_custom_recipes(self) -> list[dict]:
        return [
            {
                "id": "r-1",
                "name": "Tomatensuppe",
                "total_time": 3600,
                "url": "https://cookidoo.de/created-recipes/de-DE/r-1",
            }
        ]


def install_fake() -> FakeCookidooClient:
    fake = FakeCookidooClient()
    set_client(fake)
    return fake


@pytest.fixture(autouse=True)
def _reset_client():
    """Never leak the fake client into other test modules."""
    yield
    set_client(None)


async def test_upload_recipe_builds_patch_payload(monkeypatch):
    monkeypatch.setenv("THERMOMIX_MODEL", "TM7")
    fake = install_fake()
    async with Client(mcp) as client:
        result = await client.call_tool(
            "upload_recipe",
            {
                "name": "Tomatensuppe",
                "ingredients": [{"name": "Tomaten", "quantity": "500", "unit": "g"}],
                "steps": [
                    {"text": "Die Tomaten zerkleinern.", "time_seconds": 5, "speed": 5}
                ],
            },
        )
    assert result.data == {
        "recipe_id": "r-1",
        "url": "https://cookidoo.de/created-recipes/de-DE/r-1",
    }
    name, payload = fake.created[0]
    assert name == "Tomatensuppe"
    assert payload["tools"] == ["TM7"]
    instruction = payload["instructions"][0]
    assert instruction["text"] == "Die Tomaten zerkleinern. 5 Sek./Stufe 5"
    tts = [a for a in instruction["annotations"] if a["type"] == "TTS"]
    assert tts
    assert tts[0]["data"] == {"speed": "5", "time": 5}


async def test_list_custom_recipes():
    install_fake()
    async with Client(mcp) as client:
        result = await client.call_tool("list_custom_recipes", {})
    assert result.data[0]["id"] == "r-1"
    assert result.data[0]["name"] == "Tomatensuppe"


async def test_delete_custom_recipe():
    fake = install_fake()
    async with Client(mcp) as client:
        result = await client.call_tool("delete_custom_recipe", {"recipe_id": "r-1"})
    assert fake.api.calls == [("remove_custom_recipe", "r-1")]
    assert "r-1" in result.data


async def test_delete_custom_recipe_error_becomes_tool_error():
    fake = install_fake()
    fake.api.fail = True
    async with Client(mcp) as client:
        with pytest.raises(ToolError, match="Cookidoo"):
            await client.call_tool("delete_custom_recipe", {"recipe_id": "r-1"})


async def test_auth_error_invalidates_client_and_retries():
    fake = install_fake()
    fake.api.fail_auth_once = True
    async with Client(mcp) as client:
        result = await client.call_tool("delete_custom_recipe", {"recipe_id": "r-1"})
    assert fake.invalidated is True
    assert fake.api.calls == [("remove_custom_recipe", "r-1")]
    assert "r-1" in result.data


async def test_lifespan_closes_client_on_shutdown():
    fake = install_fake()
    async with Client(mcp) as client:
        await client.call_tool("list_custom_recipes", {})
    assert fake.closed is True
    assert server._client is None


async def test_add_items_to_shopping_list():
    fake = install_fake()
    async with Client(mcp) as client:
        result = await client.call_tool(
            "add_items_to_shopping_list", {"items": ["Milch", "Brot"]}
        )
    assert fake.api.calls == [("add_additional_items", ["Milch", "Brot"])]
    assert [item["name"] for item in result.data] == ["Milch", "Brot"]


async def test_prompt_contains_guide_and_dish():
    install_fake()
    async with Client(mcp) as client:
        result = await client.get_prompt(
            "thermomix-rezept-erstellen", {"gericht": "Gulasch"}
        )
    text = result.messages[0].content.text
    assert "Mixtopf" in text
    assert "Gulasch" in text


async def test_resource_returns_recipe_guide():
    install_fake()
    async with Client(mcp) as client:
        contents = await client.read_resource("cookidoo://rezept-anleitung")
    assert contents[0].text == RECIPE_GUIDE


class TestBindSocket:
    def test_dual_stack_for_ipv6_wildcard(self):
        import socket

        sock = server._bind_socket("::", 0)
        try:
            assert sock.family == socket.AF_INET6
            # 0 means dual-stack: IPv4-mapped connections are accepted too.
            # asyncio would force this option to 1, silently dropping IPv4.
            assert sock.getsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY) == 0
        finally:
            sock.close()

    def test_plain_ipv4(self):
        import socket

        sock = server._bind_socket("127.0.0.1", 0)
        try:
            assert sock.family == socket.AF_INET
        finally:
            sock.close()
