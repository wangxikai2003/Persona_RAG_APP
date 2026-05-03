import pytest

from app.models.dynamic_schema import ALLOWED_SCHEMA_FIELD_TYPES, build_dynamic_row_model, validate_rows_against_schema
from app.models.maidx import SchemaField


def test_build_dynamic_model_with_duplicate_names() -> None:
    schema = [
        SchemaField(name="管理费率", description="fee"),
        SchemaField(name="管理费率", description="fee duplicate"),
        SchemaField(name="Risk Level", description="risk", type="string"),
    ]
    bundle = build_dynamic_row_model(schema, model_name="MaidxRow")

    assert bundle.model_name == "MaidxRow"
    assert len(bundle.normalized_to_origin) == 3
    assert "管理费率" in bundle.origin_to_normalized


def test_validate_rows_against_dynamic_schema() -> None:
    schema = [
        SchemaField(name="Fund Manager", type="string", required=True),
        SchemaField(name="Management Fee", type="number"),
        SchemaField(name="Risk Flag", type="boolean"),
    ]
    rows = [
        {
            "Fund Manager": "Alice",
            "Management Fee": 1.2,
            "Risk Flag": True,
        },
        {
            "Fund Manager": "Bob",
            "Management Fee": "bad-number",
            "Risk Flag": "not-bool",
        },
    ]
    result = validate_rows_against_schema(schema, rows)

    assert len(result.valid_rows) == 1
    assert len(result.invalid_rows) == 1
    assert result.valid_rows[0]["Fund Manager"] == "Alice"
    assert result.invalid_rows[0].row_index == 1
    assert len(result.invalid_rows[0].issues) >= 1


def test_build_dynamic_model_rejects_empty_schema() -> None:
    with pytest.raises(ValueError, match="must not be empty"):
        build_dynamic_row_model([])


def test_allowed_schema_field_types_matches_product_lock() -> None:
    assert ALLOWED_SCHEMA_FIELD_TYPES == ("boolean", "date", "number", "string")


def test_validate_rows_detects_extra_fields() -> None:
    schema = [SchemaField(name="Fund Manager", type="string", required=True)]
    rows = [{"Fund Manager": "Alice", "Unexpected": "value"}]
    result = validate_rows_against_schema(schema, rows)

    assert len(result.valid_rows) == 0
    assert len(result.invalid_rows) == 1
