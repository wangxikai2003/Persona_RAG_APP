from __future__ import annotations

import re
import shutil
from pathlib import Path


def sanitize_db_segment(database_id: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9._-]+", "_", database_id.strip()).strip("._")
    return s or "db"


def sanitize_original_filename(name: str) -> str:
    base = Path(name).name
    cleaned = re.sub(r"[^a-zA-Z0-9._-]+", "_", base).strip("._")
    return (cleaned or "file")[:180]


class DocumentFileStore:
    """Keeps originals under `{root}/{db_id}/{document_id}__{safe_name}` — aligned with Kai file-group磁盘留存。"""

    def __init__(self, root: Path | str) -> None:
        self._root = Path(root).expanduser().resolve()

    def _db_dir(self, database_id: str) -> Path:
        return (self._root / sanitize_db_segment(database_id)).resolve()

    def save(self, database_id: str, document_id: str, original_filename: str, data: bytes) -> str:
        """Atomically writes file; returns storage key (basename under db folder)."""
        db_dir = self._db_dir(database_id)
        db_dir.mkdir(parents=True, exist_ok=True)
        safe_name = sanitize_original_filename(original_filename)
        rel_key = f"{document_id}__{safe_name}"
        target = (db_dir / rel_key).resolve()
        if db_dir not in target.parents and target != db_dir:
            raise ValueError("INVALID_STORAGE_PATH")
        tmp = target.with_suffix(target.suffix + ".part")
        tmp.write_bytes(data)
        tmp.replace(target)
        return rel_key

    def resolve_read_path(self, database_id: str, storage_rel_path: str) -> Path:
        db_dir = self._db_dir(database_id)
        rel_key = Path(storage_rel_path).name
        full = (db_dir / rel_key).resolve()
        if db_dir not in full.parents:
            raise FileNotFoundError("path_escape")
        if not full.is_file():
            raise FileNotFoundError("missing")
        return full

    def delete_file(self, database_id: str, storage_rel_path: str | None) -> None:
        if not storage_rel_path:
            return
        try:
            path = self.resolve_read_path(database_id, storage_rel_path)
            path.unlink(missing_ok=True)
        except FileNotFoundError:
            pass

    def delete_database_folder(self, database_id: str) -> None:
        db_dir = self._db_dir(database_id)
        if db_dir.is_dir():
            shutil.rmtree(db_dir, ignore_errors=True)
