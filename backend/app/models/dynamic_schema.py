from __future__ import annotations

import re
from typing import Any, Final

from pydantic import BaseModel, ConfigDict, Field, ValidationError, create_model

from app.models.maidx import SchemaField

FIELD_TYPE_MAP: dict[str, type[Any]] = {
    "string": str,
    "number": float,
    "boolean": bool,
    "date": str,
}

ALLOWED_SCHEMA_FIELD_TYPES: Final[tuple[str, ...]] = tuple(sorted(FIELD_TYPE_MAP.keys()))


class FieldValidationIssue(BaseModel):
    model_config = ConfigDict(extra="forbid")

    field: str
    message: str
    error_type: str


class RowValidationIssue(BaseModel):
    model_config = ConfigDict(extra="forbid")

    row_index: int
    issues: list[FieldValidationIssue]
    input_data: dict[str, Any]


class DynamicValidationResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    valid_rows: list[dict[str, Any]] = Field(default_factory=list)
    invalid_rows: list[RowValidationIssue] = Field(default_factory=list)


class DynamicModelBundle(BaseModel):
    model_name: str
    normalized_to_origin: dict[str, str]
    origin_to_normalized: dict[str, str]
    dynamic_model: type[BaseModel]

    model_config = ConfigDict(arbitrary_types_allowed=True, extra="forbid")


def _normalize_field_name(raw_name: str, fallback_index: int) -> str:
    normalized = re.sub(r"[^\w]+", "_", raw_name.strip().lower(), flags=re.UNICODE)
    normalized = normalized.strip("_")
    if not normalized:
        normalized = f"field_{fallback_index}"
    if normalized[0].isdigit():
        normalized = f"field_{normalized}"
    return normalized


def build_dynamic_row_model(
    schema_fields: list[SchemaField],
    model_name: str = "DynamicExtractRow",
) -> DynamicModelBundle:
    """将 `SchemaField` 转为 Pydantic 行模型；重复展示名会规范化为 `field_0`, `field_0_1` 等内部键。
    用户侧请求须先通过 `ExtractPayload` 唯一性校验（忽略大小写），避免列语义歧义进入抽取。"""
    if not schema_fields:
        raise ValueError("schema_fields must not be empty")

    normalized_to_origin: dict[str, str] = {}
    origin_to_normalized: dict[str, str] = {}
    counters: dict[str, int] = {}
    model_fields: dict[str, tuple[type[Any], Field]] = {}

    for index, item in enumerate(schema_fields):
        base_name = _normalize_field_name(item.name, index)
        current_count = counters.get(base_name, 0)
        counters[base_name] = current_count + 1
        normalized_name = base_name if current_count == 0 else f"{base_name}_{current_count}"

        py_type = FIELD_TYPE_MAP.get(item.type, str)
        default_value = ... if item.required else None
        model_fields[normalized_name] = (
            py_type,
            Field(
                default=default_value,
                alias=item.name,
                description=item.description,
            ),
        )
        normalized_to_origin[normalized_name] = item.name
        origin_to_normalized[item.name] = normalized_name

    dynamic_model = create_model(  # type: ignore[call-overload]
        model_name,
        __config__=ConfigDict(populate_by_name=True, extra="forbid"),
        **model_fields,
    )

    return DynamicModelBundle(
        model_name=model_name,
        normalized_to_origin=normalized_to_origin,
        origin_to_normalized=origin_to_normalized,
        dynamic_model=dynamic_model,
    )


def validate_rows_against_schema(
    schema_fields: list[SchemaField],
    rows: list[dict[str, Any]],
    model_name: str = "DynamicExtractRow",
) -> DynamicValidationResult:
    bundle = build_dynamic_row_model(schema_fields=schema_fields, model_name=model_name)
    result = DynamicValidationResult()

    for index, row in enumerate(rows):
        try:
            parsed = bundle.dynamic_model.model_validate(row)
            result.valid_rows.append(parsed.model_dump(by_alias=True))
        except ValidationError as exc:
            issues: list[FieldValidationIssue] = []
            for error in exc.errors():
                loc = error.get("loc", ())
                field = str(loc[0]) if loc else "unknown"
                field_alias = bundle.normalized_to_origin.get(field, field)
                issues.append(
                    FieldValidationIssue(
                        field=field_alias,
                        message=error.get("msg", "validation error"),
                        error_type=error.get("type", "value_error"),
                    )
                )
            result.invalid_rows.append(
                RowValidationIssue(row_index=index, issues=issues, input_data=row)
            )

    return result
