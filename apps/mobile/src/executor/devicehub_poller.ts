import { AgentOSClientConfig, buildAgentOSHeaders } from "../client/agentos_client";
import { runMockMobileJob, DEFAULT_CONSENT, MobileExecutorConsent, MobileJob } from "./mock_mobile_executor";

type DeviceHubPollItem = {
  job_id: string;
  steps?: Array<Record<string, unknown>>;
  payload?: Record<string, unknown>;
};

type DeviceHubPollResponse = {
  count: number;
  items: DeviceHubPollItem[];
};

function normalizeBaseUrl(baseUrl: string): string {
  return baseUrl.replace(/\/+$/, "");
}

async function pollJobs(
  config: AgentOSClientConfig,
  deviceId: string,
  limit = 10
): Promise<DeviceHubPollResponse> {
  const url = `${normalizeBaseUrl(config.baseUrl)}/device-fabric/jobs/poll?device_id=${encodeURIComponent(
    deviceId
  )}&executor_type=mobile&limit=${encodeURIComponent(String(limit))}`;
  const response = await fetch(url, {
    method: "GET",
    headers: buildAgentOSHeaders(config, config.defaultUserId)
  });
  if (!response.ok) {
    const text = await response.text();
    throw new Error(`poll jobs failed (${response.status}): ${text}`);
  }
  return (await response.json()) as DeviceHubPollResponse;
}

async function completeJob(
  config: AgentOSClientConfig,
  jobId: string,
  payload: {
    final_status: "completed" | "failed";
    result_payload_json: string;
    error: string;
    event_log_json: string;
    screenshot_ref: string;
  }
): Promise<void> {
  const url = `${normalizeBaseUrl(config.baseUrl)}/device-fabric/jobs/${encodeURIComponent(jobId)}/complete`;
  const response = await fetch(url, {
    method: "POST",
    headers: {
      ...buildAgentOSHeaders(config, config.defaultUserId),
      "Content-Type": "application/json"
    },
    body: JSON.stringify(payload)
  });
  if (!response.ok) {
    const text = await response.text();
    throw new Error(`complete job failed (${response.status}): ${text}`);
  }
}

export async function processMobileJobsOnce(
  config: AgentOSClientConfig,
  deviceId: string,
  consent: MobileExecutorConsent = DEFAULT_CONSENT
): Promise<{ polled: number; processed: number }> {
  const polled = await pollJobs(config, deviceId);
  let processed = 0;
  for (const item of polled.items || []) {
    const job: MobileJob = {
      job_id: item.job_id,
      steps: item.steps || [],
      payload: item.payload || {}
    };
    const result = runMockMobileJob(job, consent);
    await completeJob(config, item.job_id, {
      final_status: result.status === "ok" ? "completed" : "failed",
      result_payload_json: JSON.stringify(result.result_payload || {}),
      error: result.error || "",
      event_log_json: JSON.stringify((result.event_log || []).map((event) => ({ event }))),
      screenshot_ref: ""
    });
    processed += 1;
  }
  return { polled: polled.count || 0, processed };
}

