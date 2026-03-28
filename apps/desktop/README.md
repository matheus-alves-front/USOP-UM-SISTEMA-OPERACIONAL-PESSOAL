# apps/desktop

Cliente desktop (Electron + Agent UI).

## Fase 1 (cliente API)
- helper HTTP em `src/client/agentos_client.ts`
- envia `Authorization: Bearer <OS_SECURITY_KEY>` automaticamente quando configurado
- envia `X-User-ID` automaticamente (default `matheus`)
- suporta cancelamento de runs e guard de timeout (auto-cancel)

## Fase 8 (cockpit desktop v0)
- app Electron básico (`main.js`) com painel único em `src/ui/`
- painéis operacionais:
  - Chat + run SSE
  - Agent UI embed (`iframe`, path configurável)
  - Session Console
  - Pending approvals (approve/reject) + export auditável
  - Devices
  - Rules/Policies
  - Memory Graph
  - Desktop Execution Mode toggle (`auto|interactive|background`)
  - Master Mode
  - Listening Device
  - Approval Preview
  - Downloads/Artifacts

### Rodar localmente
```bash
cd apps/desktop
npm install
npm start
```

`npm start` roda em modo dev com fallback `--no-sandbox` (Linux).  
Para tentar modo padrão do Electron (sandbox ativo), use:

```bash
npm run start:secure
```

Observação: o cockpit consome o AgentOS em `http://localhost:8000` por padrão e permite trocar `baseUrl`, `securityKey` e `userId` na própria UI.
