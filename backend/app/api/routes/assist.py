from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request

from app.core.settings import settings
from app.models.base import RequestEnvelope, ResponseEnvelope
from app.services.llm_client import openai_compatible_chat_completion

router = APIRouter(tags=["assist"])


@router.post("/api/assist/chat")
async def assist_chat(request: Request, req: RequestEnvelope) -> ResponseEnvelope[dict]:
    if req.action != "assist_chat":
        return ResponseEnvelope.failure(
            request_id=req.request_id,
            code="VALIDATION_ERROR",
            message="Invalid assist action",
            detail={"expected_action": "assist_chat"},
        )

    payload = req.payload if isinstance(req.payload, dict) else {}
    messages_raw = payload.get("messages")
    if not isinstance(messages_raw, list) or not messages_raw:
        return ResponseEnvelope.failure(
            request_id=req.request_id,
            code="VALIDATION_ERROR",
            message="messages must be a non-empty array",
        )

    messages_out: list[dict[str, Any]] = []
    for index, item in enumerate(messages_raw):
        if not isinstance(item, dict):
            return ResponseEnvelope.failure(
                request_id=req.request_id,
                code="VALIDATION_ERROR",
                message="invalid message item",
                detail={"index": index},
            )
        role = item.get("role")
        content = item.get("content")
        if role not in ("system", "user", "assistant"):
            return ResponseEnvelope.failure(
                request_id=req.request_id,
                code="VALIDATION_ERROR",
                message="message.role must be system|user|assistant",
                detail={"index": index},
            )
        if not isinstance(content, str) or not content.strip():
            return ResponseEnvelope.failure(
                request_id=req.request_id,
                code="VALIDATION_ERROR",
                message="message.content must be non-empty string",
                detail={"index": index},
            )
        messages_out.append({"role": role, "content": content.strip()})

    api_key = request.headers.get("X-DeepInfra-Api-Key", "").strip() or settings.deepinfra_api_key
    chat_url = request.headers.get("X-Llm-Base-Url", "").strip() or settings.deepinfra_chat_completions_url
    chat_model = request.headers.get("X-Llm-Model", "").strip() or settings.deepinfra_chat_model

    if not api_key:
        return ResponseEnvelope.failure(
            request_id=req.request_id,
            code="LLM_AUTH_MISSING",
            message="DeepInfra API key missing; set X-DeepInfra-Api-Key header or DEEPINFRA_API_KEY env",
        )

    try:
        reply = openai_compatible_chat_completion(
            url=chat_url,
            api_key=api_key,
            model=chat_model,
            messages=messages_out,
            max_tokens=1024,
            temperature=0.4,
            timeout_seconds=90.0,
        )
    except Exception as exc:  # noqa: BLE001
        return ResponseEnvelope.failure(
            request_id=req.request_id,
            code="LLM_CALL_FAILED",
            message="Assistant model call failed",
            detail={"reason": str(exc).replace("\n", " ")[:500]},
        )

    return ResponseEnvelope.success(
        request_id=req.request_id,
        data={"reply": reply, "model": chat_model},
    )
