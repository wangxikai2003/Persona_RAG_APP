from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, Generic, Optional, TypeVar, Union
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, model_validator

TData = TypeVar("TData")


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class ErrorObject(BaseModel):
    """RORO 错误载荷：`detail` 为 JSON 对象或省略；禁止把整段 traceback 塞进 `message`。"""

    model_config = ConfigDict(extra="forbid")

    code: str = Field(min_length=1, description="Stable machine-readable code for UI / ops.")
    message: str = Field(min_length=1, description="Human-readable summary; keep concise.")
    detail: Optional[Dict[str, Any]] = Field(
        default=None,
        description="Optional structured context (validation errors, ids, hints). Must be JSON-serializable.",
    )


class RequestEnvelope(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request_id: str = Field(default_factory=lambda: str(uuid4()))
    action: str = Field(min_length=1)
    payload: dict[str, Any] = Field(default_factory=dict)
    context: Optional[Dict[str, Any]] = None


class ResponseEnvelope(BaseModel, Generic[TData]):
    model_config = ConfigDict(extra="forbid")

    ok: bool
    request_id: str
    timestamp: str = Field(default_factory=_utc_now_iso)
    data: Union[TData, Dict[str, Any]] = Field(default_factory=dict)
    error: Optional[ErrorObject] = None

    @model_validator(mode="after")
    def ensure_consistent_state(self) -> "ResponseEnvelope[TData]":
        if self.ok and self.error is not None:
            raise ValueError("error must be null when ok is true")
        if not self.ok and self.error is None:
            raise ValueError("error must be provided when ok is false")
        return self

    @classmethod
    def success(
        cls,
        request_id: str,
        data: Union[TData, Dict[str, Any]],
    ) -> "ResponseEnvelope[TData]":
        return cls(ok=True, request_id=request_id, data=data, error=None)

    @classmethod
    def failure(
        cls,
        request_id: str,
        code: str,
        message: str,
        detail: Optional[Dict[str, Any]] = None,
    ) -> "ResponseEnvelope[TData]":
        return cls(
            ok=False,
            request_id=request_id,
            data={},
            error=ErrorObject(code=code, message=message, detail=detail),
        )
