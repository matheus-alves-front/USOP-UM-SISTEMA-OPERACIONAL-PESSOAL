# SOFTWARE-ARCHITECTURE.md (v2 — Modular + Device Fabric)
> Arquitetura técnica do **JARVIS Personal OS** (Agno + AgentOS) com **memory-first**, **tool governance**, **device fabric** e **UI multi-cliente**.  
> **Data:** 2026-02-13  
> **Referência de memória:** `MEMORY-ARCHITECTURE.md`.

---

## 0) Decisões arquiteturais (travas)

1) **Single Brain**: AgentOS + Jarvis Master rodam no **desktop** inicialmente.
2) **Clients**: Desktop UI + Mobile App são **clientes** do AgentOS (SSE).
3) **Listening ≠ Execution**: o device que ouve é só entrada; execução é roteada por step.
4) **Memory-first**: decisões consultam `Tool Map` + `Capability Registry` + `Routing Rules`.
5) **Sem endpoints custom como core**: consumir API do AgentOS para runs/sessions/memories/knowledge.
6) **HITL nativo + Master TTL**: AgentOS pausa; UI controla; master mode é feature de UX.
7) **RAG oficial**: `Knowledge(vector_db=Qdrant(...))` com coleções por escopo.

---

## 1) Componentes

### 1.1 Runtime (apps/os)
- Define agentes, tools, policies, providers, knowledge.
- Sobe a API FastAPI gerada pelo AgentOS.
- Persistência: Postgres (AgentOS DB) + Qdrant (archival).

### 1.2 Desktop UI (apps/desktop)
- Electron (proposta) com:
  - chat + streaming SSE
  - approvals (pause/continue)
  - master mode TTL
  - voice always-on (wakeword/STT/TTS)
  - observabilidade (event timeline)
  - explorador de memória (v0) + mindmap (evolução)

### 1.3 Mobile App (apps/mobile)
- React Native (Expo) (proposta) com:
  - chat + streaming SSE
  - approvals
  - downloads/artefatos
  - toggle de “listening device”
  - painel de devices (online/offline)
  - (fase posterior) executor mobile completo

### 1.4 Device Fabric
- **Device Registry**: catálogo de devices conectados.
- **Execution Router**: seleciona executor por step.
- **Executors**:
  - Desktop Executor Agent (shell/fs/browser/desktop automation)
  - Mobile Executor Agent (android control)

---

## 2) Monorepo (organização modular)

```
repo/
  apps/
    os/                         # Python: AgentOS runtime + agentes
      agno_os.py
      src/
        kernel/                 # kernel loop (normalize/retrieve/plan/route/gate/execute/write/respond)
        agents/                 # jarvis, research, code, computer, mobile
        tools/                  # tool impls (shell/fs/web/mcp/memory)
        executors/              # desktop executor, mobile executor (adapters)
        device_fabric/          # registry, router, routing rules
        memory/                 # structured memory schema + writer + conflict/dedup
        knowledge/              # qdrant setup + ingest + retrieval policies
        policies/               # loaders YAML + risk evaluation
        providers/              # llm + embed adapters (ollama first)
        session/                # session hooks, summarization, exports
        api/                    # optional: extra routes (only if needed)
        tests/                  # unit + integration + e2e scripts
    desktop/                    # Electron
      src/
        client/                 # AgentOS API client + SSE parser
        ui/                     # chat, approvals, memory explorer
        voice/                  # wakeword/stt/tts gateway
        storage/                # device_id, listening_device, master mode TTL
        rules/                  # routing rules editor UI
    mobile/                     # RN/Expo
      src/
        client/                 # AgentOS API client + SSE parser
        ui/                     # chat, approvals, downloads
        storage/                # device_id, listening_device
        rules/                  # routing rules viewer/editor (v1)
  packages/
    protocol/                   # DTOs: events, run status, evidence, memory nodes
    policies/                   # YAMLs: risk, allowlists, danger patterns, filesystem roots
    voice/                      # shared wrappers/binaries configs
  infra/
    docker/                     # postgres(pgvector) + qdrant
    scripts/
  docs/
    plans/                      # planos gerados pelo code_agent
```

---

## 3) Kernel Loop (implementação)

**Objetivo:** tornar o fluxo “fixo” e auditável (menos improviso).

### 3.1 Contrato interno do Kernel
- Input: `{message, user_id, session_id, listening_device, client_device_id}`
- Output: `{final_text, events[], evidence[], memory_writes[]}`

### 3.2 Pipeline (módulos)
- `kernel/normalize.py`
- `kernel/retrieve.py` (core + structured + knowledge)
- `kernel/routines.py` (triggers)
- `kernel/capabilities.py` (capability check)
- `kernel/plan.py` (step plan)
- `kernel/route.py` (device router)
- `kernel/gate.py` (risk + HITL)
- `kernel/execute.py` (executor calls + evidence)
- `kernel/memory_write.py` (version/dedup/conflict)
- `kernel/respond.py`

---

## 4) Tool Map + Capability Registry (onde “ele vê as tools”)

### 4.1 Onde fica (storage)
- Persistidos como **Structured Memory** no Postgres (via recursos do AgentOS ou camada do produto).
- Mantidos coerentes por:
  - registro explícito (`register_tool`, `register_capability`)
  - health checks
  - smoke tests (training)

### 4.2 Quando é consultado (runtime)
- **Kernel Step 1 — Retrieve**: carrega resumos + entradas relevantes.
- **Kernel Step 3 — Capability check**: decide se dá pra cumprir.
- **Kernel Step 5 — Route**: escolhe executor por step (desktop/mobile) baseado nas regras.

### 4.3 Schema mínimo
- Tool:
  - `tool_name`, `category`, `inputs_schema`, `outputs_schema`, `risk`, `gate`, `examples`, `status`, `last_validated_at`
- Capability:
  - `capability_id`, `status`, `required_tools[]`, `executor_scope`, `risk`, `gate`, `smoke_test_ref`, `validated_at`, `tags[]`

---

## 5) Device Fabric (código)

### 5.1 Device Registry
- Fonte: heartbeats dos clientes/executors.
- Campos:
  - `device_id`, `device_type`, `online`, `trusted`, `executors[]`, `last_seen_at`

### 5.2 Execution Router
- Input: `Plan(steps[])`
- Output: `RoutedPlan(step -> executor_device_id)`
- Regras:
  - respeita `routing_rules`
  - se executor indisponível → step `pending` ou pedir fallback
  - cross-device sensível → gate adicional (opcional)

### 5.3 Routing Rules (editáveis)
- Armazenadas em Structured Memory (`layer=routing_rules`)
- Editor no UI escreve regra versionada.

---

## 6) Persistência

### 6.1 Postgres (source of truth)
- sessions, runs, traces (AgentOS)
- structured memory (produto)
- indexes: capabilities, tool map, routines, skills, device registry snapshot (opcional)

### 6.2 Qdrant (knowledge)
- coleções:
  - `jarvis_global`
  - `jarvis_domain_<slug>`
  - `jarvis_agent_<agent_id>`
  - `jarvis_project_<slug>` (opcional)
- metadata:
  - `source`, `timestamp`, `domain`, `agent_scope`, `confidence`, `tags[]`, `doc_version`, `is_active`

---

## 7) Segurança e gates

### 7.1 Policy Engine (server-side)
- YAMLs em `packages/policies/`
  - `risk_policy.yaml`, `shell_allowlist.yaml`, `filesystem_roots.yaml`, `danger_patterns.yaml`
- Runtime:
  - `policies/evaluator.py` classifica risco e define gate.

### 7.2 HITL (AgentOS)
- Tools sensíveis com `requires_confirmation=True`.
- Run pausa; UI continua via `/continue`.

### 7.3 Master Mode (produto/UI)
- TTL + PIN
- auto-aprova apenas risk low/medium (nunca irreversível)
- auditoria reforçada (export de sessão)

---

## 8) UI/UX (decisões de arquitetura)

### 8.1 Por que Electron + RN
- Desktop precisa: voz always-on + automação local + debug rico.
- Mobile precisa: chat + approvals + entrega de artefatos + gatilhos mobile.

### 8.2 Mindmap de memória (evolução)
- v0: árvore navegável (camadas: identity/skills/routines/capabilities/knowledge refs)
- v1: grafo/mindmap (nodes + relations) com filtros por tags e escopo

---

## 9) Testes (para checklist futura)

- Unit: policy evaluator, dedup/conflict, routing rules.
- Integration: runs SSE, pause/continue, knowledge ingest/retrieval.
- E2E: cross-device (mobile->desktop, desktop->mobile) com evidências.

---

## 99) Device Fabric: arquitetura de execução remota (Listening ≠ Execution)

### 99.1 Componentes
- **AgentOS Runtime (Desktop)**: cérebro e source of truth (sessions/memory/knowledge).
- **Desktop Executor**: ferramentas locais (shell/fs/browser/gui).
- **Mobile Executor**: serviço background (Android) responsável por executar comandos no celular.
- **Device Registry**: tabela/entidade com `device_id`, `online_state`, `executor_endpoint`, `supported_capabilities`.
- **Execution Router**: módulo que seleciona o executor por step com base em:
  - `required_capability`,
  - `routing_rules`,
  - `online_state`,
  - `risk_policy`.

### 99.2 Protocolo (recomendação)
- Um canal **WebSocket** do Mobile → Desktop (DeviceHub) para receber jobs e enviar evidências.
- Jobs com:
  - `job_id` (idempotency key),
  - `steps[]`,
  - `required_capability`,
  - `payload`,
  - `approval_token` (se gated),
  - `deadline/timeout`.
- Evidências retornam como:
  - `event_log`,
  - `screenshot_ref` (quando permitido),
  - `result_payload`,
  - `error`.

### 99.3 Observabilidade
- O Desktop mantém um **Session Timeline** persistido no Postgres:
  - step_id, tool, device_id, started_at, finished_at, status, evidence_refs.
- UIs consomem esse timeline para “ver” a execução em tempo real.

### 99.4 Organização de pastas (módulos novos)
Recomenda-se adicionar em `apps/os/src`:
- `device_hub/` (websocket + registry + auth)
- `execution_router/` (roteamento por step)
- `evidence/` (storage refs + export)
- `rules/` (routing rules + editor schema)
