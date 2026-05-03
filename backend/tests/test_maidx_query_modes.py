"""maidx_query_modes：库级 chunk 过滤、三主模式 × retrieval_focus（及九合一兼容）。"""

import pytest

from app.models.db import DatabaseRecord, DocumentRecord
from app.services.maidx_query_modes import (
    MAIDX_COMPOUND_MODES,
    MAIDX_PRIMARY_MODES,
    compound_mode,
    filter_chunks_for_database,
    is_database_catalog_empty,
    maidx_temperature_for_primary,
    parse_maidx_rag_payload,
    retrieval_focus_api,
    split_maidx_mode,
)


def test_filter_chunks_global_when_database_none() -> None:
    chunks = [
        {"chunk_id": "1", "content": "x", "metadata": {"source_file": "other.pdf"}},
    ]
    assert len(filter_chunks_for_database(chunks, None, 10)) == 1


def test_filter_chunks_empty_when_database_has_no_documents() -> None:
    db = DatabaseRecord(
        database_id="db-x",
        name="Empty",
        description="",
        embedding_model="m",
        documents=[],
    )
    chunks = [{"chunk_id": "1", "content": "x", "metadata": {"source_file": "a.pdf"}}]
    assert filter_chunks_for_database(chunks, db, 10) == []


def test_filter_chunks_no_fallback_when_no_filename_match() -> None:
    db = DatabaseRecord(
        database_id="db-x",
        name="N",
        description="",
        embedding_model="m",
        documents=[
            DocumentRecord(document_id="d1", file_name="sheet.xlsx"),
        ],
    )
    chunks = [
        {"chunk_id": "1", "content": "wrong", "metadata": {"source_file": "other.pdf"}},
        {"chunk_id": "2", "content": "ok", "metadata": {"source_file": "sheet.xlsx"}},
    ]
    out = filter_chunks_for_database(chunks, db, 10)
    assert len(out) == 1
    assert out[0]["content"] == "ok"


def test_is_database_catalog_empty_true() -> None:
    db = DatabaseRecord(
        database_id="db-x",
        name="N",
        description="",
        embedding_model="m",
        documents=[],
    )
    assert is_database_catalog_empty(db) is True


def test_is_database_catalog_empty_false() -> None:
    db = DatabaseRecord(
        database_id="db-x",
        name="N",
        description="",
        embedding_model="m",
        documents=[
            DocumentRecord(document_id="d1", file_name="a.pdf"),
        ],
    )
    assert is_database_catalog_empty(db) is False


@pytest.mark.parametrize("mode", MAIDX_COMPOUND_MODES)
def test_parse_legacy_compound_roundtrip(mode: str) -> None:
    parsed = parse_maidx_rag_payload({"mode": mode})
    assert parsed is not None
    primary, intr = parsed
    assert compound_mode(primary, intr) == mode


@pytest.mark.parametrize("mode", MAIDX_PRIMARY_MODES)
def test_primary_defaults_hybrid(mode: str) -> None:
    assert parse_maidx_rag_payload({"mode": mode}) == (mode, "both")


@pytest.mark.parametrize(
    "raw,expect_primary",
    [
        ("QUICK_QUERY", "quick_query"),
        ("precise", "precise_query"),
        ("report", "report"),
        ("qq", "quick_query"),
    ],
)
def test_primary_aliases(raw: str, expect_primary: str) -> None:
    parsed = parse_maidx_rag_payload({"mode": raw})
    assert parsed == (expect_primary, "both")


def test_retrieval_focus_sql_vector_synonyms() -> None:
    assert parse_maidx_rag_payload(
        {"mode": "precise_query", "retrieval_focus": "structured"},
    ) == ("precise_query", "sql")
    assert parse_maidx_rag_payload(
        {"mode": "report", "retrieval_focus": "document"},
    ) == ("report", "vector")


def test_legacy_compound_ignores_stray_retrieval_focus() -> None:
    assert parse_maidx_rag_payload(
        {"mode": "quick_query_vector", "retrieval_focus": "structured"},
    ) == ("quick_query", "vector")


def test_invalid_retrieval_focus() -> None:
    assert parse_maidx_rag_payload({"mode": "quick_query", "retrieval_focus": "bogus"}) is None


def test_invalid_mode() -> None:
    assert parse_maidx_rag_payload({"mode": "fancy_mode"}) is None


@pytest.mark.parametrize(
    "mode,work,sfx",
    [
        ("quick_query_sql", "quick_query", "sql"),
        ("quick_query_vector", "quick_query", "vector"),
        ("precise_query_both", "precise_query", "both"),
        ("report_sql", "report", "sql"),
        ("report_both", "report", "both"),
    ],
)
def test_split_maidx_mode_compat(mode: str, work: str, sfx: str) -> None:
    assert split_maidx_mode(mode) == (work, sfx)


def test_retrieval_focus_api_mapping() -> None:
    assert retrieval_focus_api("sql") == "structured"
    assert retrieval_focus_api("vector") == "document"
    assert retrieval_focus_api("both") == "hybrid"


def test_maidx_temperature_report_higher_than_precise() -> None:
    assert maidx_temperature_for_primary("report") > maidx_temperature_for_primary("precise_query")
