from __future__ import annotations

import httpx

from app.core.settings import settings
from app.models.maidx import DoclingBlock, ExtractPayload


class DoclingService:
    """Docling adapter with predictable fallback output."""

    def parse(self, payload: ExtractPayload) -> tuple[list[DoclingBlock], dict[str, str | bool | None]]:
        if settings.docling_parse_url:
            remote_blocks = self._try_remote(payload)
            if remote_blocks is not None:
                return remote_blocks

        blocks: list[DoclingBlock] = []
        for index, field in enumerate(payload.schema_fields, start=1):
            blocks.append(
                DoclingBlock(
                    block_id=f"blk-{index}",
                    page_number=1,
                    block_type="schema_placeholder",
                    text="",
                    bbox=[10.0 * index, 20.0, 100.0, 30.0],
                    meta={
                        "schema_field": field.name,
                        "local_fallback": True,
                        "hint": "configure_docling_parse_url_for_layout_blocks",
                    },
                )
            )
        telemetry = {
            "provider": "mock",
            "remote_enabled": bool(settings.docling_parse_url),
            "fallback_reason": "remote_unavailable_or_failed" if settings.docling_parse_url else "remote_not_configured",
        }
        return blocks, telemetry

    def _try_remote(
        self,
        payload: ExtractPayload,
    ) -> tuple[list[DoclingBlock], dict[str, str | bool | None]] | None:
        try:
            req = {
                "file_name": payload.file_name,
                "schema": [item.model_dump() for item in payload.schema_fields],
                "options": payload.options.model_dump(),
            }
            with httpx.Client(timeout=15.0) as client:
                response = client.post(settings.docling_parse_url, json=req)
                response.raise_for_status()
                data = response.json()

            raw_blocks = data.get("docling_blocks", [])
            telemetry = {
                "provider": "docling_remote",
                "remote_enabled": True,
                "fallback_reason": None,
            }
            return [DoclingBlock.model_validate(item) for item in raw_blocks], telemetry
        except Exception:
            return None
