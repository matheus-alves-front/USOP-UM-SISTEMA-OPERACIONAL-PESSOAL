# packages/protocol

Contratos compartilhados (DTOs + schemas) entre runtime e UIs.

## Estrutura

- `src/contracts.ts`: tipos TypeScript canônicos para desktop/mobile.
- `contracts/*.json`: contratos versionados em JSON (fonte para runtime/auditoria).
- `contracts/manifest.json`: índice de contratos publicados.

## Objetivo

Centralizar o contrato de payloads usados em:

- `/ui/session-console/*`
- `/ui/approvals/*`
- `/ui/devices/status`
- `/ui/memory-graph`
- `device-fabric/jobs/*`

Assim evitamos deriva de formato entre backend e clientes.
