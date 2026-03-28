# MEMORY-ARCHITECTURE.md (v2 — Memory-first + Device Fabric)
> Arquitetura de memória **memory-first** para o JARVIS Personal OS.  
> **Data:** 2026-02-13  
> Objetivo: memória durável e escalável, governando decisão, segurança e aprendizado.

---

## 0) Princípios

1) **Memória não é histórico**
- Histórico = log de sessão (grande, verboso)
- Memória = sinais úteis, estruturados, versionados

2) **Tudo que importa vira memória — mas em camadas**
- CORE (sempre no contexto)
- Structured (Postgres, consultável)
- Knowledge (Qdrant, pesado)

3) **Separação por responsabilidade**
- humano / sistema / execução / conhecimento / procedimentos

4) **Aprendizado só é válido com evidência**
- capability ativa = smoke test + tool map + memória estruturada + (se necessário) knowledge

---

## 1) Camadas

## 1.1 CORE (sempre no contexto)
Blocos curtos e estáveis:
- `human`
- `persona`
- `policies`
- `routing`
- `tool_map_summary`

**Regras**
- core é curto (hard limit)
- só fatos estáveis entram
- tool_map_summary é resumo, não catálogo completo

---

## 1.2 STRUCTURED MEMORY (Postgres)
Memória estruturada e versionada. Camadas oficiais:

- `identity` (usuário)
- `jarvis_core` (persona/policies/rules)
- `capabilities` (executável + validada)
- `tool_map` (inventário de tools e gates)
- `skills` (procedimentos reutilizáveis)
- `routines` (skills com triggers)
- `projects` (contextos longos, stacks, pastas)
- `devices` (device registry + trust + executors)
- `routing_rules` (regras editáveis do roteamento)
- `training` (smoke tests, first-runs)
- `session_summaries` (compressão do log — não vira memória automaticamente)

### 1.2.1 Schema mínimo (todo registro)
```
id: UUID
layer: <one of layers above>
type: <subtype>
content: JSON + text
source: user|agent|tool|import|system
confidence: 0..1
tags: []
created_at, updated_at
version: int
supersedes: UUID|null
status: active|deprecated|conflicting|pending_validation
relations: [{relation_type, target_id}]
evidence_refs: [{kind, ref}]
```

### 1.2.2 Versionamento
- nunca sobrescrever: criar nova versão
- marcar anterior como `deprecated`
- manter `supersedes` e `reason`

### 1.2.3 Dedup + conflito
- dedup por `(layer,type,hash(content),time_window)`
- conflito quando:
  - novo fato contradiz memória high-confidence
  - ou múltiplas fontes divergentes
- conflito → `conflicting` + pedir confirmação (HITL)

---

## 1.3 KNOWLEDGE (Qdrant)
Documentos e fontes externas chunked.

### 1.3.1 Namespacing
- `jarvis_global`
- `jarvis_domain_<slug>`
- `jarvis_agent_<agent_id>`
- `jarvis_project_<slug>` (opcional)

### 1.3.2 Metadata obrigatória
- `source_ref` (url/path/hash)
- `domain`
- `agent_scope`
- `timestamp`
- `confidence`
- `tags[]`
- `doc_version`, `is_active`

### 1.3.3 Regra “aprendeu de verdade”
Só considera “aprendido” se existir:
1) knowledge ingerido
2) memória estruturada que referencia o knowledge (relation/evidence_ref)
3) capability ativa (se aplicável) com smoke test

---

## 2) Mapas que governam o sistema

## 2.1 Tool Map (catálogo de tools)
Structured memory `layer=tool_map`.

**Campos mínimos**
- `tool_name`
- `category`
- `risk_level` (low|medium|high)
- `required_gate` (none|confirm|master)
- `executor_scope` (desktop|mobile|any)
- `examples`
- `status`
- `last_validated_at`

## 2.2 Capability Registry (o que é executável)
Structured memory `layer=capabilities`.

**Campos mínimos**
- `capability_id`
- `status`
- `required_tools[]`
- `executor_scope`
- `risk/gate`
- `smoke_test_ref` (training id)
- `validated_at`

## 2.3 Skills (procedimentos)
Structured memory `layer=skills`.

**Campos mínimos**
- `skill_id`
- `goal`
- `steps` (cada step aponta para capability)
- `constraints` (preferências, risks)
- `knowledge_refs[]`
- `examples`

## 2.4 Routines (skill + trigger)
Structured memory `layer=routines`.

**Campos mínimos**
- `routine_id`
- `skill_ref`
- `trigger` (time/session_start/event/manual)
- `conditions`
- `schedule`
- `status`

---

## 3) Sessões e summaries

### 3.1 Session log
- tudo que aconteceu: eventos, tool calls, evidências

### 3.2 Session summary
- compressão do log para recontextualizar
- **não vira memória automaticamente**

### 3.3 Memory write policy
- após run:
  - registrar somente sinais úteis (capability/training/routine/identity changes)
  - linkar evidência (stdout/screenshot/diff)

---

## 4) Device Fabric na memória

### 4.1 Devices (registry)
Structured memory `layer=devices`:
- `device_id`, `type`, `trusted`, `online`, `executors[]`, `last_seen_at`

### 4.2 Routing rules
Structured memory `layer=routing_rules`:
- regras versionadas editáveis no UI
- ex.: browser→desktop, calls→mobile, cross-device→confirm

---

## 5) Fluxo oficial de aprendizado (memory-first)

1) Diagnóstico (gap) → registra `capability pending`
2) Research → ingestão knowledge + tags + fonte
3) Plano (code agent) → `.md` + mudanças esperadas
4) Implementação (humano/agent)
5) Smoke test → training com evidência
6) Registro:
   - capability `active`
   - tool map atualizado
   - skill (se virar procedimento)
   - (opcional) routine (se recorrente)

---

## 6) Checklist de robustez (o que não pode quebrar)
- Core pequeno
- Tool Map e Capability Registry sempre consultáveis
- Versionamento obrigatório
- Evidência obrigatória para ações reais
- Conflitos detectáveis
- Knowledge sempre referenciado por structured memory
