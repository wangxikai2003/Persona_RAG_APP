from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import httpx

from app.core.settings import settings
from app.models.realtime import AudioChunkPayload, RealtimeAck, TranscriptSegment
from app.services.llm_client import translate_to_zh
from app.services.local_faster_whisper_asr import transcribe_audio_chunk_payload


@dataclass
class SenseVoiceService:
    """ASR：`SENSEVOICE_HTTP_URL` 远程适配器 → 可选本地 `faster-whisper` → 占位 stub；译文走 LLM。"""

    def process_chunk(
        self,
        payload: AudioChunkPayload,
        *,
        session_llm_prefs: dict[str, str] | None = None,
    ) -> tuple[RealtimeAck, TranscriptSegment, dict[str, Any]]:
        session_llm_prefs = session_llm_prefs or {}
        api_key = (
            session_llm_prefs.get("api_key", "").strip()
            or getattr(settings, "deepinfra_api_key", "")
        ).strip()
        chat_url = (
            session_llm_prefs.get("chat_url", "").strip()
            or settings.deepinfra_chat_completions_url
        ).strip()
        chat_model = (
            session_llm_prefs.get("chat_model", "").strip() or settings.deepinfra_chat_model
        ).strip()

        if settings.sensevoice_http_url:
            remote = self._try_remote(payload)
            if remote is not None:
                ack, transcript, telemetry = remote
                translation, tr_meta = self._resolve_translation(
                    transcript,
                    api_key=api_key,
                    chat_url=chat_url,
                    chat_model=chat_model,
                )
                merged = transcript.model_copy(update={"translation": translation or None})
                telemetry = {**telemetry, "translation": tr_meta}
                telemetry["provider"] = telemetry.get("asr_provider", "sensevoice_remote")
                return ack, merged, telemetry

        local_out = transcribe_audio_chunk_payload(payload)
        if local_out is not None:
            text, asr_meta = local_out
            ack = RealtimeAck(
                session_id=payload.session_id,
                accepted_chunk_id=payload.chunk_id,
                server_offset_ms=payload.audio_offset_ms,
                queue_size=0,
            )
            transcript = TranscriptSegment(
                session_id=payload.session_id,
                segment_id=f"seg-{payload.chunk_id}",
                transcript=text.strip() if text else "",
                translation=None,
                speaker="SPEAKER_A",
                start_ms=max(payload.audio_offset_ms - 1200, 0),
                end_ms=payload.audio_offset_ms,
                confidence=None,
            )
            translation, tr_meta = self._resolve_translation(
                transcript,
                api_key=api_key,
                chat_url=chat_url,
                chat_model=chat_model,
            )
            transcript = transcript.model_copy(update={"translation": translation or None})
            telemetry = {
                **asr_meta,
                "remote_asr_enabled": bool(settings.sensevoice_http_url),
                "translation": tr_meta,
                "provider": asr_meta.get("asr_provider", "faster_whisper"),
                "fallback_reason": None if text.strip() else asr_meta.get("reason"),
            }
            return ack, transcript, telemetry

        ack = RealtimeAck(
            session_id=payload.session_id,
            accepted_chunk_id=payload.chunk_id,
            server_offset_ms=payload.audio_offset_ms,
            queue_size=0,
        )

        transcript = TranscriptSegment(
            session_id=payload.session_id,
            segment_id=f"seg-{payload.chunk_id}",
            transcript=(
                "[offline-asr] Configure SENSEVOICE_HTTP_URL for hosted ASR, or run backend/scripts/"
                'install_tab1_local_models.sh then set LOCAL_WHISPER_MODEL to the downloaded CT2 snapshot; '
                'install deps with `pip install -e ".[local-asr]"` (Python 3.10+) and FFmpeg for WebM/Opus.'
            ),
            translation=None,
            speaker="SPEAKER_A",
            start_ms=max(payload.audio_offset_ms - 1200, 0),
            end_ms=payload.audio_offset_ms,
            confidence=None,
        )
        telemetry: dict[str, Any] = {
            "asr_provider": "local_stub",
            "remote_asr_enabled": bool(settings.sensevoice_http_url),
            "local_whisper_configured": bool(getattr(settings, "local_whisper_model", "").strip()),
            "fallback_reason": (
                "remote_unavailable_or_failed"
                if settings.sensevoice_http_url
                else (
                    "local_whisper_not_ready"
                    if getattr(settings, "local_whisper_model", "").strip()
                    else "sensevoice_http_and_local_whisper_unconfigured"
                )
            ),
        }
        translation, tr_meta = self._resolve_translation(
            transcript,
            api_key=api_key,
            chat_url=chat_url,
            chat_model=chat_model,
        )
        transcript = transcript.model_copy(update={"translation": translation or None})
        telemetry["translation"] = tr_meta
        telemetry["provider"] = telemetry.get("asr_provider", "local_stub")
        return ack, transcript, telemetry

    def _resolve_translation(
        self,
        transcript: TranscriptSegment,
        *,
        api_key: str,
        chat_url: str,
        chat_model: str,
    ) -> tuple[str, dict[str, Any]]:
        existing = (transcript.translation or "").strip()
        if existing:
            return existing, {"provider": "upstream", "used_existing": True}
        text = transcript.transcript.strip()
        if not text or not api_key:
            return "", {
                "provider": "skipped",
                "reason": "missing_api_key_or_empty_transcript",
            }
        if not chat_url or not chat_model:
            return "", {
                "provider": "skipped",
                "reason": "missing_chat_url_or_model",
            }
        try:
            zh = translate_to_zh(
                url=chat_url,
                api_key=api_key,
                model=chat_model,
                source_text=text,
                timeout_seconds=25.0,
            )
            if zh.strip():
                return zh, {"provider": "llm", "model": chat_model}
            return "", {"provider": "failed", "reason": "empty_model_output"}
        except Exception as exc:  # noqa: BLE001
            return "", {
                "provider": "failed",
                "reason": str(exc).replace("\n", " ")[:220],
            }

    def _try_remote(
        self,
        payload: AudioChunkPayload,
    ) -> tuple[RealtimeAck, TranscriptSegment, dict[str, Any]] | None:
        try:
            req: dict[str, Any] = {
                "session_id": payload.session_id,
                "chunk_id": payload.chunk_id,
                "audio_base64": payload.audio_base64,
                "audio_offset_ms": payload.audio_offset_ms,
                "mime_type": payload.mime_type,
                "sample_rate": payload.sample_rate,
                "channels": payload.channels,
                "language_hint": payload.language_hint,
                "model": settings.sensevoice_model or None,
            }
            with httpx.Client(timeout=10.0) as client:
                response = client.post(settings.sensevoice_http_url, json=req)
                response.raise_for_status()
                data = response.json()

            ack = RealtimeAck.model_validate(data.get("ack", {}))
            segment = TranscriptSegment.model_validate(data.get("segment", {}))
            telemetry = {
                "asr_provider": "sensevoice_remote",
                "remote_asr_enabled": True,
                "fallback_reason": None,
            }
            return ack, segment, telemetry
        except Exception:
            return None
