"""可选本地开源 ASR：faster-whisper（OpenAI Whisper 推理实现）。按需懒加载模型，线程安全串行推断。"""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any, Dict, Literal, Optional, Tuple

from app.core.settings import settings
from app.models.realtime import AudioChunkPayload
from app.services.audio_payload_decode import (
    decode_audio_payload_to_float32_mono_16k,
    whisper_language_token,
)

_model_lock = threading.Lock()
_infer_lock = threading.Lock()
_model_holder: Dict[str, Any] = {}


def resolve_local_whisper_model_arg(
    token: str,
    *,
    models_root: str = "",
) -> tuple[Literal["path", "size"], str]:
    """
    判定 LOCAL_WHISPER_MODEL 是指向 CTranslate2 快照的目录路径，还是 faster-whisper / HF 档名（tiny、base…）。

    相对路径会与 models_root（LOCAL_WHISPER_MODELS_ROOT）拼接后再 resolve。
    """
    t = (token or "").strip()
    if not t:
        return ("size", "")
    root = (models_root or "").strip()
    if t.startswith("~"):
        p = Path(t).expanduser()
        if not p.is_absolute() and root:
            p = Path(root) / p
        return ("path", str(p.resolve()))
    if "/" in t or "\\" in t or t.startswith("."):
        p = Path(t).expanduser()
        if not p.is_absolute() and root:
            p = Path(root) / p
        return ("path", str(p.resolve()))
    return ("size", t)


def transcribe_audio_chunk_payload(
    payload: AudioChunkPayload,
) -> Optional[Tuple[str, dict[str, Any]]]:
    """
    使用 settings.local_whisper_model（目录路径或 tiny/base/small 等档名）推断；未配置则返回 None；
    依赖未安装或加载失败时返回带 telemetry 的空串，供 Tab1 仍然走「定稿」信封而非静默退回 HTTP。
    """
    raw_token = getattr(settings, "local_whisper_model", "").strip()
    if not raw_token:
        return None

    try:
        from faster_whisper import WhisperModel
    except ImportError:
        return "", {
            "asr_provider": "faster_whisper",
            "reason": "missing_faster_whisper_package",
            "hint": 'pip install -e ".[local-asr]"',
        }

    models_root = getattr(settings, "local_whisper_models_root", "") or ""
    kind, ref = resolve_local_whisper_model_arg(raw_token, models_root=models_root)
    if kind == "path" and not Path(ref).is_dir():
        return "", {
            "asr_provider": "faster_whisper",
            "reason": "local_model_path_not_found",
            "path": ref,
            "hint": "Run backend/scripts/install_tab1_local_models.sh or set LOCAL_WHISPER_MODEL to a CT2 snapshot dir",
        }

    cache_key = f"{kind}:{ref}"
    model, load_err = _get_or_create_model(WhisperModel, cache_key, ref)
    if model is None:
        meta: dict[str, Any] = {
            "asr_provider": "faster_whisper",
            "reason": "model_load_failed",
            "model": ref,
        }
        if load_err:
            meta["error"] = load_err
        meta["hint"] = (
            "Check LOCAL_WHISPER_MODEL path, FFmpeg for WebM decode, AVX/cpu torch deps, "
            "and pip install -e \".[local-asr]\""
        )
        return "", meta

    audio = decode_audio_payload_to_float32_mono_16k(payload.audio_base64, payload.mime_type)
    if audio is None or audio.size < 160:  # < ~10 ms @16kHz
        return "", {
            "asr_provider": "faster_whisper",
            "reason": "decode_failed_or_audio_too_short",
            "model": ref,
            "mime_type": payload.mime_type,
        }

    lang = whisper_language_token(payload.language_hint)
    telemetry: dict[str, Any] = {
        "asr_provider": "faster_whisper",
        "model": ref,
        "decode_samples": int(audio.shape[0]),
        "language_requested": lang,
    }

    try:
        kwargs: dict[str, Any] = {
            "beam_size": 1,
            "vad_filter": True,
            "without_timestamps": True,
            "condition_on_previous_text": False,
        }
        if lang:
            kwargs["language"] = lang

        with _infer_lock:
            segments, info = model.transcribe(audio, **kwargs)

        texts = "".join(seg.text.strip() + " " for seg in segments if seg.text.strip()).strip()
        telemetry["whisper_detected_language"] = getattr(info, "language", None)
        telemetry["whisper_probability"] = getattr(info, "language_probability", None)
        return texts, telemetry
    except Exception as exc:  # noqa: BLE001
        telemetry["asr_provider"] = "faster_whisper"
        telemetry["error"] = str(exc).replace("\n", " ")[:220]
        return "", telemetry


def _get_or_create_model(whisper_cls: Any, cache_key: str, ref: str) -> tuple[Optional[Any], Optional[str]]:
    global _model_holder
    with _model_lock:
        cached = _model_holder.get(cache_key)
        if cached is not None:
            return cached, None
        device = getattr(settings, "local_whisper_device", "cpu") or "cpu"
        ctype = getattr(settings, "local_whisper_compute_type", "int8") or "int8"
        try:
            loaded = whisper_cls(ref, device=device, compute_type=ctype)
        except Exception as exc:  # noqa: BLE001
            err = str(exc).replace("\n", " ")[:500]
            return None, err
        _model_holder[cache_key] = loaded
        return loaded, None


def unload_whisper_models() -> None:
    """测试或热重载时可选清空缓存。"""
    global _model_holder
    with _model_lock:
        _model_holder.clear()
