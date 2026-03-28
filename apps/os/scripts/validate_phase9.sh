#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../../.." && pwd)"
cd "$ROOT"

if [ -f "$ROOT/.env" ]; then
  set -a
  # shellcheck disable=SC1091
  source "$ROOT/.env"
  set +a
fi

BASE="${BASE:-http://localhost:8000}"
USER_ID="${DEFAULT_USER_ID:-matheus}"
AUTH=()
if [ -n "${OS_SECURITY_KEY:-}" ]; then
  AUTH=(-H "Authorization: Bearer ${OS_SECURITY_KEY}")
fi

run_curl() {
  local method="$1"
  local url="$2"
  local out="$3"
  local body="${4:-}"
  if [ -n "$body" ]; then
    curl -sS --max-time 60 -X "$method" "$url" \
      "${AUTH[@]}" \
      -H "X-User-ID: ${USER_ID}" \
      -H "Content-Type: application/json" \
      -d "$body" >"$out"
  else
    curl -sS --max-time 60 -X "$method" "$url" \
      "${AUTH[@]}" \
      -H "X-User-ID: ${USER_ID}" >"$out"
  fi
}

echo "== PRECHECK voice health/config =="
run_curl "GET" "$BASE/health/voice" "/tmp/t9_health_voice.json"
run_curl "GET" "$BASE/voice/config" "/tmp/t9_voice_config.json"
python3 - <<'PY'
import json
h=json.load(open('/tmp/t9_health_voice.json'))
c=json.load(open('/tmp/t9_voice_config.json'))
assert h.get('ok') is True, h
assert c.get('ok') is True, c
print('[PASS] PRECHECK voice endpoints')
PY

echo
echo "== T9-1 wakeword calibração =="
SID1="t9-wakeword-$(date +%s)"
run_curl "POST" "$BASE/voice/wakeword/calibrate" "/tmp/t9_1_wakeword.json" "$(cat <<JSON
{
  "session_id": "${SID1}",
  "threshold": 0.55,
  "chunk_size": 1024,
  "attempts": [
    {"expected": true, "detected": true, "latency_ms": 160},
    {"expected": true, "detected": true, "latency_ms": 170},
    {"expected": true, "detected": true, "latency_ms": 175},
    {"expected": true, "detected": true, "latency_ms": 180},
    {"expected": true, "detected": true, "latency_ms": 178},
    {"expected": true, "detected": true, "latency_ms": 169},
    {"expected": true, "detected": true, "latency_ms": 171},
    {"expected": true, "detected": true, "latency_ms": 181},
    {"expected": true, "detected": true, "latency_ms": 177},
    {"expected": true, "detected": true, "latency_ms": 168},
    {"expected": true, "detected": true, "latency_ms": 173},
    {"expected": true, "detected": true, "latency_ms": 176},
    {"expected": true, "detected": true, "latency_ms": 179},
    {"expected": true, "detected": true, "latency_ms": 182},
    {"expected": true, "detected": true, "latency_ms": 174},
    {"expected": true, "detected": true, "latency_ms": 172},
    {"expected": true, "detected": true, "latency_ms": 167},
    {"expected": true, "detected": true, "latency_ms": 166},
    {"expected": true, "detected": true, "latency_ms": 165},
    {"expected": false, "detected": false, "latency_ms": 0}
  ]
}
JSON
)"
python3 - <<'PY'
import json
d=json.load(open('/tmp/t9_1_wakeword.json'))
assert d.get('ok') is True, d
m=d.get('metrics') or {}
assert m.get('total_attempts',0) >= 20, m
assert float(m.get('recall',0)) >= 0.95, m
assert float(m.get('false_positive_rate',1)) <= 0.10, m
print('[PASS] T9-1 wakeword recall/fpr')
PY

echo
echo "== T9-2 SSE -> TTS incremental pipeline =="
SID2="t9-stream-$(date +%s)"
run_curl "POST" "$BASE/voice/metric" "/tmp/t9_2_metric_first.json" "{\"session_id\":\"${SID2}\",\"stage\":\"voice.sse.first_token\",\"duration_ms\":120,\"status\":\"ok\"}"
run_curl "POST" "$BASE/voice/tts/incremental" "/tmp/t9_2_tts.json" "$(cat <<JSON
{
  "session_id":"${SID2}",
  "max_chunk_chars": 100,
  "text":"Este eh um texto longo para validar chunking incremental de TTS. A resposta deve ser dividida em multiplos blocos para permitir inicio de fala antes do termino completo da geracao textual."
}
JSON
)"
run_curl "POST" "$BASE/voice/metric" "/tmp/t9_2_metric_done.json" "{\"session_id\":\"${SID2}\",\"stage\":\"voice.sse.completed\",\"duration_ms\":1450,\"status\":\"ok\"}"
run_curl "GET" "$BASE/ui/voice/debug?session_id=${SID2}&limit=200" "/tmp/t9_2_debug.json"
python3 - <<'PY'
import json
t=json.load(open('/tmp/t9_2_tts.json'))
d=json.load(open('/tmp/t9_2_debug.json'))
assert t.get('ok') is True, t
assert t.get('status') == 'ready', t
assert int(t.get('chunks_count',0)) >= 2, t
items=d.get('items') or []
stages=[str(x.get('stage','')) for x in items]
assert 'voice.sse.first_token' in stages, stages
assert 'voice.tts.incremental' in stages, stages
assert 'voice.sse.completed' in stages, stages
print('[PASS] T9-2 pipeline incremental + debug')
PY

echo
echo "== T9-3 cancelamento por voz =="
SID3="t9-cancel-$(date +%s)"
run_curl "POST" "$BASE/voice/cancel" "/tmp/t9_3_cancel.json" "{\"session_id\":\"${SID3}\",\"reason\":\"voice_cancel_test\"}"
run_curl "POST" "$BASE/voice/tts/incremental" "/tmp/t9_3_tts.json" "{\"session_id\":\"${SID3}\",\"text\":\"nao deve falar pois sessao foi cancelada\"}"
run_curl "GET" "$BASE/ui/voice/debug?session_id=${SID3}&limit=200" "/tmp/t9_3_debug.json"
python3 - <<'PY'
import json
c=json.load(open('/tmp/t9_3_cancel.json'))
t=json.load(open('/tmp/t9_3_tts.json'))
d=json.load(open('/tmp/t9_3_debug.json'))
assert c.get('ok') is True and c.get('cancelled') is True, c
assert t.get('ok') is True and t.get('status') == 'cancelled', t
assert d.get('cancelled') is True, d
stages=[str(x.get('stage','')) for x in (d.get('items') or [])]
assert 'voice.cancel' in stages, stages
print('[PASS] T9-3 cancelamento por voz')
PY

echo
echo "== RESULTADO FINAL =="
echo "PASS: T9-1 T9-2 T9-3"
