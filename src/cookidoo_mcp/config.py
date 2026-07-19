"""Server configuration loaded from environment variables and .env files."""

import os
from dataclasses import dataclass

from dotenv import load_dotenv

ALLOWED_TRANSPORTS = ("http", "stdio")


@dataclass(frozen=True)
class Settings:
    """Runtime settings for the Cookidoo MCP server."""

    email: str
    password: str
    country: str
    language: str
    thermomix_model: str
    transport: str
    host: str
    port: int
    ssl_certfile: str | None
    ssl_keyfile: str | None


def load_settings() -> Settings:
    """Load settings from a .env file (if present) and environment variables.

    Missing credentials do not raise here; the Cookidoo client raises at
    login time instead.
    """
    load_dotenv()
    transport = os.getenv("MCP_TRANSPORT", "http")
    if transport not in ALLOWED_TRANSPORTS:
        raise ValueError(
            f"MCP_TRANSPORT must be one of {ALLOWED_TRANSPORTS}, got {transport!r}"
        )
    ssl_certfile = os.getenv("MCP_SSL_CERTFILE") or None
    ssl_keyfile = os.getenv("MCP_SSL_KEYFILE") or None
    if bool(ssl_certfile) != bool(ssl_keyfile):
        raise ValueError("MCP_SSL_CERTFILE and MCP_SSL_KEYFILE must be set together")
    return Settings(
        email=os.getenv("COOKIDOO_EMAIL", ""),
        password=os.getenv("COOKIDOO_PASSWORD", ""),
        country=os.getenv("COOKIDOO_COUNTRY", "de"),
        language=os.getenv("COOKIDOO_LANGUAGE", "de-DE"),
        thermomix_model=os.getenv("THERMOMIX_MODEL", "TM7"),
        transport=transport,
        host=os.getenv("MCP_HOST", "127.0.0.1"),
        port=int(os.getenv("MCP_PORT", "8000")),
        ssl_certfile=ssl_certfile,
        ssl_keyfile=ssl_keyfile,
    )
