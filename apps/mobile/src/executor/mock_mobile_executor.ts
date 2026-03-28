export type DeviceHubStep = {
  step?: string;
  action?: string;
  [key: string]: unknown;
};

export type MobileJob = {
  job_id: string;
  steps?: DeviceHubStep[];
  payload?: Record<string, unknown>;
};

export type MobileExecutorConsent = {
  allowCalls: boolean;
  allowOpenApp: boolean;
  allowNotifications: boolean;
  allowArtifactDownloads: boolean;
};

export type MobileJobResult = {
  job_id: string;
  status: "ok" | "error";
  event_log: string[];
  result_payload?: Record<string, unknown>;
  error?: string;
};

export const DEFAULT_CONSENT: MobileExecutorConsent = {
  allowCalls: true,
  allowOpenApp: true,
  allowNotifications: true,
  allowArtifactDownloads: true
};

function detectAction(job: MobileJob): string {
  const first = (job.steps && job.steps.length > 0 ? job.steps[0] : {}) || {};
  const fromStep = String(first.action || first.step || "").trim().toLowerCase();
  return fromStep || "unknown_action";
}

function canExecute(action: string, consent: MobileExecutorConsent): boolean {
  if (action === "start_call") return consent.allowCalls;
  if (action === "open_app") return consent.allowOpenApp;
  if (action === "send_notification") return consent.allowNotifications;
  if (action === "download_artifact") return consent.allowArtifactDownloads;
  return true;
}

export function runMockMobileJob(
  job: MobileJob,
  consent: MobileExecutorConsent = DEFAULT_CONSENT
): MobileJobResult {
  const action = detectAction(job);
  const eventLog: string[] = [
    "mock_mobile_executor.received",
    `mock_mobile_executor.action:${action}`
  ];

  if (!canExecute(action, consent)) {
    eventLog.push("mock_mobile_executor.blocked_by_consent");
    return {
      job_id: job.job_id,
      status: "error",
      event_log: eventLog,
      error: `consent_blocked:${action}`
    };
  }

  const payload = job.payload || {};
  if (action === "start_call") {
    eventLog.push("mobile.call.starting");
    eventLog.push("mobile.call.started");
    return {
      job_id: job.job_id,
      status: "ok",
      event_log: eventLog,
      result_payload: {
        action,
        contact: payload["contact"] || null,
        mocked: true
      }
    };
  }
  if (action === "open_app") {
    eventLog.push("mobile.app.opening");
    eventLog.push("mobile.app.opened");
    return {
      job_id: job.job_id,
      status: "ok",
      event_log: eventLog,
      result_payload: {
        action,
        app_package: payload["app_package"] || null,
        mocked: true
      }
    };
  }
  if (action === "send_notification") {
    eventLog.push("mobile.notification.sending");
    eventLog.push("mobile.notification.sent");
    return {
      job_id: job.job_id,
      status: "ok",
      event_log: eventLog,
      result_payload: {
        action,
        title: payload["title"] || null,
        mocked: true
      }
    };
  }
  if (action === "download_artifact") {
    eventLog.push("mobile.download.started");
    eventLog.push("mobile.download.completed");
    return {
      job_id: job.job_id,
      status: "ok",
      event_log: eventLog,
      result_payload: {
        action,
        artifact_url: payload["artifact_url"] || null,
        mocked: true
      }
    };
  }

  eventLog.push("mock_mobile_executor.completed");
  return {
    job_id: job.job_id,
    status: "ok",
    event_log: eventLog,
    result_payload: {
      action,
      mocked: true
    }
  };
}
