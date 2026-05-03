from __future__ import annotations

import json
import mimetypes
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, Query, Request, UploadFile
from pydantic import ValidationError

from app.api.deps import (
    get_db_registry_service,
    get_document_file_store,
    get_extraction_service,
    get_runtime_state,
)
from app.core.settings import settings
from app.models.base import RequestEnvelope, ResponseEnvelope
from app.models.maidx import ExtractPayload, ExtractResult, SchemaField
from app.services.db_registry_service import DatabaseRegistryService
from app.services.document_file_store import DocumentFileStore
from app.services.extraction_service import ExtractionService
from app.services.excel_sqlite_service import sqlite_db_path
from app.services.llm_client import openai_compatible_chat_completion
from app.services.maidx_query_modes import (
    MAIDX_PRIMARY_MODES,
    compound_mode,
    is_database_catalog_empty,
    maidx_temperature_for_primary,
    normalize_optional_parser_profile,
    parse_chunk_hints,
    parse_maidx_rag_payload,
    retrieval_focus_api,
    run_rag_mode_answer,
    run_sql_select,
    validate_select_sql,
)
from app.services.sqlite_schema_prompt import get_db_prompt_excerpt
from app.state.runtime import AppRuntimeState

router = APIRouter(tags=["maidx"])


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


@router.post("/api/maidx/extract")
async def extract_data(
    req: RequestEnvelope,
    extraction_service: ExtractionService = Depends(get_extraction_service),
    runtime: AppRuntimeState = Depends(get_runtime_state),
    db_registry: DatabaseRegistryService = Depends(get_db_registry_service),
    document_store: DocumentFileStore = Depends(get_document_file_store),
) -> ResponseEnvelope[dict]:
    if req.action != "extract":
        return ResponseEnvelope.failure(
            request_id=req.request_id,
            code="VALIDATION_ERROR",
            message="Invalid maidx action",
            detail={"expected_action": "extract"},
        )

    try:
        payload = ExtractPayload.model_validate(req.payload)
    except ValidationError as exc:
        return ResponseEnvelope.failure(
            request_id=req.request_id,
            code="VALIDATION_ERROR",
            message="Invalid extract payload",
            detail={"errors": exc.errors()},
        )

    if not payload.schema_fields:
        return ResponseEnvelope.failure(
            request_id=req.request_id,
            code="VALIDATION_ERROR",
            message="schema must contain at least one field",
        )

    return await _run_extract(
        job_id=req.request_id,
        request_id=req.request_id,
        payload=payload,
        extraction_service=extraction_service,
        runtime=runtime,
        db_registry=db_registry,
        document_store=document_store,
        upload_body=None,
        upload_mime="",
    )


@router.post("/api/maidx/extract/upload")
async def extract_data_upload(
    request_id: str = Form(default="upload-request"),
    schema_payload: str = Form(..., alias="schema_json"),
    database_id: Optional[str] = Form(default=None),
    file: UploadFile = File(...),
    extraction_service: ExtractionService = Depends(get_extraction_service),
    runtime: AppRuntimeState = Depends(get_runtime_state),
    db_registry: DatabaseRegistryService = Depends(get_db_registry_service),
    document_store: DocumentFileStore = Depends(get_document_file_store),
) -> ResponseEnvelope[dict]:
    upload_bytes = await file.read()
    try:
        raw_schema = json.loads(schema_payload)
        schema_fields = [SchemaField.model_validate(item) for item in raw_schema]
    except Exception as exc:
        return ResponseEnvelope.failure(
            request_id=request_id,
            code="VALIDATION_ERROR",
            message="Invalid schema_json payload",
            detail={"reason": str(exc)},
        )

    normalized_db_id = database_id.strip() if database_id and database_id.strip() else None
    payload_body: dict = {
        "file_name": file.filename or "uploaded.pdf",
        "schema": [item.model_dump() for item in schema_fields],
    }
    if normalized_db_id:
        payload_body["database_id"] = normalized_db_id

    payload = ExtractPayload.model_validate(payload_body)
    if not payload.schema_fields:
        return ResponseEnvelope.failure(
            request_id=request_id,
            code="VALIDATION_ERROR",
            message="schema must contain at least one field",
        )
    guessed_mime = (file.content_type or "").strip() or (
        mimetypes.guess_type(payload.file_name)[0] or ""
    )
    return await _run_extract(
        job_id=request_id,
        request_id=request_id,
        payload=payload,
        extraction_service=extraction_service,
        runtime=runtime,
        db_registry=db_registry,
        document_store=document_store,
        upload_body=upload_bytes,
        upload_mime=guessed_mime,
    )


@router.get("/api/maidx/jobs")
async def list_extract_jobs(
    request_id: str = "maidx-jobs-list",
    database_id: Optional[str] = None,
    runtime: AppRuntimeState = Depends(get_runtime_state),
) -> ResponseEnvelope[dict]:
    jobs = list(runtime.extraction_jobs.values())
    scope = (database_id or "").strip()
    if scope:
        jobs = [j for j in jobs if j.get("database_id") == scope]
    jobs = sorted(
        jobs,
        key=lambda x: x.get("updated_at", ""),
        reverse=True,
    )
    return ResponseEnvelope.success(
        request_id=request_id,
        data={"jobs": jobs},
    )


@router.get("/api/maidx/sqlite-schema-prompt")
async def maidx_sqlite_schema_prompt_excerpt(
    database_id: str = Query(..., min_length=1),
    max_chars: int = Query(default=12000, ge=2000, le=500_000),
    request_id: str = Query(default="maidx-sqlite-schema-prompt"),
    db_registry: DatabaseRegistryService = Depends(get_db_registry_service),
) -> ResponseEnvelope[dict]:
    """SQLite 库结构节选（对齐 Kai `get_db_prompt`，供 Web 只读预览）。"""
    if db_registry.get_database(database_id) is None:
        return ResponseEnvelope.failure(
            request_id=request_id,
            code="DB_NOT_FOUND",
            message="Database not found",
            detail={"database_id": database_id},
        )
    path = sqlite_db_path(database_id)
    text, truncated = get_db_prompt_excerpt(path, max_chars=max_chars)
    sqlite_ready = path.is_file()
    return ResponseEnvelope.success(
        request_id=request_id,
        data={
            "prompt_excerpt": text,
            "truncated": truncated,
            "sqlite_ready": sqlite_ready,
            "max_chars": max_chars,
        },
    )


@router.get("/api/maidx/jobs/{job_id}")
async def get_extract_job(
    job_id: str,
    request_id: str = "maidx-job-get",
    database_id: Optional[str] = Query(default=None),
    runtime: AppRuntimeState = Depends(get_runtime_state),
) -> ResponseEnvelope[dict]:
    job = runtime.extraction_jobs.get(job_id)
    if not job:
        return ResponseEnvelope.failure(
            request_id=request_id,
            code="JOB_NOT_FOUND",
            message=f"Extraction job not found: {job_id}",
        )
    scope = (database_id or "").strip()
    if scope:
        j_db = job.get("database_id")
        if j_db != scope:
            return ResponseEnvelope.failure(
                request_id=request_id,
                code="JOB_NOT_FOUND",
                message=f"Extraction job not found: {job_id}",
            )
    return ResponseEnvelope.success(
        request_id=request_id,
        data={"job": job},
    )


async def _run_extract(
    job_id: str,
    request_id: str,
    payload: ExtractPayload,
    extraction_service: ExtractionService,
    runtime: AppRuntimeState,
    db_registry: DatabaseRegistryService,
    document_store: DocumentFileStore | None,
    upload_body: bytes | None,
    upload_mime: str,
) -> ResponseEnvelope[dict]:
    runtime.extraction_jobs[job_id] = {
        "job_id": job_id,
        "request_id": request_id,
        "status": "running",
        "file_name": payload.file_name,
        "database_id": payload.database_id,
        "started_at": _now_iso(),
        "updated_at": _now_iso(),
        "error": None,
    }
    try:
        if payload.database_id and db_registry.get_database(payload.database_id) is None:
            runtime.extraction_jobs[job_id].update(
                {
                    "status": "failed",
                    "updated_at": _now_iso(),
                    "error": {"reason": "target database not found"},
                }
            )
            return ResponseEnvelope.failure(
                request_id=request_id,
                code="DB_NOT_FOUND",
                message="Target database not found",
                detail={"database_id": payload.database_id},
            )

        if payload.database_id:
            meta = db_registry.get_database(payload.database_id)
            if meta is not None:
                ppm = (meta.pdf_parse_mode or "").strip().lower()
                if ppm in ("advanced", "deep", "deep_ocr", "heavy"):
                    ocrm = "deep"
                elif ppm in ("simple", "plain", "light"):
                    ocrm = "simple"
                else:
                    ocrm = payload.options.ocr_mode
                tuned = payload.options.model_copy(
                    update={
                        "chunk_size": meta.chunk_size,
                        "chunk_overlap": meta.chunk_overlap,
                        "ocr_mode": ocrm,
                    },
                )
                payload = payload.model_copy(update={"options": tuned})

        if (
            payload.database_id
            and upload_body is not None
            and document_store is not None
            and upload_body
        ):
            guessed = (upload_mime or "").split(";")[0].strip() or (
                mimetypes.guess_type(payload.file_name)[0] or "application/octet-stream"
            )
            db_registry.persist_uploaded_document(
                document_store,
                payload.database_id,
                payload.file_name,
                upload_body,
                guessed,
            )

        resolved_body: bytes | None = upload_body if upload_body else None
        resolved_mime = (upload_mime or "").split(";")[0].strip()
        if resolved_body is None and payload.database_id and document_store is not None:
            stored, sm = db_registry.read_stored_document_body(
                document_store,
                payload.database_id,
                payload.file_name,
            )
            if stored:
                resolved_body = stored
            if sm:
                resolved_mime = sm
        if not resolved_mime:
            resolved_mime = (mimetypes.guess_type(payload.file_name)[0] or "").strip()

        result, validated_rows, extraction_telemetry = extraction_service.extract(
            payload,
            file_bytes=resolved_body,
            mime_hint=resolved_mime,
        )
        runtime.vector_store.add_extracted_pages(result.extracted_pages)

        runtime.extraction_jobs[job_id].update(
            {
                "status": "succeeded",
                "updated_at": _now_iso(),
                "telemetry": extraction_telemetry,
                "result": {
                    "rows": len(result.rows),
                    "json_records": len(result.json_records),
                    "warnings": len(result.warnings),
                },
            }
        )

        if payload.database_id:
            db_registry.record_extract_result(
                database_id=payload.database_id,
                file_name=payload.file_name,
                page_count=len(result.extracted_pages),
                row_count=len(validated_rows),
            )

        return ResponseEnvelope.success(
            request_id=request_id,
            data={
                **result.model_dump(by_alias=True),
                "job_id": job_id,
                "job_status": runtime.extraction_jobs[job_id]["status"],
                "job_status_url": f"/api/maidx/jobs/{job_id}",
                "telemetry": extraction_telemetry,
            },
        )
    except Exception as exc:
        runtime.extraction_jobs[job_id].update(
            {
                "status": "failed",
                "updated_at": _now_iso(),
                "error": {"reason": str(exc)},
            }
        )
        return ResponseEnvelope.failure(
            request_id=request_id,
            code="EXTRACT_FAILED",
            message="Extraction pipeline failed",
            detail={"reason": str(exc)},
        )


def _chunk_citation_row(ch: dict) -> dict:
    meta = ch.get("metadata") if isinstance(ch.get("metadata"), dict) else {}
    src = meta.get("source_file") if isinstance(meta, dict) else None
    page = meta.get("page_number") or meta.get("page")
    preview = str(ch.get("content") or "")[:320]
    return {
        "chunk_id": str(ch.get("chunk_id") or ""),
        "source_file": str(src or "").strip(),
        "page": page,
        "relevance": ch.get("relevance"),
        "preview": preview,
    }


@router.post("/api/maidx/rag-query")
async def maidx_rag_query(
    request: Request,
    req: RequestEnvelope,
    runtime: AppRuntimeState = Depends(get_runtime_state),
    db_registry: DatabaseRegistryService = Depends(get_db_registry_service),
) -> ResponseEnvelope[dict]:
    """MAIDX RAG：三档工作模式 × `retrieval_focus`；向量检索 + 主 LLM；结构化侧配合仅 SELECT SQL。"""
    if req.action != "maidx_rag_query":
        return ResponseEnvelope.failure(
            request_id=req.request_id,
            code="VALIDATION_ERROR",
            message="Invalid maidx action",
            detail={"expected_action": "maidx_rag_query"},
        )
    payload = req.payload if isinstance(req.payload, dict) else {}
    q = str(payload.get("query", "")).strip()
    if not q:
        return ResponseEnvelope.failure(
            request_id=req.request_id,
            code="VALIDATION_ERROR",
            message="payload.query is required",
        )
    parsed = parse_maidx_rag_payload(payload)
    if not parsed:
        modes_csv = "|".join(MAIDX_PRIMARY_MODES)
        return ResponseEnvelope.failure(
            request_id=req.request_id,
            code="VALIDATION_ERROR",
            message=(
                f"payload.mode / retrieval_focus 无效；mode 须为三种之一（{modes_csv}），"
                "或历史九合一 quick_query_* / precise_query_* / report_*；"
                "retrieval_focus 须为 structured | document | hybrid（或兼容 sql | vector | both）。"
            ),
        )
    primary_mode, internal_focus = parsed
    compound = compound_mode(primary_mode, internal_focus)
    rf_api = retrieval_focus_api(internal_focus)

    profile_raw = payload.get("parser_profile")
    parser_profile_norm = normalize_optional_parser_profile(profile_raw)
    if profile_raw not in (None, "") and parser_profile_norm is None:
        return ResponseEnvelope.failure(
            request_id=req.request_id,
            code="VALIDATION_ERROR",
            message="payload.parser_profile invalid",
            detail={"allowed": sorted({"deep_ocr", "excel_table", "pdf_contextual", "plain_text", "default"})},
        )

    chunk_size, chunk_overlap = parse_chunk_hints(payload)

    db_id = str(payload.get("database_id", "")).strip()
    database = db_registry.get_database(db_id) if db_id else None
    if db_id and database is None:
        return ResponseEnvelope.failure(
            request_id=req.request_id,
            code="DB_NOT_FOUND",
            message="Target database not found",
            detail={"database_id": db_id},
        )

    # Kai：文件组内无文件则不应调用向量/LLM；Web 侧绑定 database_id 且目录为空时直接提示。
    if database is not None and is_database_catalog_empty(database):
        return ResponseEnvelope.success(
            request_id=req.request_id,
            data={
                "mode": primary_mode,
                "retrieval_focus": rf_api,
                "reply": "当前库尚无登记文档，请先上传原文或导入 Excel/CSV 后再查询。",
                "model": "",
                "chunk_count": 0,
                "citations": [],
            },
        )

    pack = run_rag_mode_answer(
        runtime=runtime,
        mode_compound=compound,
        user_query=q,
        database=database,
        chunk_target_size=chunk_size,
        chunk_overlap=chunk_overlap,
        parser_profile=parser_profile_norm,
    )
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
            messages=pack["messages"],
            max_tokens=int(pack["max_tokens"]),
            temperature=maidx_temperature_for_primary(primary_mode),
            timeout_seconds=120.0,
        )
    except Exception as exc:  # noqa: BLE001
        return ResponseEnvelope.failure(
            request_id=req.request_id,
            code="LLM_CALL_FAILED",
            message="RAG query LLM call failed",
            detail={"reason": str(exc).replace("\n", " ")[:500]},
        )

    cites = [_chunk_citation_row(c) for c in pack["chunks_used"]]
    data_out: dict = {
        "mode": primary_mode,
        "retrieval_focus": rf_api,
        "reply": reply,
        "model": chat_model,
        "chunk_count": len(cites),
        "citations": cites,
        "effective_top_k": pack.get("effective_top_k"),
        "effective_snippet_cap": pack.get("effective_snippet_cap"),
    }
    if parser_profile_norm:
        data_out["parser_profile"] = parser_profile_norm
    if chunk_size is not None:
        data_out["chunk_target_size"] = chunk_size
    if chunk_overlap is not None:
        data_out["chunk_overlap"] = chunk_overlap
    return ResponseEnvelope.success(
        request_id=req.request_id,
        data=data_out,
    )


@router.post("/api/maidx/sql-select")
async def maidx_sql_select_route(
    req: RequestEnvelope,
    db_registry: DatabaseRegistryService = Depends(get_db_registry_service),
) -> ResponseEnvelope[dict]:
    """对齐 Kai「直接查询」·SQL 执行：仅 SELECT，作用于当前库 SQLite。"""
    if req.action != "maidx_sql_select":
        return ResponseEnvelope.failure(
            request_id=req.request_id,
            code="VALIDATION_ERROR",
            message="Invalid maidx action",
            detail={"expected_action": "maidx_sql_select"},
        )
    payload = req.payload if isinstance(req.payload, dict) else {}
    db_id = str(payload.get("database_id", "")).strip()
    sql_raw = payload.get("sql")
    sql = str(sql_raw).strip() if sql_raw is not None else ""
    if not db_id:
        return ResponseEnvelope.failure(
            request_id=req.request_id,
            code="VALIDATION_ERROR",
            message="payload.database_id is required",
        )
    ok_sql, sql_msg = validate_select_sql(sql)
    if not ok_sql:
        return ResponseEnvelope.failure(
            request_id=req.request_id,
            code="VALIDATION_ERROR",
            message=sql_msg,
        )
    if db_registry.get_database(db_id) is None:
        return ResponseEnvelope.failure(
            request_id=req.request_id,
            code="DB_NOT_FOUND",
            message="Target database not found",
            detail={"database_id": db_id},
        )
    try:
        data = run_sql_select(db_id, sql)
    except ValueError as exc:
        return ResponseEnvelope.failure(
            request_id=req.request_id,
            code="SQL_EXEC_FAILED",
            message=str(exc),
        )
    except Exception as exc:  # noqa: BLE001
        return ResponseEnvelope.failure(
            request_id=req.request_id,
            code="SQL_EXEC_FAILED",
            message="SQL query failed",
            detail={"reason": str(exc).replace("\n", " ")[:500]},
        )
    return ResponseEnvelope.success(request_id=req.request_id, data=data)
