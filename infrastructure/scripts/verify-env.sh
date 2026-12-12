#!/usr/bin/env bash
set -euo pipefail

if [ ! -f .env ]; then
  echo "No .env file found. Copying .env.example -> .env"
  cp .env.example .env
fi

echo "Validating docker compose configuration..."
docker compose config --quiet
echo "Docker Compose configuration is valid."
