from __future__ import annotations

import json
import math
import re
from io import BytesIO
from typing import Any

import pandas as pd

from app.models.dynamic_schema import validate_rows_against_schema
from app.models.maidx import DoclingBlock, ExtractPayload, ExtractResult, ExtractedPageData
from app.services.docling_service import DoclingService


def _normalized_header_key(name: str) -> str:
    s = str(name).strip().casefold()
    return re.sub(r"[\s_]+", "", s, flags=re.UNICODE)


def _mock_page_bbox(chunk_index: int, total_chunks: int) -> list[float]:
    """Deterministic normalized bbox for layout preview when regions are unknown."""
    _ = total_chunks
    y1 = 0.06 + chunk_index * 0.12
    y2 = min(0.94, y1 + 0.28)
    return [0.06, y1, 0.94, y2]


def _coerce_cell_scalar(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
        return None
    if hasattr(value, "item"):
        try:
            return value.item()
        except Exception:
            pass
    return value


MAX_TABULAR_ROWS_FOR_VECTORS = 500
MAX_CHROMA_METADATA_KEYS_FROM_ROW = 24
MAX_EXTRA_COLS_IN_TEXT = 40


def _build_column_lookup(df: pd.DataFrame) -> dict[str, str]:
    out: dict[str, str] = {}
    for col in df.columns:
        key = _normalized_header_key(col)
        if key and key not in out:
            out[key] = str(col)
    return out


def _map_dataframe_to_schema_rows(
    df: pd.DataFrame,
    payload: ExtractPayload,
) -> tuple[list[dict[str, Any]], list[list[tuple[str, str]]], dict[str, Any]]:
    lookup = _build_column_lookup(df)
    schema_nf = {_normalized_header_key(f.name) for f in payload.schema_fields}
    extra_candidates: list[str] = []
    for col in df.columns:
        nk = _normalized_header_key(col)
        if nk not in schema_nf:
            extra_candidates.append(str(col))

    rows_out: list[dict[str, Any]] = []
    extras_by_row: list[list[tuple[str, str]]] = []
    for _, series in df.iterrows():
        mapped: dict[str, Any] = {}
        for sf in payload.schema_fields:
            nk = _normalized_header_key(sf.name)
            src_col = lookup.get(nk)
            raw = _coerce_cell_scalar(series[src_col]) if src_col is not None else None
            mapped[sf.name] = raw
        rows_out.append(mapped)
        pairs: list[tuple[str, str]] = []
        for col in df.columns:
            nk = _normalized_header_key(col)
            if nk in schema_nf:
                continue
            val = _coerce_cell_scalar(series[col])
            if val is None or str(val).strip() == "":
                continue
            pairs.append((str(col), str(val)))
        extras_by_row.append(pairs[:MAX_EXTRA_COLS_IN_TEXT])

    telemetry = {
        "tabular_column_map": lookup,
        "extra_spreadsheet_columns": extra_candidates[:MAX_EXTRA_COLS_IN_TEXT],
        "row_count": len(rows_out),
    }
    return rows_out, extras_by_row, telemetry


def _read_tabular_bytes(
    payload: ExtractPayload,
    file_bytes: bytes,
) -> tuple[list[dict[str, Any]], list[list[tuple[str, str]]], dict[str, Any]] | None:
    name = payload.file_name.strip().lower()
    bio = BytesIO(file_bytes)
    try:
        if name.endswith(".csv"):
            df = pd.read_csv(bio)
        elif name.endswith(".xlsx") or name.endswith(".xlsm"):
            df = pd.read_excel(bio, engine="openpyxl")
        elif name.endswith(".tsv"):
            df = pd.read_csv(bio, sep="\t")
        else:
            return None
    except Exception:
        return None
    if df is None or df.empty:
        return None
    df = df.dropna(axis=1, how="all")
    if df.empty:
        return None
    rows, extras, tel = _map_dataframe_to_schema_rows(df, payload)
    return rows, extras, {"format": "tabular", **tel}


def _split_text_chunks(text: str, chunk_size: int, chunk_overlap: int) -> list[str]:
    t = (text or "").strip()
    if not t:
        return []
    size = max(200, int(chunk_size))
    overlap = max(0, min(int(chunk_overlap), size // 2))
    chunks: list[str] = []
    start = 0
    n = len(t)
    while start < n:
        end = min(n, start + size)
        piece = t[start:end].strip()
        if piece:
            chunks.append(piece)
        if end >= n:
            break
        start = end - overlap if overlap else end
    return chunks


def _pdf_text_pages(file_bytes: bytes) -> list[tuple[int, str]]:
    try:
        from pypdf import PdfReader
    except Exception:
        return []
    try:
        reader = PdfReader(BytesIO(file_bytes))
    except Exception:
        return []
    out: list[tuple[int, str]] = []
    for i, page in enumerate(reader.pages):
        try:
            txt = page.extract_text() or ""
        except Exception:
            txt = ""
        cleaned = txt.strip()
        if cleaned:
            out.append((i + 1, cleaned))
    return out


def _row_to_chunk_text(payload: ExtractPayload, row: dict[str, Any], extra_cols: list[tuple[str, str]]) -> str:
    lines = [f"{f.name}: {row.get(f.name, '')}" for f in payload.schema_fields]
    if extra_cols:
        lines.append("---")
        for k, v in extra_cols[:MAX_EXTRA_COLS_IN_TEXT]:
            lines.append(f"{k}: {v}")
    return "\n".join(lines)


def _slice_row_metadata(row: dict[str, Any], *, max_keys: int) -> dict[str, Any]:
    meta: dict[str, Any] = {}
    i = 0
    for key, val in row.items():
        if i >= max_keys:
            break
        if val is None:
            continue
        sk = str(key)[:200]
        meta[f"field_{sk[:80]}"] = val
        i += 1
    return meta


class ExtractionService:
    def __init__(self, docling_service: DoclingService | None = None):
        self._docling = docling_service or DoclingService()

    def extract(
        self,
        payload: ExtractPayload,
        *,
        file_bytes: bytes | None = None,
        mime_hint: str = "",
    ) -> tuple[ExtractResult, list[dict[str, Any]], dict[str, Any]]:
        docling_blocks: list[DoclingBlock] = []
        docling_telemetry: dict[str, Any] = {
            "provider": "disabled",
            "remote_enabled": False,
            "fallback_reason": "include_docling_blocks_false",
        }
        if payload.options.include_docling_blocks:
            docling_blocks, docling_telemetry = self._docling.parse(payload)

        source_telemetry: dict[str, Any] = {
            "bytes_len": len(file_bytes) if file_bytes else 0,
            "mime_hint": (mime_hint or "").split(";")[0].strip(),
        }
        raw_rows: list[dict[str, Any]] = []
        tabular_meta: dict[str, Any] | None = None
        tabular_extras_by_row: list[list[tuple[str, str]]] = []

        if file_bytes:
            tab = _read_tabular_bytes(payload, file_bytes)
            if tab is not None:
                raw_rows, tabular_extras_by_row, tabular_meta = tab
                source_telemetry["tabular"] = tabular_meta
                source_telemetry["structured_source"] = "spreadsheet"
            elif payload.file_name.strip().lower().endswith(".pdf") or "pdf" in (mime_hint or "").lower():
                source_telemetry["structured_source"] = "pdf_text_chunks"
            else:
                source_telemetry["structured_source"] = "unparsed_no_tabular_match"

        validation = validate_rows_against_schema(payload.schema_fields, raw_rows)
        warnings = [
            f"row={item.row_index} validation_failed issues={len(item.issues)}"
            for item in validation.invalid_rows
        ]

        headers = [f.name for f in payload.schema_fields]
        rows = [[str(item.get(col, "")) for col in headers] for item in validation.valid_rows]

        pages: list[ExtractedPageData] = []
        if payload.options.include_extracted_pages:
            if raw_rows and tabular_meta is not None:
                extras_list = tabular_meta.get("extra_spreadsheet_columns") or []
                invalid_ix = {it.row_index for it in validation.invalid_rows}
                vector_i = 0
                embedded = 0
                valid_ord = 0
                for row_index, _raw in enumerate(raw_rows):
                    if row_index in invalid_ix:
                        continue
                    if embedded >= MAX_TABULAR_ROWS_FOR_VECTORS:
                        break
                    if valid_ord >= len(validation.valid_rows):
                        break
                    coerced = validation.valid_rows[valid_ord]
                    valid_ord += 1
                    extra = tabular_extras_by_row[row_index] if row_index < len(tabular_extras_by_row) else []
                    content = _row_to_chunk_text(payload, coerced, extra)
                    slim_meta = _slice_row_metadata(coerced, max_keys=MAX_CHROMA_METADATA_KEYS_FROM_ROW)
                    pages.append(
                        ExtractedPageData(
                            source_file=payload.file_name,
                            page_number=1,
                            chunk_index=vector_i,
                            content=content,
                            bbox=_mock_page_bbox(vector_i, max(embedded + 1, 1)),
                            metadata={
                                "source_file": payload.file_name,
                                "extract_method": "tabular_row",
                                "row_index": row_index,
                                "extra_column_names_json": json.dumps(extras_list, ensure_ascii=True)[
                                    :8000
                                ],
                                **slim_meta,
                            },
                        )
                    )
                    vector_i += 1
                    embedded += 1
                valid_tabular_rows = sum(1 for i in range(len(raw_rows)) if i not in invalid_ix)
                if valid_tabular_rows > embedded:
                    warnings.append(
                        f"tabular_row_vector_cap exceeded={MAX_TABULAR_ROWS_FOR_VECTORS}",
                    )
            elif file_bytes and (
                payload.file_name.strip().lower().endswith(".pdf") or "pdf" in (mime_hint or "").lower()
            ):
                page_texts = _pdf_text_pages(file_bytes)
                if not page_texts:
                    warnings.append("pdf_text_extract_empty_or_unreadable")
                chunk_index = 0
                cs = payload.options.chunk_size
                ov = payload.options.chunk_overlap
                for page_no, ptext in page_texts:
                    for piece in _split_text_chunks(ptext, cs, ov):
                        pages.append(
                            ExtractedPageData(
                                source_file=payload.file_name,
                                page_number=page_no,
                                chunk_index=chunk_index,
                                content=piece,
                                bbox=_mock_page_bbox(chunk_index, max(1, chunk_index + 1)),
                                metadata={
                                    "source_file": payload.file_name,
                                    "extract_method": "pypdf_text",
                                    "page_number": page_no,
                                },
                            )
                        )
                        chunk_index += 1
                source_telemetry["pdf_pages_with_text"] = len(page_texts)
                source_telemetry["pdf_text_chunks"] = chunk_index
            elif not file_bytes:
                warnings.append("no_document_bytes_structured_rows_skipped")

        result = ExtractResult(
            headers=headers,
            rows=rows,
            json_records=validation.valid_rows,
            docling_blocks=docling_blocks,
            extracted_pages=pages,
            warnings=warnings,
        )
        telemetry = {
            "docling": docling_telemetry,
            "dynamic_schema": {
                "valid_rows": len(validation.valid_rows),
                "invalid_rows": len(validation.invalid_rows),
            },
            "source": source_telemetry,
        }
        return result, validation.valid_rows, telemetry
