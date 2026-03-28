# apps/mobile

Cliente mobile (React Native + Expo).

SDK atual: Expo 54.

Nesta fase, temos scaffold + mock executor + cockpit mobile v0.

## Fase 1 (cliente API)
- helper HTTP em `src/client/agentos_client.ts`
- envia `Authorization: Bearer <OS_SECURITY_KEY>` automaticamente quando configurado
- envia `X-User-ID` automaticamente (default `matheus`)
- suporta cancelamento de runs e guard de timeout (auto-cancel)

## Fase 6 (Device Fabric - executor mobile stub)
- `src/executor/mock_mobile_executor.ts`
  - executa ações `start_call`, `open_app`, `send_notification`, `download_artifact`
  - gera `event_log` + `result_payload` para evidência
  - aplica consentimento local por ação (`MobileExecutorConsent`)
- `src/executor/devicehub_poller.ts`
  - faz polling em `GET /device-fabric/jobs/poll`
  - processa jobs no mock executor
  - envia conclusão/evidência em `POST /device-fabric/jobs/{job_id}/complete`

### Observação
Este executor é **stub operacional** para validação de contrato cross-device.
A implementação nativa RN/Expo background (Android service real + permissões de sistema) continua evoluindo nas fases de UI/mobile.

## Fase 8 (UI mobile v0)
- `App.tsx` com cockpit operacional:
  - chat com tentativa de streaming SSE (fallback automático sem streaming)
  - approvals pendentes + ações approve/reject
  - downloads/artefatos (`/ui/downloads` + `/device-fabric/artifacts/*`)
  - listening device toggle (desktop/mobile)
  - device status
  - master mode (status/activate/deactivate)
  - memory graph por `capability_id`
  - session console raw para auditoria
- consumo direto dos endpoints `/ui/*` e `/agents/jarvis/runs`.

### Rodar localmente
```bash
cd apps/mobile
npm install
npm start
```

`npm start` usa `--lan` por padrao (recomendado pelo Expo para desenvolvimento local em mesma rede).

### Modos de start
```bash
# LAN (padrao)
npm start

# LAN limpando cache do Metro
npm run start:clear

# Tunnel (fallback quando LAN nao funciona)
npm run start:tunnel
npm run start:tunnel:clear
```

### Troubleshooting (Expo Go abre tela branca/falha)
1. Verifique no celular se `http://<IP_DO_PC>:8081/status` responde `packager-status:running`.
2. Se nao responder, use `npm run start:tunnel` (LAN bloqueada por firewall/AP isolation).
3. Se tunnel falhar com `remote gone away`, e indisponibilidade do servico de tunnel (ngrok), aguarde/retente ou use LAN.
