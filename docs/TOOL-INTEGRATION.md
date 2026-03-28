# TOOL-INTEGRATION.md
> Guia operacional para implementar **tools** e **agentes especialistas** no JARVIS Personal OS.
>
> Escopo: estado atual consolidado após a Fase 5 (governança + delegação multiagente via `run_agent_task`).

---

## 1) Resumo curto (o que é o quê)

- **Tool executável**: código real que o agente consegue chamar.
- **Tool Map**: inventário persistido de tools (metadados, risco, gate, executor).
- **Capability**: “o sistema consegue fazer X com segurança”, com status `pending|active|deprecated`.
- **Skill**: procedimento reutilizável composto de capabilities.
- **Routine**: skill com trigger (`session_start`, `manual`, etc.).
- **Agente especialista**: agente dedicado (research/code/computer/mobile), normalmente orquestrado pelo Jarvis.

Regra fundamental:
- Entrar no `tool_map` **não** significa executar de verdade.
- Para executar de verdade: a tool precisa existir no código e estar ligada ao agente/runtime.

---

## 2) Onde cada peça está no código

- Runtime principal: `apps/os/agno_os.py`
- Tools Python atuais:
  - `apps/os/src/tools/memory_tools.py`
  - `apps/os/src/tools/knowledge_tools.py`
- Loader de Tool Map (consolidação Python/MCP/executor):
  - `apps/os/src/tools/tool_map_loader.py`
- Capability check e health de capability:
  - `apps/os/src/kernel/capabilities.py`
- Retrieve usando Tool Map + Capability Registry:
  - `apps/os/src/kernel/retrieve.py`
- Memória estruturada:
  - `apps/os/src/memory/store.py`

---

## 3) Fluxo certo para criar uma nova tool (executável)

## 3.1 Definir o alvo

Antes de codar:
- `tool_name` (ex.: `desktop.fs.read_file`)
- `capability_id` associada (ex.: `desktop.fs.read_file`)
- `risk_level` (`low|medium|high`)
- `required_gate` (`none|confirm|master`)
- `executor_scope` (`desktop|mobile|any`)

## 3.2 Implementar a tool no código

1. Adicionar método no toolkit correto (ou criar novo toolkit) em `apps/os/src/tools/`.
2. Incluir o método em `tools=[...]` no `Toolkit`.
3. Garantir assinatura clara (args tipados) e retorno serializável (`dict`).

## 3.3 Ligar no runtime

No `apps/os/agno_os.py`:
1. Instanciar toolkit.
2. Incluir toolkit em `tools=[...]` do agente.
3. Reiniciar AgentOS.

Sem esse passo, a tool não executa.

## 3.4 Registrar capacidade (governança)

Use `capability_register`:
- primeiro em `pending` para capability nova;
- depois, após smoke, promover para `active`.

Importante:
- `status=active` exige `smoke_test_ref` e `evidence_ref` (validação aplicada no toolkit).

## 3.5 Rodar smoke e evidência

1. Executar cenário mínimo da capability.
2. Guardar evidência (run/session trace, log, referência de teste).
3. Atualizar capability para `active` com:
   - `smoke_test_ref`
   - `evidence_ref`
   - `validated_at`

## 3.6 Verificar health

Endpoints:
- `GET /health/tools`
- `GET /health/capabilities/critical`
- `GET /health/capabilities/{capability_id}`

Critério de pronto:
- capability crítica deve aparecer `ok=true` no health correspondente.

---

## 4) Fluxo para tools MCP/executor “extras” (catálogo via env)

As variáveis abaixo alimentam o **catálogo** do Tool Map:
- `MCP_TOOL_NAMES`
- `MCP_TOOL_CATALOG_JSON`
- `EXECUTOR_TOOL_CATALOG_JSON`

Uso recomendado:
- Use `*_CATALOG_JSON` para metadados completos.
- Use `MCP_TOOL_NAMES` só como fallback simples.

Limitação importante:
- preencher env **não implementa execução**.
- env só descreve inventário/metadados.

Para execução real MCP, você ainda precisa:
1. integrar cliente/adapter MCP no runtime;
2. expor tool executável no toolkit;
3. validar com smoke/evidência e capability ativa.

---

## 5) Fluxo para criar agente especialista

Estado atual:
- runtime expõe `jarvis` + especialistas (`research_agent`, `code_agent`, `computer_agent`, `mobile_agent`, `designer_agent`).
- contrato formal de delegação multiagente está ativo via `run_agent_task`.

Fluxo recomendado (compatível com roadmap):

1. Definir responsabilidade única do agente
- Ex.: `research_agent` só curadoria/ingest.

2. Definir interface de entrada/saída
- input claro
- output obrigatório com `result` e `evidence[]`

3. Implementar agente e tools permitidas
- princípio de menor privilégio (só tools necessárias).

4. Registrar capability/skill/routine relacionadas
- capability em `pending` até smoke.
- skill com steps apontando capabilities.
- routine quando houver gatilho recorrente.

5. Integrar no AgentOS
- incluir agente no `AgentOS(agents=[...])`.

6. Validar por teste de fase
- sem teste, não promover capability para `active`.

---

## 6) Checklist operacional (copiável)

Para cada nova integração:

1. Criar/ajustar tool executável no código.
2. Conectar tool ao agente no runtime.
3. Reiniciar AgentOS.
4. Confirmar presença no inventário (`/health/tools` + consulta `tool_map`).
5. Registrar capability `pending`.
6. Rodar smoke real com evidência.
7. Promover capability para `active` com `smoke_test_ref` + `evidence_ref`.
8. Confirmar health de capability (`/health/capabilities/{id}`).

---

## 7) Erros comuns (e como evitar)

- **Erro:** “aparece no Tool Map então executa”.
  - **Correção:** Tool Map é catálogo; execução depende de código + wiring.

- **Erro:** ativar capability sem smoke/evidência.
  - **Correção:** `status=active` com `smoke_test_ref` e `evidence_ref`.

- **Erro:** duplicar tool em `MCP_TOOL_NAMES` e `MCP_TOOL_CATALOG_JSON`.
  - **Correção:** preferir só `MCP_TOOL_CATALOG_JSON`.

- **Erro:** esquecer restart após mudar env ou runtime.
  - **Correção:** reiniciar AgentOS sempre após alterações de integração.

---

## 8) Comandos rápidos de validação

```bash
cd /home/matheus/Dev/AI/USOP-UM-SISTEMA-OPERACIONAL-PESSOAL
set -a; source .env; set +a

curl -s -H "Authorization: Bearer $OS_SECURITY_KEY" "http://localhost:8000/health/tools"; echo
curl -s -H "Authorization: Bearer $OS_SECURITY_KEY" "http://localhost:8000/health/capabilities/critical"; echo
curl -s -H "Authorization: Bearer $OS_SECURITY_KEY" "http://localhost:8000/health/capabilities/tool_map.lookup"; echo
```

---

## 9) Estado vs próximas fases

- Fase 4: governança e inventário já operacionais.
- Fase 5: delegação multiagente (`run_agent_task`) concluída e validada por testes T5.
- Próximas fases: expandir execução cross-device, UI avançada e integrações externas.

---

## 10) Contrato final de delegação (`run_agent_task`)

Assinatura operacional:
- `agent_id`: especialista alvo (`research_agent|code_agent|computer_agent|mobile_agent|designer_agent`)
- `objective`: objetivo explícito da tarefa
- `allowed_tools_csv`: escopo permitido para execução
- `output_format_json`: contrato desejado de saída (tolerante a erro de parsing)
- `evidence_required_csv`: evidências exigidas
- `payload_json`: parâmetros estruturados da tarefa
- `auto_apply_memory_writes`: se `true`, aplica automaticamente `recommended_memory_writes`

Retorno padronizado:
- `ok`
- `agent_id`
- `contract`
- `result`
- `evidence[]`
- `recommended_memory_writes[]`
- `applied_memory_writes[]`
- `parse_warnings[]`
- `delegated_at`

Regra de promoção `pending -> active`:
1. capability nasce/permanece `pending_validation` quando há gap.
2. especialista executa pesquisa/plano/ação com evidência.
3. smoke validado registra `smoke_test_ref` + `evidence_ref`.
4. capability é gravada em `active` com `validated_at`.

---

## 11) Regra de aprendizado concluído em Knowledge (Fase 3.4)

Nos métodos de ingestão (`knowledge_insert_url|file|text`) existe suporte a:
- `required_capability_id`
- `mark_as_learned`

Comportamento:
- sem capability vinculada: ingest gera memória `training` com `learning_status=linked`.
- com `required_capability_id`: ingest registra vínculo com capability e marca:
  - `learning_status=concluded` somente se capability estiver `active` **e** com `smoke_test_ref` + `evidence_ref` + `validated_at` + smoke referenciado.
  - caso contrário: `learning_status=pending_validation`.
- com `mark_as_learned=true`, a operação só prossegue se a validação acima estiver OK; senão retorna erro explícito.
