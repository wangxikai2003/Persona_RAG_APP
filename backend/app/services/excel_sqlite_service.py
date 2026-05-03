"""Excel → SQLite（对齐 Kai `excel_to_sqlite` 的 Web 轻量化版：单表单表导入）。"""

from __future__ import annotations

import io
import re
import shutil
import sqlite3
from pathlib import Path

import pandas as pd

from app.core.settings import settings
from app.services.document_file_store import sanitize_db_segment


def _sanitize_table_name(raw: str) -> str:
    s = (raw or "").strip()
    cleaned = re.sub(r"[^\w\u4e00-\u9fff]", "_", s, flags=re.UNICODE)
    cleaned = re.sub(r"_+", "_", cleaned).strip("_")
    if not cleaned:
        return "sheet_data"
    if cleaned[0].isdigit():
        cleaned = "_" + cleaned
    return cleaned[:120]


def sqlite_db_path(database_id: str) -> Path:
    root = Path(settings.sqlite_databases_root).expanduser().resolve()
    return root / sanitize_db_segment(database_id) / "data.db"


def import_first_sheet_bytes(
    database_id: str,
    *,
    filename: str,
    content: bytes,
    table_name: str | None = None,
    sheet_name: str | None = None,
) -> tuple[str, int]:
    """将 xlsx/xls 首表或指定表写入 `{sqlite_databases_root}/{db}/data.db`。
    Returns: (canonical_table_name, row_count)
    """
    base_table = table_name.strip() if table_name and table_name.strip() else ""
    if not base_table:
        stem = Path(filename or "sheet").stem
        base_table = _sanitize_table_name(stem)

    tbl = base_table.lower()
    if not tbl.startswith("excel_"):
        tbl = _sanitize_table_name(f"excel_{tbl}")

    path = sqlite_db_path(database_id)
    path.parent.mkdir(parents=True, exist_ok=True)

    bio = io.BytesIO(content)
    if filename.lower().endswith(".csv"):
        df = pd.read_csv(bio)
    else:
        kw: dict = {"engine": "openpyxl"}
        if sheet_name and sheet_name.strip():
            kw["sheet_name"] = sheet_name.strip()
        else:
            kw["sheet_name"] = 0
        df = pd.read_excel(bio, **kw)

    if df.empty:
        raise ValueError("EMPTY_TABLE")

    conn = sqlite3.connect(str(path))
    try:
        df.to_sql(tbl, conn, if_exists="replace", index=False)
    finally:
        conn.close()

    return tbl, len(df.index)


def delete_sqlite_database_bundle(database_id: str) -> None:
    folder = sqlite_db_path(database_id).parent
    if folder.is_dir():
        shutil.rmtree(folder, ignore_errors=True)


_SAFE_IDENT = re.compile(r"^[A-Za-z0-9_\u4e00-\u9fff]+$")


def drop_table_if_exists(database_id: str, table_name: str) -> None:
    if not table_name or not _SAFE_IDENT.match(table_name):
        raise ValueError("INVALID_TABLE_NAME")
    path = sqlite_db_path(database_id)
    if not path.is_file():
        return
    conn = sqlite3.connect(str(path))
    try:
        conn.execute(f'DROP TABLE IF EXISTS "{table_name}"')
        conn.commit()
    finally:
        conn.close()
