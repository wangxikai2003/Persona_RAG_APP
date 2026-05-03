import json

from app.core.contract_manifest import (
    build_contract_manifest,
    manifest_sidecar_path,
    openapi_canonical_json,
)


def test_openapi_canonical_json_stable_key_order() -> None:
    schema = {"b": 1, "a": 2}
    s = openapi_canonical_json(schema)
    parsed = json.loads(s)
    assert list(parsed.keys()) == ["a", "b"]


def test_build_contract_manifest_shape() -> None:
    schema = {"openapi": "3.1.0", "info": {"title": "t"}}
    m = build_contract_manifest(schema, "9.9.9")
    assert m["contract_version"] == "9.9.9"
    assert m["exported_at"].endswith("+00:00")
    assert m["openapi_sha256"]
    assert len(m["openapi_sha256"]) == 64
    assert "git_sha" in m
    assert "git_dirty" in m


def test_manifest_sidecar_path() -> None:
    p = manifest_sidecar_path(__import__("pathlib").Path("/x/y/openapi.snapshot.json"))
    assert p.name == "openapi.snapshot.manifest.json"
