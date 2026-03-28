export type JsonRecord = Record<string, unknown>;

export type CreateRunRequestDTO = {
  message: string;
  stream?: boolean;
  session_id?: string;
  user_id?: string;
};

export type CreateRunResponseDTO = {
  run_id: string;
  agent_id: string;
  session_id: string;
  user_id: string;
  content: string;
  status?: string;
  [k: string]: unknown;
};

export type TimelineStepDTO = {
  step_id: string;
  tool_name: string;
  executor_device: string;
  status: string;
  execution_mode?: string;
  evidence_refs?: JsonRecord[];
  [k: string]: unknown;
};

export type SessionTimelineDTO = {
  ok: boolean;
  session_id: string;
  count: number;
  items: TimelineStepDTO[];
  [k: string]: unknown;
};

export type PendingApprovalPreviewDTO = {
  action_type?: string;
  risk_level?: string;
  required_gate?: string;
  executor_target?: string;
  [k: string]: unknown;
};

export type PendingApprovalItemDTO = {
  approval_id: string;
  session_id: string;
  step_id: string;
  tool_name: string;
  details: JsonRecord;
  preview: PendingApprovalPreviewDTO;
  created_at?: string;
  [k: string]: unknown;
};

export type PendingApprovalsResponseDTO = {
  ok: boolean;
  count: number;
  items: PendingApprovalItemDTO[];
  [k: string]: unknown;
};

export type SessionConsoleSummaryDTO = {
  timeline_steps: number;
  jobs_count: number;
  awaiting_confirmation_steps: number;
  evidence_refs_count: number;
  pending_approvals_count: number;
  [k: string]: unknown;
};

export type SessionConsoleResponseDTO = {
  ok: boolean;
  session_id: string;
  timeline: SessionTimelineDTO;
  jobs: JsonRecord[];
  pending_approvals: PendingApprovalsResponseDTO;
  summary: SessionConsoleSummaryDTO;
  [k: string]: unknown;
};

export type ApprovalDecisionResponseDTO = {
  ok: boolean;
  approval_id: string;
  decision: "approve" | "reject";
  status: string;
  tool_name?: string;
  response_message?: string;
  execution_result?: JsonRecord;
  resume?: JsonRecord;
  [k: string]: unknown;
};

export type DeviceStatusItemDTO = {
  device_id: string;
  type: string;
  online_state: string;
  trusted: boolean;
  executor_endpoint?: string;
  executors?: string[];
  supported_capabilities?: string[];
  last_seen_at?: string;
  updated_at?: string;
  [k: string]: unknown;
};

export type DevicesStatusResponseDTO = {
  ok: boolean;
  count: number;
  online_count: number;
  offline_count: number;
  items: DeviceStatusItemDTO[];
  [k: string]: unknown;
};

export type MemoryGraphNodeDTO = {
  id: string;
  kind: string;
  label?: string;
  layer?: string;
  type?: string;
  status?: string;
  [k: string]: unknown;
};

export type MemoryGraphEdgeDTO = {
  source: string;
  target: string;
  relation_type: string;
  [k: string]: unknown;
};

export type MemoryGraphResponseDTO = {
  ok: boolean;
  capability_focus?: string | null;
  count_nodes: number;
  count_edges: number;
  nodes: MemoryGraphNodeDTO[];
  edges: MemoryGraphEdgeDTO[];
  [k: string]: unknown;
};

export type MasterModeStatusResponseDTO = {
  scope: string;
  enabled: boolean;
  active: boolean;
  ttl_seconds: number;
  expires_at: string | null;
  auto_approve_max_risk: string;
  has_pin: boolean;
  [k: string]: unknown;
};

export type ListeningDeviceResponseDTO = {
  listening_device: "desktop" | "mobile";
  source?: string;
  record_id?: string | null;
  updated_at?: string | null;
  [k: string]: unknown;
};

export type DeviceFabricSubmitJobRequestDTO = {
  job_id: string;
  target_executor: "desktop" | "mobile";
  target_device_id: string;
  steps_json: string;
  payload_json: string;
  session_id?: string;
};

export type DeviceFabricSubmitJobResponseDTO = {
  ok: boolean;
  operation: "created" | "dedup";
  job_id: string;
  status: string;
  [k: string]: unknown;
};
