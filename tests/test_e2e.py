"""End-to-end tests against the real Cookidoo API.

These tests need real credentials in .env (COOKIDOO_EMAIL, COOKIDOO_PASSWORD)
and talk to the live Cookidoo backend. Without credentials the whole module
is skipped. Run with: uv run pytest tests/test_e2e.py -q
"""

import asyncio
import os
import uuid

import pytest
from dotenv import load_dotenv

load_dotenv()

HAS_CREDENTIALS = bool(os.getenv("COOKIDOO_EMAIL")) and bool(os.getenv("COOKIDOO_PASSWORD"))

pytestmark = [
    pytest.mark.e2e,
    pytest.mark.skipif(
        not HAS_CREDENTIALS,
        reason="COOKIDOO_EMAIL and COOKIDOO_PASSWORD must be set in .env",
    ),
]

TEST_RECIPE = {
    "name": "",  # filled per test run with a unique suffix
    "ingredients": [
        {"name": "Zwiebel", "quantity": "1", "unit": "Stueck"},
        {"name": "Wasser", "quantity": "500", "unit": "g"},
    ],
    "steps": [
        {
            "text": "Die Zwiebel halbieren und in den Mixtopf geben.",
            "time_seconds": 5,
            "speed": 5,
        },
        {"text": "Das Wasser zugeben und alles verruehren."},
    ],
    "servings": 2,
    "prep_time_minutes": 5,
    "total_time_minutes": 10,
}


async def test_login_smoke():
    """Log in with the configured locale and print what Cookidoo resolves.

    Prints the resolved localization so the open DE-vs-AT locale question
    can be answered from the test output (run pytest with -s).
    """
    from cookidoo_mcp.config import load_settings
    from cookidoo_mcp.cookidoo_client import CookidooClient

    settings = load_settings()
    client = CookidooClient(
        email=settings.email,
        password=settings.password,
        country=settings.country,
        language=settings.language,
    )
    try:
        await asyncio.wait_for(client.ensure_login(), timeout=30)

        localization = client.localization
        print(
            f"Resolved localization: country={localization.country_code} "
            f"language={localization.language} url={localization.url}"
        )

        # cookidoo-api 0.17.2 authenticates via session cookies, not tokens.
        assert client.api._logged_in is True
        assert len(client._session.cookie_jar) > 0
    finally:
        await client.close()


async def test_upload_roundtrip():
    """Upload a test recipe via the MCP server, verify it, always delete it."""
    from fastmcp import Client

    # Imported here so collection works even before the server module lands.
    from cookidoo_mcp import server

    recipe = dict(TEST_RECIPE)
    recipe["name"] = f"MCP E2E Test {uuid.uuid4().hex[:8]}"

    async def roundtrip():
        async with Client(server.mcp) as client:
            upload = await client.call_tool("upload_recipe", recipe)
            recipe_id = upload.data["recipe_id"]
            try:
                listing = await client.call_tool("list_custom_recipes", {})
                assert any(
                    entry["id"] == recipe_id and entry["name"] == recipe["name"]
                    for entry in listing.data
                ), f"uploaded recipe {recipe_id} not found in list_custom_recipes"

                details = await client.call_tool(
                    "get_custom_recipe", {"recipe_id": recipe_id}
                )
                assert recipe["name"] in str(details.data)
            finally:
                await client.call_tool(
                    "delete_custom_recipe", {"recipe_id": recipe_id}
                )

    await asyncio.wait_for(roundtrip(), timeout=120)
