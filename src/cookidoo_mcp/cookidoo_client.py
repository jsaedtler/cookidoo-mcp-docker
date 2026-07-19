"""Cookidoo access layer.

Thin adapter over cookidoo-api plus raw HTTP calls for the two operations
the released library (0.17.2) lacks: creating and listing custom recipes.

Note on authentication: cookidoo-api 0.17.2 logs in via a browser-style
OAuth2 flow and stores session cookies in the shared aiohttp session, so the
raw requests here are authenticated by those cookies. Older library versions
exposed a bearer token as api.auth_data.access_token; when such a token is
available it is additionally sent as an Authorization header.
"""

import asyncio
import logging
from typing import Any, NoReturn
from urllib.parse import urlparse

import aiohttp
import isodate
from cookidoo_api import (
    Cookidoo,
    CookidooAuthException,
    CookidooConfig,
    CookidooLocalizationConfig,
    get_localization_options,
)

logger = logging.getLogger(__name__)

PROPAGATION_DELAY_SECONDS = 3


def _parse_total_time(value: Any) -> int | None:
    """Parse a total time value (seconds or ISO-8601 duration) to seconds."""
    if isinstance(value, (int, float)):
        return int(value)
    if isinstance(value, str):
        try:
            if value.startswith("P"):
                return int(isodate.parse_duration(value).total_seconds())
            return int(float(value))
        except (ValueError, TypeError):
            return None
    return None


class CookidooClient:
    """Adapter around cookidoo-api with raw HTTP for custom recipe create/list."""

    def __init__(
        self,
        email: str,
        password: str,
        country: str = "de",
        language: str = "de-DE",
    ) -> None:
        self._email = email
        self._password = password
        self._country = country
        self._language = language
        self._session: aiohttp.ClientSession | None = None
        self._api: Cookidoo | None = None
        self.localization: CookidooLocalizationConfig | None = None
        self._login_lock = asyncio.Lock()

    async def login(self) -> None:
        """Log in to Cookidoo, creating the shared aiohttp session."""
        session = aiohttp.ClientSession(cookie_jar=aiohttp.CookieJar(unsafe=True))
        try:
            options = await get_localization_options(
                country=self._country, language=self._language
            )
            if not options:
                raise ValueError(
                    f"No Cookidoo localization found for country={self._country!r}, "
                    f"language={self._language!r}"
                )
            localization = options[0]
            api = Cookidoo(
                session=session,
                cfg=CookidooConfig(
                    email=self._email,
                    password=self._password,
                    localization=localization,
                ),
            )
            await api.login()
        except BaseException:
            await session.close()
            raise
        self._session = session
        self.localization = localization
        self._api = api

    async def ensure_login(self) -> None:
        """Log in exactly once; safe under concurrent calls."""
        async with self._login_lock:
            if self._api is None:
                await self.login()

    async def invalidate(self) -> None:
        """Drop the session and login state so the next ensure_login is fresh.

        Called when the session cookies have expired; cookidoo-api 0.17.2 has
        no refresh mechanism, a new login is the only way to re-authenticate.
        """
        async with self._login_lock:
            await self.close()
            self._api = None

    @property
    def api(self) -> Cookidoo:
        """The logged-in Cookidoo instance."""
        if self._api is None:
            raise RuntimeError("Not logged in, call ensure_login() first")
        return self._api

    async def close(self) -> None:
        """Close the aiohttp session."""
        if self._session is not None:
            await self._session.close()
            self._session = None

    @property
    def _base_url(self) -> str:
        """Scheme and host of the Cookidoo web API, e.g. https://cookidoo.de."""
        parsed = urlparse(self.localization.url)
        return f"{parsed.scheme}://{parsed.netloc}"

    def _headers(self) -> dict[str, str]:
        """Headers for raw requests; adds a bearer token when the lib exposes one."""
        headers = {"Accept": "application/json", "Content-Type": "application/json"}
        auth_data = getattr(self.api, "auth_data", None)
        token = getattr(auth_data, "access_token", None)
        if token:
            headers["Authorization"] = f"Bearer {token}"
        return headers

    async def create_custom_recipe(self, name: str, payload: dict) -> dict:
        """Create a custom recipe: POST an empty recipe, then PATCH the content."""
        create_url = f"{self._base_url}/created-recipes/{self.localization.language}"
        async with self._session.post(
            create_url, json={"recipeName": name}, headers=self._headers()
        ) as resp:
            if not 200 <= resp.status < 300:
                self._raise_for_status(
                    "Creating custom recipe", resp.status, await resp.text()
                )
            body = await resp.json()
        recipe_id = body["recipeId"]

        # The backend needs a moment to propagate the newly created recipe.
        await asyncio.sleep(PROPAGATION_DELAY_SECONDS)
        patch_url = f"{create_url}/{recipe_id}"
        status, text = await self._patch(patch_url, payload)
        if status not in (200, 204):
            await asyncio.sleep(PROPAGATION_DELAY_SECONDS)
            status, text = await self._patch(patch_url, payload)
            if status not in (200, 204):
                await self._delete_orphan(recipe_id)
                self._raise_for_status(
                    f"Updating custom recipe {recipe_id}", status, text
                )
        return {"recipe_id": recipe_id, "url": self._recipe_url(recipe_id)}

    def _raise_for_status(self, action: str, status: int, text: str) -> NoReturn:
        """Raise for a failed raw request; 401 means the session has expired."""
        message = f"{action} failed with status {status}: {text}"
        if status == 401:
            raise CookidooAuthException(message)
        raise RuntimeError(message)

    async def _delete_orphan(self, recipe_id: str) -> None:
        """Best-effort removal of the empty recipe left over by a failed PATCH."""
        try:
            await self.api.remove_custom_recipe(recipe_id)
        except Exception:
            logger.warning("Could not delete orphaned custom recipe %s", recipe_id)

    async def _patch(self, url: str, payload: dict) -> tuple[int, str]:
        async with self._session.patch(
            url, json=payload, headers=self._headers()
        ) as resp:
            return resp.status, await resp.text()

    async def list_custom_recipes(self) -> list[dict]:
        """List custom recipes, normalized to id, name, total_time and url."""
        url = f"{self._base_url}/created-recipes/{self.localization.language}"
        async with self._session.get(url, headers=self._headers()) as resp:
            if resp.status != 200:
                self._raise_for_status(
                    "Listing custom recipes", resp.status, await resp.text()
                )
            body = await resp.json()
        items = body.get("items") if isinstance(body, dict) else body
        if not isinstance(items, list):
            items = []
        return [self._normalize_custom_recipe(item) for item in items]

    def _normalize_custom_recipe(self, item: dict) -> dict:
        recipe_id = item.get("recipeId") or item.get("id")
        content = item.get("recipeContent") or {}
        return {
            "id": recipe_id,
            "name": content.get("name") or item.get("name"),
            "total_time": _parse_total_time(content.get("totalTime")),
            "url": self._recipe_url(recipe_id) if recipe_id else None,
        }

    def _recipe_url(self, recipe_id: str) -> str:
        """Web URL of a custom recipe, e.g. https://cookidoo.de/created-recipes/de-DE/{id}."""
        return f"{self._base_url}/created-recipes/{self.localization.language}/{recipe_id}"
