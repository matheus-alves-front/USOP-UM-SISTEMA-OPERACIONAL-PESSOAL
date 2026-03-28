# SOFTWARE-CHECKLIST.v2.md
> Checklist **phaseada** para construir o **JARVIS Personal OS (memory-first)** do zero até **prod local testável**.
>
> Base: `SOFTWARE-REQUIREMENTS`, `SOFTWARE-ARCHITECTURE`, `MEMORY-ARCHITECTURE` + `FINAL-TEST`.
>
> Data: 2026-02-13

**Legenda**
- `[ ]` pendente
- `[x]` concluído
- `(*)` exige decisão/validação manual
- `(!)` alto risco (exige gate / confirmação)

---

## Regras do jogo (não negociáveis)
1. **Passa de fase só com 100% da fase concluída.**
2. Cada fase termina com **Testes de Fase** obrigatórios (com critérios de aceite).
3. Tudo que altera o mundo real (arquivos, shell, email, device) precisa de **evidência**:
   - stdout/stderr, diff, screenshot, event log, arquivo gerado, etc.
4. **Memory-first**:
   - logs != memória
   - toda “capability” só vira `active` após smoke test + evidência + registro.
5. **Device Fabric**:
   - usuário escolhe **apenas** “quem está ouvindo”
   - execução pode ser remota em qualquer device conectado (desktop/mobile), roteada por regras.
6. **Sem endpoints inventados como core**:
   - runs/sessions/memories/knowledge via API do AgentOS.
7. **Tudo versionado**:
   - memória estruturada com `version`/`supersedes`/`status`, dedup e conflito.
8. **Ações sensíveis sempre com gate**:
   - `requires_confirmation=True` quando aplicável.
   - `Master Mode TTL` nunca remove confirmação de irreversíveis.

---

## Padrão obrigatório para testes de fase
Todo teste `T*-*` deve declarar explicitamente:
- Entrada (prompt/ação ou chamada API).
- Pré-condição (estado esperado antes do teste).
- Evidência mínima obrigatória (`stdout|stderr|diff|screenshot|event_log|export`).
- Critério de aceite objetivo (status/campo/resultado esperado).
- Timeout de verificação (quando aplicável).

---

## FASE 0 — Repo, Infra, Bootstrap (rodável e repetível)
**Objetivo:** monorepo preparado, infra estável, AgentOS rodando com 1 agente “jarvis” e base de testes reproduzível.

### 0.1 Estrutura do monorepo
- [x] `apps/os` (runtime AgentOS + kernel + agents + tools + memory + knowledge + policies + session + device_fabric)
- [x] `apps/desktop` (UI desktop: Electron wrapper + Agent UI + painéis extras)
- [x] `apps/mobile` (UI mobile: RN/Expo + background service + executor mobile)
- [x] `packages/protocol` (DTOs/eventos: runs, approvals, device commands, evidence)
- [x] `packages/policies` (YAMLs: risk, allowlists, routing defaults, danger patterns)
- [x] `packages/voice` (wakeword/stt/tts wrappers + gateway)
- [x] `infra/docker` e `infra/scripts`
- [x] `docs/plans` (planos gerados pelo code_agent)

### 0.2 Infra docker-compose (local)
- [x] `infra/docker/docker-compose.yml`
  - [x] Postgres + pgvector
  - [x] Qdrant + volume persistente
- [x] scripts `infra/scripts/up.sh` e `down.sh`
- [x] `.env.example` completo:
  - [x] DB/Qdrant
  - [x] LLM/Embeddings
  - [x] `LLM_PROVIDER` model-agnóstico (`ollama|claude|gemini|openai`)
  - [x] variáveis por provider (Ollama/Claude/Gemini/OpenAI)
  - [x] Auth (`OS_SECURITY_KEY`)
  - [x] Voice

### 0.3 Harness mínimo de teste
- [x] seed script para dados mínimos (`identity`, `tool_map` básico, `capability` exemplo)
- [x] fixtures para knowledge ingest (arquivo/texto controlado)
- [x] mock/stub de mobile executor para testes locais iniciais
- [x] pasta padrão para evidências/export de sessão

### 0.4 Smoke: AgentOS sobe
- [x] `apps/os/agno_os.py`:
  - [x] `AgentOS(agents=[jarvis, ...])`
  - [x] `app = agent_os.get_app()`
  - [x] `agent_os.serve(...)`
  - [x] provider layer para LLM via env (`LLM_PROVIDER`) sem acoplamento a um modelo único
- [x] `apps/os/requirements.txt` inclui dependências de runtime do PostgresDb (ex.: `sqlalchemy`)
- [x] `apps/os/requirements.txt` inclui extras do AgentOS (`agno[os]`) e SDKs dos providers alvo (`ollama|openai|anthropic|google`)
- [x] health de Postgres compatível com `DB_URL` estilo SQLAlchemy (`postgresql+psycopg://`)
- [x] healthcheck de Qdrant no compose ajustado para evitar `unhealthy` por comando incompatível
- [x] Validar runtime:
  - [x] `/docs`
  - [x] `/config`
  - [x] `/agents`

### 0.5 Health endpoints básicos
- [x] implementar/validar `/health`
- [x] implementar/validar `/health/postgres`
- [x] implementar/validar `/health/qdrant`
- [x] implementar/validar `/health/voice`

#### Testes de Fase 0 (obrigatório)
- [x] **T0-1**: `docker compose up` sobe Postgres + Qdrant sem erro; restart preserva volume.
- [x] **T0-2**: AgentOS sobe e `/docs` lista rotas de runs/sessions/memories/knowledge.
- [x] **T0-3**: `POST /agents/jarvis/runs` responde SSE usando body em `multipart/form-data` ou `x-www-form-urlencoded` (campo obrigatório `message`).
- [x] **T0-4**: `/health*` retornam `OK` com latências plausíveis.
- [x] **T0-5**: seed/harness executa sem erro e gera dados/evidências esperadas.
- [x] **T0-6**: trocar `LLM_PROVIDER` (ex.: `ollama`) e validar `/health/llm` refletindo provider/model sem alterar código.

---

## FASE 1 — Persistência real (Postgres) + Sessions + Segurança base
**Objetivo:** AgentOS usando Postgres como source of truth, sessions persistem, auth/cancel operacionais.

### 1.1 PostgresDb no AgentOS
- [x] trocar `SqliteDb` por `PostgresDb`
- [x] `DB_URL` no `.env`
- [x] migrations / criação de tabelas (se aplicável)

### 1.2 Sessions persistentes
- [x] rodar runs com `session_id` e verificar reuso
- [x] persistir `user_id` padrão (`matheus`) em toda chamada

### 1.3 Auth por `OS_SECURITY_KEY` (*)
- [x] habilitar bearer-token em todas as rotas quando configurado
- [x] UI desktop/mobile envia header automaticamente quando definido

### 1.4 Cancelamento e timeout de run
- [x] suportar cancelamento via API/UI
- [x] garantir estado final coerente (`completed|cancelled|failed`)

#### Testes de Fase 1
- [x] **T1-1**: criar sessão, rodar run, reiniciar OS, recuperar histórico da sessão.
- [x] **T1-2**: com `OS_SECURITY_KEY` setado, request sem token falha, com token passa.
- [x] **T1-3**: cancelar run em andamento interrompe execução e registra evento de cancel.

---

## FASE 2 — Kernel Loop + Memória Estruturada (memory-first de verdade)
**Objetivo:** fixar o loop oficial auditável e a política de memória estruturada versionada.

### 2.1 Kernel Loop (contrato e módulos)
- [x] contrato de entrada:
  - [x] `{message, user_id, session_id, listening_device, client_device_id}`
- [x] contrato de saída:
  - [x] `{final_text, events[], evidence[], memory_writes[]}`
- [x] módulos:
  - [x] `normalize`
  - [x] `retrieve`
  - [x] `routines`
  - [x] `capability_check`
  - [x] `plan`
  - [x] `route`
  - [x] `gate`
  - [x] `execute`
  - [x] `memory_write`
  - [x] `respond`

### 2.2 Core blocks (sempre no contexto)
- [x] bootstrap dos core blocks:
  - [x] `[human]`, `[persona]`, `[policies]`, `[routing]`, `[tool_map_summary]`
- [x] regras: core curto; update manual via tools (não via auto-update)

### 2.3 Memory write via tools (sem auto-write)
- [x] `update_memory_on_run=False`
- [x] tools:
  - [x] `memory.create(versioned)`
  - [x] `memory.supersede`
  - [x] `memory.deprecate`
  - [x] `memory.mark_conflicting`
  - [x] `memory.query` (por layer/type/tags)

### 2.4 Schema mínimo obrigatório (Structured Memory)
- [x] validar em toda escrita:
  - [x] `id`, `layer`, `type`, `content`, `source`, `confidence`, `tags`
  - [x] `created_at`, `updated_at`, `version`, `supersedes`, `status`
  - [x] `relations[]`, `evidence_refs[]`, `reason` (quando supersede/deprecate)

### 2.5 Entidades mínimas
- [x] `identity`
- [x] `jarvis_core`
- [x] `projects`
- [x] `routines`
- [x] `skills`
- [x] `capabilities`
- [x] `training`
- [x] `tool_map`
- [x] `routing_rules`
- [x] `devices`
- [x] `session_summaries`

### 2.6 Dedup + conflito
- [x] dedup por `(layer,type,hash(content),time_window)` + idempotency key
- [x] conflito: fato novo diverge de memória high-confidence -> `conflicting` + HITL

### 2.7 Session summary policy
- [x] gerar `session_summary` como compressão de log
- [x] **não promover para memória automaticamente**
- [x] promover somente via tool explícita de memory write

### 2.8 Hardening pós-validação
- [x] evitar poluição de `chat_history` por contexto interno do kernel (sem sobrescrever mensagem do usuário)
- [x] injetar contexto de memória como contexto adicional de sistema apenas durante o run
- [x] bloquear `memory.query` sem filtro explícito para evitar tool-call espúria em prompts genéricos
- [x] limitar contexto injetado por tamanho configurável (`KERNEL_CONTEXT_MAX_CHARS`)

#### Testes de Fase 2
- [x] **T2-1**: “Quem sou eu?” retorna `identity` após restart.
- [x] **T2-2**: atualizar preferência cria nova versão com `supersedes` e deprecia anterior.
- [x] **T2-3**: dedup impede writes duplicados em chamadas repetidas.
- [x] **T2-4**: conflito (X vs Y) gera status `conflicting` e pedido de confirmação.
- [x] **T2-5**: summary de sessão é gerado/reutilizado e não vira memória sem ação explícita.
- [x] **T2-6**: execução de request percorre todos os passos do loop com eventos auditáveis.

---

## FASE 3 — Knowledge Base (Qdrant) + Ingestão + Grounding
**Objetivo:** RAG oficial do Agno, coleções por escopo, ingestão com metadados e aprendizado referenciado.

### 3.1 Qdrant + Knowledge
- [x] `vector_db = Qdrant(collection=..., url=..., api_key=...)`
- [x] `knowledge_base = Knowledge(vector_db=vector_db)`
- [x] coleções padrão:
  - [x] `jarvis_global`
  - [x] `jarvis_domain_<slug>`
  - [x] `jarvis_agent_<agent>`
  - [x] `jarvis_project_<slug>` (opcional)

### 3.2 Ingestão (URL, arquivo, texto)
- [x] `knowledge.insert(url=...)`
- [x] `knowledge.insert(file=...)` (quando aplicável)
- [x] chunking configurável (`chunk_size`/`overlap`)
- [x] metadata obrigatória:
  - [x] `source_ref`, `domain`, `agent_scope`, `timestamp`, `confidence`
  - [x] `tags[]`, `doc_version`, `is_active`

### 3.3 Grounding estrito
- [x] respostas usando knowledge só podem citar/ancorar em trechos recuperados
- [x] sem chunks suficientes: admitir limitação e sugerir ingestão/pesquisa

### 3.4 Regra “aprendeu de verdade”
- [x] após ingestão relevante, criar structured memory com `relation/evidence_ref` para knowledge
- [x] quando aplicável, exigir capability + smoke test para marcar aprendizado concluído

#### Testes de Fase 3
- [x] **T3-1**: ingerir doc por URL/domínio e responder com grounding em trechos retornados.
- [x] **T3-2**: sem chunks, Jarvis não inventa; admite limitação.
- [x] **T3-3**: inserir doc versão 2 marca versão 1 inativa (quando suportado).
- [x] **T3-4**: ingestão + memória referenciada + (se aplicável) smoke test => aprendizado válido.

---

## FASE 4 — Tool Governance + Capability Registry + Skills/Routines
**Objetivo:** tornar tools/capabilities/skills/routines consultáveis e coerentes com o kernel.

### 4.1 Tool Map (inventário de tools)
- [x] entidade `tool_map` persistida:
  - [x] `tool_name`
  - [x] `category`
  - [x] `description`
  - [x] `input_schema` / `output_schema`
  - [x] `risk_level`
  - [x] `required_gate`
  - [x] `executor_scope` (`desktop|mobile|any`)
  - [x] `examples`
  - [x] `status`
  - [x] `last_validated_at`
- [x] loader que consolida:
  - [x] tools Python
  - [x] tools MCP
  - [x] tools por executor (desktop/mobile)

### 4.2 Capability Registry (executável e validado)
- [x] entidade `capabilities` persistida:
  - [x] `capability_id`
  - [x] `description`
  - [x] `required_tools[]`
  - [x] `executor_scope`
  - [x] `risk_level` + `gate`
  - [x] `status: pending|active|deprecated`
  - [x] `smoke_test_ref` + `evidence_ref`
  - [x] `validated_at`

### 4.3 Skill (procedimento reutilizável)
- [x] entidade `skills`:
  - [x] `skill_id`
  - [x] `goal`
  - [x] `steps` (refs para capabilities)
  - [x] `constraints` (preferências, riscos)
  - [x] `knowledge_refs[]`
  - [x] `examples`

### 4.4 Routine (workflow com trigger)
- [x] entidade `routines`:
  - [x] `routine_id`
  - [x] `skill_ref`
  - [x] `trigger` (`time|session_start|event|manual`)
  - [x] `conditions`
  - [x] `schedule`
  - [x] `status`
  - [x] `last_run` + `last_result`

### 4.5 Governança operacional
- [x] registrar/atualizar tool e capability via mecanismos explícitos
- [x] healthcheck/smoke vinculado a capability crítica
- [x] kernel consulta Tool Map (retrieve) e Capability Registry (capability check)

#### Testes de Fase 4
- [x] **T4-1**: “Quais tools você tem?” retorna `tool_map_summary` + lista consultável.
- [x] **T4-2**: capability ausente para tarefa solicitada -> registrar `capability pending` e não executar cegamente.
- [x] **T4-3**: criar routine simples de `session_start` e validar disparo/auditoria.

---

## FASE 5 — Especialistas + Contrato de Delegação + Learning Loop controlado
**Objetivo:** Jarvis orquestra especialistas e fecha ciclo de evolução (`pending -> active`).

### 5.1 Agentes mínimos
- [x] `jarvis` (entrypoint da UI)
- [x] `research_agent`
- [x] `code_agent`
- [x] `computer_agent`
- [x] `mobile_agent` (stub inicial permitido)
- [x] `designer_agent` (stub de contrato)

### 5.2 Contrato de delegação (obrigatório)
- [x] tool `run_agent_task(agent_id, payload)` define:
  - [x] objetivo
  - [x] ferramentas permitidas
  - [x] formato de saída
  - [x] evidências exigidas
- [x] retorno padronizado:
  - [x] `result`
  - [x] `evidence[]`
  - [x] `recommended_memory_writes[]`

### 5.3 Learning loop end-to-end
- [x] gap detectado -> `capability pending`
- [x] `research_agent` retorna fontes + plano de ingest/tags
- [x] `code_agent` gera plano `.md` implementável
- [x] implementação + smoke test com evidência
- [x] capability atualizada para `active` + `validated_at`
- [x] Tool Map/Skills atualizados quando aplicável

### 5.4 Documentação operacional (tools + especialistas)
- [x] revisar e atualizar `docs/TOOL-INTEGRATION.md` com contrato final de delegação multiagente (`run_agent_task`) e fluxo oficial de promoção `pending -> active`.

#### Testes de Fase 5
- [x] **T5-1**: Jarvis delega pesquisa; retorna fontes + proposta de ingest.
- [x] **T5-2**: Jarvis delega plano ao code_agent; gera `.md` implementável.
- [x] **T5-3**: fluxo completo `pending -> smoke -> active` atualiza capability e tool map.
- [x] **T5-4**: Jarvis delega ação ao computer_agent; captura evidência.

---

## FASE 6 — Device Fabric (Listening != Execution) + Executor Mobile
**Objetivo:** execução cross-device auditável, com roteamento por step e fallback robusto.

### 6.1 Device Registry
- [x] registro persistido `devices`:
  - [x] `device_id`
  - [x] `type (desktop|mobile)`
  - [x] `online_state`
  - [x] `last_seen_at`
  - [x] `trusted`
  - [x] `executor_endpoint`
  - [x] `supported_capabilities[]`
- [x] heartbeat de devices (mobile/desktop)

### 6.2 Execution Router
- [x] componente `execution_router`:
  - [x] recebe plano de steps (`required_capability` por step)
  - [x] escolhe executor por step (desktop/mobile)
  - [x] respeita `routing_rules` + risco
  - [x] quando executor indisponível: `pending` ou fallback explícito

### 6.3 DeviceHub / protocolo de jobs (cross-device)
- [x] canal de jobs (websocket/poll) mobile <-> desktop
- [x] contrato de job:
  - [x] `job_id` (idempotency key)
  - [x] `steps[]`
  - [x] `payload`
  - [x] `approval_token` (se gated)
  - [x] `deadline/timeout`
- [x] retorno de evidência:
  - [x] `event_log`
  - [x] `result_payload`
  - [x] `screenshot_ref` (quando permitido)
  - [x] `error`

### 6.4 Mobile Executor (RN/Expo)
- [ ] background service Android:
  - [ ] recebe job do desktop
  - [ ] executa actions (call, open app, notification)
  - [ ] retorna evidence (event log + optional screenshot/recording)
- [ ] permissões e UX de consentimento (obrigatório)
  - [x] Implementado como stub operacional (poller + consentimento por ação no app mobile), pronto para evolução nativa RN/Expo.

### 6.5 File bridge mínimo para cross-device
- [x] capability mínima `desktop.fs.read_file` (allowlist de roots)
- [x] capability `desktop_send_file_to_mobile` com evidência de transferência
- [x] capability `mobile_upload_file_to_desktop` (mínimo funcional)

#### Testes de Fase 6
- [x] **T6-1**: “Do mobile: me envie arquivo X do PC” -> desktop lê em root permitida, mobile recebe link/arquivo.
- [ ] **T6-2**: “Do desktop: ligue para Luana no celular” -> mobile executor realiza ação e retorna evidência.
- [x] **T6-3**: mobile offline -> task vira `pending`/fallback; Jarvis informa indisponibilidade.
- [x] **T6-4**: retry de mesmo `job_id` não duplica ação (idempotência).

---

## FASE 7 — Controle do Computador (Desktop Executor) + Evidência visível
**Objetivo:** controle robusto do desktop (shell/fs/browser/gui) com logs e provas auditáveis.

### 7.1 ShellRunner (policy-based)
- [x] allowlist + danger patterns
- [x] timeout + capture stdout/stderr
- [x] requires_confirmation para comandos fora do safe set

### 7.2 FileSystem ops (completo)
- [x] roots allowlist
- [x] write via patch (diff obrigatório)
- [x] move/delete gated (!)

### 7.3 Browser (Playwright MCP)
- [x] navegar, extrair, screenshot
- [x] anti click-blind
- [x] evidência: screenshot before/after

### 7.4 Session Timeline + export
- [x] timeline por step:
  - [x] tool invoked
  - [x] executor device
  - [x] status
  - [x] evidence link (screenshot/log/diff)
- [x] export de sessão (JSON/MD)

#### Testes de Fase 7
- [x] **T7-1**: “Abra LinkedIn” -> browser abre; screenshots before/after no timeline.
- [x] **T7-2**: “Pesquise X e resuma” -> extrai dados + evidência + resumo.
- [x] **T7-3**: ação destrutiva sem confirmação -> run pausa; sem approve não executa.
- [x] **T7-4**: edição de arquivo mostra diff, aplica patch e registra evidência.

---

## FASE 8 — UI Desktop + UI Mobile + Painéis avançados + Master Mode
**Objetivo:** cockpit completo com approvals, devices, rules, memory graph e controles de segurança.

### 8.1 Desktop UI (Electron)
- [x] embed Agent UI
- [x] painel “Session Console” (timeline + evidências)
- [x] painel “Devices” (online/offline, last seen, capabilities)
- [x] painel “Rules” (routing + risk + allowlists) (*)
- [x] painel “Memory Graph” (v0 navegável) (*)
- [x] approvals com preview de risco (diff/screenshot/executor alvo)
- [x] toggle de modo de execução desktop (auto|interactive|background)
- [x] APIs backend do cockpit prontas (`/ui/session-console`, `/ui/devices/status`, `/ui/rules/*`, `/ui/memory-graph`, `/ui/approvals/preview`)
- [x] app Electron v0 criado (painel único com conexão + chamadas para Session/Devices/Rules/Graph/Master/Listening/Approval Preview)
- [x] bootstrap local do Electron ajustado (`npm start` limpa `ELECTRON_RUN_AS_NODE` e usa fallback `--no-sandbox`)

### 8.2 Mobile UI (RN/Expo)
- [x] chat + streaming SSE
- [x] approvals
- [x] downloads panel (arquivos vindos do desktop)
- [x] toggle de listening device
- [x] device status (desktop/mobile)
- [x] APIs backend consumíveis pelo app mobile prontas (`/ui/listening-device`, `/ui/devices/status`, `/ui/session-console`)
- [x] app Expo v0 criado (cockpit mínimo para Session/Devices/Graph/Master/Listening)
- [x] bootstrap Expo corrigido com dependência obrigatória `expo-asset`
- [x] app mobile atualizado para SDK Expo estável mais recente (`expo@54.0.33`, `react-native@0.81.5`)

### 8.3 Master Mode TTL + PIN
- [x] ativação com TTL e PIN
- [x] auto-approve apenas risco low/medium
- [x] irreversíveis continuam exigindo confirmação
- [x] auditoria reforçada no export de sessão

#### Testes de Fase 8
- [x] runner unificado criado: `apps/os/scripts/validate_phase8.sh`
- [x] **T8-1**: run pausado aparece na UI; aprovar/rejeitar continua corretamente.
- [x] **T8-2**: timeline mostra evidências por step (tool/device/status/artefato).
- [x] **T8-3**: memory graph abre capability e mostra tools/validação/relações.
- [x] **T8-4**: master mode ativo não executa irreversível sem confirmação.
- [x] roteiro UI consolidado criado: `docs/UI-TEST-STACK.v1.md`

### 8.4 Rebaseline de conformidade (obrigatório antes da Fase 9)
- [ ] kernel `execute` deixa de ser stub `llm_only` e passa a orquestrar execução real por step
- [ ] fluxo de approval retoma corretamente a execução e devolve resposta final no chat (sem “sem conteúdo retornado”)
- [x] Session Console passa a atualizar automaticamente após decisão de approval (sem depender de refresh manual para estado crítico)
- [x] parser de alvo para deleção por chat corrigido (path absoluto sem truncamento por regex)
- [ ] modo `interactive` garante execução visual real (sem `completed_with_fallback` silencioso)
- [ ] `desktop_browser_search_extract` em modo interativo gera evidência visual explícita do fluxo (navegação + captura)
- [x] bridge determinístico browser/search publica status operacional explícito (completed/unavailable + detalhe) no chat
- [x] painel Rules permite editar/criar/desativar regras (não apenas leitura)
- [x] `packages/protocol` sai de placeholder e publica DTOs usados por desktop/mobile/runtime
- [x] `packages/voice` sai de placeholder com gateway mínimo funcional (base para Fase 9)

#### Testes de Rebaseline (bloqueadores)
- [ ] **RB-1**: approval de ação destrutiva retorna confirmação final no chat + status final `completed` no timeline
- [x] **RB-2**: browser open em `interactive` abre de forma visível e gera screenshots válidos (não placeholder)
- [x] **RB-3**: search em `interactive` evidencia o fluxo de navegação + extração com resultados úteis
- [x] **RB-4**: Rules CRUD via UI altera roteamento observado no Session Console
- [ ] **RB-5**: mobile approvals operam fim-a-fim sem terminal
- [x] **RB-6**: exports de sessão (JSON/MD) incluem evidências íntegras e decisões de gate

---

## FASE 9 — Voz always-on (robustez) + streaming incremental
**Objetivo:** voz previsível: wakeword >=95%, STT confiável, TTS incremental, cancel/barge-in.

- [x] wakeword calibração (`threshold`, `chunk size`) — backend/gateway
- [x] VAD/silêncio (evitar cortar cedo) — backend/gateway
- [x] streaming SSE -> TTS incremental — backend/gateway
- [x] cancelamento por voz (pré-run e durante speaking) — backend/gateway
- [x] painel debug de voz (latências por etapa) — backend/UI debug

### 9.1 Voz E2E (microfone -> comando -> execução)
- [ ] captura de microfone no desktop UI (PTT + always-on opcional)
- [ ] STT em tempo real integrado ao chat/run (sem fallback manual)
- [ ] execução de comando por voz fim-a-fim (ex.: “abra o browser…”)
- [ ] TTS reproduzido no cliente (desktop/mobile), não apenas chunking backend
- [ ] barge-in real no cliente: “cancela” interrompe áudio e run ativo

#### Testes de Fase 9
- [x] runner de validação criado: `apps/os/scripts/validate_phase9.sh`
- [x] **T9-1**: 20 tentativas wakeword -> >=95% acerto, falsos positivos controlados (backend).
- [x] **T9-2**: resposta longa começa a ser falada antes do fim do run (backend chunking + métricas).
- [x] **T9-3**: “cancela” interrompe fala e cancela run (backend/session).
- [ ] **T9-4**: falar “abra o browser com o site linkedin” no microfone executa ação fim-a-fim.
- [ ] **T9-5**: durante resposta por voz no cliente, “cancela” interrompe playback e cancela run.
- [ ] **T9-6**: mobile e desktop executam fluxo de voz E2E sem terminal.

---

## FASE 10 — Integrações externas + Production local readiness
**Objetivo:** integrar serviços reais com gates e concluir prontidão operacional local.

### 10.1 Gmail/Calendar (capabilities)
- [ ] listar emails (read-only)
- [ ] listar eventos (read-only)
- [ ] criar rascunho (gated)
- [ ] criar evento (gated)

### 10.2 Production local
- [ ] scripts de start/stop
- [ ] auto-start opcional (systemd/launchd) (*)
- [ ] backup de Postgres e Qdrant (*)
- [ ] restore drill validado
- [ ] health dashboard

### 10.3 Stress / Regression operacional
- [ ] 50 runs sequenciais (mix leitura/execução)
- [ ] restart durante execução + reconexão de UI
- [ ] validação de latência estável e sem bloat no CORE

#### Testes de Fase 10
- [ ] **T10-1**: listar emails com evidência e sem efeitos colaterais.
- [ ] **T10-2**: routine de sessão (ex.: agenda 10:00) executa e responde.
- [ ] **T10-3**: reboot completo mantém sessions/memory e executa novo run.
- [ ] **T10-4**: stress/restart passam sem inconsistência de estado.

---

# CHECKPOINT FINAL — “Prod local testável”
- [ ] UI desktop + UI mobile funcionando
- [ ] device fabric (mobile executa ações e desktop executa ações)
- [ ] memory-first (capabilities/skills/routines versionadas)
- [ ] tool governance consultável
- [ ] evidências completas por sessão
- [ ] voz always-on estável
- [ ] health endpoints operacionais
- [ ] critérios do `FINAL-TEST.md` (A->K) aprovados
