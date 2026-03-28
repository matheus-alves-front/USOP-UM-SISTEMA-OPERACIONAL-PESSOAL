#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
COMPOSE_FILE="$ROOT_DIR/infra/docker/docker-compose.yml"
ENV_FILE="$ROOT_DIR/.env"
ENV_FILE_FALLBACK="$ROOT_DIR/.env.example"

if [[ ! -f "$ENV_FILE" ]]; then
  echo "[INFO] .env não encontrado. Usando .env.example como fallback."
  ENV_FILE="$ENV_FILE_FALLBACK"
fi

docker compose -f "$COMPOSE_FILE" --env-file "$ENV_FILE" up -d
