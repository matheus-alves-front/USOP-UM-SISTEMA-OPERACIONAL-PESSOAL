(function () {
  const state = {
    graph: null,
    selectedNodeId: "",
    lastSessionConsole: null,
    refreshInFlight: false
  };
  let autoRefreshTimer = null;

  function getConfig() {
    const saved = JSON.parse(localStorage.getItem("jarvisDesktopConfig") || "{}");
    return {
      baseUrl: saved.baseUrl || "http://localhost:8000",
      securityKey: saved.securityKey || "",
      userId: saved.userId || "matheus",
      agentUiPath: saved.agentUiPath || "/"
    };
  }

  function setConfig(cfg) {
    localStorage.setItem("jarvisDesktopConfig", JSON.stringify(cfg));
  }

  function readConfigFromInputs() {
    return {
      baseUrl: document.getElementById("baseUrl").value.trim().replace(/\/+$/, ""),
      securityKey: document.getElementById("securityKey").value.trim(),
      userId: document.getElementById("userId").value.trim() || "matheus",
      agentUiPath: document.getElementById("agentUiPath").value.trim() || "/"
    };
  }

  function fillConfigInputs() {
    const cfg = getConfig();
    document.getElementById("baseUrl").value = cfg.baseUrl;
    document.getElementById("securityKey").value = cfg.securityKey;
    document.getElementById("userId").value = cfg.userId;
    document.getElementById("agentUiPath").value = cfg.agentUiPath;
  }

  function toJsonText(payload) {
    if (typeof payload === "string") return payload;
    return JSON.stringify(payload, null, 2);
  }

  function print(outId, payload) {
    const el = document.getElementById(outId);
    el.textContent = toJsonText(payload);
  }

  function apiHeaders(cfg, hasBody) {
    const headers = { "X-User-ID": cfg.userId };
    if (cfg.securityKey) headers.Authorization = `Bearer ${cfg.securityKey}`;
    if (hasBody) headers["Content-Type"] = "application/json";
    return headers;
  }

  async function callApi(path, options = {}) {
    const cfg = readConfigFromInputs();
    const response = await fetch(`${cfg.baseUrl}${path}`, {
      method: options.method || "GET",
      headers: apiHeaders(cfg, options.body !== undefined),
      body: options.body === undefined ? undefined : JSON.stringify(options.body)
    });
    const text = await response.text();
    let data = text;
    try {
      data = JSON.parse(text);
    } catch (_err) {
      // noop
    }
    if (!response.ok) {
      throw new Error(`HTTP ${response.status}: ${typeof data === "string" ? data : JSON.stringify(data)}`);
    }
    return data;
  }

  function chatContainer() {
    return document.getElementById("chatMessages");
  }

  function appendMessage(role, text) {
    const wrap = document.createElement("div");
    wrap.className = `chat-message ${role}`;
    const badge = document.createElement("div");
    badge.className = "chat-role";
    badge.textContent = role;
    const body = document.createElement("div");
    body.className = "chat-body";
    body.textContent = text;
    wrap.appendChild(badge);
    wrap.appendChild(body);
    chatContainer().appendChild(wrap);
    chatContainer().scrollTop = chatContainer().scrollHeight;
    return body;
  }

  function setAgentUiFrame() {
    const cfg = readConfigFromInputs();
    const path = cfg.agentUiPath.startsWith("/") ? cfg.agentUiPath : `/${cfg.agentUiPath}`;
    document.getElementById("agentUiFrame").src = `${cfg.baseUrl}${path}`;
  }

  async function runJarvisStream(sessionId, message) {
    const startedAt = performance.now();
    const cfg = readConfigFromInputs();
    const headers = {
      "Content-Type": "application/x-www-form-urlencoded",
      "X-User-ID": cfg.userId
    };
    if (cfg.securityKey) headers.Authorization = `Bearer ${cfg.securityKey}`;

    const body = new URLSearchParams();
    body.set("message", message);
    body.set("stream", "true");
    if (sessionId) body.set("session_id", sessionId);

    const response = await fetch(`${cfg.baseUrl}/agents/jarvis/runs`, {
      method: "POST",
      headers,
      body: body.toString()
    });
    if (!response.ok) {
      const txt = await response.text();
      throw new Error(`Run failed (${response.status}): ${txt}`);
    }
    const reader = response.body && response.body.getReader ? response.body.getReader() : null;
    if (!reader) {
      const txt = await response.text();
      return txt || "(stream não suportado)";
    }

    const decoder = new TextDecoder();
    let buffer = "";
    let assistantText = "";
    let firstTokenRecorded = false;
    let lastTtsChars = 0;
    let runCompletedPayload = null;
    const assistantEl = appendMessage("assistant", "");

    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      let idx = buffer.indexOf("\n\n");
      while (idx >= 0) {
        const chunk = buffer.slice(0, idx);
        buffer = buffer.slice(idx + 2);
        idx = buffer.indexOf("\n\n");

        const lines = chunk.split(/\r?\n/);
        let eventName = "";
        const dataLines = [];
        for (const line of lines) {
          if (line.startsWith("event:")) eventName = line.slice(6).trim();
          if (line.startsWith("data:")) dataLines.push(line.slice(5).trim());
        }
        if (!eventName) continue;
        const rawData = dataLines.join("\n");
        let payload = {};
        try {
          payload = JSON.parse(rawData);
        } catch (_err) {
          payload = {};
        }

        if (eventName === "RunContent") {
          assistantText += String(payload.content || "");
          assistantEl.textContent = assistantText;
          if (!firstTokenRecorded) {
            firstTokenRecorded = true;
            void sendVoiceMetric("voice.sse.first_token", performance.now() - startedAt, "ok");
          }
          if (assistantText.length - lastTtsChars >= 180) {
            lastTtsChars = assistantText.length;
            const sidMetric = sessionId || resolveVoiceSessionId();
            if (sidMetric) {
              void callApi("/voice/tts/incremental", {
                method: "POST",
                body: {
                  session_id: sidMetric,
                  text: assistantText
                }
              }).catch(() => undefined);
            }
          }
        }
        if (eventName === "RunCompleted") {
          runCompletedPayload = payload || {};
          const finalText = String(
            payload.content ||
              ((payload.session_state || {}).kernel_last_output || {}).final_text ||
              payload.final_text ||
              assistantText ||
              ""
          );
          assistantEl.textContent = finalText;
          assistantText = finalText;
        }
      }
    }

    if (!assistantText) {
      const fallbackText = String(
        ((runCompletedPayload || {}).session_state || {}).kernel_last_output?.final_text ||
          (runCompletedPayload || {}).final_text ||
          ""
      ).trim();
      if (fallbackText) {
        assistantText = fallbackText;
        assistantEl.textContent = assistantText;
      }
    }
    if (!assistantText) {
      assistantText = "(sem conteúdo retornado)";
      assistantEl.textContent = assistantText;
    }
    void sendVoiceMetric("voice.sse.completed", performance.now() - startedAt, "ok", "", {
      chars: assistantText.length
    });
    return assistantText;
  }

  function renderTimelineTable(items) {
    const table = document.getElementById("timelineTable");
    if (!Array.isArray(items) || items.length === 0) {
      table.innerHTML = "<tr><td colspan='6' class='muted'>Sem steps para esta sessão.</td></tr>";
      return;
    }
    const rows = items
      .map((item) => {
        const evidence = Array.isArray(item.evidence_refs) ? item.evidence_refs.length : 0;
        return `<tr>
          <td>${item.step_id || "-"}</td>
          <td>${item.tool_name || "-"}</td>
          <td>${item.executor_device || "-"}</td>
          <td>${item.status || "-"}</td>
          <td>${item.execution_mode || "-"}</td>
          <td>${evidence}</td>
        </tr>`;
      })
      .join("");
    table.innerHTML = rows;
  }

  function renderApprovals(items) {
    const box = document.getElementById("approvalQueue");
    if (!Array.isArray(items) || items.length === 0) {
      box.innerHTML = "<div class='muted'>Sem approvals pendentes.</div>";
      return;
    }
    box.innerHTML = "";
    for (const item of items) {
      const el = document.createElement("div");
      el.className = "approval-item";
      const preview = item.preview || {};
      el.innerHTML = `
        <div><strong>${item.tool_name || "-"}</strong> • step ${item.step_id || "-"}</div>
        <div class="muted">risk=${preview.risk_level || "-"} gate=${preview.required_gate || "-"}</div>
        <pre>${toJsonText(preview)}</pre>
        <div class="actions">
          <button data-approval="${item.approval_id}" data-decision="approve">Approve</button>
          <button data-approval="${item.approval_id}" data-decision="reject">Reject</button>
        </div>
      `;
      box.appendChild(el);
    }

    for (const button of box.querySelectorAll("button[data-approval]")) {
      button.addEventListener("click", async (event) => {
        const target = event.currentTarget;
        const approvalId = target.getAttribute("data-approval");
        const decision = target.getAttribute("data-decision");
        const reason = document.getElementById("approvalDecisionReason").value.trim();
        try {
          const data = await callApi(`/ui/approvals/${encodeURIComponent(approvalId)}/decision`, {
            method: "POST",
            body: { decision, reason, resolved_by: "desktop_ui" }
          });
          print("sessionConsoleRaw", data);
          await loadSessionConsole();
          const summary =
            (data && (data.assistant_message || data.response_message)
              ? String(data.assistant_message || data.response_message)
              : "") ||
            `Approval ${String(decision || "resolved")}.`;
          appendMessage("assistant", summary);
        } catch (err) {
          print("sessionConsoleRaw", String(err));
          appendMessage("assistant", `Falha ao resolver approval: ${String(err)}`);
        }
      });
    }
  }

  function renderDevices(items) {
    const out = document.getElementById("devicesTable");
    if (!Array.isArray(items) || items.length === 0) {
      out.innerHTML = "<tr><td colspan='5' class='muted'>Sem devices.</td></tr>";
      return;
    }
    out.innerHTML = items
      .map(
        (item) => `<tr>
      <td>${item.device_id || "-"}</td>
      <td>${item.type || "-"}</td>
      <td>${item.online_state || "-"}</td>
      <td>${item.last_seen_at || "-"}</td>
      <td>${Array.isArray(item.supported_capabilities) ? item.supported_capabilities.length : 0}</td>
    </tr>`
      )
      .join("");
  }

  function renderRoutingRules(items) {
    const out = document.getElementById("routingRulesTable");
    if (!Array.isArray(items) || items.length === 0) {
      out.innerHTML = "<tr><td colspan='6' class='muted'>Sem regras.</td></tr>";
      return;
    }
    out.innerHTML = items
      .map(
        (item) => `<tr>
      <td>${item.rule_id || "-"}</td>
      <td>${item.capability_pattern || "*"}</td>
      <td>${item.preferred_executor || "-"}</td>
      <td>${item.fallback_executor || "-"}</td>
      <td>${item.priority || "-"}</td>
      <td>${item.enabled ? "true" : "false"}</td>
    </tr>`
      )
      .join("");
  }

  function routingRulePayload(overrides = {}) {
    return {
      rule_id: document.getElementById("rrRuleId").value.trim(),
      capability_pattern: document.getElementById("rrPattern").value.trim() || "*",
      preferred_executor: document.getElementById("rrPreferred").value.trim() || "any",
      fallback_executor: document.getElementById("rrFallback").value.trim() || "pending",
      risk_level_max: document.getElementById("rrRiskMax").value.trim() || "critical",
      priority: Number(document.getElementById("rrPriority").value || "100"),
      require_online: document.getElementById("rrRequireOnline").value === "true",
      enabled: document.getElementById("rrEnabled").value === "true",
      conditions_json: "{}",
      ...overrides
    };
  }

  async function loadRoutingRules() {
    const data = await callApi("/ui/rules/routing?only_enabled=false&limit=500");
    renderRoutingRules(data.items || []);
    print("rulesOut", data);
    return data;
  }

  async function saveRoutingRule(overrides = {}) {
    const data = await callApi("/ui/rules/routing", {
      method: "POST",
      body: routingRulePayload(overrides)
    });
    print("rulesOut", data);
    await loadRoutingRules();
    return data;
  }

  function renderGraph() {
    const graph = state.graph;
    if (!graph) {
      print("memoryGraphOut", "Carregue o memory graph.");
      return;
    }
    const nodes = Array.isArray(graph.nodes) ? graph.nodes : [];
    const edges = Array.isArray(graph.edges) ? graph.edges : [];
    const list = document.getElementById("graphNodes");
    list.innerHTML = "";
    for (const node of nodes) {
      const btn = document.createElement("button");
      btn.className = state.selectedNodeId === node.id ? "node-btn selected" : "node-btn";
      btn.textContent = `${node.kind || "node"} • ${node.label || node.id}`;
      btn.addEventListener("click", () => {
        state.selectedNodeId = node.id;
        renderGraph();
      });
      list.appendChild(btn);
    }

    const selected = nodes.find((n) => n.id === state.selectedNodeId) || nodes[0] || null;
    const related = selected
      ? edges.filter((e) => e.source === selected.id || e.target === selected.id)
      : [];
    const details = {
      selected,
      related_edges: related
    };
    print("memoryGraphOut", {
      count_nodes: graph.count_nodes,
      count_edges: graph.count_edges,
      focus: graph.capability_focus || null,
      details
    });
  }

  async function loadSessionConsole() {
    const sid = document.getElementById("sessionId").value.trim();
    if (!sid) return print("sessionConsoleRaw", "Informe session_id.");
    const data = await callApi(`/ui/session-console/${encodeURIComponent(sid)}?timeline_limit=400`);
    state.lastSessionConsole = data;
    renderTimelineTable((data.timeline || {}).items || []);
    renderApprovals((data.pending_approvals || {}).items || []);
    print("sessionConsoleRaw", data.summary || data);
    return data;
  }

  async function loadDownloads() {
    const data = await callApi("/ui/downloads?limit=100");
    const cfg = readConfigFromInputs();
    const list = document.getElementById("downloadsList");
    const items = Array.isArray(data.items) ? data.items : [];
    if (!items.length) {
      list.innerHTML = "<div class='muted'>Sem artefatos no momento.</div>";
      return;
    }
    list.innerHTML = items
      .map((item) => {
        const href = `${cfg.baseUrl}${item.download_path}`;
        return `<div class="download-item">
          <a href="${href}" target="_blank" rel="noreferrer">${item.artifact_name}</a>
          <span class="muted">${item.size_bytes} bytes</span>
        </div>`;
      })
      .join("");
  }

  function resolveVoiceSessionId() {
    const explicit = document.getElementById("voiceSessionId").value.trim();
    if (explicit) return explicit;
    return document.getElementById("sessionId").value.trim();
  }

  async function sendVoiceMetric(stage, durationMs, status = "ok", detail = "", meta = {}) {
    const sid = resolveVoiceSessionId();
    if (!sid) return;
    try {
      await callApi("/voice/metric", {
        method: "POST",
        body: {
          session_id: sid,
          stage,
          duration_ms: Number(durationMs || 0),
          status,
          detail,
          meta
        }
      });
    } catch (_err) {
      // best effort metric
    }
  }

  async function loadVoiceDebug() {
    const sid = resolveVoiceSessionId();
    if (!sid) return print("voiceOut", "Informe Session ID ou Voice Session ID.");
    const data = await callApi(`/ui/voice/debug?session_id=${encodeURIComponent(sid)}&limit=200`);
    print("voiceOut", data);
    return data;
  }

  async function calibrateWakeword() {
    const sid = resolveVoiceSessionId();
    if (!sid) return print("voiceOut", "Informe Session ID ou Voice Session ID.");
    const threshold = Number(document.getElementById("voiceWakewordThreshold").value || "0.55");
    const chunkSize = Number(document.getElementById("voiceWakewordChunkSize").value || "1024");
    const attempts = [
      { expected: true, detected: true, latency_ms: 180 },
      { expected: true, detected: true, latency_ms: 205 },
      { expected: true, detected: false, latency_ms: 0 },
      { expected: false, detected: false, latency_ms: 0 },
      { expected: false, detected: true, latency_ms: 0 },
      { expected: true, detected: true, latency_ms: 170 },
      { expected: true, detected: true, latency_ms: 160 },
      { expected: false, detected: false, latency_ms: 0 },
      { expected: true, detected: true, latency_ms: 190 },
      { expected: true, detected: true, latency_ms: 175 }
    ];
    const data = await callApi("/voice/wakeword/calibrate", {
      method: "POST",
      body: {
        session_id: sid,
        threshold,
        chunk_size: chunkSize,
        attempts
      }
    });
    print("voiceOut", data);
    return data;
  }

  async function evaluateVad() {
    const sid = resolveVoiceSessionId();
    if (!sid) return print("voiceOut", "Informe Session ID ou Voice Session ID.");
    const levels = [
      0.01, 0.02, 0.18, 0.21, 0.25, 0.19, 0.11, 0.08, 0.03, 0.01, 0.0, 0.0
    ];
    const data = await callApi("/voice/vad/evaluate", {
      method: "POST",
      body: {
        session_id: sid,
        levels,
        frame_ms: 30,
        silence_threshold: 0.05,
        silence_frames: 3
      }
    });
    print("voiceOut", data);
    return data;
  }

  async function ttsIncrementalPreview() {
    const sid = resolveVoiceSessionId();
    if (!sid) return print("voiceOut", "Informe Session ID ou Voice Session ID.");
    const text = document.getElementById("voiceTtsText").value.trim();
    const data = await callApi("/voice/tts/incremental", {
      method: "POST",
      body: {
        session_id: sid,
        text,
        max_chunk_chars: 120
      }
    });
    print("voiceOut", data);
    return data;
  }

  async function cancelVoiceSession() {
    const sid = resolveVoiceSessionId();
    if (!sid) return print("voiceOut", "Informe Session ID ou Voice Session ID.");
    const data = await callApi("/voice/cancel", {
      method: "POST",
      body: {
        session_id: sid,
        reason: "ui_voice_cancel"
      }
    });
    print("voiceOut", data);
    return data;
  }

  async function getExecutionMode() {
    const scope = document.getElementById("execScope").value.trim() || "desktop";
    const data = await callApi(`/desktop-executor/mode?scope=${encodeURIComponent(scope)}`);
    if (data && data.configured_mode && document.getElementById("execMode")) {
      document.getElementById("execMode").value = String(data.configured_mode);
    }
    print("execModeOut", data);
    return data;
  }

  async function setExecutionMode() {
    const scope = document.getElementById("execScope").value.trim() || "desktop";
    const mode = document.getElementById("execMode").value;
    const data = await callApi("/desktop-executor/mode", {
      method: "POST",
      body: { scope, mode }
    });
    print("execModeOut", data);
    await getExecutionMode();
    return data;
  }

  async function bind() {
    document.getElementById("saveConfig").addEventListener("click", () => {
      const cfg = readConfigFromInputs();
      setConfig(cfg);
      print("healthOut", { ok: true, saved: cfg });
      setAgentUiFrame();
    });

    document.getElementById("loadAgentUi").addEventListener("click", setAgentUiFrame);

    document.getElementById("healthBtn").addEventListener("click", async () => {
      try {
        const data = await callApi("/health/desktop-executor");
        print("healthOut", data);
      } catch (err) {
        print("healthOut", String(err));
      }
    });

    document.getElementById("sendMessageBtn").addEventListener("click", async () => {
      const message = document.getElementById("chatInput").value.trim();
      const sessionId = document.getElementById("sessionId").value.trim();
      if (!message) return;
      appendMessage("user", message);
      document.getElementById("chatInput").value = "";
      try {
        await runJarvisStream(sessionId, message);
        await loadSessionConsole();
      } catch (err) {
        appendMessage("assistant", String(err));
      }
    });

    document.getElementById("clearChatBtn").addEventListener("click", () => {
      chatContainer().innerHTML = "";
    });

    document.getElementById("loadSessionConsole").addEventListener("click", async () => {
      try {
        await loadSessionConsole();
      } catch (err) {
        print("sessionConsoleRaw", String(err));
      }
    });

    document.getElementById("exportSessionJson").addEventListener("click", async () => {
      try {
        const sid = document.getElementById("sessionId").value.trim();
        const data = await callApi(`/session-timeline/${encodeURIComponent(sid)}/export?export_format=json`);
        print("sessionConsoleRaw", data);
      } catch (err) {
        print("sessionConsoleRaw", String(err));
      }
    });

    document.getElementById("exportSessionMd").addEventListener("click", async () => {
      try {
        const sid = document.getElementById("sessionId").value.trim();
        const data = await callApi(`/session-timeline/${encodeURIComponent(sid)}/export?export_format=md`);
        print("sessionConsoleRaw", data);
      } catch (err) {
        print("sessionConsoleRaw", String(err));
      }
    });

    document.getElementById("loadDevices").addEventListener("click", async () => {
      try {
        const data = await callApi("/ui/devices/status?include_offline=true&limit=300");
        renderDevices(data.items || []);
        print("devicesOut", data);
      } catch (err) {
        print("devicesOut", String(err));
      }
    });

    document.getElementById("loadPolicies").addEventListener("click", async () => {
      try {
        const data = await callApi("/ui/rules/policies");
        print("rulesOut", data);
      } catch (err) {
        print("rulesOut", String(err));
      }
    });

    document.getElementById("loadRoutingRules").addEventListener("click", async () => {
      try {
        await loadRoutingRules();
      } catch (err) {
        print("rulesOut", String(err));
      }
    });

    document.getElementById("saveRoutingRule").addEventListener("click", async () => {
      try {
        await saveRoutingRule();
      } catch (err) {
        print("rulesOut", String(err));
      }
    });

    document.getElementById("disableRoutingRule").addEventListener("click", async () => {
      try {
        await saveRoutingRule({ enabled: false });
      } catch (err) {
        print("rulesOut", String(err));
      }
    });

    document.getElementById("loadMemoryGraph").addEventListener("click", async () => {
      const capabilityId = document.getElementById("capabilityId").value.trim();
      try {
        const qs = capabilityId ? `?capability_id=${encodeURIComponent(capabilityId)}&limit=800` : "?limit=800";
        state.graph = await callApi(`/ui/memory-graph${qs}`);
        state.selectedNodeId = "";
        renderGraph();
      } catch (err) {
        print("memoryGraphOut", String(err));
      }
    });

    document.getElementById("masterStatusBtn").addEventListener("click", async () => {
      try {
        const scope = document.getElementById("mmScope").value.trim() || "desktop";
        const data = await callApi(`/ui/master-mode/status?scope=${encodeURIComponent(scope)}`);
        print("masterOut", data);
      } catch (err) {
        print("masterOut", String(err));
      }
    });

    document.getElementById("execModeGetBtn").addEventListener("click", async () => {
      try {
        await getExecutionMode();
      } catch (err) {
        print("execModeOut", String(err));
      }
    });

    document.getElementById("execModeSetBtn").addEventListener("click", async () => {
      try {
        await setExecutionMode();
      } catch (err) {
        print("execModeOut", String(err));
      }
    });

    document.getElementById("masterActivateBtn").addEventListener("click", async () => {
      try {
        const data = await callApi("/ui/master-mode/activate", {
          method: "POST",
          body: {
            scope: document.getElementById("mmScope").value.trim() || "desktop",
            pin: document.getElementById("mmPin").value.trim(),
            ttl_seconds: Number(document.getElementById("mmTtl").value || "900"),
            auto_approve_max_risk: "medium"
          }
        });
        print("masterOut", data);
      } catch (err) {
        print("masterOut", String(err));
      }
    });

    document.getElementById("masterDeactivateBtn").addEventListener("click", async () => {
      try {
        const data = await callApi("/ui/master-mode/deactivate", {
          method: "POST",
          body: {
            scope: document.getElementById("mmScope").value.trim() || "desktop",
            pin: document.getElementById("mmPin").value.trim()
          }
        });
        print("masterOut", data);
      } catch (err) {
        print("masterOut", String(err));
      }
    });

    document.getElementById("listeningGetBtn").addEventListener("click", async () => {
      try {
        const data = await callApi("/ui/listening-device");
        print("listeningOut", data);
      } catch (err) {
        print("listeningOut", String(err));
      }
    });

    document.getElementById("listeningSetBtn").addEventListener("click", async () => {
      try {
        const data = await callApi("/ui/listening-device", {
          method: "POST",
          body: {
            listening_device: document.getElementById("listeningDevice").value
          }
        });
        print("listeningOut", data);
      } catch (err) {
        print("listeningOut", String(err));
      }
    });

    document.getElementById("approvalPreviewBtn").addEventListener("click", async () => {
      try {
        const data = await callApi("/ui/approvals/preview", {
          method: "POST",
          body: {
            action_type: document.getElementById("apActionType").value.trim(),
            message: document.getElementById("apMessage").value.trim(),
            listening_device: document.getElementById("apListening").value.trim() || "desktop",
            command: document.getElementById("apCommand").value.trim()
          }
        });
        print("approvalOut", data);
      } catch (err) {
        print("approvalOut", String(err));
      }
    });

    document.getElementById("loadDownloads").addEventListener("click", async () => {
      try {
        await loadDownloads();
      } catch (err) {
        document.getElementById("downloadsList").textContent = String(err);
      }
    });

    document.getElementById("voiceLoadDebugBtn").addEventListener("click", async () => {
      try {
        await loadVoiceDebug();
      } catch (err) {
        print("voiceOut", String(err));
      }
    });

    document.getElementById("voiceWakewordBtn").addEventListener("click", async () => {
      try {
        await calibrateWakeword();
      } catch (err) {
        print("voiceOut", String(err));
      }
    });

    document.getElementById("voiceVadBtn").addEventListener("click", async () => {
      try {
        await evaluateVad();
      } catch (err) {
        print("voiceOut", String(err));
      }
    });

    document.getElementById("voiceTtsBtn").addEventListener("click", async () => {
      try {
        await ttsIncrementalPreview();
      } catch (err) {
        print("voiceOut", String(err));
      }
    });

    document.getElementById("voiceCancelBtn").addEventListener("click", async () => {
      try {
        await cancelVoiceSession();
      } catch (err) {
        print("voiceOut", String(err));
      }
    });
  }

  async function autoRefreshTick() {
    const sid = document.getElementById("sessionId").value.trim();
    if (!sid || state.refreshInFlight) return;
    state.refreshInFlight = true;
    try {
      await loadSessionConsole();
    } catch (_err) {
      // noop
    } finally {
      state.refreshInFlight = false;
    }
  }

  function startAutoRefresh() {
    if (autoRefreshTimer) clearInterval(autoRefreshTimer);
    autoRefreshTimer = setInterval(() => {
      void autoRefreshTick();
    }, 4000);
  }

  fillConfigInputs();
  setAgentUiFrame();
  bind();
  startAutoRefresh();
  getExecutionMode().catch((_err) => {
    // noop on startup
  });
})();
