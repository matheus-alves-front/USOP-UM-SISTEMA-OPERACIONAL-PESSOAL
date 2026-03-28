import { StatusBar } from "expo-status-bar";
import React, { useEffect, useMemo, useState } from "react";
import {
  Linking,
  Pressable,
  SafeAreaView,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  View
} from "react-native";

type JsonLike = Record<string, unknown> | unknown[] | string | number | boolean | null;

type Config = {
  baseUrl: string;
  securityKey: string;
  userId: string;
};

type ChatMessage = {
  id: string;
  role: "user" | "assistant";
  text: string;
};

const initialConfig: Config = {
  baseUrl: "http://localhost:8000",
  securityKey: "",
  userId: "matheus"
};

function pretty(value: JsonLike): string {
  if (typeof value === "string") return value;
  try {
    return JSON.stringify(value, null, 2);
  } catch {
    return String(value);
  }
}

function uniqueId(prefix: string): string {
  return `${prefix}-${Date.now()}-${Math.random().toString(16).slice(2, 8)}`;
}

function parseSseChunk(
  chunk: string,
  onEvent: (eventName: string, payload: Record<string, unknown>) => void
): void {
  const lines = chunk.split(/\r?\n/);
  let eventName = "";
  const dataLines: string[] = [];
  for (const line of lines) {
    if (line.startsWith("event:")) eventName = line.slice(6).trim();
    if (line.startsWith("data:")) dataLines.push(line.slice(5).trim());
  }
  if (!eventName) return;
  const rawData = dataLines.join("\n");
  let payload: Record<string, unknown> = {};
  try {
    payload = JSON.parse(rawData);
  } catch {
    payload = {};
  }
  onEvent(eventName, payload);
}

export default function App() {
  const [config, setConfig] = useState<Config>(initialConfig);
  const [sessionId, setSessionId] = useState("t8-mobile-session");
  const [messageInput, setMessageInput] = useState("");
  const [chat, setChat] = useState<ChatMessage[]>([]);
  const [pendingApprovals, setPendingApprovals] = useState<Record<string, unknown>[]>([]);
  const [downloads, setDownloads] = useState<Record<string, unknown>[]>([]);
  const [deviceStatusText, setDeviceStatusText] = useState("Clique em Refresh Devices.");
  const [sessionConsoleText, setSessionConsoleText] = useState("Clique em Load Session Console.");
  const [masterText, setMasterText] = useState("Clique em Master Status.");
  const [graphText, setGraphText] = useState("Clique em Load Graph.");
  const [graphCapabilityId, setGraphCapabilityId] = useState("desktop.fs.patch");
  const [masterScope, setMasterScope] = useState("desktop");
  const [masterPin, setMasterPin] = useState("1234");
  const [masterTtl, setMasterTtl] = useState("900");
  const [voiceText, setVoiceText] = useState("Clique em Voice Debug para carregar métricas.");
  const [voiceTtsInput, setVoiceTtsInput] = useState("Resposta longa de exemplo para chunking incremental de TTS.");
  const [busy, setBusy] = useState(false);

  const headers = useMemo(() => {
    const out: Record<string, string> = {
      "X-User-ID": config.userId
    };
    if (config.securityKey.trim()) out.Authorization = `Bearer ${config.securityKey.trim()}`;
    return out;
  }, [config.securityKey, config.userId]);

  async function call(path: string, method: "GET" | "POST" = "GET", body?: JsonLike) {
    const res = await fetch(`${config.baseUrl}${path}`, {
      method,
      headers: {
        ...headers,
        ...(body === undefined ? {} : { "Content-Type": "application/json" })
      },
      body: body === undefined ? undefined : JSON.stringify(body)
    });
    const text = await res.text();
    let payload: JsonLike = text;
    try {
      payload = JSON.parse(text);
    } catch {
      // noop
    }
    if (!res.ok) throw new Error(`HTTP ${res.status}: ${pretty(payload)}`);
    return payload;
  }

  async function sendVoiceMetric(
    stage: string,
    durationMs: number,
    status = "ok",
    detail = "",
    meta: Record<string, unknown> = {}
  ): Promise<void> {
    try {
      await call("/voice/metric", "POST", {
        session_id: sessionId,
        stage,
        duration_ms: Number(durationMs || 0),
        status,
        detail,
        meta
      });
    } catch {
      // best effort
    }
  }

  function updateChatMessage(messageId: string, nextText: string): void {
    setChat((prev) => prev.map((item) => (item.id === messageId ? { ...item, text: nextText } : item)));
  }

  async function runJarvisWithSse(session: string, message: string, targetMessageId: string): Promise<void> {
    const startedAt = Date.now();
    const form = new URLSearchParams();
    form.set("message", message);
    form.set("stream", "true");
    if (session.trim()) form.set("session_id", session.trim());

    const response = await fetch(`${config.baseUrl}/agents/jarvis/runs`, {
      method: "POST",
      headers: {
        ...headers,
        "Content-Type": "application/x-www-form-urlencoded"
      },
      body: form.toString()
    });

    if (!response.ok) {
      const text = await response.text();
      throw new Error(`run failed (${response.status}): ${text}`);
    }

    const reader = response.body?.getReader?.();
    if (!reader) {
      throw new Error("stream reader indisponível neste ambiente");
    }

    const decoder = new TextDecoder();
    let buffer = "";
    let assistantText = "";
    let firstTokenRecorded = false;
    let lastTtsChars = 0;
    let runCompletedPayload: Record<string, unknown> = {};

    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });

      let idx = buffer.indexOf("\n\n");
      while (idx >= 0) {
        const chunk = buffer.slice(0, idx);
        buffer = buffer.slice(idx + 2);
        idx = buffer.indexOf("\n\n");

        parseSseChunk(chunk, (eventName, payload) => {
          if (eventName === "RunContent") {
            assistantText += String(payload.content || "");
            updateChatMessage(targetMessageId, assistantText);
            if (!firstTokenRecorded) {
              firstTokenRecorded = true;
              void sendVoiceMetric("voice.sse.first_token", Date.now() - startedAt, "ok");
            }
            if (assistantText.length - lastTtsChars >= 180) {
              lastTtsChars = assistantText.length;
              void call("/voice/tts/incremental", "POST", {
                session_id: session,
                text: assistantText,
                max_chunk_chars: 120
              }).catch(() => undefined);
            }
          }
          if (eventName === "RunCompleted") {
            runCompletedPayload = payload || {};
            const sessionState = (payload.session_state as Record<string, unknown> | undefined) || {};
            const kernelLastOutput = (sessionState.kernel_last_output as Record<string, unknown> | undefined) || {};
            const finalText = String(
              payload.content ||
                kernelLastOutput.final_text ||
                payload.final_text ||
                assistantText ||
                ""
            );
            assistantText = finalText;
            updateChatMessage(targetMessageId, assistantText);
          }
        });
      }
    }

    if (!assistantText.trim()) {
      const sessionState = (runCompletedPayload.session_state as Record<string, unknown> | undefined) || {};
      const kernelLastOutput = (sessionState.kernel_last_output as Record<string, unknown> | undefined) || {};
      const fallbackText = String(kernelLastOutput.final_text || runCompletedPayload.final_text || "").trim();
      updateChatMessage(targetMessageId, fallbackText || "(sem conteúdo retornado)");
    }
    void sendVoiceMetric("voice.sse.completed", Date.now() - startedAt, "ok", "", {
      chars: assistantText.length
    });
  }

  async function runJarvisFallback(session: string, message: string, targetMessageId: string): Promise<void> {
    const startedAt = Date.now();
    const form = new URLSearchParams();
    form.set("message", message);
    form.set("stream", "false");
    if (session.trim()) form.set("session_id", session.trim());

    const response = await fetch(`${config.baseUrl}/agents/jarvis/runs`, {
      method: "POST",
      headers: {
        ...headers,
        "Content-Type": "application/x-www-form-urlencoded"
      },
      body: form.toString()
    });
    const text = await response.text();
    let payload: Record<string, unknown> = {};
    try {
      payload = JSON.parse(text);
    } catch {
      payload = {};
    }
    if (!response.ok) {
      throw new Error(`run failed (${response.status}): ${text}`);
    }
    const finalText = String(payload.content || payload.final_text || "(sem conteúdo retornado)");
    updateChatMessage(targetMessageId, finalText);
    void sendVoiceMetric("voice.run.fallback", Date.now() - startedAt, "ok", "", {
      chars: finalText.length
    });
  }

  async function sendMessage(): Promise<void> {
    const message = messageInput.trim();
    if (!message || busy) return;
    setBusy(true);
    setMessageInput("");

    const userMsg: ChatMessage = { id: uniqueId("user"), role: "user", text: message };
    const assistantId = uniqueId("assistant");
    const assistantMsg: ChatMessage = { id: assistantId, role: "assistant", text: "" };
    setChat((prev) => [...prev, userMsg, assistantMsg]);

    try {
      await runJarvisWithSse(sessionId, message, assistantId);
    } catch (err) {
      updateChatMessage(
        assistantId,
        `SSE indisponível (${String(err)}). Executando fallback sem streaming...`
      );
      try {
        await runJarvisFallback(sessionId, message, assistantId);
      } catch (fallbackErr) {
        updateChatMessage(assistantId, `Falha no fallback: ${String(fallbackErr)}`);
      }
    } finally {
      setBusy(false);
      await loadPendingApprovals();
      await loadSessionConsole();
    }
  }

  async function loadPendingApprovals(): Promise<void> {
    const filtered = (await call(
      `/ui/approvals/pending?session_id=${encodeURIComponent(sessionId)}&limit=50`
    )) as Record<string, unknown>;
    let items = Array.isArray(filtered.items) ? (filtered.items as Record<string, unknown>[]) : [];

    if (items.length === 0) {
      const allData = (await call("/ui/approvals/pending?limit=100")) as Record<string, unknown>;
      const allItems = Array.isArray(allData.items) ? (allData.items as Record<string, unknown>[]) : [];
      const expected = sessionId.trim();
      const placeholders = new Set([
        "",
        "unknown",
        "unique-session-id",
        "unique-session-id-123",
        "session-id",
        "session_id"
      ]);
      items = allItems.filter((item) => {
        const sid = String(item.session_id || "").trim();
        if (!sid && expected) return true;
        if (sid === expected) return true;
        return placeholders.has(sid.toLowerCase());
      });
    }

    setPendingApprovals(items);
  }

  async function resolveApproval(approvalId: string, decision: "approve" | "reject"): Promise<void> {
    const data = (await call(`/ui/approvals/${encodeURIComponent(approvalId)}/decision`, "POST", {
      decision,
      resolved_by: "mobile_ui"
    })) as Record<string, unknown>;
    await loadPendingApprovals();
    await loadSessionConsole();
    const summary =
      String(data.assistant_message || data.response_message || "").trim() ||
      `Approval ${decision} aplicado.`;
    setChat((prev) => [
      ...prev,
      {
        id: uniqueId("assistant"),
        role: "assistant",
        text: summary
      }
    ]);
  }

  async function loadDownloads(): Promise<void> {
    const data = (await call("/ui/downloads?limit=100")) as Record<string, unknown>;
    setDownloads(Array.isArray(data.items) ? (data.items as Record<string, unknown>[]) : []);
  }

  async function loadDevices(): Promise<void> {
    const data = await call("/ui/devices/status?include_offline=true&limit=200");
    setDeviceStatusText(pretty(data));
  }

  async function loadSessionConsole(): Promise<void> {
    if (!sessionId.trim()) return;
    const data = await call(`/ui/session-console/${encodeURIComponent(sessionId)}?timeline_limit=300`);
    setSessionConsoleText(pretty(data));
  }

  async function loadMemoryGraph(): Promise<void> {
    const capability = graphCapabilityId.trim();
    const path = capability
      ? `/ui/memory-graph?capability_id=${encodeURIComponent(capability)}&limit=400`
      : "/ui/memory-graph?limit=400";
    const data = await call(path);
    setGraphText(pretty(data));
  }

  async function masterStatus(): Promise<void> {
    const scope = masterScope.trim() || "desktop";
    const data = await call(`/ui/master-mode/status?scope=${encodeURIComponent(scope)}`);
    setMasterText(pretty(data));
  }

  async function masterActivate(): Promise<void> {
    const payload = {
      scope: masterScope.trim() || "desktop",
      pin: masterPin,
      ttl_seconds: Number(masterTtl || "900"),
      auto_approve_max_risk: "medium"
    };
    const data = await call("/ui/master-mode/activate", "POST", payload);
    setMasterText(pretty(data));
  }

  async function masterDeactivate(): Promise<void> {
    const payload = {
      scope: masterScope.trim() || "desktop",
      pin: masterPin
    };
    const data = await call("/ui/master-mode/deactivate", "POST", payload);
    setMasterText(pretty(data));
  }

  async function setListeningDevice(nextDevice: "desktop" | "mobile"): Promise<void> {
    await call("/ui/listening-device", "POST", { listening_device: nextDevice });
  }

  async function openArtifact(path: string): Promise<void> {
    const url = `${config.baseUrl}${path}`;
    await Linking.openURL(url);
  }

  async function loadVoiceDebug(): Promise<void> {
    if (!sessionId.trim()) return;
    const data = await call(`/ui/voice/debug?session_id=${encodeURIComponent(sessionId)}&limit=200`);
    setVoiceText(pretty(data));
  }

  async function calibrateWakeword(): Promise<void> {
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
    const data = await call("/voice/wakeword/calibrate", "POST", {
      session_id: sessionId,
      threshold: 0.55,
      chunk_size: 1024,
      attempts
    });
    setVoiceText(pretty(data));
  }

  async function evaluateVad(): Promise<void> {
    const data = await call("/voice/vad/evaluate", "POST", {
      session_id: sessionId,
      levels: [0.01, 0.02, 0.19, 0.25, 0.2, 0.1, 0.03, 0.01, 0.0, 0.0],
      frame_ms: 30,
      silence_threshold: 0.05,
      silence_frames: 3
    });
    setVoiceText(pretty(data));
  }

  async function ttsIncrementalPreview(): Promise<void> {
    const data = await call("/voice/tts/incremental", "POST", {
      session_id: sessionId,
      text: voiceTtsInput,
      max_chunk_chars: 120
    });
    setVoiceText(pretty(data));
  }

  async function cancelVoiceSession(): Promise<void> {
    const data = await call("/voice/cancel", "POST", {
      session_id: sessionId,
      reason: "mobile_ui_voice_cancel"
    });
    setVoiceText(pretty(data));
  }

  useEffect(() => {
    const timer = setInterval(() => {
      void loadPendingApprovals();
      void loadSessionConsole();
    }, 5000);
    return () => clearInterval(timer);
  }, [sessionId, config.baseUrl, config.securityKey, config.userId]);

  return (
    <SafeAreaView style={styles.container}>
      <StatusBar style="dark" />
      <ScrollView contentContainerStyle={styles.scroll}>
        <Text style={styles.title}>JARVIS Mobile Cockpit</Text>
        <Text style={styles.subtitle}>Phase 8 - chat/SSE + approvals + downloads</Text>

        <View style={styles.card}>
          <Text style={styles.cardTitle}>Connection</Text>
          <TextInput
            value={config.baseUrl}
            onChangeText={(value) => setConfig((old) => ({ ...old, baseUrl: value }))}
            placeholder="Base URL"
            style={styles.input}
          />
          <TextInput
            value={config.securityKey}
            onChangeText={(value) => setConfig((old) => ({ ...old, securityKey: value }))}
            placeholder="Security Key"
            style={styles.input}
          />
          <TextInput
            value={config.userId}
            onChangeText={(value) => setConfig((old) => ({ ...old, userId: value }))}
            placeholder="User ID"
            style={styles.input}
          />
          <TextInput value={sessionId} onChangeText={setSessionId} placeholder="Session ID" style={styles.input} />
        </View>

        <View style={styles.card}>
          <Text style={styles.cardTitle}>Chat (SSE)</Text>
          <TextInput
            value={messageInput}
            onChangeText={setMessageInput}
            placeholder="Digite sua mensagem"
            style={styles.input}
          />
          <View style={styles.row}>
            <ActionButton title={busy ? "Sending..." : "Send"} disabled={busy} onPress={() => void sendMessage()} />
            <ActionButton title="Clear Chat" onPress={() => setChat([])} />
            <ActionButton title="Load Console" onPress={() => void loadSessionConsole()} />
          </View>
          <View style={styles.chatBox}>
            {chat.length === 0 ? (
              <Text style={styles.mutedText}>Sem mensagens ainda.</Text>
            ) : (
              chat.map((item) => (
                <View key={item.id} style={[styles.chatMessage, item.role === "user" ? styles.userMsg : styles.assistantMsg]}>
                  <Text style={styles.chatRole}>{item.role}</Text>
                  <Text style={styles.chatText}>{item.text || "..."}</Text>
                </View>
              ))
            )}
          </View>
        </View>

        <View style={styles.card}>
          <Text style={styles.cardTitle}>Approvals</Text>
          <View style={styles.row}>
            <ActionButton title="Refresh Approvals" onPress={() => void loadPendingApprovals()} />
          </View>
          {pendingApprovals.length === 0 ? (
            <Text style={styles.mutedText}>Sem approvals pendentes.</Text>
          ) : (
            pendingApprovals.map((item) => {
              const approvalId = String(item.approval_id || "");
              const preview = item.preview || {};
              return (
                <View key={approvalId} style={styles.approvalItem}>
                  <Text style={styles.chatRole}>{String(item.tool_name || "-")}</Text>
                  <Text style={styles.chatText}>{pretty(preview as JsonLike)}</Text>
                  <View style={styles.row}>
                    <ActionButton title="Approve" onPress={() => void resolveApproval(approvalId, "approve")} />
                    <ActionButton title="Reject" onPress={() => void resolveApproval(approvalId, "reject")} />
                  </View>
                </View>
              );
            })
          )}
        </View>

        <View style={styles.card}>
          <Text style={styles.cardTitle}>Downloads</Text>
          <View style={styles.row}>
            <ActionButton title="Refresh Downloads" onPress={() => void loadDownloads()} />
          </View>
          {downloads.length === 0 ? (
            <Text style={styles.mutedText}>Sem artefatos no momento.</Text>
          ) : (
            downloads.map((item) => {
              const key = String(item.artifact_name || "");
              const downloadPath = String(item.download_path || "");
              return (
                <View key={key} style={styles.downloadItem}>
                  <Text style={styles.chatText}>{key}</Text>
                  <ActionButton title="Open" onPress={() => void openArtifact(downloadPath)} />
                </View>
              );
            })
          )}
        </View>

        <View style={styles.card}>
          <Text style={styles.cardTitle}>Device Status + Listening</Text>
          <View style={styles.row}>
            <ActionButton title="Refresh Devices" onPress={() => void loadDevices()} />
            <ActionButton title="Listening Desktop" onPress={() => void setListeningDevice("desktop")} />
            <ActionButton title="Listening Mobile" onPress={() => void setListeningDevice("mobile")} />
          </View>
          <Text style={styles.output}>{deviceStatusText}</Text>
        </View>

        <View style={styles.card}>
          <Text style={styles.cardTitle}>Master Mode</Text>
          <TextInput
            value={masterScope}
            onChangeText={setMasterScope}
            placeholder="Scope (desktop/mobile)"
            style={styles.input}
          />
          <TextInput value={masterPin} onChangeText={setMasterPin} placeholder="PIN" style={styles.input} />
          <TextInput value={masterTtl} onChangeText={setMasterTtl} placeholder="TTL (seconds)" style={styles.input} />
          <View style={styles.row}>
            <ActionButton title="Master Status" onPress={() => void masterStatus()} />
            <ActionButton title="Master Activate" onPress={() => void masterActivate()} />
            <ActionButton title="Master Deactivate" onPress={() => void masterDeactivate()} />
          </View>
          <Text style={styles.output}>{masterText}</Text>
        </View>

        <View style={styles.card}>
          <Text style={styles.cardTitle}>Memory Graph</Text>
          <TextInput
            value={graphCapabilityId}
            onChangeText={setGraphCapabilityId}
            placeholder="capability_id (ex: desktop.fs.patch)"
            style={styles.input}
          />
          <View style={styles.row}>
            <ActionButton title="Load Graph" onPress={() => void loadMemoryGraph()} />
          </View>
          <Text style={styles.output}>{graphText}</Text>
        </View>

        <View style={styles.card}>
          <Text style={styles.cardTitle}>Voice Debug (Phase 9)</Text>
          <TextInput
            value={voiceTtsInput}
            onChangeText={setVoiceTtsInput}
            placeholder="Texto para TTS incremental"
            style={styles.input}
          />
          <View style={styles.row}>
            <ActionButton title="Voice Debug" onPress={() => void loadVoiceDebug()} />
            <ActionButton title="Wakeword Calibrate" onPress={() => void calibrateWakeword()} />
            <ActionButton title="VAD Evaluate" onPress={() => void evaluateVad()} />
            <ActionButton title="TTS Incremental" onPress={() => void ttsIncrementalPreview()} />
            <ActionButton title="Voice Cancel" onPress={() => void cancelVoiceSession()} />
          </View>
          <Text style={styles.output}>{voiceText}</Text>
        </View>

        <View style={styles.card}>
          <Text style={styles.cardTitle}>Session Console (raw)</Text>
          <Text style={styles.output}>{sessionConsoleText}</Text>
        </View>
      </ScrollView>
    </SafeAreaView>
  );
}

function ActionButton({
  title,
  onPress,
  disabled
}: {
  title: string;
  onPress: () => void;
  disabled?: boolean;
}) {
  return (
    <Pressable onPress={onPress} disabled={disabled} style={[styles.button, disabled ? styles.buttonDisabled : null]}>
      <Text style={styles.buttonText}>{title}</Text>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  container: {
    flex: 1,
    backgroundColor: "#f3f6f8"
  },
  scroll: {
    padding: 14,
    gap: 10
  },
  title: {
    fontSize: 24,
    fontWeight: "700",
    color: "#0f1720"
  },
  subtitle: {
    marginTop: 2,
    marginBottom: 6,
    color: "#4b5a6a"
  },
  card: {
    backgroundColor: "#fff",
    borderWidth: 1,
    borderColor: "#d7e0e8",
    borderRadius: 12,
    padding: 10,
    gap: 8
  },
  cardTitle: {
    fontSize: 16,
    fontWeight: "600",
    color: "#10212d"
  },
  input: {
    borderWidth: 1,
    borderColor: "#c9d5df",
    borderRadius: 8,
    paddingVertical: 8,
    paddingHorizontal: 10
  },
  row: {
    flexDirection: "row",
    flexWrap: "wrap",
    gap: 8
  },
  button: {
    backgroundColor: "#e9faf7",
    borderWidth: 1,
    borderColor: "#9fd8cf",
    borderRadius: 8,
    paddingVertical: 8,
    paddingHorizontal: 10
  },
  buttonDisabled: {
    opacity: 0.5
  },
  buttonText: {
    color: "#0b4f4a",
    fontWeight: "600"
  },
  output: {
    fontFamily: "monospace",
    color: "#1f2e3a"
  },
  chatBox: {
    borderWidth: 1,
    borderColor: "#d0dae3",
    borderRadius: 8,
    padding: 8,
    gap: 8
  },
  chatMessage: {
    borderWidth: 1,
    borderRadius: 8,
    padding: 8
  },
  userMsg: {
    borderColor: "#9fd8cf",
    backgroundColor: "#f0fdfa"
  },
  assistantMsg: {
    borderColor: "#cbd5e1",
    backgroundColor: "#f8fafc"
  },
  chatRole: {
    fontSize: 11,
    textTransform: "uppercase",
    color: "#64748b",
    marginBottom: 4
  },
  chatText: {
    color: "#0f1720"
  },
  mutedText: {
    color: "#64748b"
  },
  approvalItem: {
    borderWidth: 1,
    borderColor: "#f1b9b0",
    backgroundColor: "#fff7f5",
    borderRadius: 8,
    padding: 8,
    gap: 6
  },
  downloadItem: {
    borderWidth: 1,
    borderColor: "#d7e0e8",
    borderRadius: 8,
    padding: 8,
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "center"
  }
});
