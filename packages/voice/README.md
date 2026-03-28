# packages/voice

Wrappers e configurações de voz (wakeword, STT, TTS).

Gateway mínimo funcional entregue na Fase 8:

- `gateway.py`: `VoiceGateway` + `VoiceGatewayConfig`
- health/config derivada de env (`build_voice_gateway_from_env`)
- validação leve de providers suportados

Extensões da Fase 9:

- calibração de wakeword (`calibrate_wakeword`)
- avaliação de VAD/silêncio (`evaluate_vad`)
- chunking incremental de TTS (`tts_incremental`)
- cancelamento de sessão por voz (`cancel` / `is_cancelled`)
- métricas de debug por sessão (`register_metric` / `get_debug`)

Variáveis de ambiente suportadas:

- `VOICE_ENABLED` (`true|false`)
- `VOICE_PROVIDER` (`local|mock|openai|azure|google|offline`)
- `VOICE_WAKEWORD_PROVIDER`
- `VOICE_STT_PROVIDER`
- `VOICE_TTS_PROVIDER`
- `VOICE_ALLOW_STREAMING` (`true|false`)
- `VOICE_WAKEWORD_THRESHOLD` (0..1)
- `VOICE_WAKEWORD_CHUNK_SIZE` (int)
- `VOICE_VAD_FRAME_MS` (int)
- `VOICE_VAD_SILENCE_THRESHOLD` (0..1)
- `VOICE_VAD_SILENCE_FRAMES` (int)
- `VOICE_TTS_CHUNK_CHARS` (int)
