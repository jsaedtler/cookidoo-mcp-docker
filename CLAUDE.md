# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project

MCP server for the Thermomix Cookidoo platform, packaged as a Docker container. Primary target is the owner's Ubuntu home server; a public release is a possible later goal, so the code must never contain personal credentials or hardcoded secrets (Cookidoo login via environment variables / `.env`, with a committed `.env.example`).

## Status

Greenfield: no code exists yet. The decisions below were made at project init; update this file as soon as scaffolding, build, and test commands actually exist.

## Planned architecture

- Python with the FastMCP framework.
- Cookidoo access via the unofficial `cookidoo-api` library (https://github.com/miaucl/cookidoo-api), which already implements the reverse-engineered OAuth2 login and endpoints (recipes, shopping list, meal planner). It is aiohttp-based and async, and requires `CookieJar(unsafe=True)` for the cross-domain cookie login flow.
- Transport: Streamable HTTP. The container runs permanently on the home server and listens on a port; clients (Claude Desktop, Claude Code) connect over the LAN. stdio is not the deployment model.
- Docker as the delivery format; the image must be buildable and runnable on Ubuntu (linux/amd64).

## Reference projects

- https://github.com/alexandrepa/mcp-cookidoo — existing minimal Cookidoo MCP server (Python + FastMCP + cookidoo-api, credentials via `.env`). Tools it exposes: `connect_to_cookidoo`, `get_recipe_details`, `generate_recipe_structure`, `upload_custom_recipe`. Useful as a pattern, but it has no Docker packaging and no HTTP transport setup.
- https://medium.com/@alexandre.patelli_17989/how-i-connected-my-thermomix-to-gemini-4bd51d768abb — write-up accompanying that project.
- https://miaucl.github.io/cookidoo-api/ — API docs of the cookidoo-api library.

## Constraints

- Cookidoo/Vorwerk offers no official public API; everything relies on the reverse-engineered API of `cookidoo-api`. Breakage after Cookidoo backend changes is expected — keep the coupling to that library thin and isolated so it can be updated or patched in one place.
