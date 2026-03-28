# SOFTWARE-REQUIREMENTS.md (v2 — Personal OS / Device Fabric)
> **JARVIS (Agno + AgentOS)** — requisitos funcionais e não-funcionais para um **assistente pessoal memory-first**, com **controle de dispositivos** (desktop + mobile) e **aprendizado via capabilities**.  
> **Data:** 2026-02-13  
> **Docs ligados:** `SOFTWARE-ARCHITECTURE.md` e `MEMORY-ARCHITECTURE.md`.

---

## 0) O que este documento é (e o que não é)

**É**
- Contrato de requisitos **testáveis** (funcionais + NFR).
- Definição de **entidades do produto** (capability/skill/routine/knowledge/session).
- Definição do **Kernel Loop** (fluxo fixo de pensamento/execução).

**Não é**
- Tutorial de implementação.
- Roadmap vago.
- Especificação de UI pixel-perfect.

---

## 1) Visão operacional (o que é o produto)

O JARVIS é um **Personal OS**:
- Um **cérebro único** (AgentOS + Jarvis Master) rodando inicialmente no **desktop**.
- **Múltiplos clientes** (Desktop UI e Mobile App) que podem **ser o “dispositivo que está ouvindo”**.
- **Execução remota distribuída** via **Device Fabric**: o Jarvis pode executar ações no **desktop** ou no **mobile**, independentemente de onde o comando foi dito.

**Premissas**
- **Listening ≠ Execution**: o usuário escolhe quem está ouvindo; o Jarvis roteia execução para o executor adequado.
- **Memory-first**: decisões (roteamento, segurança, sugestões, rotina) são governadas por memória estruturada e versionada.
- **Safe-by-default**: qualquer ação sensível exige gate (HITL) e evidência.

---

## 2) Entidades centrais (vocabulário oficial)

### 2.1 Capability (executável + validada)
**Capability** = “o sistema consegue executar X com evidência”, com:
- status `pending|active|deprecated`
- smoke test + evidência
- risk + gate (confirm/master/none)
- escopo (global / por agente / por device executor)

Ex.: `desktop.browser.open_url`, `mobile.call.start`, `desktop.fs.read_file`, `figma.mcp.list_files`.

### 2.2 Tool (método de execução)
**Tool** = função invocável pelo agente (Agno Tool / MCP Tool).  
Uma tool pode compor uma ou várias capabilities.  
Ex.: `tool_web_navigate`, `tool_mcp_figma_list_files`.

### 2.3 Skill (procedimento reutilizável)
**Skill** = procedimento “how-to” reutilizável que combina:
- capabilities (o que executar)
- knowledge (fontes e referências)
- constraints (gates, dispositivos, preferências)

Ex.: `skill_morning_briefing`, `skill_publish_content`, `skill_setup_integration_mcp`.

### 2.4 Routine (skill + gatilho)
**Routine** = skill com trigger e condições.
- trigger: `time`, `session_start`, `event`, `manual`
- condições: “se tiver reunião hoje”, “se for 10:00”

Ex.: “Ao iniciar sessão às 10h, checar calendário e perguntar ‘como deseja começar?’”.

### 2.5 Knowledge (base de conhecimento / archival)
**Knowledge** = documentos externos e pesados (Qdrant), chunked e com metadata.  
**Regra:** algo só é “aprendido” quando:
1) foi ingerido no knowledge e
2) gerou memória estruturada referenciando o knowledge.

### 2.6 Session (contexto operacional)
**Session** = unidade de interação e tracing.
- guarda log detalhado (tool calls, eventos, evidências)
- pode gerar **Session Summary** (compressão) sem virar memória automaticamente

---

## 3) Kernel Loop (fluxo fixo por request)

Este é o “pensamento” padrão do Jarvis Master para **qualquer** pedido:

0. **Normalize**: intenção, entidades, `listening_device`, constraints.
1. **Retrieve**: CORE + Structured Memory + Knowledge (quando necessário).
2. **Routine triggers**: executar rotinas aplicáveis (session start / tempo / evento).
3. **Capability check**: existe capability ativa para cumprir o objetivo?
4. **Plan**: decompor em steps; cada step declara capability(s) requerida(s).
5. **Route**: escolher executor por step (desktop/mobile) via Device Fabric.
6. **Gate**: aplicar policy engine (risk) + HITL (pause/continue) + master TTL.
7. **Execute**: executar tools; capturar evidência por step.
8. **Write Memory**: registrar resultados úteis (versionado, dedup, conflitos).
9. **Respond**: resposta final + próximos passos.

---

## 4) Device Fabric (multi-device)

### 4.1 Conceito
- O usuário escolhe **somente** quem está ouvindo (desktop UI ou mobile app).
- O Jarvis pode executar steps em qualquer device conectado:
  - **Desktop Executor**: shell/fs/browser/desktop automation
  - **Mobile Executor**: chamadas/notifications/mobile-app control (Android)

### 4.2 Requisitos do roteamento
- Deve existir um **Device Registry**:
  - `device_id`, `device_type`, `online`, `executor_type`, `last_seen_at`, `trusted`
- Deve existir **Execution Router**:
  - seleciona executor por step
  - respeita routing rules e risco
  - suporta cross-device no mesmo job
- Deve existir **Routing Rules (editáveis no UI)**:
  - preferências (ex.: browser -> desktop)
  - restrições (ex.: chamadas -> mobile)
  - regras de confirmação (ex.: cross-device sempre confirma)

### 4.3 Exemplos obrigatórios (E2E)
- **E-DEV1**: (desktop ouvindo) “ligue para a Luana no celular” → executor mobile inicia chamada.
- **E-DEV2**: (mobile ouvindo) “me mande o arquivo X do meu computador” → executor desktop lê e disponibiliza download no mobile.
- **E-DEV3**: (mobile ouvindo) “abre meu LinkedIn” → executor desktop abre browser; retorno com evidência (screenshot/log) aparece no mobile.

---

## 5) Escopo do v0 (pronto para teste real)

### 5.1 Entregáveis obrigatórios
1) **AgentOS runtime (desktop)**
- Runs + SSE streaming + cancel
- Sessions + Memories + Knowledge resources
- Auth opcional via `OS_SECURITY_KEY`

2) **Jarvis Master + especialistas mínimos**
- `jarvis` (master)
- `research_agent` (curadoria + ingest)
- `code_agent` (planos .md)
- `computer_agent` (execução desktop)
- `mobile_agent` (execução mobile) — pode iniciar como “stub executor” com API simples

3) **Persistência**
- Postgres (source of truth: memórias estruturadas + sessão/traces)
- Qdrant (knowledge archival)

4) **Tool governance**
- Tool Map consultável
- Capability registry consultável
- Policies (risk/allowlists/danger patterns) aplicadas a todas tools

5) **UI**
- Desktop UI: chat + approvals + logs + master mode TTL + voice (always-on)
- Mobile App: chat + approvals + “downloads/artefatos” + seleção de listening device
- Visualização: explorador de memórias (mindmap-like) **mínimo navegável** (v0), evoluindo para mindmap completo

> Decisão de stack UI (proposta): **Electron no desktop** + **React Native (Expo) no mobile**.  
> (v0 pode subir com desktop primeiro e mobile como cliente leve.)

---

## 6) Requisitos funcionais (FR)

### 6.1 Conversa e execução
- **FR-CHAT-1**: enviar mensagem por texto e receber resposta por streaming (SSE).
- **FR-CHAT-2**: exibir eventos: tool calls, gating, executor escolhido, evidência.
- **FR-EXEC-1**: executar ação no desktop (abrir URL, shell, fs) com evidência.
- **FR-EXEC-2**: executar ação no mobile (ex.: iniciar chamada/notification) com evidência.

### 6.2 HITL / Aprovações
- **FR-HITL-1**: tools com `requires_confirmation=True` pausam o run.
- **FR-HITL-2**: UI aprova/rejeita e continua o run.
- **FR-HITL-3**: UI deve mostrar: risco, preview (diff/screenshot), executor alvo.

### 6.3 Memória
- **FR-MEM-1**: Core memory bootstrap com blocos: human/persona/policies/routing/tool_map_summary.
- **FR-MEM-2**: escrita de memória estruturada via tool dedicada (versionada + dedup).
- **FR-MEM-3**: detecção de conflito marca `conflicting` e pede confirmação.
- **FR-MEM-4**: rotinas podem ser criadas/ativadas/desativadas e avaliadas em triggers.

### 6.4 Knowledge / RAG
- **FR-KB-1**: ingestão de URL/PDF/texto para Qdrant, com metadata e tags.
- **FR-KB-2**: respostas com grounding estrito em trechos recuperados quando usar knowledge.
- **FR-KB-3**: “aprendizado válido” exige knowledge + memória estruturada + smoke test.

### 6.5 Learning loop (auto-evolução controlada)
- **FR-LEARN-1**: ao detectar lacuna de capability, o Jarvis:
  1) registra gap
  2) pede ao research_agent fontes + proposta de coleção/tags
  3) pede ao code_agent um plano `.md`
  4) após implementação, roda smoke test
  5) registra capability ativa

### 6.6 Device fabric
- **FR-DEV-1**: selecionar “listening device” no UI (desktop ou mobile).
- **FR-DEV-2**: roteamento automático por step (router).
- **FR-DEV-3**: regras de roteamento editáveis no UI.
- **FR-DEV-4**: device registry visível (online/offline, last seen).

---

## 7) Requisitos não-funcionais (NFR)

- **NFR-SEC-1**: safe-by-default; ações de risco exigem gate.
- **NFR-AUD-1**: toda ação no mundo real gera evidência (stdout/stderr, diff, screenshot, receipt).
- **NFR-OBS-1**: health checks: AgentOS, Postgres, Qdrant, voice, executors.
- **NFR-REL-1**: idempotency em execuções sensíveis (evitar duplicar ação).
- **NFR-PERF-1**: streaming com TTFT baixo (meta: < 1s em local).
- **NFR-OFF-1**: operação degradada: se mobile offline, tasks de mobile ficam `pending`.

---

## 8) Critérios de aceite (E2E mínimos)

### Memória
- **T-M1**: “Quem sou eu?” retorna identidade persistida após restart.
- **T-M2**: preferências versionam (nova deprecia antiga).
- **T-M3**: Tool Map/Capability registry consultável e coerente.

### Device Fabric
- **T-D1**: (mobile ouvindo) abrir LinkedIn no desktop e ver evidência no mobile.
- **T-D2**: (desktop ouvindo) iniciar chamada no mobile.
- **T-D3**: (mobile ouvindo) solicitar arquivo do desktop e receber download no mobile.

### Learning
- **T-L1**: pedir integração MCP → gerar plano `.md` + capability `pending`.
- **T-L2**: após smoke test, capability vira `active` e entra no Tool Map.

### HITL
- **T-H1**: `fs_delete` pausa e exige confirmação.
- **T-H2**: com master mode TTL, reduz prompts apenas para riscos médios (nunca irreversíveis).

---

## 9) Fora de escopo (por enquanto)
- Multi-tenant / multi-user.
- iOS deep control (foco inicial Android).
- Execução remota fora da LAN (pode vir com tunnel/VPN depois).

---

## 99) Device Fabric e Controle “Visível” (Listening ≠ Execution)

### 99.1 Conceito
- **Listening device**: o dispositivo que está capturando voz/texto (Desktop UI ou Mobile App).
- **Execution device**: o dispositivo que executa as ações (Desktop Executor ou Mobile Executor).
- O usuário **não precisa** escolher “onde executar” por padrão: o sistema roteia por **regras**.
- O usuário pode **forçar** execução por step no UI quando quiser.

### 99.2 Requisito: Execução cross-device
O sistema deve suportar cenários como:
- “(Desktop) Jarvis, ligue para a Luana no celular” → execução no **mobile**.
- “(Mobile) Jarvis, me mande o arquivo X do meu computador” → execução no **desktop** e entrega no **mobile**.

### 99.3 Requisito: Ver o que a Jarvis está fazendo (evidência + timeline)
Para qualquer ação em desktop/mobile, o usuário deve conseguir **ver**:
- qual device executou,
- qual tool/capability foi usada,
- evidências:
  - desktop: stdout/stderr, diff, **screenshots** (browser), logs,
  - mobile: event log e, quando permitido, **captura de tela/recording**.

Isso aparece em um **Session Console** no Agent-UI (desktop e mobile).

### 99.4 Requisito: Rules UI (controle do usuário)
O sistema deve oferecer UI para:
- editar **routing rules** (preferências e restrições),
- editar **risk gates** (com limites),
- visualizar allowlists/roots/danger patterns.

### 99.5 Segurança (consentimento e permissões)
- Mobile executor exige consentimento explícito (permissões Android).
- Ações cross-device sensíveis exigem HITL (pause/continue) salvo master TTL (com limites).
