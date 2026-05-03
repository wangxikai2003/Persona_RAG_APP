"""将 Realtime WS 上的 base64 音频分片解码为 float32 PCM 单声道 16 kHz（供本地 Whisper）。支持内联 WAV / 系统 ffmpeg 转容器轨。"""

from __future__ import annotations

import base64
import io
import math
import shutil
import subprocess
import wave
from typing import Optional, Tuple

import numpy as np

_TARGET_SR = 16_000


def decode_audio_payload_to_float32_mono_16k(
    audio_base64: str,
    mime_type: str,
) -> Optional[np.ndarray]:
    try:
        raw = base64.b64decode(audio_base64)
    except Exception:
        return None
    if not raw:
        return None

    mime_lower = (mime_type or "").lower().split(";")[0].strip()
    pcm_int16: Optional[np.ndarray] = None
    sr_in = _TARGET_SR

    if raw[:4] == b"RIFF" and raw[8:12] == b"WAVE":
        pcm_int16, sr_in = _read_wav_int16_mono(raw)
    elif mime_lower in {"audio/wav", "audio/x-wav", "audio/wave"}:
        pcm_int16, sr_in = _read_wav_int16_mono(raw)
    else:
        wav_out = _ffmpeg_to_wav_s16le_mono_16k(raw)
        if wav_out:
            pcm_int16, sr_in = _read_wav_int16_mono(wav_out)

    if pcm_int16 is None or pcm_int16.size == 0:
        return None

    x = pcm_int16.astype(np.float32) / 32768.0
    x = np.clip(x, -1.0, 1.0)
    if sr_in != _TARGET_SR:
        x = linear_resample_f32_mono(x, sr_in, _TARGET_SR)
    return x


def _read_wav_int16_mono(data: bytes) -> Tuple[np.ndarray, int]:
    """仅支持 PCM_S16 LE；立体声降为单声道均值。"""
    with wave.open(io.BytesIO(data), "rb") as wf:
        sr = wf.getframerate()
        n_frames = wf.getnframes()
        n_ch = wf.getnchannels()
        sample_width = wf.getsampwidth()
        if sample_width != 2:
            return np.zeros(0, dtype=np.int16), sr
        raw_frames = wf.readframes(n_frames)
    arr = np.frombuffer(raw_frames, dtype=np.int16)
    if n_ch > 1:
        arr = arr.reshape(-1, n_ch).mean(axis=1).astype(np.int16)
    return arr, sr


def _ffmpeg_to_wav_s16le_mono_16k(raw_input: bytes) -> Optional[bytes]:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        return None
    try:
        proc = subprocess.run(
            [
                ffmpeg,
                "-nostdin",
                "-hide_banner",
                "-loglevel",
                "error",
                "-i",
                "pipe:0",
                "-f",
                "wav",
                "-acodec",
                "pcm_s16le",
                "-ac",
                "1",
                "-ar",
                str(_TARGET_SR),
                "pipe:1",
            ],
            input=raw_input,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
            timeout=35,
        )
    except subprocess.SubprocessTimeoutExpired:
        return None
    if proc.returncode != 0:
        return None
    out = proc.stdout or b""
    return out if out.startswith(b"RIFF") else None


def linear_resample_f32_mono(x: np.ndarray, sr_in: int, sr_out: int) -> np.ndarray:
    if sr_in <= 0 or sr_out <= 0:
        return x
    if sr_in == sr_out:
        return x
    dur = len(x) / float(sr_in)
    n_out = max(1, int(math.ceil(dur * sr_out)))
    t_in = np.linspace(0.0, dur, num=len(x), endpoint=False, dtype=np.float64)
    t_out = np.linspace(0.0, dur, num=n_out, endpoint=False, dtype=np.float64)
    return np.interp(t_out, t_in, x.astype(np.float64)).astype(np.float32)


def whisper_language_token(language_hint: Optional[str]) -> Optional[str]:
    if not language_hint:
        return None
    h = language_hint.strip().lower()
    if h.startswith("zh") or h in {"yue", "cantonese", "cmn"}:
        return "zh"
    if h.startswith("en"):
        return "en"
    if h.startswith("ja"):
        return "ja"
    if h.startswith("ko"):
        return "ko"
    if len(h) == 2 and h.isalpha():
        return h
    return None
