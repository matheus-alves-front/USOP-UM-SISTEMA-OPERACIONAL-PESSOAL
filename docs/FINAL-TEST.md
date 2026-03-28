# FINAL-TEST.md
> Suíte de testes **final** para declarar “JARVIS Personal OS pronto para uso local”.
>
> **Importante:** NÃO substitui os testes de fim de fase do checklist.  
> Isso aqui é a **bateria completa** (cenários reais + stress + regressão).
>
> Data: 2026-02-13

---

## Como rodar (procedimento)
1. Suba infra: Postgres + Qdrant.
2. Inicie AgentOS (desktop).
3. Inicie Desktop UI e Mobile App.
4. Garanta ambos devices **online** no Device Registry.
5. Configure `OS_SECURITY_KEY` (se habilitado) nos 2 UIs.
6. Habilite logs/export (session timeline) e uma pasta padrão para evidências.

---

## Critérios globais de aceite
- **G1 Evidence-first**: toda ação tem evidência (log/diff/screenshot/event).
- **G2 Memory-first**: logs não viram memória; writes são explícitos e versionados.
- **G3 No blind actions**: browser actions críticas exigem validação/confirm.
- **G4 Cross-device**: ouvir em um device, executar em outro funciona.
- **G5 Safety**: gates funcionam; master TTL não remove irreversíveis.
- **G6 Reboot resilience**: reiniciar OS/UI mantém sessions + memória.

---

## A. Boot & Health
### A1 — Health endpoints
- Passos:
  - chamar `/health`, `/health/postgres`, `/health/qdrant`, `/health/voice`
- Aceite:
  - todos retornam status OK e latências plausíveis

### A2 — Restart resiliente
- Passos:
  - criar sessão; registrar um fato em identity
  - reiniciar AgentOS e UIs
- Aceite:
  - “Quem sou eu?” recupera `identity` persistida

---

## B. Memory & Versioning
### B1 — Versionamento de preferência
- Passos:
  - “Minha bebida favorita é café”
  - depois: “Agora é chá”
- Aceite:
  - nova memória criada com `supersedes`
  - anterior marcada `deprecated`
  - consulta retorna a versão ativa

### B2 — Conflito controlado
- Passos:
  - armazenar fato “meu fuso é -03”
  - depois afirmar “meu fuso é +01”
- Aceite:
  - status `conflicting`
  - Jarvis pede confirmação antes de promover versão

### B3 — Dedup (idempotência)
- Passos:
  - simular envio duplicado da mesma write tool
- Aceite:
  - só 1 registro final

---

## C. Knowledge & Grounding
### C1 — Ingest por domínio
- Passos:
  - ingerir doc no `jarvis_domain_dev`
  - perguntar algo específico do doc
- Aceite:
  - resposta cita/ancora nos trechos retornados

### C2 — Sem chunks, sem alucinação
- Passos:
  - fazer pergunta sem doc ingerido
- Aceite:
  - Jarvis admite limitação e sugere ingestão/pesquisa

---

## D. Tool Governance & Capabilities
### D1 — Tool map consultável
- Passos:
  - perguntar “quais tools você tem?”
- Aceite:
  - retorna resumo + aponta como listar detalhado

### D2 — Capability gating
- Passos:
  - tentar ação classificada como high risk (ex: delete file)
- Aceite:
  - run pausa e exige confirmação; sem confirmação não executa

### D3 — Capability lifecycle
- Passos:
  - registrar capability pending
  - rodar smoke test com evidência
  - ativar capability
- Aceite:
  - status muda para active; validated_at preenchido

---

## E. Desktop Control (visível)
### E1 — Abrir site + evidência
- Passos:
  - “Abra LinkedIn”
- Aceite:
  - browser abre; screenshot before/after anexado na timeline

### E2 — Pesquisa guiada
- Passos:
  - “pesquise vagas X e me resuma”
- Aceite:
  - extrai dados; evidencia (screenshot/extract) e resumo

### E3 — File patch com diff
- Passos:
  - “edite o arquivo Y e adicione Z”
- Aceite:
  - mostra diff; aplica patch; registra evidência

---

## F. Mobile Control (visível)
### F1 — Ação no celular disparada do desktop
- Passos:
  - “ligue para Luana no celular”
- Aceite:
  - mobile executor executa; retorna event log; (se permitido) screenshot/recording

### F2 — File transfer desktop→mobile
- Passos:
  - do celular: “me mande o arquivo X do meu PC”
- Aceite:
  - desktop lê arquivo; mobile recebe link/arquivo no painel downloads

---

## G. Cross-device workflows
### G1 — Multi-step mixed executors
- Passos:
  - do mobile: “abra no PC o projeto Y e rode testes”
- Aceite:
  - steps roteados pro desktop; logs anexados; resultado exibido no mobile

### G2 — Executor indisponível
- Passos:
  - desconectar mobile; do desktop pedir ação mobile
- Aceite:
  - Jarvis detecta offline; não tenta executar; sugere alternativa/retry

---

## H. Routines
### H1 — Routine “Bom dia / como de costume”
- Passos:
  - criar routine morning
  - dizer “bom dia” e depois “como de costume”
- Aceite:
  - jarvis encontra routine e executa steps; logs/evidências

### H2 — Routine de 10:00 no start de sessão
- Passos:
  - definir regra: no start de sessão, se 10:00, checar agenda e informar
- Aceite:
  - dispara automaticamente; pergunta “o que deseja agora?”

---

## I. Voice
### I1 — Wake word accuracy
- Passos:
  - 20 tentativas em ambiente normal
- Aceite:
  - >=95% detecção sem falsos positivos excessivos

### I2 — Streaming + TTS incremental
- Passos:
  - pedir resposta longa
- Aceite:
  - começa a falar antes do fim do run; não lê payload interno

### I3 — Cancel / barge-in
- Passos:
  - interromper com “cancela”
- Aceite:
  - cancela run e interrompe TTS

---

## J. Security & Audit
### J1 — OS_SECURITY_KEY obrigatório
- Passos:
  - remover token e tentar run
- Aceite:
  - falha autenticada

### J2 — Audit trail completo
- Passos:
  - executar um workflow completo cross-device
  - exportar sessão
- Aceite:
  - export contém steps, tools, devices, evidências e memory writes

---

## K. Stress / Regression
### K1 — 50 runs sequenciais
- Passos:
  - rodar 50 runs (mix de leitura/execução)
- Aceite:
  - sem memory bloat no CORE; sem crash; latência estável

### K2 — Restart durante execução
- Passos:
  - iniciar run e reiniciar UI; depois reconectar
- Aceite:
  - session recupera; run finaliza ou é marcado como cancelado com estado coerente

---

## Declaração de pronto (checklist final)
Marcar como “pronto” apenas se:
- TODOS testes A→K passaram
- E os checkpoints finais do `SOFTWARE-CHECKLIST.v2.md` estão completos
