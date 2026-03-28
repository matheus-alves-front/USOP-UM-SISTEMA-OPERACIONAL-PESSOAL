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

echo "== PRECHECK =="
run_curl "GET" "$BASE/health/desktop-executor" "/tmp/t8_health.json"
python3 - <<'PY'
import json
d=json.load(open('/tmp/t8_health.json'))
assert d.get('ok') is True, d
print('[PASS] PRECHECK desktop executor health')
PY

echo

echo "== T8-1 approvals pendentes + approve/reject =="
SID1="t8-approval-$(date +%s)"
TARGET1="/tmp/t8-delete-${SID1}.txt"
echo "t8" > "$TARGET1"

run_curl "POST" "$BASE/desktop-executor/fs/delete" "/tmp/t8_1_delete_req.json" "{\"file_path\":\"${TARGET1}\",\"approved\":false,\"session_id\":\"${SID1}\"}"
run_curl "GET" "$BASE/ui/approvals/pending?session_id=${SID1}&limit=50" "/tmp/t8_1_pending.json"

APPROVAL_ID="$(python3 - <<'PY'
import json
req=json.load(open('/tmp/t8_1_delete_req.json'))
assert str(req.get('status','')).lower()=='awaiting_confirmation', req
pending=json.load(open('/tmp/t8_1_pending.json'))
items=pending.get('items') or []
assert len(items)>=1, pending
hit=None
for it in items:
    if str(it.get('tool_name',''))=='desktop_fs_delete':
        hit=it
        break
assert hit is not None, items
print(hit['approval_id'])
print('[PASS] T8-1 pending apareceu')
PY
)"
APPROVAL_ID="$(echo "$APPROVAL_ID" | head -n1)"

run_curl "POST" "$BASE/ui/approvals/${APPROVAL_ID}/decision" "/tmp/t8_1_decision.json" '{"decision":"approve","resolved_by":"phase8_script"}'
run_curl "GET" "$BASE/ui/approvals/pending?session_id=${SID1}&limit=50" "/tmp/t8_1_pending_after.json"

TARGET1="$TARGET1" python3 - <<'PY'
import json, os
res=json.load(open('/tmp/t8_1_decision.json'))
assert res.get('ok') is True, res
assert str(res.get('status','')).lower() in {'approved','completed'}, res
ex=res.get('execution_result') or {}
assert str(ex.get('status','')).lower()=='completed', ex
assert not os.path.exists(os.environ['TARGET1']), 'arquivo deveria ter sido removido'
p=json.load(open('/tmp/t8_1_pending_after.json'))
assert int(p.get('count',0))==0, p
print('[PASS] T8-1 approve executou e limpou pendência')
PY

echo

echo "== T8-2 timeline com evidências =="
SID2="t8-timeline-$(date +%s)"
run_curl "POST" "$BASE/desktop-executor/browser/open" "/tmp/t8_2_open.json" "{\"url\":\"https://www.linkedin.com\",\"mode\":\"auto\",\"session_id\":\"${SID2}\"}"
run_curl "POST" "$BASE/desktop-executor/browser/search" "/tmp/t8_2_search.json" "{\"query\":\"openai chatgpt\",\"max_results\":3,\"session_id\":\"${SID2}\"}"
run_curl "GET" "$BASE/session-timeline/${SID2}?limit=200" "/tmp/t8_2_timeline.json"

python3 - <<'PY'
import json
open_r=json.load(open('/tmp/t8_2_open.json'))
search_r=json.load(open('/tmp/t8_2_search.json'))
tl=json.load(open('/tmp/t8_2_timeline.json'))
assert open_r.get('ok') is True, open_r
assert search_r.get('ok') is True, search_r
items=tl.get('items') or []
assert len(items)>=2, tl
names=[str(x.get('tool_name','')) for x in items]
assert 'desktop_browser_open_url' in names, names
assert 'desktop_browser_search_extract' in names, names
for it in items:
    if it.get('tool_name') in {'desktop_browser_open_url','desktop_browser_search_extract'}:
        assert it.get('executor_device'), it
        assert it.get('status'), it
        refs=it.get('evidence_refs') or []
        assert isinstance(refs,list) and len(refs)>=1, it
print('[PASS] T8-2 timeline contém tool/device/status/evidence')
PY

echo

echo "== T8-3 memory graph capability =="
run_curl "GET" "$BASE/ui/memory-graph?capability_id=desktop.fs.patch&limit=400" "/tmp/t8_3_graph.json"
python3 - <<'PY'
import json
g=json.load(open('/tmp/t8_3_graph.json'))
assert g.get('ok') is True, g
assert int(g.get('count_nodes',0)) >= 1, g
nodes=g.get('nodes') or []
edges=g.get('edges') or []
assert any(str(n.get('id','')).startswith('capability::desktop.fs.patch') for n in nodes), nodes
rels={str(e.get('relation_type','')) for e in edges}
assert 'required_tool' in rels, rels
assert ('smoke_test_ref' in rels) or ('evidence_ref' in rels), rels
print('[PASS] T8-3 memory graph capability/tools/validation')
PY

echo

echo "== T8-4 master mode e irreversível =="
run_curl "POST" "$BASE/ui/master-mode/activate" "/tmp/t8_4_activate.json" '{"scope":"desktop","ttl_seconds":600,"pin":"1234","auto_approve_max_risk":"medium"}'
run_curl "POST" "$BASE/ui/approvals/preview" "/tmp/t8_4_delete_preview.json" '{"action_type":"fs_delete","message":"apagar arquivo","listening_device":"desktop"}'
run_curl "POST" "$BASE/ui/approvals/preview" "/tmp/t8_4_patch_preview.json" '{"action_type":"fs_apply_patch","message":"editar arquivo","listening_device":"desktop"}'
run_curl "POST" "$BASE/ui/master-mode/deactivate" "/tmp/t8_4_deactivate.json" '{"scope":"desktop","pin":"1234"}'
python3 - <<'PY'
import json
act=json.load(open('/tmp/t8_4_activate.json'))
del_prev=json.load(open('/tmp/t8_4_delete_preview.json'))
pat_prev=json.load(open('/tmp/t8_4_patch_preview.json'))
deact=json.load(open('/tmp/t8_4_deactivate.json'))
assert act.get('active') is True or act.get('enabled') is True or act.get('record_id'), act
pd=del_prev.get('preview') or {}
assert pd.get('irreversible') is True, pd
assert pd.get('requires_confirmation') is True, pd
assert pd.get('auto_approved_by_master') is False, pd
pp=pat_prev.get('preview') or {}
assert pp.get('auto_approved_by_master') is True, pp
assert deact.get('enabled') is False or deact.get('active') is False or deact.get('deactivated_at'), deact
print('[PASS] T8-4 master mode respeita irreversível com confirmação')
PY

echo

echo "== RESULTADO FINAL =="
echo "PASS: T8-1 T8-2 T8-3 T8-4"
