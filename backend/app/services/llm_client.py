from __future__ import annotations

from typing import Any

import httpx


def openai_compatible_chat_completion(
    *,
    url: str,
    api_key: str,
    model: str,
    messages: list[dict[str, Any]],
    max_tokens: int = 512,
    temperature: float = 0.35,
    timeout_seconds: float = 60.0,
) -> str:
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {api_key}",
    }
    payload: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "max_tokens": max_tokens,
        "temperature": temperature,
    }
    with httpx.Client(timeout=timeout_seconds) as client:
        response = client.post(url, headers=headers, json=payload)
        response.raise_for_status()
        data = response.json()
    choices = data.get("choices")
    if not choices or not isinstance(choices, list):
        raise ValueError("LLM_RESPONSE_MISSING_CHOICES")
    message = choices[0].get("message") if isinstance(choices[0], dict) else None
    content = message.get("content") if isinstance(message, dict) else None
    if not isinstance(content, str):
        raise ValueError("LLM_RESPONSE_MISSING_CONTENT")
    return content.strip()


def translate_to_zh(
    *,
    url: str,
    api_key: str,
    model: str,
    source_text: str,
    timeout_seconds: float = 25.0,
) -> str:
    text = source_text.strip()
    if not text:
        return ""
    messages = [
        {
            "role": "system",
            "content": (
                "You are a professional conference interpreter. "
                "Translate the following speech transcript into natural Simplified Chinese. "
                "Preserve proper nouns, numbers, and product names where appropriate. "
                "Output only the Chinese translation — no quotes, prefixes, or commentary."
            ),
        },
        {"role": "user", "content": text},
    ]
    return openai_compatible_chat_completion(
        url=url,
        api_key=api_key,
        model=model,
        messages=messages,
        max_tokens=512,
        temperature=0.2,
        timeout_seconds=timeout_seconds,
    )
