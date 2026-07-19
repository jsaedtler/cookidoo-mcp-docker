"""Tests for cookidoo_mcp.config and cookidoo_mcp.guidance."""

import dataclasses

import pytest

from cookidoo_mcp import config, guidance

ENV_VARS = [
    "COOKIDOO_EMAIL",
    "COOKIDOO_PASSWORD",
    "COOKIDOO_COUNTRY",
    "COOKIDOO_LANGUAGE",
    "THERMOMIX_MODEL",
    "MCP_TRANSPORT",
    "MCP_HOST",
    "MCP_PORT",
    "MCP_SSL_CERTFILE",
    "MCP_SSL_KEYFILE",
]


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    """Remove all relevant env vars and disable .env loading."""
    for var in ENV_VARS:
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setattr(config, "load_dotenv", lambda: False)


def test_defaults():
    settings = config.load_settings()
    assert settings.email == ""
    assert settings.password == ""
    assert settings.country == "de"
    assert settings.language == "de-DE"
    assert settings.thermomix_model == "TM7"
    assert settings.transport == "http"
    assert settings.host == "127.0.0.1"
    assert settings.port == 8000
    assert settings.ssl_certfile is None
    assert settings.ssl_keyfile is None


def test_ssl_settings(monkeypatch):
    monkeypatch.setenv("MCP_SSL_CERTFILE", "/ssl/fullchain.pem")
    monkeypatch.setenv("MCP_SSL_KEYFILE", "/ssl/privkey.pem")
    settings = config.load_settings()
    assert settings.ssl_certfile == "/ssl/fullchain.pem"
    assert settings.ssl_keyfile == "/ssl/privkey.pem"


def test_ssl_certfile_without_keyfile_raises(monkeypatch):
    monkeypatch.setenv("MCP_SSL_CERTFILE", "/ssl/fullchain.pem")
    with pytest.raises(ValueError):
        config.load_settings()


def test_env_overrides(monkeypatch):
    monkeypatch.setenv("COOKIDOO_EMAIL", "user@example.com")
    monkeypatch.setenv("COOKIDOO_PASSWORD", "secret")
    monkeypatch.setenv("COOKIDOO_COUNTRY", "at")
    monkeypatch.setenv("COOKIDOO_LANGUAGE", "de-AT")
    monkeypatch.setenv("THERMOMIX_MODEL", "TM6")
    monkeypatch.setenv("MCP_TRANSPORT", "stdio")
    monkeypatch.setenv("MCP_HOST", "0.0.0.0")
    monkeypatch.setenv("MCP_PORT", "9000")
    settings = config.load_settings()
    assert settings.email == "user@example.com"
    assert settings.password == "secret"
    assert settings.country == "at"
    assert settings.language == "de-AT"
    assert settings.thermomix_model == "TM6"
    assert settings.transport == "stdio"
    assert settings.host == "0.0.0.0"
    assert settings.port == 9000


def test_invalid_transport_raises(monkeypatch):
    monkeypatch.setenv("MCP_TRANSPORT", "carrier-pigeon")
    with pytest.raises(ValueError):
        config.load_settings()


def test_settings_is_frozen():
    settings = config.load_settings()
    with pytest.raises(dataclasses.FrozenInstanceError):
        settings.port = 1234


def test_guidance_constants():
    assert isinstance(guidance.RECIPE_GUIDE, str)
    assert isinstance(guidance.SERVER_INSTRUCTIONS, str)
    assert guidance.RECIPE_GUIDE
    assert guidance.SERVER_INSTRUCTIONS
    assert "Mixtopf" in guidance.RECIPE_GUIDE
    assert "Stufe" in guidance.RECIPE_GUIDE
