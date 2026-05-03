from __future__ import annotations

import base64
import io
import wave

import numpy as np

from app.services.audio_payload_decode import (
    decode_audio_payload_to_float32_mono_16k,
    whisper_language_token,
)


def _pcm_wav_mono_16k(s16: np.ndarray) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(16_000)
        wf.writeframes(s16.astype(np.int16).tobytes())
    return buf.getvalue()


def test_decode_wav_roundtrip_and_normalized_range() -> None:
    pcm = np.zeros(8000, dtype=np.int16)
    pcm[1000:2000] = 8000
    wav = _pcm_wav_mono_16k(pcm)
    b64 = base64.b64encode(wav).decode("ascii")

    decoded = decode_audio_payload_to_float32_mono_16k(b64, "audio/wav")
    assert decoded is not None
    assert decoded.dtype == np.float32
    assert decoded.shape == (8000,)
    assert float(decoded.min()) >= -1.0
    assert float(decoded.max()) <= 1.0


def test_whisper_language_token_maps_zh_hints() -> None:
    assert whisper_language_token(None) is None
    assert whisper_language_token("zh-CN") == "zh"
    assert whisper_language_token("yue") == "zh"
    assert whisper_language_token("EN-us") == "en"
