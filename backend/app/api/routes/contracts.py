from __future__ import annotations

import json
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Query, Request

from app.core.contract_manifest import (
    build_contract_manifest,
    manifest_sidecar_path,
    openapi_canonical_json,
)
from app.core.settings import settings
from app.models.base import ResponseEnvelope

router = APIRouter(tags=["contracts"])


@router.get("/api/contracts/openapi")
async def get_openapi_contract(
    request: Request,
    request_id: str = Query(default="contracts-openapi"),
) -> ResponseEnvelope[dict]:
    schema = request.app.openapi()
    manifest = build_contract_manifest(schema, settings.contract_version)
    return ResponseEnvelope.success(
        request_id=request_id,
        data={"openapi": schema, "manifest": manifest},
    )


@router.post("/api/contracts/openapi/export")
async def export_openapi_contract(
    request: Request,
    request_id: str = Query(default="contracts-openapi-export"),
    output_path: Optional[str] = Query(default=None),
) -> ResponseEnvelope[dict]:
    schema = request.app.openapi()
    manifest = build_contract_manifest(schema, settings.contract_version)
    target_path = Path(output_path or settings.contracts_snapshot_path)
    target_path.parent.mkdir(parents=True, exist_ok=True)
    content = openapi_canonical_json(schema)
    target_path.write_text(content, encoding="utf-8")
    manifest_path = manifest_sidecar_path(target_path)
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=True, indent=2),
        encoding="utf-8",
    )
    return ResponseEnvelope.success(
        request_id=request_id,
        data={
            "path": str(target_path),
            "manifest_path": str(manifest_path),
            "sha256": manifest["openapi_sha256"],
            "bytes": len(content.encode("utf-8")),
            "manifest": manifest,
        },
    )
