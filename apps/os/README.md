# apps/os

Runtime do JARVIS com AgentOS.

## Fase 0
- Bootstrap do AgentOS em `agno_os.py`
- Health endpoints básicos
- Seeds/fixtures iniciais
- LLM provider agnóstico via env (`LLM_PROVIDER`)

## Fase 1
- Postgres obrigatório (`DB_URL`) como source of truth
- `DEFAULT_USER_ID` aplicado no agente (`matheus` por padrão)
- Auth por `OS_SECURITY_KEY` com Bearer token (quando configurado)
- Cancelamento de runs via `/agents/{agent_id}/runs/{run_id}/cancel`
- Timeout orientado ao cliente (`RUN_TIMEOUT_SECONDS`) para auto-cancel

## Fase 2
- Kernel loop fixo por hooks (`normalize -> retrieve -> routines -> capability_check -> plan -> route -> gate -> execute -> memory_write -> respond`)
- Memória estruturada versionada em Postgres (`jarvis_structured_memory`)
- Tools explícitas de memória:
  - `memory_create`
  - `memory_supersede`
  - `memory_deprecate`
  - `memory_mark_conflicting`
  - `memory_query`
- Session summaries habilitados (`enable_session_summaries=True`) sem promoção automática para memória estruturada
- Health adicional: `/health/memory`

## Fase 3
- Knowledge oficial com Qdrant (`Knowledge(vector_db=Qdrant(...))`)
- Coleções por escopo:
  - `jarvis_global`
  - `jarvis_domain_<slug>`
  - `jarvis_agent_<agent>`
  - `jarvis_project_<slug>`
- Tools explícitas de knowledge:
  - `knowledge_insert_url`
  - `knowledge_insert_file`
  - `knowledge_insert_text`
  - `knowledge_query`
- Grounding estrito no kernel:
  - quando há chunks, resposta deve se ancorar neles
  - quando não há chunks suficientes, instrução explícita para admitir limitação e sugerir ingestão
- Ingestão relevante cria write em `training/knowledge_ingest` com `relations` + `evidence_refs`
- Health adicional: `/health/knowledge`

## Configuração de modelo (env)
- `LLM_PROVIDER=ollama|claude|gemini|openai`
- `ollama`: `OLLAMA_HOST`, `OLLAMA_MODEL`, `OLLAMA_EMBEDDING_MODEL`, `OLLAMA_API_KEY`
- `claude`: `CLAUDE_MODEL`, `CLAUDE_API_KEY`
- `gemini`: `GEMINI_MODEL`, `GEMINI_API_KEY`
- `openai`: `OPENAI_MODEL`, `OPENAI_API_KEY`, `OPENAI_BASE_URL`

## Configuração de knowledge (env)
- `QDRANT_URL`, `QDRANT_API_KEY`
- `KNOWLEDGE_CHUNK_SIZE` (default `1200`)
- `KNOWLEDGE_CHUNK_OVERLAP` (default `120`)
- `KNOWLEDGE_MAX_RESULTS` (default `5`)
- `OLLAMA_EMBEDDING_MODEL` + `OLLAMA_EMBEDDING_DIMENSIONS` (quando `LLM_PROVIDER=ollama`)

## Rodar
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python3 agno_os.py
```

## SSE run (AgentOS)
Use `message` via `multipart/form-data` (como definido pelo AgentOS):
```bash
curl -N -X POST "http://localhost:8000/agents/jarvis/runs" \
  -F "message=teste fase 0 sse" \
  -F "stream=true" \
  -F "user_id=matheus" \
  -F "session_id=phase0-final"
```

Alternativa com `application/x-www-form-urlencoded`:
```bash
curl -N -X POST "http://localhost:8000/agents/jarvis/runs" \
  --data-urlencode "message=teste fase 0 sse" \
  --data-urlencode "stream=true" \
  --data-urlencode "user_id=matheus" \
  --data-urlencode "session_id=phase0-final"
```

## Auth por `OS_SECURITY_KEY`
Com `OS_SECURITY_KEY` definido, enviar header:
```bash
-H "Authorization: Bearer $OS_SECURITY_KEY"
```

## Cancelamento de run
```bash
curl -X POST "http://localhost:8000/agents/jarvis/runs/<RUN_ID>/cancel" \
  -H "Authorization: Bearer $OS_SECURITY_KEY"
```
