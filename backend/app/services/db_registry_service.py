from __future__ import annotations

import json
from pathlib import Path
from threading import Lock
from uuid import uuid4

from app.core.settings import settings
from app.models.db import DatabaseRecord, DocumentRecord, utc_now_iso
from app.services.document_file_store import DocumentFileStore


class DatabaseRegistryService:
    def __init__(self, storage_path: str | None = None):
        self._storage_path = Path(storage_path or "./data/databases.json")
        self._lock = Lock()
        self._databases: dict[str, DatabaseRecord] = {}
        self._load()

    def _load(self) -> None:
        if not self._storage_path.exists():
            return
        try:
            raw = json.loads(self._storage_path.read_text(encoding="utf-8"))
            items = raw.get("databases", [])
            self._databases = {
                item["database_id"]: DatabaseRecord.model_validate(item)
                for item in items
            }
        except Exception:
            self._databases = {}

    def _save(self) -> None:
        self._storage_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "databases": [
                item.model_dump()
                for item in sorted(
                    self._databases.values(),
                    key=lambda db: db.created_at,
                )
            ]
        }
        self._storage_path.write_text(
            json.dumps(payload, ensure_ascii=True, indent=2),
            encoding="utf-8",
        )

    def list_databases(self) -> list[DatabaseRecord]:
        """Kai `DataSourceManager.get_all_sources` 按最近使用排序；Web 用 `updated_at` 近似。"""
        with self._lock:
            return [
                item.model_copy(deep=True)
                for item in sorted(
                    self._databases.values(),
                    key=lambda db: db.updated_at,
                    reverse=True,
                )
            ]

    def get_database(self, database_id: str) -> DatabaseRecord | None:
        with self._lock:
            item = self._databases.get(database_id)
            return item.model_copy(deep=True) if item is not None else None

    def create_database(
        self,
        name: str,
        description: str,
        embedding_model: str,
        *,
        pdf_parse_mode: str | None = None,
        chunk_size: int | None = None,
        chunk_overlap: int | None = None,
    ) -> DatabaseRecord:
        normalized_name = name.strip().lower()
        if not normalized_name:
            raise ValueError("EMPTY_NAME")
        with self._lock:
            if any(db.name.strip().lower() == normalized_name for db in self._databases.values()):
                raise ValueError("DB_ALREADY_EXISTS")
            extra: dict = {}
            if pdf_parse_mode is not None and str(pdf_parse_mode).strip():
                extra["pdf_parse_mode"] = str(pdf_parse_mode).strip()
            if chunk_size is not None and chunk_size >= 64:
                extra["chunk_size"] = chunk_size
            if chunk_overlap is not None and chunk_overlap >= 0:
                extra["chunk_overlap"] = chunk_overlap
            created = DatabaseRecord(
                database_id=f"db-{uuid4().hex[:12]}",
                name=name.strip(),
                description=description.strip(),
                embedding_model=embedding_model.strip() or settings.deepinfra_embedding_model,
                **extra,
            )
            self._databases[created.database_id] = created
            self._save()
            return created.model_copy(deep=True)

    def upload_document(self, database_id: str, file_name: str) -> tuple[DatabaseRecord, DocumentRecord]:
        normalized_file = file_name.strip()
        if not normalized_file:
            raise ValueError("EMPTY_FILE_NAME")
        with self._lock:
            db = self._databases.get(database_id)
            if db is None:
                raise KeyError("DB_NOT_FOUND")
            now = utc_now_iso()
            document = DocumentRecord(
                document_id=f"doc-{uuid4().hex[:12]}",
                file_name=normalized_file,
                doc_kind="file",
                status="indexed",
                status_flow=["uploaded", "parsed", "indexed"],
                created_at=now,
                updated_at=now,
            )
            db.documents.append(document)
            db.document_count = len(db.documents)
            db.updated_at = now
            self._databases[database_id] = db
            self._save()
            return db.model_copy(deep=True), document.model_copy(deep=True)

    def persist_uploaded_document(
        self,
        store: DocumentFileStore,
        database_id: str,
        file_name: str,
        content: bytes,
        mime_type: str,
    ) -> tuple[DatabaseRecord, DocumentRecord]:
        normalized_file = file_name.strip()
        if not normalized_file:
            raise ValueError("EMPTY_FILE_NAME")
        if not content:
            raise ValueError("EMPTY_FILE_BODY")
        mt = (mime_type or "").split(";")[0].strip() or "application/octet-stream"
        with self._lock:
            db = self._databases.get(database_id)
            if db is None:
                raise KeyError("DB_NOT_FOUND")
            now = utc_now_iso()
            updated = db.model_copy(deep=True)
            idx = next(
                (i for i, d in enumerate(updated.documents) if d.file_name == normalized_file),
                None,
            )
            if idx is None:
                doc_id = f"doc-{uuid4().hex[:12]}"
                rel_key = store.save(database_id, doc_id, normalized_file, content)
                stored_doc = DocumentRecord(
                    document_id=doc_id,
                    file_name=normalized_file,
                    doc_kind="file",
                    status="uploaded",
                    status_flow=["uploaded"],
                    storage_rel_path=rel_key,
                    mime_type=mt,
                    byte_size=len(content),
                    created_at=now,
                    updated_at=now,
                )
                updated.documents = [*updated.documents, stored_doc]
            else:
                cur = updated.documents[idx]
                if cur.storage_rel_path:
                    store.delete_file(database_id, cur.storage_rel_path)
                rel_key = store.save(database_id, cur.document_id, normalized_file, content)
                flow = list(cur.status_flow)
                if "uploaded" not in flow:
                    flow.append("uploaded")
                stored_doc = cur.model_copy(
                    update={
                        "storage_rel_path": rel_key,
                        "mime_type": mt,
                        "byte_size": len(content),
                        "updated_at": now,
                        "status_flow": flow,
                    }
                )
                docs = list(updated.documents)
                docs[idx] = stored_doc
                updated.documents = docs
            updated.document_count = len(updated.documents)
            updated.updated_at = now
            self._databases[database_id] = updated
            self._save()
            return updated.model_copy(deep=True), stored_doc.model_copy(deep=True)

    def read_stored_document_body(
        self,
        store: DocumentFileStore,
        database_id: str,
        file_name: str,
    ) -> tuple[bytes | None, str]:
        """Return bytes + recorded mime for a catalogued file with on-disk storage."""
        normalized_file = file_name.strip()
        rel_key: str | None = None
        mime = ""
        with self._lock:
            db = self._databases.get(database_id)
            if db is None:
                return None, ""
            doc = next((d for d in db.documents if d.file_name == normalized_file), None)
            if doc is None or not doc.storage_rel_path:
                return None, ""
            rel_key = doc.storage_rel_path
            mime = (doc.mime_type or "").split(";")[0].strip()
        if not rel_key:
            return None, ""
        try:
            path = store.resolve_read_path(database_id, rel_key)
            return path.read_bytes(), mime
        except (OSError, FileNotFoundError):
            return None, mime

    def record_extract_result(
        self,
        database_id: str,
        file_name: str,
        page_count: int,
        row_count: int,
    ) -> DatabaseRecord:
        with self._lock:
            db = self._databases.get(database_id)
            if db is None:
                raise KeyError("DB_NOT_FOUND")
            now = utc_now_iso()
            existing_doc = next((doc for doc in db.documents if doc.file_name == file_name), None)
            if existing_doc is None:
                existing_doc = DocumentRecord(
                    document_id=f"doc-{uuid4().hex[:12]}",
                    file_name=file_name,
                    doc_kind="file",
                    status="indexed",
                    status_flow=["uploaded", "parsed", "indexed"],
                    created_at=now,
                    updated_at=now,
                )
                db.documents.append(existing_doc)
            existing_doc.status = "indexed"
            existing_doc.status_flow = ["uploaded", "parsed", "indexed"]
            existing_doc.page_count = max(page_count, 0)
            existing_doc.row_count = max(row_count, 0)
            existing_doc.updated_at = now

            db.document_count = len(db.documents)
            db.updated_at = now
            db.last_extract_at = now
            self._databases[database_id] = db
            self._save()
            return db.model_copy(deep=True)

    def record_excel_import(
        self,
        database_id: str,
        file_name: str,
        table_name: str,
        row_count: int,
    ) -> DatabaseRecord:
        normalized_file = file_name.strip()
        tn = table_name.strip()
        if not normalized_file or not tn:
            raise ValueError("EMPTY_EXCEL_META")
        with self._lock:
            db = self._databases.get(database_id)
            if db is None:
                raise KeyError("DB_NOT_FOUND")
            now = utc_now_iso()
            updated = db.model_copy(deep=True)
            if tn not in updated.sql_tables:
                updated.sql_tables = [*updated.sql_tables, tn]
            doc = DocumentRecord(
                document_id=f"doc-{uuid4().hex[:12]}",
                file_name=normalized_file,
                doc_kind="excel_sql",
                sql_table_ref=tn,
                status="indexed",
                status_flow=["uploaded", "parsed", "indexed"],
                row_count=max(row_count, 0),
                page_count=0,
                created_at=now,
                updated_at=now,
            )
            updated.documents = [*updated.documents, doc]
            updated.document_count = len(updated.documents)
            updated.updated_at = now
            self._databases[database_id] = updated
            self._save()
            return updated.model_copy(deep=True)

    def update_database(
        self,
        database_id: str,
        *,
        name: str | None = None,
        description: str | None = None,
        embedding_model: str | None = None,
        pdf_parse_mode: str | None = None,
        chunk_size: int | None = None,
        chunk_overlap: int | None = None,
    ) -> DatabaseRecord:
        with self._lock:
            db = self._databases.get(database_id)
            if db is None:
                raise ValueError("DB_NOT_FOUND")
            next_name = name.strip() if name is not None else db.name
            if not next_name:
                raise ValueError("EMPTY_NAME")
            normalized = next_name.strip().lower()
            if any(
                other.database_id != database_id and other.name.strip().lower() == normalized
                for other in self._databases.values()
            ):
                raise ValueError("DB_ALREADY_EXISTS")
            now = utc_now_iso()
            updated = db.model_copy(deep=True)
            updated.name = next_name
            if description is not None:
                updated.description = description.strip()
            if embedding_model is not None and embedding_model.strip():
                updated.embedding_model = embedding_model.strip()
            if pdf_parse_mode is not None:
                ppm = pdf_parse_mode.strip()
                if ppm:
                    updated.pdf_parse_mode = ppm
            if chunk_size is not None:
                updated.chunk_size = max(64, min(chunk_size, 50000))
            if chunk_overlap is not None:
                updated.chunk_overlap = max(0, min(chunk_overlap, 10000))
            updated.updated_at = now
            self._databases[database_id] = updated
            self._save()
            return updated.model_copy(deep=True)

    def delete_database(self, database_id: str) -> DatabaseRecord:
        with self._lock:
            popped = self._databases.pop(database_id, None)
            if popped is None:
                raise ValueError("DB_NOT_FOUND")
            self._save()
            return popped.model_copy(deep=True)

    def remove_document(
        self,
        database_id: str,
        *,
        document_id: str | None = None,
        file_name: str | None = None,
    ) -> DatabaseRecord:
        key_id = document_id.strip() if document_id else ""
        key_fn = file_name.strip() if file_name else ""
        if not key_id and not key_fn:
            raise ValueError("EMPTY_DOCUMENT_KEY")
        with self._lock:
            db = self._databases.get(database_id)
            if db is None:
                raise ValueError("DB_NOT_FOUND")
            now = utc_now_iso()
            updated = db.model_copy(deep=True)
            keep = []
            dropped: DocumentRecord | None = None
            for doc in updated.documents:
                if key_id and doc.document_id == key_id:
                    dropped = doc
                    continue
                if key_fn and doc.file_name == key_fn:
                    dropped = doc
                    continue
                keep.append(doc)
            if dropped is None:
                raise ValueError("DOCUMENT_NOT_FOUND")
            if dropped.doc_kind == "excel_sql" and dropped.sql_table_ref:
                tn = dropped.sql_table_ref.strip()
                if tn:
                    updated.sql_tables = [t for t in updated.sql_tables if t != tn]
            updated.documents = keep
            updated.document_count = len(updated.documents)
            updated.updated_at = now
            self._databases[database_id] = updated
            self._save()
            return updated.model_copy(deep=True)
