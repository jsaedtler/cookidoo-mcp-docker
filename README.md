# cookidoo-mcp

An MCP server that bridges LLM sessions (Claude, Gemini, or any MCP client)
to Cookidoo custom recipes on a Thermomix (TM7 by default). Describe a recipe
in a chat, and the server uploads it as a Cookidoo custom recipe with proper
structured Thermomix settings (time, temperature, speed, reverse) so it looks
and behaves like an official recipe on the device.

The server ships its own German authoring guide as an MCP prompt and resource,
so the writing rules for Thermomix steps do not have to live in your prompts.

Disclaimer: Cookidoo/Vorwerk offers no official public API. This project
relies on the reverse-engineered API of
[miaucl/cookidoo-api](https://github.com/miaucl/cookidoo-api) and may break
whenever the Cookidoo backend changes. Use at your own risk.

Prior art this project builds on:

- [miaucl/cookidoo-api](https://github.com/miaucl/cookidoo-api) - the
  unofficial Cookidoo API library used for login and session handling
- [alexandrepa/mcp-cookidoo](https://github.com/alexandrepa/mcp-cookidoo) -
  first Cookidoo MCP server, source of the create/patch upload flow
- [Xdev22/cookidoo-mcp](https://github.com/Xdev22/cookidoo-mcp) - discovered
  the structured TTS and INGREDIENT annotations that make custom recipes look
  like official ones

## Features

- `upload_recipe` - upload a recipe with structured ingredients and steps.
  The LLM supplies semantics only (text, time, temperature, speed, reverse);
  the server renders the German settings notation and computes all Cookidoo
  annotations itself.
- `list_custom_recipes` - list your custom recipes.
- `get_custom_recipe` - fetch one custom recipe by id.
- `delete_custom_recipe` - delete a custom recipe by id.
- MCP prompt and resource with the full German Thermomix authoring guide,
  plus compact server instructions delivered to every client on connect.

## Requirements

- Python 3.12 or newer
- [uv](https://docs.astral.sh/uv/)
- A Cookidoo account with an active subscription

## Setup

```bash
uv sync
cp .env.example .env
```

Then edit `.env` and fill in your Cookidoo credentials:

| Variable | Meaning | Default |
| --- | --- | --- |
| `COOKIDOO_EMAIL` | Cookidoo account email | required |
| `COOKIDOO_PASSWORD` | Cookidoo account password | required |
| `COOKIDOO_COUNTRY` | Country code | `de` |
| `COOKIDOO_LANGUAGE` | Language code | `de-DE` |
| `THERMOMIX_MODEL` | Device written to the recipe tools field | `TM7` |

Locale examples:

| Country | `COOKIDOO_COUNTRY` | `COOKIDOO_LANGUAGE` |
| --- | --- | --- |
| Germany | `de` | `de-DE` |
| Austria | `at` | `de-AT` |

## Running

```bash
uv run cookidoo-mcp
```

This starts the server with streamable HTTP transport on
`http://127.0.0.1:8000/mcp`. Host and port are configurable via `MCP_HOST`
and `MCP_PORT`.

For clients that spawn the server as a subprocess, use stdio transport
instead:

```bash
MCP_TRANSPORT=stdio uv run cookidoo-mcp
```

## Client configuration

### Claude Code

```bash
claude mcp add --transport http cookidoo http://localhost:8000/mcp
```

### Claude Desktop

Add the server to your `claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "cookidoo": {
      "type": "http",
      "url": "http://localhost:8000/mcp"
    }
  }
}
```

## Public exposure and OAuth

Connectors on claude.ai (web, mobile app, and the Claude Desktop
connector dialog) are established from Anthropic servers, so LAN-only
deployments are not reachable there. To use the server from those
clients it must be exposed to the internet - and then it MUST be
protected, otherwise anyone could use your Cookidoo account.

The server supports GitHub OAuth via FastMCP:

1. Register an OAuth app at https://github.com/settings/developers.
   Homepage: your `MCP_BASE_URL`; callback URL:
   `<MCP_BASE_URL>/auth/callback`.
2. Set `GITHUB_CLIENT_ID`, `GITHUB_CLIENT_SECRET`, `MCP_BASE_URL`,
   `ALLOWED_GITHUB_USERS` (and ideally `MCP_JWT_SIGNING_KEY` plus
   `MCP_STATE_DIR` for persistent client registrations - without it a
   restart disconnects all authorized clients) in the `.env` file and
   restart the container.
3. Forward the port on your router.
4. Add the connector with your public `https://.../mcp` URL; Claude
   redirects you through the GitHub login once per client.

Only the GitHub accounts listed in `ALLOWED_GITHUB_USERS` are accepted;
every other login is rejected after authentication. Without the GitHub
variables the server runs unauthenticated as before - keep it LAN-only
in that case.

Note for IPv6-only connections (DS-Lite): the claude.ai connector
infrastructure connects over IPv4, so an IPv6-only port release will
never be reached. A simple way out is Tailscale Funnel: publish the
container port on localhost only, run `tailscale funnel --bg <port>`,
set `MCP_BASE_URL` (and the GitHub app URLs) to the resulting
`https://<node>.<tailnet>.ts.net` address and drop the `MCP_SSL_*`
variables - the funnel terminates TLS with an auto-renewing
certificate.

## Testing

```bash
uv run pytest
```

Unit and integration tests run offline against mocked HTTP. The end-to-end
tests in `tests/test_e2e.py` talk to the live Cookidoo API and are skipped
unless real credentials are present in `.env`.

## Docker

### Prebuilt image (recommended)

Every push to main builds a multi-arch image (amd64/arm64) via GitHub
Actions and publishes it as
`ghcr.io/jsaedtler/cookidoo-mcp-docker:latest`. On the server you only
need the credentials file and one script:

```bash
sudo mkdir -p /docker/cookidoo-mcp
sudo cp .env.example /docker/cookidoo-mcp/.env   # fill in your credentials
./deploy/update-cookidoo-mcp.sh
```

`deploy/update-cookidoo-mcp.sh` stops and removes the old container,
pulls the latest image and starts it again with `--restart=unless-stopped`.
Re-run it any time to update. Adjust the `ENV_FILE`, `SSL_DIR` and `PORT`
variables at the top of the script to your setup.

### HTTPS

Claude Desktop requires an https URL for remote MCP servers. The server
terminates TLS itself when `MCP_SSL_CERTFILE` and `MCP_SSL_KEYFILE` are
set; mount a certificate directory into the container (the deploy script
does this via `SSL_DIR`). Any certificate you already have works, for
example a Let's Encrypt certificate from another service on the same
host. The hostname in the MCP URL must match the certificate, so with a
certificate for `home.example.com` connect to
`https://home.example.com:8443/mcp`. After a certificate renewal restart
the container (`docker restart cookidoo-mcp`) so it picks up the new
files.

### Build locally

```bash
cp .env.example .env   # fill in your Cookidoo credentials
docker compose up -d --build
```

The server then listens on `http://<host>:8000/mcp` (Streamable HTTP) for
clients in your network. To change the port, adjust both sides of the
`ports` mapping in `docker-compose.yml`.

Notes:

- Credentials are injected at runtime via `env_file`; the `.env` file is
  never baked into the image (see `.dockerignore`).
- The container binds `::` (dual-stack). If the Docker daemon runs with
  `ip6tables: true`, published ports are DNATed to the container's IPv6
  address, so a v4-only bind would time out for all IPv6 clients even
  though the port looks open on IPv4.
- The image runs as a non-root user and binds `0.0.0.0` inside the
  container. It builds on both amd64 and arm64.
- Typical deployment on a server: clone the repository, create `.env`,
  run `docker compose up -d --build`. The `restart: unless-stopped`
  policy brings the container back after reboots.
