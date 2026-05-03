from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field


class AudioChunkPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_id: str = Field(min_length=1, max_length=320)
    chunk_id: str = Field(min_length=1, max_length=160)
    audio_base64: str = Field(min_length=1, max_length=2_000_000)
    audio_offset_ms: int = Field(ge=0, le=86_400_000)
    mime_type: str = Field(default="audio/webm;codecs=opus", min_length=1, max_length=160)
    sample_rate: int = Field(default=16000, gt=0, le=192_000)
    channels: int = Field(default=1, gt=0, le=32)
    language_hint: Optional[str] = Field(default=None, max_length=32)
    audio_encoding: Literal["webm_opus"] = Field(
        default="webm_opus",
        description="Browser MediaRecorder frame; ASR adapts decoding when needed (not raw PCM16).",
    )


class TranscriptSegment(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_id: str
    segment_id: str
    transcript: str
    translation: Optional[str] = None
    speaker: Optional[str] = None
    start_ms: int = Field(ge=0)
    end_ms: int = Field(ge=0)
    confidence: Optional[float] = Field(default=None, ge=0.0, le=1.0)


class EditorAnchorUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_id: str = Field(min_length=1, max_length=320)
    document_id: str = Field(min_length=1, max_length=320)
    audio_offset_ms: int = Field(ge=0, le=86_400_000)
    anchor_id: Optional[str] = Field(default=None, max_length=320)
    note_text: Optional[str] = Field(default=None, max_length=200_000)
    source: Literal["tiptap_on_update", "manual"] = "tiptap_on_update"


class RealtimeAck(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_id: str
    accepted_chunk_id: str
    server_offset_ms: int = Field(ge=0)
    queue_size: int = Field(ge=0)
