from __future__ import annotations

from typing import Any, Literal, Optional

from collections import Counter

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from pydantic_core import PydanticCustomError


FieldType = Literal["string", "number", "boolean", "date"]


class SchemaField(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1)
    description: str = ""
    type: FieldType = "string"
    required: bool = False


class ExtractOptions(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ocr_mode: Literal["auto", "simple", "deep"] = "auto"
    include_docling_blocks: bool = True
    include_extracted_pages: bool = True
    chunk_size: int = Field(default=1200, gt=0)
    chunk_overlap: int = Field(default=120, ge=0)


class ExtractPayload(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    file_name: str = Field(min_length=1)
    database_id: Optional[str] = None
    schema_fields: list[SchemaField] = Field(default_factory=list, alias="schema")
    options: ExtractOptions = Field(default_factory=ExtractOptions)

    @model_validator(mode="after")
    def schema_field_display_names_unique(self) -> ExtractPayload:
        """PM Phase 2：禁止用户声明「展示名」在忽略大小写/首尾空白冲突，避免动态列语义歧义。"""
        folds = [f.name.strip().casefold() for f in self.schema_fields]
        dup_keys = sorted(k for k, n in Counter(folds).items() if n > 1)
        if dup_keys:
            examples: dict[str, list[str]] = {}
            for k in dup_keys:
                examples[k] = [f.name.strip() for f in self.schema_fields if f.name.strip().casefold() == k]
            raise PydanticCustomError(
                "schema_duplicate_field_names",
                "schema fields contain duplicate names (case-insensitive): {dup}",
                {"dup": dup_keys, "examples_by_casefold_key": examples},
            )
        return self


class ExtractRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request_id: str
    action: Literal["extract"] = "extract"
    payload: ExtractPayload


class DoclingBlock(BaseModel):
    model_config = ConfigDict(extra="forbid")

    block_id: str
    page_number: int = Field(ge=1)
    block_type: str
    text: str = ""
    bbox: Optional[list[float]] = None
    meta: dict[str, Any] = Field(default_factory=dict)


class ExtractedPageData(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_file: str
    page_number: int = Field(ge=1)
    chunk_index: int = Field(ge=0)
    content: str
    # Normalized region [x1, y1, x2, y2] in 0–1 page space when available.
    bbox: Optional[list[float]] = None
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("bbox")
    @classmethod
    def bbox_is_quad_or_none(cls, v: Optional[list[float]]) -> Optional[list[float]]:
        if v is None:
            return v
        if len(v) != 4:
            msg = "bbox must contain exactly four floats [x1, y1, x2, y2]"
            raise ValueError(msg)
        return v


class ExtractResult(BaseModel):
    """MAIDX 抽取 API 的稳定输出外壳（字段集合冻结；前端可依 `alias=json` 读表格行对象）。"""

    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    headers: list[str] = Field(default_factory=list, description="抽取表头顺序，与 rows 列对齐")
    rows: list[list[str]] = Field(default_factory=list, description="按行展开的单元格值")
    json_records: list[dict[str, Any]] = Field(
        default_factory=list,
        alias="json",
        description="结构化行 dict 列表（列名为 schema 定义的 name）",
    )
    docling_blocks: list[DoclingBlock] = Field(
        default_factory=list,
        description="Docling 块级拓扑，供并排可视与调试",
    )
    extracted_pages: list[ExtractedPageData] = Field(
        default_factory=list,
        description="已向量化分页文本块摘要，供检索与图谱增量",
    )
    warnings: list[str] = Field(default_factory=list, description="非致命提示（如缺页、回退解析）")
