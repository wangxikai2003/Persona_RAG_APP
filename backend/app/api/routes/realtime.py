from __future__ import annotations

"""
Tab1 Realtime：`/ws/realtime/audio` 当前对接 `SenseVoiceService` 的分片解码 + 占位 `transcript.pending`
与定稿 `transcript.final`。若演进低延迟/高精度 ASR，可对照这些维护较活跃的开源路线：

- **FunASR / SenseVoice ONNX**：与现栈概念最接近，适于本地 ONNX 推理 batch 或分段流式包装。
- **Faster-Whisper**（CTranslate2）：离线或准实时 chunk，延迟与 WER 的权衡由模型尺寸与分段长度决定。
- **Sherpa-ONNX streaming**：端到端流式识别 + 端点可控，适合嵌入式/本地低延迟管线。
- **whisper.cpp** stream：CPU/C 侧整段或小窗流式转写。
- **Silero VAD**：语音活动检测常与上述 ASR 组合以切句、减静音上传。

一般而言：**流式 + 小段**尾延迟更低；**batch / 大模型整段重转**WER 更低，适合「录制结束后精修」。
"""

from fastapi import APIRouter, Request, WebSocket, WebSocketDisconnect
from pydantic import ValidationError

from app.api.deps import get_sensevoice_service
from app.models.base import RequestEnvelope, ResponseEnvelope
from app.models.realtime import AudioChunkPayload, EditorAnchorUpdate
from app.services.sensevoice_service import SenseVoiceService
from app.state.runtime import AppRuntimeState

router = APIRouter(tags=["realtime"])


@router.post("/api/realtime/session/create")
async def create_realtime_session(
    request: Request,
    req: RequestEnvelope,
) -> ResponseEnvelope[dict]:
    runtime: AppRuntimeState = request.app.state.runtime  # type: ignore[assignment]
    session_id = str(req.payload.get("meeting_id", "demo-meeting"))
    sample_rate = req.payload.get("sample_rate", 16000)

    prefs: dict[str, str] = {}
    if api_key := request.headers.get("X-DeepInfra-Api-Key", "").strip():
        prefs["api_key"] = api_key
    if url := request.headers.get("X-Llm-Base-Url", "").strip():
        prefs["chat_url"] = url
    if model := request.headers.get("X-Llm-Model", "").strip():
        prefs["chat_model"] = model

    if prefs:
        runtime.realtime_ai_prefs[session_id] = prefs
    else:
        runtime.realtime_ai_prefs.pop(session_id, None)

    return ResponseEnvelope.success(
        request_id=req.request_id,
        data={
            "session_id": session_id,
            "ws_url": "/ws/realtime/audio",
            "rtc_config": {
                "codec": "opus_webm",
                "frame_ms": 200,
                "sample_rate": sample_rate,
                "channels": 1,
                "mime_type": "audio/webm;codecs=opus",
                "transport": "websocket",
                "pcm16_notes": (
                    "Browser capture uses encoded WebM/Opus blobs; decoding to PCM16 for "
                    "ASR is backend responsibility when required."
                ),
            },
        },
    )


@router.websocket("/ws/realtime/audio")
async def realtime_audio_stream(websocket: WebSocket) -> None:
    sensevoice_service: SenseVoiceService = get_sensevoice_service()
    runtime: AppRuntimeState = websocket.app.state.runtime  # type: ignore[assignment]
    await websocket.accept()
    try:
        while True:
            incoming = await websocket.receive_json()
            try:
                if not isinstance(incoming, dict):
                    await websocket.send_json(
                        ResponseEnvelope.failure(
                            request_id="unknown",
                            code="BAD_ENVELOPE",
                            message="Realtime envelope must be a JSON object",
                        ).model_dump(by_alias=True)
                    )
                    continue

                if "request_id" not in incoming or "action" not in incoming:
                    await websocket.send_json(
                        ResponseEnvelope.failure(
                            request_id=str(incoming.get("request_id", "unknown")),
                            code="BAD_ENVELOPE",
                            message="Realtime envelope must contain request_id and action",
                        ).model_dump(by_alias=True)
                    )
                    continue

                req = RequestEnvelope.model_validate(incoming)

                if req.action == "ping":
                    await websocket.send_json(
                        ResponseEnvelope.success(
                            request_id=req.request_id,
                            data={"event": "pong"},
                        ).model_dump(by_alias=True)
                    )
                    continue

                if req.action == "audio_chunk":
                    payload = AudioChunkPayload.model_validate(req.payload)
                    session_prefs = runtime.realtime_ai_prefs.get(payload.session_id)
                    # 先推「识别中」占位，便于 Tab1 左侧立刻有实时反馈（ASR 仍在处理）
                    await websocket.send_json(
                        ResponseEnvelope.success(
                            request_id=req.request_id,
                            data={
                                "event": "transcript.pending",
                                "audio_offset_ms": payload.audio_offset_ms,
                                "chunk_id": payload.chunk_id,
                            },
                        ).model_dump(by_alias=True)
                    )
                    ack, transcript, telemetry = sensevoice_service.process_chunk(
                        payload,
                        session_llm_prefs=session_prefs,
                    )
                    telemetry = {**telemetry, "audio_encoding": payload.audio_encoding}
                    await websocket.send_json(
                        ResponseEnvelope.success(
                            request_id=req.request_id,
                            data={
                                "event": "transcript.final",
                                "ack": ack.model_dump(by_alias=True),
                                "segment": transcript.model_dump(by_alias=True),
                                "telemetry": telemetry,
                            },
                        ).model_dump(by_alias=True)
                    )
                    continue

                if req.action == "note_anchor_upsert":
                    anchor = EditorAnchorUpdate.model_validate(req.payload)
                    await websocket.send_json(
                        ResponseEnvelope.success(
                            request_id=req.request_id,
                            data={
                                "event": "note.anchor.accepted",
                                "session_id": anchor.session_id,
                                "document_id": anchor.document_id,
                                "audio_offset_ms": anchor.audio_offset_ms,
                                "anchor_id": anchor.anchor_id,
                                "note_text": anchor.note_text,
                                "source": anchor.source,
                            },
                        ).model_dump(by_alias=True)
                    )
                    continue

                await websocket.send_json(
                    ResponseEnvelope.failure(
                        request_id=req.request_id,
                        code="UNSUPPORTED_ACTION",
                        message=f"Unsupported realtime action: {req.action}",
                    ).model_dump(by_alias=True)
                )
            except ValidationError as exc:
                await websocket.send_json(
                    ResponseEnvelope.failure(
                        request_id=str(incoming.get("request_id", "unknown"))
                        if isinstance(incoming, dict)
                        else "unknown",
                        code="VALIDATION_ERROR",
                        message="Invalid realtime payload",
                        detail={"errors": exc.errors()},
                    ).model_dump(by_alias=True)
                )
    except WebSocketDisconnect:
        return
