# UI Test Stack v1 (Desktop + Mobile)

Objetivo: validar ponta a ponta o cockpit da Fase 8 usando interface visual.

## Pré-requisitos
- AgentOS ativo em `http://localhost:8000`
- Electron desktop UI aberto
- Mobile UI (Expo) aberto
- `.env` carregado com `OS_SECURITY_KEY`

---

## Bloco A - Desktop UI (smoke de conexão)
1. Preencher `Base URL`, `Security Key`, `User ID`, `Agent UI Path`.
2. Clicar `Save Config`.
3. Clicar `Health Desktop Executor`.
4. Esperado: `ok=true` com `policy_dir`, `runtime_dir`, `allowed_shell_commands`.

---

## Bloco B - Chat + Session Console
1. Definir `session_id` novo (ex.: `ui-stack-<timestamp>`).
2. Enviar mensagem no chat.
3. Clicar `Session Console -> Load`.
4. Esperado:
- timeline atualizada com `step/tool/executor/status/mode/evidence`
- resumo com `timeline_steps > 0`

---

## Bloco C - Approvals (T8-1)
1. Gerar pendência de ação irreversível via API:
```bash
SID="ui-stack-approval-$(date +%s)"
FILE="/tmp/ui-stack-delete-$SID.txt"
echo "x" > "$FILE"
curl -s -X POST "http://localhost:8000/desktop-executor/fs/delete" \
  -H "Authorization: Bearer $OS_SECURITY_KEY" \
  -H "Content-Type: application/json" \
  -d "{\"file_path\":\"$FILE\",\"approved\":false,\"session_id\":\"$SID\"}"
```
2. Na UI, usar o `session_id` e clicar `Load`.
3. Em `Pending Approvals`, testar `Reject` e `Approve`.
4. Esperado:
- pendência aparece
- decisão resolve pendência
- `Approve` executa ação
- `Reject` bloqueia ação

---

## Bloco D - Timeline de evidências (T8-2)
1. No chat, pedir:
- abrir browser em URL
- pesquisar termo e resumir
2. Clicar `Session Console -> Load`.
3. Esperado:
- eventos `desktop_browser_open_url` e `desktop_browser_search_extract`
- `executor_device` preenchido
- `evidence` > 0 nos passos relevantes
4. Clicar `Export JSON` e `Export MD`.
5. Esperado: retorno com `ok=true`, `export_path`, `audit_profile`.

---

## Bloco E - Devices + Rules
1. Clicar `Refresh Devices`.
2. Clicar `Load Policies`.
3. Clicar `Load Routing Rules`.
4. Esperado:
- devices online/offline aparecem
- policies carregam `risk_policy`, `shell_allowlist`, `filesystem_roots`, `danger_patterns`
- routing rules retornam lista consistente

---

## Bloco F - Memory Graph (T8-3)
1. Em `Memory Graph`, usar `capability_id=desktop.fs.patch`.
2. Clicar `Load Graph`.
3. Esperado:
- `count_nodes > 0`
- relação `required_tool`
- relação de validação (`smoke_test_ref` e/ou `evidence_ref`)

---

## Bloco G - Approval Preview + Master Mode (T8-4)
1. Em `Master Mode + Listening`, ativar:
- scope `desktop`
- pin `1234`
- ttl `900`
2. Em `Approval Preview`:
- `action_type=fs_apply_patch` -> preview com auto-approve em risco médio
- `action_type=fs_delete` -> preview com confirmação obrigatória
3. Esperado:
- `fs_apply_patch`: `auto_approved_by_master=true`
- `fs_delete`: `requires_confirmation=true` e `auto_approved_by_master=false`

---

## Bloco H - Execution Mode Toggle (Desktop)
1. Em `Desktop Execution Mode`, clicar `Get Mode`.
2. Selecionar `interactive` e clicar `Set Mode`.
3. Clicar `Get Mode` novamente.
4. Esperado:
- `configured_mode=interactive`
5. Repetir para `auto` e `background`.

---

## Bloco I - Downloads / Artifacts
1. Clicar `Load Downloads`.
2. Esperado:
- lista de artefatos quando houver transferência/execução que gera arquivo
- links de download válidos

---

## Bloco J - Mobile UI
1. Enviar mensagem no chat mobile.
2. `Refresh Approvals` e resolver uma pendência.
3. `Refresh Downloads` e abrir artefato.
4. Alternar listening (`desktop/mobile`).
5. `Refresh Devices`.
6. Esperado:
- dados consistentes com backend e desktop UI

---

## Critério de conclusão
- Blocos A a J executados sem regressão.
- Para checklist Fase 8, marcar:
  - `T8-1`
  - `T8-2`
  - `T8-3`
  - `T8-4`
