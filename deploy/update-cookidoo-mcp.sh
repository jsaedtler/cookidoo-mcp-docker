#!/bin/bash
# Pulls the latest image and restarts the container.
#
# Adjust these three paths to your setup:
# - ENV_FILE: Cookidoo credentials (see .env.example in the repository)
# - SSL_DIR: directory containing fullchain.pem and privkey.pem for https;
#   leave empty ("") to serve plain http instead
ENV_FILE=/docker/cookidoo-mcp/.env
SSL_DIR=/docker/cookidoo-mcp/ssl
STATE_DIR=/docker/cookidoo-mcp/state
PORT=8443

docker stop cookidoo-mcp
docker rm cookidoo-mcp
docker pull ghcr.io/jsaedtler/cookidoo-mcp-docker

SSL_ARGS=()
if [ -n "$SSL_DIR" ]; then
    SSL_ARGS=(
        -v "$SSL_DIR":/ssl:ro
        -e MCP_SSL_CERTFILE=/ssl/fullchain.pem
        -e MCP_SSL_KEYFILE=/ssl/privkey.pem
    )
fi

# OAuth client registrations and tokens persist here so container
# restarts do not disconnect already-authorized clients.
mkdir -p "$STATE_DIR"

docker run \
   -d \
   --name cookidoo-mcp \
   --restart=unless-stopped \
   -p "$PORT":8000 \
   --env-file "$ENV_FILE" \
   -e MCP_HOST=:: \
   -e MCP_STATE_DIR=/state \
   -v "$STATE_DIR":/state \
   -e TZ=Europe/Berlin \
   "${SSL_ARGS[@]}" \
   ghcr.io/jsaedtler/cookidoo-mcp-docker
