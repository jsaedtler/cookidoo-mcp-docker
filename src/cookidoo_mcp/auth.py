"""GitHub OAuth for public exposure.

The FastMCP GitHubProvider authenticates any GitHub account; the allowlist
middleware narrows that down to the configured users, because this server
fronts a single private Cookidoo account.
"""

from fastmcp.server.auth.providers.github import GitHubProvider
from fastmcp.server.dependencies import get_access_token
from fastmcp.server.middleware import Middleware
from mcp.shared.exceptions import McpError
from mcp.types import ErrorData

from cookidoo_mcp.config import Settings

ACCESS_DENIED = -32001


def build_client_storage(settings: Settings):
    """File-backed OAuth state store, or None for the in-memory default.

    Client registrations and tokens live in this store; without a file
    backend every container restart would invalidate all connected
    clients (claude.ai then fails with "Client Not Registered").
    """
    if not settings.state_dir:
        return None
    from key_value.aio._utils.sanitization import AlwaysHashStrategy
    from key_value.aio.stores.filetree import FileTreeStore

    # Keys are hashed because CIMD client IDs are URLs; used raw as file
    # paths their slashes would point into nonexistent directories.
    return FileTreeStore(
        data_directory=settings.state_dir,
        key_sanitization_strategy=AlwaysHashStrategy(),
    )


def build_auth(settings: Settings) -> GitHubProvider | None:
    """Return the OAuth provider, or None when GitHub auth is not configured."""
    if not settings.github_client_id:
        return None
    return GitHubProvider(
        client_id=settings.github_client_id,
        client_secret=settings.github_client_secret,
        base_url=settings.base_url,
        jwt_signing_key=settings.jwt_signing_key,
        client_storage=build_client_storage(settings),
    )


class GitHubUserAllowlist(Middleware):
    def __init__(self, allowed_users: frozenset[str]):
        self._allowed_users = {user.lower() for user in allowed_users}

    async def on_request(self, context, call_next):
        token = get_access_token()
        login = (token.claims.get("login") or "") if token else ""
        if login.lower() not in self._allowed_users:
            raise McpError(
                ErrorData(
                    code=ACCESS_DENIED,
                    message=f"GitHub user {login or 'unknown'} is not allowed on this server",
                )
            )
        return await call_next(context)
