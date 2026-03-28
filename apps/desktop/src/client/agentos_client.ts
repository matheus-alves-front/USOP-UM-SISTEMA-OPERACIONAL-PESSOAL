import type {
  ApprovalDecisionResponseDTO,
  DevicesStatusResponseDTO,
  ListeningDeviceResponseDTO,
  MasterModeStatusResponseDTO,
  MemoryGraphResponseDTO,
  PendingApprovalsResponseDTO,
  SessionConsoleResponseDTO,
} from "../../../../packages/protocol/src/contracts";

export type AgentOSClientConfig = {
  baseUrl: string;
  securityKey?: string;
  defaultUserId?: string;
  runTimeoutMs?: number;
};

export type CreateRunRequest = {
  message: string;
  stream?: boolean;
  sessionId?: string;
  userId?: string;
};

export type JsonValue = string | number | boolean | null | JsonValue[] | { [k: string]: JsonValue };

const FALLBACK_USER_ID = "matheus";
const FALLBACK_TIMEOUT_MS = 90_000;

function normalizeBaseUrl(baseUrl: string): string {
  return baseUrl.replace(/\/+$/, "");
}

function resolveUserId(config: AgentOSClientConfig, overrideUserId?: string): string {
  return (overrideUserId || config.defaultUserId || FALLBACK_USER_ID).trim();
}

export function buildAgentOSHeaders(
  config: AgentOSClientConfig,
  overrideUserId?: string
): Record<string, string> {
  const headers: Record<string, string> = {
    "Content-Type": "application/x-www-form-urlencoded",
    "X-User-ID": resolveUserId(config, overrideUserId)
  };

  const token = (config.securityKey || "").trim();
  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }

  return headers;
}

export function buildAgentOSJsonHeaders(
  config: AgentOSClientConfig,
  overrideUserId?: string
): Record<string, string> {
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    "X-User-ID": resolveUserId(config, overrideUserId)
  };
  const token = (config.securityKey || "").trim();
  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }
  return headers;
}

async function fetchJson<T = any>(
  config: AgentOSClientConfig,
  path: string,
  options?: {
    method?: "GET" | "POST" | "PUT" | "DELETE";
    userId?: string;
    body?: JsonValue;
  }
): Promise<T> {
  const method = options?.method || "GET";
  const response = await fetch(`${normalizeBaseUrl(config.baseUrl)}${path}`, {
    method,
    headers: buildAgentOSJsonHeaders(config, options?.userId),
    body: options?.body === undefined ? undefined : JSON.stringify(options.body)
  });
  if (!response.ok) {
    const errorText = await response.text();
    throw new Error(`Request falhou (${response.status}): ${errorText}`);
  }
  return (await response.json()) as T;
}

export async function createAgentRun(
  config: AgentOSClientConfig,
  agentId: string,
  payload: CreateRunRequest
): Promise<Response> {
  const body = new URLSearchParams();
  body.set("message", payload.message);
  body.set("stream", String(payload.stream ?? true));

  if (payload.sessionId) {
    body.set("session_id", payload.sessionId);
  }
  if (payload.userId) {
    body.set("user_id", payload.userId);
  }

  return fetch(`${normalizeBaseUrl(config.baseUrl)}/agents/${agentId}/runs`, {
    method: "POST",
    headers: buildAgentOSHeaders(config, payload.userId),
    body: body.toString()
  });
}

export async function cancelAgentRun(
  config: AgentOSClientConfig,
  agentId: string,
  runId: string,
  userId?: string
): Promise<void> {
  const response = await fetch(
    `${normalizeBaseUrl(config.baseUrl)}/agents/${agentId}/runs/${runId}/cancel`,
    {
      method: "POST",
      headers: buildAgentOSHeaders(config, userId)
    }
  );

  if (!response.ok) {
    const errorText = await response.text();
    throw new Error(`Cancelamento falhou (${response.status}): ${errorText}`);
  }
}

export function armRunTimeoutCancellation(
  config: AgentOSClientConfig,
  agentId: string,
  runId: string,
  userId?: string,
  timeoutMs?: number
): () => void {
  const effectiveTimeout = timeoutMs ?? config.runTimeoutMs ?? FALLBACK_TIMEOUT_MS;
  if (effectiveTimeout <= 0) {
    return () => undefined;
  }

  const timer: ReturnType<typeof setTimeout> = setTimeout(() => {
    void cancelAgentRun(config, agentId, runId, userId);
  }, effectiveTimeout);

  return () => clearTimeout(timer);
}

export function getSessionConsole(
  config: AgentOSClientConfig,
  sessionId: string,
  timelineLimit = 300,
  userId?: string
): Promise<SessionConsoleResponseDTO> {
  return fetchJson(config, `/ui/session-console/${encodeURIComponent(sessionId)}?timeline_limit=${timelineLimit}`, {
    userId
  });
}

export function getDevicesStatus(
  config: AgentOSClientConfig,
  params?: { includeOffline?: boolean; limit?: number; userId?: string }
): Promise<DevicesStatusResponseDTO> {
  const includeOffline = params?.includeOffline ?? true;
  const limit = params?.limit ?? 500;
  return fetchJson(
    config,
    `/ui/devices/status?include_offline=${includeOffline ? "true" : "false"}&limit=${limit}`,
    { userId: params?.userId }
  );
}

export function getRulesPolicies(config: AgentOSClientConfig, userId?: string) {
  return fetchJson(config, "/ui/rules/policies", { userId });
}

export function updateRulePolicy(
  config: AgentOSClientConfig,
  policyName: string,
  payload: JsonValue,
  userId?: string
) {
  return fetchJson(config, `/ui/rules/policies/${encodeURIComponent(policyName)}`, {
    method: "PUT",
    body: payload,
    userId
  });
}

export function getMemoryGraph(
  config: AgentOSClientConfig,
  params?: { capabilityId?: string; limit?: number; userId?: string }
): Promise<MemoryGraphResponseDTO> {
  const capabilityId = (params?.capabilityId || "").trim();
  const limit = params?.limit ?? 600;
  const query = capabilityId
    ? `?capability_id=${encodeURIComponent(capabilityId)}&limit=${limit}`
    : `?limit=${limit}`;
  return fetchJson(config, `/ui/memory-graph${query}`, { userId: params?.userId });
}

export function getMasterModeStatus(
  config: AgentOSClientConfig,
  scope = "desktop",
  userId?: string
): Promise<MasterModeStatusResponseDTO> {
  return fetchJson(config, `/ui/master-mode/status?scope=${encodeURIComponent(scope)}`, { userId });
}

export function activateMasterMode(
  config: AgentOSClientConfig,
  payload: { scope?: string; ttl_seconds: number; pin: string; auto_approve_max_risk?: string },
  userId?: string
): Promise<MasterModeStatusResponseDTO> {
  return fetchJson(config, "/ui/master-mode/activate", { method: "POST", body: payload as unknown as JsonValue, userId });
}

export function deactivateMasterMode(
  config: AgentOSClientConfig,
  payload: { scope?: string; pin: string },
  userId?: string
): Promise<MasterModeStatusResponseDTO> {
  return fetchJson(config, "/ui/master-mode/deactivate", {
    method: "POST",
    body: payload as unknown as JsonValue,
    userId
  });
}

export function getListeningDevice(
  config: AgentOSClientConfig,
  userId?: string
): Promise<ListeningDeviceResponseDTO> {
  return fetchJson(config, "/ui/listening-device", { userId });
}

export function setListeningDevice(
  config: AgentOSClientConfig,
  listeningDevice: "desktop" | "mobile",
  userId?: string
): Promise<ListeningDeviceResponseDTO> {
  return fetchJson(config, "/ui/listening-device", {
    method: "POST",
    body: { listening_device: listeningDevice },
    userId
  });
}

export function getPendingApprovals(
  config: AgentOSClientConfig,
  params?: { sessionId?: string; limit?: number; userId?: string }
): Promise<PendingApprovalsResponseDTO> {
  const sessionId = (params?.sessionId || "").trim();
  const limit = params?.limit ?? 100;
  const query = sessionId
    ? `?session_id=${encodeURIComponent(sessionId)}&limit=${limit}`
    : `?limit=${limit}`;
  return fetchJson(config, `/ui/approvals/pending${query}`, { userId: params?.userId });
}

export function decideApproval(
  config: AgentOSClientConfig,
  approvalId: string,
  payload: { decision: "approve" | "reject"; reason?: string; resolved_by?: string },
  userId?: string
): Promise<ApprovalDecisionResponseDTO> {
  return fetchJson(config, `/ui/approvals/${encodeURIComponent(approvalId)}/decision`, {
    method: "POST",
    body: payload as unknown as JsonValue,
    userId
  });
}

export function getDownloads(config: AgentOSClientConfig, limit = 100, userId?: string) {
  return fetchJson(config, `/ui/downloads?limit=${limit}`, { userId });
}
