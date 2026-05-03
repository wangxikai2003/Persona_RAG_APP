"""可变列 schema 抽取：tabular 字节驱动 json / chunk / metadata（无 mock_* 常量）."""

from __future__ import annotations

from app.models.maidx import ExtractPayload, SchemaField
from app.services.extraction_service import ExtractionService


def _payload(schema: list[SchemaField], file_name: str) -> ExtractPayload:
    return ExtractPayload(file_name=file_name, schema=list(schema))


def test_csv_extra_columns_roundtrip_in_chunk_text() -> None:
    svc = ExtractionService()
    csv_body = (
        "Department,Cost Code,Approver\nEngineering,E-771205,Dr Rivera\nAccounting,A-8899,S Lee\n"
    )
    payload = _payload(
        [
            SchemaField(name="Approver", type="string", required=True),
            SchemaField(name="Department", type="string", required=True),
        ],
        "cost_rollups.csv",
    )
    result, validated, telemetry = svc.extract(payload, file_bytes=csv_body.encode("utf-8"), mime_hint="text/csv")
    assert len(validated) == 2
    assert validated[0]["Department"] == "Engineering"
    assert validated[1]["Approver"] == "S Lee"

    chunks = [(p.content, p.metadata) for p in result.extracted_pages]
    assert any("Department: Accounting" in c for c, _ in chunks)
    meta0 = chunks[0][1]
    assert meta0.get("extract_method") == "tabular_row"
    raw_extra = meta0.get("extra_column_names_json") or ""
    assert "Cost Code" in raw_extra

    tel = telemetry.get("source", {})
    assert tel.get("structured_source") == "spreadsheet"
    extra_cols = tel.get("tabular", {}).get("extra_spreadsheet_columns") or []
    assert "Cost Code" in extra_cols


def test_schema_fields_align_with_pdf_text_chunks(monkeypatch) -> None:
    def _fake_pdf_pages(_file_bytes: bytes) -> list[tuple[int, str]]:
        return [(1, "Hello PDF schema probe line")]

    monkeypatch.setattr(
        "app.services.extraction_service._pdf_text_pages",
        _fake_pdf_pages,
    )

    svc = ExtractionService()
    simple_pdf = b"%PDF-1.4\n%minimal stub body for filename gate\n"
    payload = _payload(
        [
            SchemaField(name="Facility ID", type="string", required=False),
            SchemaField(name="Reading kWh", type="number", required=False),
        ],
        "meter_visit.pdf",
    )
    result, validated, telemetry = svc.extract(
        payload,
        file_bytes=simple_pdf,
        mime_hint="application/pdf",
    )
    assert validated == []
    assert result.rows == []
    assert any("schema probe line" in p.content.lower() for p in result.extracted_pages)
    assert telemetry["source"]["structured_source"] == "pdf_text_chunks"
