from __future__ import annotations

from pathlib import Path

from app.services.local_faster_whisper_asr import resolve_local_whisper_model_arg


def test_resolve_hf_size_tokens() -> None:
    assert resolve_local_whisper_model_arg("tiny") == ("size", "tiny")
    assert resolve_local_whisper_model_arg("base.en") == ("size", "base.en")
    assert resolve_local_whisper_model_arg("  small  ") == ("size", "small")


def test_resolve_path_explicit(tmp_path: Path) -> None:
    d = tmp_path / "ct2_snap"
    d.mkdir()
    k, ref = resolve_local_whisper_model_arg(str(d))
    assert k == "path"
    assert Path(ref).resolve() == d.resolve()


def test_resolve_relative_with_models_root(tmp_path: Path) -> None:
    d = tmp_path / "models" / "w"
    d.mkdir(parents=True)
    k, ref = resolve_local_whisper_model_arg("./w", models_root=str(tmp_path / "models"))
    assert k == "path"
    assert Path(ref).resolve() == d.resolve()
