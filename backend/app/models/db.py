from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


DocumentStatus = Literal["uploaded", "parsed", "indexed", "failed"]
DocumentKind = Literal["file", "excel_sql"]


class DocumentRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    document_id: str
    file_name: str = Field(min_length=1)
    #: `file`：通用上传；`excel_sql`：Excel 导入 Kai 对齐·写入库内 SQLite
    doc_kind: DocumentKind = "file"
    #: 当 `doc_kind=excel_sql` 时对应的物理表名，便于移除时 DROP
    sql_table_ref: Optional[str] = None
    status: DocumentStatus = "indexed"
    status_flow: list[str] = Field(default_factory=list)
    page_count: int = Field(default=0, ge=0)
    row_count: int = Field(default=0, ge=0)
    #: 相对库目录的存储键（`DocumentFileStore.save` 返回值）；无则无从下载/内联查看
    storage_rel_path: Optional[str] = None
    mime_type: str = ""
    byte_size: int = Field(default=0, ge=0)
    created_at: str = Field(default_factory=utc_now_iso)
    updated_at: str = Field(default_factory=utc_now_iso)


class DatabaseRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    database_id: str
    name: str = Field(min_length=1)
    description: str = ""
    embedding_model: str = Field(min_length=1)
    #: 对齐 Kai `FileGroupManager`：`pdf_parse_mode`、`chunk_size`、`overlap_size`
    pdf_parse_mode: str = Field(default="simple", min_length=1)
    chunk_size: int = Field(default=1200, ge=64, le=50000)
    chunk_overlap: int = Field(default=120, ge=0, le=10000)
    #: 当前库内 SQLite（Excel 导入）中的表名
    sql_tables: list[str] = Field(default_factory=list)
    created_at: str = Field(default_factory=utc_now_iso)
    updated_at: str = Field(default_factory=utc_now_iso)
    last_extract_at: Optional[str] = None
    document_count: int = Field(default=0, ge=0)
    documents: list[DocumentRecord] = Field(default_factory=list)
