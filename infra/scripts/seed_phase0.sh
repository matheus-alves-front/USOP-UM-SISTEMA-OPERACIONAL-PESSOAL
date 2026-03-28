#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
SEED_SRC="$ROOT_DIR/apps/os/seeds/structured_memory.seed.json"
EVIDENCE_DIR="$ROOT_DIR/artifacts/evidence"
EVIDENCE_FILE="$EVIDENCE_DIR/phase0-seed-$(date +%Y%m%d-%H%M%S).log"

mkdir -p "$EVIDENCE_DIR"

if [[ ! -f "$SEED_SRC" ]]; then
  echo "[ERROR] Seed file não encontrado: $SEED_SRC" | tee -a "$EVIDENCE_FILE"
  exit 1
fi

{
  echo "[INFO] Phase 0 seed preparado."
  echo "[INFO] Seed source: $SEED_SRC"
  echo "[INFO] Fixture knowledge: $ROOT_DIR/apps/os/fixtures/knowledge/phase0_sample.txt"
  echo "[INFO] Próxima etapa (fase futura): aplicar via tools de memória dedicadas."
} | tee -a "$EVIDENCE_FILE"
