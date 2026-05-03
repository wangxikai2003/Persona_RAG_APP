from __future__ import annotations

import mimetypes
from uuid import uuid4

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse

from app.api.deps import get_db_registry_service, get_document_file_store, get_runtime_state
from app.models.base import RequestEnvelope, ResponseEnvelope
from app.services.db_registry_service import DatabaseRegistryService
from app.services.document_file_store import DocumentFileStore
from app.services.excel_sqlite_service import (
    delete_sqlite_database_bundle,
    drop_table_if_exists,
    import_first_sheet_bytes,
)
from app.state.runtime import AppRuntimeState

router = APIRouter(tags=["db"])


@router.post("/api/db/create")
async def create_database(
    req: RequestEnvelope,
    db_registry: DatabaseRegistryService = Depends(get_db_registry_service),
) -> ResponseEnvelope[dict]:
    if req.action != "db_create":
        return ResponseEnvelope.failure(
            request_id=req.request_id,
            code="VALIDATION_ERROR",
            message="Invalid db create action",
            detail={"expected_action": "db_create"},
        )

    try:
        name = str(req.payload.get("name", "")).strip()
        description = str(req.payload.get("description", "")).strip()
        embedding_model = str(req.payload.get("embedding_model", "")).strip()
        if not name:
            return ResponseEnvelope.failure(
                request_id=req.request_id,
                code="VALIDATION_ERROR",
                message="name is required",
            )
        if not embedding_model:
            return ResponseEnvelope.failure(
                request_id=req.request_id,
                code="VALIDATION_ERROR",
                message="embedding_model is required",
            )
        ppt = req.payload.get("pdf_parse_mode")
        ppt_s = str(ppt).strip() if ppt is not None and str(ppt).strip() else None
        chunk_size = req.payload.get("chunk_size")
        chunk_overlap = req.payload.get("chunk_overlap")
        cs_val = None
        co_val = None
        try:
            if chunk_size is not None and str(chunk_size).strip():
                cs_val = int(chunk_size)
        except ValueError:
            return ResponseEnvelope.failure(
                request_id=req.request_id,
                code="VALIDATION_ERROR",
                message="chunk_size must be an integer",
            )
        try:
            if chunk_overlap is not None and str(chunk_overlap).strip():
                co_val = int(chunk_overlap)
        except ValueError:
            return ResponseEnvelope.failure(
                request_id=req.request_id,
                code="VALIDATION_ERROR",
                message="chunk_overlap must be an integer",
            )

        created = db_registry.create_database(
            name=name,
            description=description,
            embedding_model=embedding_model,
            pdf_parse_mode=ppt_s,
            chunk_size=cs_val,
            chunk_overlap=co_val,
        )
        return ResponseEnvelope.success(
            request_id=req.request_id,
            data={"database": created.model_dump()},
        )
    except ValueError as exc:
        code = "DB_ALREADY_EXISTS" if str(exc) == "DB_ALREADY_EXISTS" else "VALIDATION_ERROR"
        return ResponseEnvelope.failure(
            request_id=req.request_id,
            code=code,
            message="Database already exists" if code == "DB_ALREADY_EXISTS" else "Invalid database payload",
        )
    except Exception as exc:
        return ResponseEnvelope.failure(
            request_id=req.request_id,
            code="DB_PERSIST_FAILED",
            message="Failed to persist database metadata",
            detail={"reason": str(exc)},
        )


@router.get("/api/db/list")
async def list_databases(
    request_id: str = Query(default_factory=lambda: str(uuid4())),
    db_registry: DatabaseRegistryService = Depends(get_db_registry_service),
) -> ResponseEnvelope[dict]:
    items = db_registry.list_databases()
    return ResponseEnvelope.success(
        request_id=request_id,
        data={"databases": [item.model_dump(exclude={"documents"}) for item in items]},
    )


@router.get("/api/db/detail")
async def db_detail(
    database_id: str = Query(..., min_length=1),
    request_id: str = Query(default_factory=lambda: str(uuid4())),
    db_registry: DatabaseRegistryService = Depends(get_db_registry_service),
) -> ResponseEnvelope[dict]:
    item = db_registry.get_database(database_id)
    if item is None:
        return ResponseEnvelope.failure(
            request_id=request_id,
            code="DB_NOT_FOUND",
            message="Database not found",
            detail={"database_id": database_id},
        )
    return ResponseEnvelope.success(
        request_id=request_id,
        data={"database": item.model_dump()},
    )


@router.post("/api/db/upload")
async def upload_document(
    req: RequestEnvelope,
    db_registry: DatabaseRegistryService = Depends(get_db_registry_service),
) -> ResponseEnvelope[dict]:
    if req.action != "db_upload":
        return ResponseEnvelope.failure(
            request_id=req.request_id,
            code="VALIDATION_ERROR",
            message="Invalid db upload action",
            detail={"expected_action": "db_upload"},
        )
    try:
        database_id = str(req.payload.get("database_id", "")).strip()
        file_name = str(req.payload.get("file_name", "")).strip()
        if not database_id or not file_name:
            return ResponseEnvelope.failure(
                request_id=req.request_id,
                code="VALIDATION_ERROR",
                message="database_id and file_name are required",
            )
        db, document = db_registry.upload_document(database_id=database_id, file_name=file_name)
        return ResponseEnvelope.success(
            request_id=req.request_id,
            data={
                "database_id": db.database_id,
                "document": document.model_dump(),
                "status_flow": document.status_flow,
                "database_document_count": db.document_count,
                "database_updated_at": db.updated_at,
            },
        )
    except KeyError:
        return ResponseEnvelope.failure(
            request_id=req.request_id,
            code="DB_NOT_FOUND",
            message="Database not found",
            detail={"database_id": req.payload.get("database_id")},
        )
    except Exception as exc:
        return ResponseEnvelope.failure(
            request_id=req.request_id,
            code="DB_PERSIST_FAILED",
            message="Failed to persist database document state",
            detail={"reason": str(exc)},
        )


@router.post("/api/db/document/upload")
async def upload_document_with_binary(
    database_id: str = Form(...),
    file: UploadFile = File(...),
    db_registry: DatabaseRegistryService = Depends(get_db_registry_service),
    file_store: DocumentFileStore = Depends(get_document_file_store),
) -> ResponseEnvelope[dict]:
    """上传原文并登记（对齐 Kai 文件组：磁盘可回访、可下载）。"""
    rid = str(uuid4())
    db_id = database_id.strip()
    if not db_id:
        return ResponseEnvelope.failure(
            request_id=rid,
            code="VALIDATION_ERROR",
            message="database_id is required",
        )
    body = await file.read()
    name = (file.filename or "").strip() or "upload.bin"
    if not body:
        return ResponseEnvelope.failure(
            request_id=rid,
            code="VALIDATION_ERROR",
            message="empty upload body",
        )
    try:
        mime = (file.content_type or "").strip() or (
            mimetypes.guess_type(name)[0] or "application/octet-stream"
        )
        db, doc = db_registry.persist_uploaded_document(file_store, db_id, name, body, mime)
        return ResponseEnvelope.success(
            request_id=rid,
            data={
                "database_id": db.database_id,
                "document": doc.model_dump(),
                "database_document_count": db.document_count,
                "database_updated_at": db.updated_at,
            },
        )
    except KeyError:
        return ResponseEnvelope.failure(
            request_id=rid,
            code="DB_NOT_FOUND",
            message="Database not found",
            detail={"database_id": db_id},
        )
    except ValueError as exc:
        tag = str(exc)
        if tag == "EMPTY_FILE_NAME":
            return ResponseEnvelope.failure(
                request_id=rid,
                code="VALIDATION_ERROR",
                message="file_name is invalid",
            )
        return ResponseEnvelope.failure(
            request_id=rid,
            code="VALIDATION_ERROR",
            message=tag,
        )
    except Exception as exc:
        return ResponseEnvelope.failure(
            request_id=rid,
            code="DB_PERSIST_FAILED",
            message="Failed to store document",
            detail={"reason": str(exc)},
        )


@router.get("/api/db/document/file")
async def serve_database_document(
    database_id: str = Query(..., min_length=1),
    document_id: str | None = Query(default=None, min_length=1),
    file_name: str | None = Query(default=None, min_length=1),
    inline: bool = Query(False, description="true=inline preview"),
    db_registry: DatabaseRegistryService = Depends(get_db_registry_service),
    file_store: DocumentFileStore = Depends(get_document_file_store),
) -> FileResponse:
    preview = db_registry.get_database(database_id)
    if preview is None:
        raise HTTPException(status_code=404, detail="Database not found")
    doc = None
    if document_id and document_id.strip():
        doc = next((d for d in preview.documents if d.document_id == document_id.strip()), None)
    if doc is None and file_name and file_name.strip():
        doc = next((d for d in preview.documents if d.file_name == file_name.strip()), None)
    if doc is None:
        raise HTTPException(status_code=404, detail="Document not found")
    if not doc.storage_rel_path:
        raise HTTPException(status_code=404, detail="No stored binary for this document")

    path = file_store.resolve_read_path(database_id, doc.storage_rel_path)

    media = (doc.mime_type or "").strip() or (
        mimetypes.guess_type(doc.file_name)[0] or "application/octet-stream"
    )
    return FileResponse(
        path=str(path),
        filename=doc.file_name,
        media_type=media,
        content_disposition_type="inline" if inline else "attachment",
    )


@router.post("/api/db/excel/import")
async def import_excel_to_sqlite_bundle(
    database_id: str = Form(...),
    file: UploadFile = File(...),
    sheet_name: str = Form(default=""),
    table_name: str = Form(default=""),
    db_registry: DatabaseRegistryService = Depends(get_db_registry_service),
) -> ResponseEnvelope[dict]:
    """Excel/CSV → 库级 SQLite（Kai `load_excel_to_db` Web 对等能力，默认首表全覆盖）。"""
    rid = str(uuid4())
    db_id = database_id.strip()
    if not db_id:
        return ResponseEnvelope.failure(
            request_id=rid,
            code="VALIDATION_ERROR",
            message="database_id is required",
        )
    raw = await file.read()
    fn = (file.filename or "import.xlsx").strip()
    low = fn.lower()
    if not raw:
        return ResponseEnvelope.failure(
            request_id=rid,
            code="VALIDATION_ERROR",
            message="empty upload body",
        )
    if not (low.endswith(".xlsx") or low.endswith(".csv")):
        return ResponseEnvelope.failure(
            request_id=rid,
            code="VALIDATION_ERROR",
            message="only .xlsx or .csv is supported",
            detail={"filename": fn},
        )
    if db_registry.get_database(db_id) is None:
        return ResponseEnvelope.failure(
            request_id=rid,
            code="DB_NOT_FOUND",
            message="Database not found",
            detail={"database_id": db_id},
        )
    try:
        tbl, rows = import_first_sheet_bytes(
            db_id,
            filename=fn,
            content=raw,
            table_name=table_name.strip() or None,
            sheet_name=sheet_name.strip() or None,
        )
        updated = db_registry.record_excel_import(db_id, fn, tbl, rows)
        return ResponseEnvelope.success(
            request_id=rid,
            data={
                "database": updated.model_dump(),
                "table_name": tbl,
                "row_count": rows,
            },
        )
    except ValueError as exc:
        if str(exc) == "EMPTY_TABLE":
            return ResponseEnvelope.failure(
                request_id=rid,
                code="EXCEL_EMPTY",
                message="No rows imported from spreadsheet",
            )
        return ResponseEnvelope.failure(
            request_id=rid,
            code="EXCEL_PARSE_FAILED",
            message=str(exc),
        )
    except Exception as exc:
        return ResponseEnvelope.failure(
            request_id=rid,
            code="EXCEL_IMPORT_FAILED",
            message="Excel import failed",
            detail={"reason": str(exc)},
        )


@router.post("/api/db/update")
async def update_database(
    req: RequestEnvelope,
    db_registry: DatabaseRegistryService = Depends(get_db_registry_service),
) -> ResponseEnvelope[dict]:
    if req.action != "db_update":
        return ResponseEnvelope.failure(
            request_id=req.request_id,
            code="VALIDATION_ERROR",
            message="Invalid db update action",
            detail={"expected_action": "db_update"},
        )
    try:
        database_id = str(req.payload.get("database_id", "")).strip()
        if not database_id:
            return ResponseEnvelope.failure(
                request_id=req.request_id,
                code="VALIDATION_ERROR",
                message="database_id is required",
            )
        name_raw = req.payload.get("name")
        desc_raw = req.payload.get("description")
        emb_raw = req.payload.get("embedding_model")
        if name_raw is not None and not str(name_raw).strip():
            return ResponseEnvelope.failure(
                request_id=req.request_id,
                code="VALIDATION_ERROR",
                message="name cannot be empty when provided",
            )
        name = str(name_raw).strip() if name_raw is not None else None
        description = str(desc_raw).strip() if desc_raw is not None else None
        embedding_model = str(emb_raw).strip() if emb_raw is not None else None
        ppm_raw = req.payload.get("pdf_parse_mode")
        pdf_parse_mode = str(ppm_raw).strip() if ppm_raw is not None and str(ppm_raw).strip() else None
        cs_raw = req.payload.get("chunk_size")
        co_raw = req.payload.get("chunk_overlap")
        chunk_size_pass: int | None = None
        chunk_overlap_pass: int | None = None
        if cs_raw is not None and str(cs_raw).strip():
            try:
                chunk_size_pass = int(cs_raw)
            except ValueError:
                return ResponseEnvelope.failure(
                    request_id=req.request_id,
                    code="VALIDATION_ERROR",
                    message="chunk_size must be an integer",
                )
        if co_raw is not None and str(co_raw).strip():
            try:
                chunk_overlap_pass = int(co_raw)
            except ValueError:
                return ResponseEnvelope.failure(
                    request_id=req.request_id,
                    code="VALIDATION_ERROR",
                    message="chunk_overlap must be an integer",
                )
        updated = db_registry.update_database(
            database_id,
            name=name if name_raw is not None else None,
            description=description if desc_raw is not None else None,
            embedding_model=embedding_model if emb_raw is not None else None,
            pdf_parse_mode=pdf_parse_mode if ppm_raw is not None else None,
            chunk_size=chunk_size_pass,
            chunk_overlap=chunk_overlap_pass,
        )
        return ResponseEnvelope.success(
            request_id=req.request_id,
            data={"database": updated.model_dump()},
        )
    except ValueError as exc:
        tag = str(exc)
        if tag == "DB_NOT_FOUND":
            return ResponseEnvelope.failure(
                request_id=req.request_id,
                code="DB_NOT_FOUND",
                message="Database not found",
                detail={"database_id": req.payload.get("database_id")},
            )
        code = "DB_ALREADY_EXISTS" if tag == "DB_ALREADY_EXISTS" else "VALIDATION_ERROR"
        return ResponseEnvelope.failure(
            request_id=req.request_id,
            code=code,
            message=tag,
        )
    except Exception as exc:
        return ResponseEnvelope.failure(
            request_id=req.request_id,
            code="DB_PERSIST_FAILED",
            message="Failed to update database",
            detail={"reason": str(exc)},
        )


async def _execute_db_delete(
    req: RequestEnvelope,
    db_registry: DatabaseRegistryService,
    runtime: AppRuntimeState,
    file_store: DocumentFileStore,
) -> ResponseEnvelope[dict]:
    if req.action != "db_delete":
        return ResponseEnvelope.failure(
            request_id=req.request_id,
            code="VALIDATION_ERROR",
            message="Invalid db delete action",
            detail={"expected_action": "db_delete"},
        )
    try:
        database_id = str(req.payload.get("database_id", "")).strip()
        if not database_id:
            return ResponseEnvelope.failure(
                request_id=req.request_id,
                code="VALIDATION_ERROR",
                message="database_id is required",
            )
        removed = db_registry.delete_database(database_id)
        file_store.delete_database_folder(database_id)
        delete_sqlite_database_bundle(database_id)
        for doc in removed.documents:
            runtime.vector_store.delete_by_source_file(doc.file_name)
        return ResponseEnvelope.success(
            request_id=req.request_id,
            data={"database_id": removed.database_id, "removed_documents": len(removed.documents)},
        )
    except ValueError as exc:
        if str(exc) == "DB_NOT_FOUND":
            return ResponseEnvelope.failure(
                request_id=req.request_id,
                code="DB_NOT_FOUND",
                message="Database not found",
                detail={"database_id": req.payload.get("database_id")},
            )
        return ResponseEnvelope.failure(
            request_id=req.request_id,
            code="VALIDATION_ERROR",
            message=str(exc),
        )
    except Exception as exc:
        return ResponseEnvelope.failure(
            request_id=req.request_id,
            code="DB_PERSIST_FAILED",
            message="Failed to delete database",
            detail={"reason": str(exc)},
        )


@router.post("/api/db/delete")
async def delete_database(
    req: RequestEnvelope,
    db_registry: DatabaseRegistryService = Depends(get_db_registry_service),
    runtime: AppRuntimeState = Depends(get_runtime_state),
    file_store: DocumentFileStore = Depends(get_document_file_store),
) -> ResponseEnvelope[dict]:
    return await _execute_db_delete(req, db_registry, runtime, file_store)


@router.post("/api/db/remove")
async def remove_database_alias_path(
    req: RequestEnvelope,
    db_registry: DatabaseRegistryService = Depends(get_db_registry_service),
    runtime: AppRuntimeState = Depends(get_runtime_state),
    file_store: DocumentFileStore = Depends(get_document_file_store),
) -> ResponseEnvelope[dict]:
    """与 `POST /api/db/delete` 行为一致，避免部分环境对路径字面量 `delete` 的误判或旧代理白名单缺失。"""
    return await _execute_db_delete(req, db_registry, runtime, file_store)


@router.post("/api/db/document/remove")
async def remove_database_document(
    req: RequestEnvelope,
    db_registry: DatabaseRegistryService = Depends(get_db_registry_service),
    runtime: AppRuntimeState = Depends(get_runtime_state),
    file_store: DocumentFileStore = Depends(get_document_file_store),
) -> ResponseEnvelope[dict]:
    if req.action != "db_document_remove":
        return ResponseEnvelope.failure(
            request_id=req.request_id,
            code="VALIDATION_ERROR",
            message="Invalid document remove action",
            detail={"expected_action": "db_document_remove"},
        )
    try:
        database_id = str(req.payload.get("database_id", "")).strip()
        document_id = str(req.payload.get("document_id", "")).strip() or None
        file_name = str(req.payload.get("file_name", "")).strip() or None
        if not database_id:
            return ResponseEnvelope.failure(
                request_id=req.request_id,
                code="VALIDATION_ERROR",
                message="database_id is required",
            )
        if not document_id and not file_name:
            return ResponseEnvelope.failure(
                request_id=req.request_id,
                code="VALIDATION_ERROR",
                message="document_id or file_name is required",
            )
        fn_for_vectors = file_name
        storage_rel: str | None = None
        excel_table_drop: str | None = None
        preview = db_registry.get_database(database_id)
        if preview:
            match = None
            if document_id:
                match = next((d for d in preview.documents if d.document_id == document_id), None)
            if match is None and file_name:
                match = next((d for d in preview.documents if d.file_name == file_name), None)
            if match:
                if not fn_for_vectors:
                    fn_for_vectors = match.file_name
                storage_rel = match.storage_rel_path
                if match.doc_kind == "excel_sql" and match.sql_table_ref:
                    excel_table_drop = match.sql_table_ref.strip()

        updated = db_registry.remove_document(
            database_id,
            document_id=document_id,
            file_name=file_name,
        )
        file_store.delete_file(database_id, storage_rel)
        if excel_table_drop:
            try:
                drop_table_if_exists(database_id, excel_table_drop)
            except ValueError:
                pass
        if fn_for_vectors:
            runtime.vector_store.delete_by_source_file(fn_for_vectors)
        return ResponseEnvelope.success(
            request_id=req.request_id,
            data={
                "database": updated.model_dump(),
                "database_document_count": updated.document_count,
            },
        )
    except ValueError as exc:
        tag = str(exc)
        if tag == "DOCUMENT_NOT_FOUND":
            return ResponseEnvelope.failure(
                request_id=req.request_id,
                code="DOCUMENT_NOT_FOUND",
                message="Document not found",
                detail={"database_id": database_id, "document_id": document_id, "file_name": file_name},
            )
        if tag == "DB_NOT_FOUND":
            return ResponseEnvelope.failure(
                request_id=req.request_id,
                code="DB_NOT_FOUND",
                message="Database not found",
                detail={"database_id": database_id},
            )
        if tag == "EMPTY_DOCUMENT_KEY":
            return ResponseEnvelope.failure(
                request_id=req.request_id,
                code="VALIDATION_ERROR",
                message="document_id or file_name is required",
            )
        return ResponseEnvelope.failure(
            request_id=req.request_id,
            code="VALIDATION_ERROR",
            message=tag,
        )
    except Exception as exc:
        return ResponseEnvelope.failure(
            request_id=req.request_id,
            code="DB_PERSIST_FAILED",
            message="Failed to remove document",
            detail={"reason": str(exc)},
        )
