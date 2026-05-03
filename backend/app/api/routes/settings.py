from __future__ import annotations

from fastapi import APIRouter, Query

from app.core.settings import settings
from app.models.base import ResponseEnvelope

router = APIRouter(tags=["settings"])


@router.get("/api/settings/interfaces")
async def get_api_interface_settings(
    request_id: str = Query(default="settings-interfaces"),
) -> ResponseEnvelope[dict]:
    return ResponseEnvelope.success(
        request_id=request_id,
        data={
            "provider": "DeepInfra",
            "api_key_configured": bool(settings.deepinfra_api_key),
            "sensevoice_http_configured": bool(settings.sensevoice_http_url.strip()),
            "docling_http_configured": bool(settings.docling_parse_url.strip()),
            "local_whisper_configured": bool(settings.local_whisper_model.strip()),
            "recommended": {
                "main_llm": {
                    "base_url": "https://api.deepinfra.com/v1/openai/chat/completions",
                    "model_name": "Qwen/Qwen3-Max",
                },
                "translation_and_assist": {
                    "base_url": settings.deepinfra_chat_completions_url,
                    "model_name": settings.deepinfra_chat_model,
                    "note": "Realtime translation + /api/assist/chat use this OpenAI-compatible endpoint.",
                },
                "embedding": {
                    "base_url": settings.deepinfra_embedding_base_url,
                    "model_name": settings.deepinfra_embedding_model,
                    "fallback_model_name": settings.deepinfra_embedding_fallback_model,
                },
                "rerank": {
                    "base_url": "https://api.deepinfra.com/v1/inference/Qwen/Qwen3-Reranker-4B",
                    "model_name": "Qwen/Qwen3-Reranker-4B",
                },
                "ocr": {
                    "base_url": "https://api.deepinfra.com/v1/openai/chat/completions",
                    "model_name": "allenai/olmOCR-2-7B-1025",
                },
                "docling": {
                    "remote_parse_url": settings.docling_parse_url or None,
                    "note": "Set DOCLING_PARSE_URL to enable remote Docling blocks; otherwise mock topology is returned.",
                },
                "sensevoice": {
                    "remote_http_url": settings.sensevoice_http_url or None,
                    "note": "Set SENSEVOICE_HTTP_URL for remote SenseVoice-compatible ASR HTTP.",
                },
                "local_faster_whisper": {
                    "pip_extra": "local-asr",
                    "env_variables": {
                        "LOCAL_WHISPER_MODEL": settings.local_whisper_model or "tiny",
                        "LOCAL_WHISPER_DEVICE": settings.local_whisper_device,
                        "LOCAL_WHISPER_COMPUTE_TYPE": settings.local_whisper_compute_type,
                    },
                    "note": (
                        "Open-source Whisper via faster-whisper (no SenseVoice HTTP required). "
                        "Install GPU ctranslate2 when using CUDA. System ffmpeg recommended for decoding WebM from the mic."
                    ),
                },
            },
        },
    )

