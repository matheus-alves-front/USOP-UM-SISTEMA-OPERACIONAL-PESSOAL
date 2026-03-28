from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from threading import Lock
from typing import Any, Dict, List, Mapping

SUPPORTED_PROVIDERS = {"local", "mock", "openai", "azure", "google", "offline"}


def _as_bool(raw: Any, default: bool = False) -> bool:
    if raw is None:
        return default
    return str(raw).strip().lower() in {"1", "true", "yes", "on"}


def _as_provider(raw: Any, default: str) -> str:
    value = str(raw or "").strip().lower()
    return value or default


def _as_int(raw: Any, default: int, *, minimum: int | None = None) -> int:
    try:
        value = int(raw)
    except Exception:
        value = default
    if minimum is not None and value < minimum:
        return minimum
    return value


def _as_float(raw: Any, default: float, *, minimum: float | None = None, maximum: float | None = None) -> float:
    try:
        value = float(raw)
    except Exception:
        value = default
    if minimum is not None and value < minimum:
        value = minimum
    if maximum is not None and value > maximum:
        value = maximum
    return value


@dataclass
class VoiceGatewayConfig:
    enabled: bool = False
    provider: str = "local"
    wakeword_provider: str = "local"
    stt_provider: str = "local"
    tts_provider: str = "local"
    allow_streaming: bool = True
    wakeword_threshold: float = 0.55
    wakeword_chunk_size: int = 1024
    vad_frame_ms: int = 30
    vad_silence_threshold: float = 0.02
    vad_silence_frames: int = 8
    tts_chunk_chars: int = 140


class VoiceGateway:
    def __init__(self, config: VoiceGatewayConfig) -> None:
        self.config = config
        self._lock = Lock()
        self._debug_by_session: Dict[str, List[Dict[str, Any]]] = {}
        self._cancellations: Dict[str, Dict[str, Any]] = {}

    def _provider_warnings(self) -> list[str]:
        warnings: list[str] = []
        for label, provider in (
            ("provider", self.config.provider),
            ("wakeword_provider", self.config.wakeword_provider),
            ("stt_provider", self.config.stt_provider),
            ("tts_provider", self.config.tts_provider),
        ):
            if provider not in SUPPORTED_PROVIDERS:
                warnings.append(f"{label} não suportado: {provider}")
        return warnings

    def health(self) -> Dict[str, Any]:
        if not self.config.enabled:
            return {
                "ok": True,
                "message": "voice disabled",
                "enabled": False,
                "provider": self.config.provider,
                "stt_provider": self.config.stt_provider,
                "tts_provider": self.config.tts_provider,
                "wakeword_provider": self.config.wakeword_provider,
                "allow_streaming": self.config.allow_streaming,
                "wakeword_threshold": self.config.wakeword_threshold,
                "wakeword_chunk_size": self.config.wakeword_chunk_size,
                "vad_frame_ms": self.config.vad_frame_ms,
                "vad_silence_threshold": self.config.vad_silence_threshold,
                "vad_silence_frames": self.config.vad_silence_frames,
                "tts_chunk_chars": self.config.tts_chunk_chars,
                "warnings": [],
            }

        warnings = self._provider_warnings()
        message = f"voice enabled ({self.config.provider})"
        if warnings:
            message = f"{message}; warnings={len(warnings)}"
        return {
            "ok": True,
            "message": message,
            "enabled": True,
            "provider": self.config.provider,
            "stt_provider": self.config.stt_provider,
            "tts_provider": self.config.tts_provider,
            "wakeword_provider": self.config.wakeword_provider,
            "allow_streaming": self.config.allow_streaming,
            "wakeword_threshold": self.config.wakeword_threshold,
            "wakeword_chunk_size": self.config.wakeword_chunk_size,
            "vad_frame_ms": self.config.vad_frame_ms,
            "vad_silence_threshold": self.config.vad_silence_threshold,
            "vad_silence_frames": self.config.vad_silence_frames,
            "tts_chunk_chars": self.config.tts_chunk_chars,
            "warnings": warnings,
        }

    def register_metric(
        self,
        *,
        session_id: str,
        stage: str,
        duration_ms: float,
        status: str = "ok",
        detail: str = "",
        meta: Dict[str, Any] | None = None,
    ) -> Dict[str, Any]:
        sid = str(session_id or "").strip()
        if not sid:
            sid = "unknown"
        item = {
            "session_id": sid,
            "stage": str(stage or "unknown"),
            "duration_ms": max(0.0, float(duration_ms or 0.0)),
            "status": str(status or "ok"),
            "detail": str(detail or ""),
            "meta": dict(meta or {}),
            "recorded_at": datetime.now(timezone.utc).isoformat(),
        }
        with self._lock:
            current = self._debug_by_session.setdefault(sid, [])
            current.append(item)
            # Keep recent entries bounded.
            if len(current) > 500:
                del current[: len(current) - 500]
        return {"ok": True, "record": item}

    def get_debug(self, *, session_id: str, limit: int = 200) -> Dict[str, Any]:
        sid = str(session_id or "").strip()
        max_items = max(1, min(int(limit), 500))
        with self._lock:
            items = list(self._debug_by_session.get(sid, []))
            cancellation = dict(self._cancellations.get(sid, {}))
        recent = items[-max_items:]
        by_stage: Dict[str, Dict[str, Any]] = {}
        for entry in recent:
            stage = str(entry.get("stage") or "unknown")
            agg = by_stage.setdefault(stage, {"count": 0, "total_ms": 0.0, "max_ms": 0.0})
            duration = float(entry.get("duration_ms") or 0.0)
            agg["count"] += 1
            agg["total_ms"] += duration
            if duration > agg["max_ms"]:
                agg["max_ms"] = duration
        for stage, agg in by_stage.items():
            count = max(1, int(agg["count"]))
            agg["avg_ms"] = round(float(agg["total_ms"]) / count, 2)
            agg["total_ms"] = round(float(agg["total_ms"]), 2)
            agg["max_ms"] = round(float(agg["max_ms"]), 2)
            by_stage[stage] = agg
        return {
            "ok": True,
            "session_id": sid,
            "count": len(recent),
            "cancelled": bool(cancellation.get("cancelled", False)),
            "cancellation": cancellation or None,
            "summary_by_stage": by_stage,
            "items": recent,
        }

    def cancel(self, *, session_id: str, reason: str = "") -> Dict[str, Any]:
        sid = str(session_id or "").strip()
        if not sid:
            return {"ok": False, "error": "session_id é obrigatório"}
        payload = {
            "cancelled": True,
            "reason": str(reason or "").strip() or "voice_cancel_requested",
            "cancelled_at": datetime.now(timezone.utc).isoformat(),
        }
        with self._lock:
            self._cancellations[sid] = payload
        self.register_metric(
            session_id=sid,
            stage="voice.cancel",
            duration_ms=0.0,
            status="cancelled",
            detail=payload["reason"],
        )
        return {"ok": True, "session_id": sid, **payload}

    def is_cancelled(self, *, session_id: str) -> bool:
        sid = str(session_id or "").strip()
        if not sid:
            return False
        with self._lock:
            payload = self._cancellations.get(sid, {})
        return bool(payload.get("cancelled", False))

    def calibrate_wakeword(
        self,
        *,
        session_id: str,
        attempts: List[Dict[str, Any]],
        threshold: float | None = None,
        chunk_size: int | None = None,
    ) -> Dict[str, Any]:
        threshold_used = _as_float(
            threshold if threshold is not None else self.config.wakeword_threshold,
            default=self.config.wakeword_threshold,
            minimum=0.0,
            maximum=1.0,
        )
        chunk_used = _as_int(
            chunk_size if chunk_size is not None else self.config.wakeword_chunk_size,
            default=self.config.wakeword_chunk_size,
            minimum=128,
        )
        rows = attempts if isinstance(attempts, list) else []
        tp = fp = tn = fn = 0
        latencies: List[float] = []
        for raw in rows:
            if not isinstance(raw, dict):
                continue
            expected = bool(raw.get("expected", False))
            detected = bool(raw.get("detected", False))
            if expected and detected:
                tp += 1
            elif expected and not detected:
                fn += 1
            elif (not expected) and detected:
                fp += 1
            else:
                tn += 1
            try:
                if raw.get("latency_ms") is not None:
                    latencies.append(float(raw.get("latency_ms")))
            except Exception:
                pass
        total = max(1, tp + tn + fp + fn)
        recall = tp / max(1, tp + fn)
        precision = tp / max(1, tp + fp)
        false_positive_rate = fp / max(1, fp + tn)
        accuracy = (tp + tn) / total
        avg_latency = round(sum(latencies) / len(latencies), 2) if latencies else None
        ok = recall >= 0.95 and false_positive_rate <= 0.10
        recommendation = {
            "threshold": threshold_used,
            "chunk_size": chunk_used,
            "change_hint": "keep",
        }
        if not ok:
            if recall < 0.95:
                recommendation["threshold"] = round(max(0.05, threshold_used - 0.05), 3)
                recommendation["change_hint"] = "decrease_threshold"
            elif false_positive_rate > 0.10:
                recommendation["threshold"] = round(min(0.95, threshold_used + 0.05), 3)
                recommendation["change_hint"] = "increase_threshold"
        out = {
            "ok": True,
            "session_id": str(session_id or "").strip() or None,
            "quality_ok": ok,
            "metrics": {
                "total_attempts": tp + tn + fp + fn,
                "true_positive": tp,
                "false_positive": fp,
                "true_negative": tn,
                "false_negative": fn,
                "recall": round(recall, 4),
                "precision": round(precision, 4),
                "false_positive_rate": round(false_positive_rate, 4),
                "accuracy": round(accuracy, 4),
                "avg_latency_ms": avg_latency,
            },
            "used": {"threshold": threshold_used, "chunk_size": chunk_used},
            "recommended": recommendation,
            "target": {"min_recall": 0.95, "max_false_positive_rate": 0.10},
        }
        if session_id:
            self.register_metric(
                session_id=str(session_id),
                stage="voice.wakeword.calibration",
                duration_ms=0.0,
                status="ok" if ok else "warning",
                detail=f"recall={out['metrics']['recall']} fpr={out['metrics']['false_positive_rate']}",
                meta={"attempts": out["metrics"]["total_attempts"]},
            )
        return out

    def evaluate_vad(
        self,
        *,
        session_id: str,
        levels: List[float],
        frame_ms: int | None = None,
        silence_threshold: float | None = None,
        silence_frames: int | None = None,
    ) -> Dict[str, Any]:
        values: List[float] = []
        if isinstance(levels, list):
            for item in levels:
                try:
                    values.append(float(item))
                except Exception:
                    continue
        frame = _as_int(frame_ms if frame_ms is not None else self.config.vad_frame_ms, self.config.vad_frame_ms, minimum=10)
        threshold = _as_float(
            silence_threshold if silence_threshold is not None else self.config.vad_silence_threshold,
            self.config.vad_silence_threshold,
            minimum=0.0,
            maximum=1.0,
        )
        silence_n = _as_int(
            silence_frames if silence_frames is not None else self.config.vad_silence_frames,
            self.config.vad_silence_frames,
            minimum=1,
        )
        speech_frames = 0
        trailing_silence = 0
        segments = 0
        in_speech = False
        for value in values:
            if value >= threshold:
                speech_frames += 1
                trailing_silence = 0
                if not in_speech:
                    segments += 1
                    in_speech = True
            else:
                trailing_silence += 1
                if in_speech and trailing_silence >= silence_n:
                    in_speech = False
        should_stop = speech_frames > 0 and trailing_silence >= silence_n
        out = {
            "ok": True,
            "session_id": str(session_id or "").strip() or None,
            "frame_ms": frame,
            "silence_threshold": threshold,
            "silence_frames": silence_n,
            "speech_frames": speech_frames,
            "segments_detected": segments,
            "trailing_silence_frames": trailing_silence,
            "should_stop": should_stop,
            "estimated_speech_ms": speech_frames * frame,
            "estimated_trailing_silence_ms": trailing_silence * frame,
        }
        if session_id:
            self.register_metric(
                session_id=str(session_id),
                stage="voice.vad.evaluate",
                duration_ms=0.0,
                status="ok",
                detail=f"segments={segments} should_stop={should_stop}",
                meta={"speech_frames": speech_frames, "silence_frames": trailing_silence},
            )
        return out

    def tts_incremental(
        self,
        *,
        session_id: str,
        text: str,
        max_chunk_chars: int | None = None,
    ) -> Dict[str, Any]:
        if self.is_cancelled(session_id=session_id):
            return {
                "ok": True,
                "session_id": str(session_id or "").strip() or None,
                "status": "cancelled",
                "chunks": [],
            }
        raw = str(text or "").strip()
        if not raw:
            return {
                "ok": False,
                "error": "text é obrigatório",
            }
        size = _as_int(max_chunk_chars if max_chunk_chars is not None else self.config.tts_chunk_chars, self.config.tts_chunk_chars, minimum=20)
        words = raw.split()
        chunks: List[str] = []
        current = ""
        for word in words:
            candidate = f"{current} {word}".strip()
            if len(candidate) <= size:
                current = candidate
                continue
            if current:
                chunks.append(current)
            current = word
        if current:
            chunks.append(current)
        if not chunks:
            chunks = [raw]
        out = {
            "ok": True,
            "session_id": str(session_id or "").strip() or None,
            "status": "ready",
            "chunk_chars": size,
            "chunks_count": len(chunks),
            "chunks": [{"index": idx, "text": value} for idx, value in enumerate(chunks, start=1)],
        }
        if session_id:
            self.register_metric(
                session_id=str(session_id),
                stage="voice.tts.incremental",
                duration_ms=0.0,
                status="ok",
                detail=f"chunks={len(chunks)}",
                meta={"chunk_chars": size},
            )
        return out


def build_voice_gateway_from_env(env: Mapping[str, Any]) -> VoiceGateway:
    config = VoiceGatewayConfig(
        enabled=_as_bool(env.get("VOICE_ENABLED"), default=False),
        provider=_as_provider(env.get("VOICE_PROVIDER"), default="local"),
        wakeword_provider=_as_provider(env.get("VOICE_WAKEWORD_PROVIDER"), default="local"),
        stt_provider=_as_provider(env.get("VOICE_STT_PROVIDER"), default="local"),
        tts_provider=_as_provider(env.get("VOICE_TTS_PROVIDER"), default="local"),
        allow_streaming=_as_bool(env.get("VOICE_ALLOW_STREAMING"), default=True),
        wakeword_threshold=_as_float(env.get("VOICE_WAKEWORD_THRESHOLD"), default=0.55, minimum=0.0, maximum=1.0),
        wakeword_chunk_size=_as_int(env.get("VOICE_WAKEWORD_CHUNK_SIZE"), default=1024, minimum=128),
        vad_frame_ms=_as_int(env.get("VOICE_VAD_FRAME_MS"), default=30, minimum=10),
        vad_silence_threshold=_as_float(env.get("VOICE_VAD_SILENCE_THRESHOLD"), default=0.02, minimum=0.0, maximum=1.0),
        vad_silence_frames=_as_int(env.get("VOICE_VAD_SILENCE_FRAMES"), default=8, minimum=1),
        tts_chunk_chars=_as_int(env.get("VOICE_TTS_CHUNK_CHARS"), default=140, minimum=20),
    )
    return VoiceGateway(config=config)
