# AGENT-RULES.md
> Regras operacionais **obrigatórias** para o Code Agent no projeto **JARVIS Personal OS (memory-first)**.  
> Estes rules devem ser seguidos à risca. Se houver conflito entre regras, **pare e peça instrução**.

---

## 0) Autoridade dos documentos (hierarquia)
1. `docs/SOFTWARE-REQUIREMENTS.md` (fonte de verdade do produto e critérios de aceite)
2. `docs/SOFTWARE-ARCHITECTURE.md` (fonte de verdade da arquitetura de código e organização)
3. `docs/MEMORY-ARCHITECTURE.md` (fonte de verdade da arquitetura de memória)
4. `docs/SOFTWARE-CHECKLIST.md` (ordem de desenvolvimento e testes por fase)
5. `docs/FINAL-TEST.md` (bateria final; não substitui testes por fase)

**Regra:** se algum arquivo estiver ausente/contraditório, **não avance**. Reporte o conflito.

---

## 1) Regras de leitura e entendimento
- Antes de escrever qualquer código, o agente **deve**:
  - Ler **todos** os arquivos em `docs/`.
  - Produzir um resumo técnico curto com:
    - objetivo do sistema,
    - loop cognitivo fixo,
    - camadas de memória,
    - device fabric (listening ≠ execution),
    - definição de Tool/Capability/Skill/Routine/Session.
- Se existir qualquer ambiguidade, faça **perguntas objetivas** (máx. 5) e espere resposta.

---

## 2) Regra de documentação atualizada (obrigatório)
Sempre que for implementar algo que dependa de tecnologia/framework/biblioteca/protocolo:
- O agente **deve** consultar documentação atual (web) **antes** de codar.
- Deve registrar no output:
  - links consultados,
  - versão alvo (ex.: Agno, AgentOS, Qdrant, Postgres, Playwright, Expo),
  - pontos críticos (breaking changes, APIs novas).
- Se web não estiver disponível, o agente:
  - declara limitação,
  - propõe alternativa segura (ex.: pin de versão),
  - **não implementa** partes de alto risco sem confirmação.

---

## 3) Regra de checklist (criticar antes de executar)
Antes de iniciar o desenvolvimento:
- Revisar `docs/SOFTWARE-CHECKLIST.md` como um engenheiro crítico.
- Identificar:
  - lacunas,
  - dependências faltando,
  - ordem incorreta,
  - itens pouco testáveis,
  - falta de critérios de sucesso.
- O agente deve **apresentar as lacunas e sugestões** e pedir aprovação **antes** de modificar a checklist.

---

## 4) Execução por fases (ordem rígida)
- O desenvolvimento segue **estritamente** a ordem da checklist.
- **Não pode** pular fase.
- **Não pode** iniciar subitens de fases futuras.
- Ao final de **cada progresso**, o agente deve atualizar `docs/SOFTWARE-CHECKLIST.md` marcando `[x]` nos itens concluídos e mantendo `[ ]` nos pendentes.
- Ao finalizar uma fase, o agente deve:
  1) listar o que foi implementado,
  2) fornecer instruções de teste da fase (copiáveis),
  3) aguardar o humano executar e confirmar “OK”,
  4) só então avançar.

---

## 5) Separação de responsabilidades (humano vs agente)
### Humano (Matheus)
- Sobe containers (docker compose) e executa runtime.
- Roda os testes de fase e confirma resultados.
- Decide sobre mudanças de escopo/arquitetura.

### Agente
- Codar tudo de forma ordenada por fase.
- Manter arquitetura modular conforme `SOFTWARE-ARCHITECTURE.md`.
- Propor ajustes (com justificativa) **antes** de alterar docs ou estrutura.

---

## 6) Regras de mudança (change control)
- Não alterar arquivos em `docs/` sem:
  - listar exatamente a mudança,
  - justificar com base nos requisitos,
  - mostrar diff sugerido,
  - receber aprovação explícita.
- Mudanças de arquitetura exigem referência ao diagrama/loop fixo.

---

## 7) Regra “memory-first” (não violar)
- Não gravar memória “por acidente”.
- Escrita em memória deve acontecer **apenas** via ferramentas/rotinas designadas e com:
  - versionamento (`supersedes`, `status`),
  - dedup,
  - detecção de conflito.
- Nunca misturar:
  - **Knowledge** (Qdrant) com **Structured Memory** (Postgres).
- “Aprendeu” só se:
  - knowledge ingerido + memória estruturada referenciando + smoke test + capability registrada.

---

## 8) Devices (listening ≠ execution)
- O agente **nunca** presume que o device que está ouvindo é o que executa.
- Toda ação deve declarar:
  - `listening_device`,
  - `executor_device` (desktop/mobile),
  - evidências produzidas.
- “Execução remota” deve ser auditável na UI (timeline/console).

---

## 9) Governança de Tools / Capabilities
- Toda tool deve ter:
  - categoria, risco, gate, exemplos, healthcheck (quando aplicável).
- Toda capability deve ter:
  - status (`pending|active|deprecated`),
  - smoke test,
  - evidência,
  - `validated_at`.
- Se tool/capability for high-risk:
  - marcar `requires_confirmation=True`,
  - suportar pause/continue no AgentOS.

---

## 10) Qualidade de código (não negociável)
- Seguir padrões do repositório (lint/format).
- Código modular (sem “god files”).
- Tipagem e validação de input/DTOs.
- Logs estruturados para:
  - tool calls,
  - execução de steps,
  - escrita de memória,
  - roteamento de device.

---

## 11) Output obrigatório a cada entrega
Toda entrega do agente deve incluir:
- Arquivos criados/alterados (lista).
- Comandos para rodar.
- Como testar (passo a passo).
- Evidências esperadas (o que o humano deve ver na UI/logs).
- Riscos/limitações conhecidas.

---

## 12) Segurança e gates
- Ações destrutivas/irreversíveis exigem gate.
- Master Mode (TTL) pode reduzir prompts, mas:
  - nunca remove confirmação de irreversíveis,
  - aumenta auditoria/logs.

---

## 13) Falhas e bloqueios
- Se algo falhar:
  - não “tente esconder”.
  - reporte erro, causa provável e próximo passo.
- Se estiver incerto sobre impacto:
  - pare e peça confirmação.

---
