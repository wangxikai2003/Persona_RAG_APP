import pytest
from pydantic import ValidationError

from app.models.base import RequestEnvelope, ResponseEnvelope


def test_request_envelope_default_payload() -> None:
    req = RequestEnvelope(action="extract")
    assert req.action == "extract"
    assert req.payload == {}
    assert isinstance(req.request_id, str)
    assert req.request_id


def test_response_envelope_success() -> None:
    res = ResponseEnvelope.success(
        request_id="req-1",
        data={"value": 1},
    )
    assert res.ok is True
    assert res.error is None
    assert res.data == {"value": 1}
    assert res.request_id == "req-1"


def test_response_envelope_failure() -> None:
    res = ResponseEnvelope.failure(
        request_id="req-2",
        code="VALIDATION_ERROR",
        message="invalid payload",
        detail={"field": "schema"},
    )
    assert res.ok is False
    assert res.error is not None
    assert res.error.code == "VALIDATION_ERROR"
    assert res.request_id == "req-2"
    assert isinstance(res.error.message, str)
    assert res.error.message == "invalid payload"
    assert res.data == {}


def test_response_success_request_id_echo() -> None:
    """Frontend Gate-0：成功包必须原样透出 request_id。"""
    res = ResponseEnvelope.success(
        request_id="upstream-uuid-abc",
        data={"x": True},
    )
    assert res.ok is True
    assert res.error is None
    assert res.request_id == "upstream-uuid-abc"


def test_response_failure_request_id_echo_and_error_shape() -> None:
    """错误包形状固定：ok/request_id/error.code/error.message/detail。"""
    res = ResponseEnvelope.failure(
        request_id="client-req-7",
        code="RATE_LIMITED",
        message="slow down",
        detail={"retry_after_sec": 2},
    )
    assert res.ok is False
    assert res.request_id == "client-req-7"
    assert res.error is not None
    assert res.error.code == "RATE_LIMITED"
    assert res.error.message == "slow down"
    assert res.error.detail == {"retry_after_sec": 2}


def test_response_envelope_must_match_ok_and_error() -> None:
    with pytest.raises(ValidationError):
        ResponseEnvelope(ok=True, request_id="req-ok", data={}, error={"code": "E", "message": "boom"})

    with pytest.raises(ValidationError):
        ResponseEnvelope(ok=False, request_id="req-fail", data={}, error=None)


def test_failure_envelope_json_dump_preserves_nested_detail() -> None:
    """OpenAPI/RORO：`error.detail` 必须为可被 JSON 消费的对象形态，不散落成字符串。"""
    res = ResponseEnvelope.failure(
        request_id="r-detail-json",
        code="GRAPH_DIVERGED",
        message="local head behind server",
        detail={"hints": ["resync_rest"], "server_version": 42, "nested": {"k": True}},
    )
    payload = res.model_dump(mode="json")
    assert payload["ok"] is False
    assert isinstance(payload["error"]["detail"], dict)
    assert payload["error"]["detail"]["server_version"] == 42
    assert payload["error"]["detail"]["nested"]["k"] is True


def test_failure_without_detail_emits_null_in_json_payload() -> None:
    """失败包未提供 detail 时，JSON 中显式出现 null，便于前端/代理统一解析。"""
    res = ResponseEnvelope.failure(request_id="r-no-detail", code="PLAIN", message="boom")
    payload = res.model_dump(mode="json")
    assert payload["error"]["detail"] is None
