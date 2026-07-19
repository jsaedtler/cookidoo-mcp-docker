#!/bin/bash
# Pulls the latest image and restarts the container.
# Expects the Cookidoo credentials in /docker/cookidoo-mcp/.env
# (see .env.example in the repository).

docker stop cookidoo-mcp
docker rm cookidoo-mcp
docker pull ghcr.io/jsaedtler/cookidoo-mcp-docker

docker run \
   -d \
   --name cookidoo-mcp \
   --restart=unless-stopped \
   -p 8000:8000 \
   --env-file /docker/cookidoo-mcp/.env \
   -e TZ=Europe/Berlin \
   ghcr.io/jsaedtler/cookidoo-mcp-docker
