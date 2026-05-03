import type { RealtimeInboundEvent } from '../types';
import { STRICT_BACKEND_CONTRACT } from './api';
import { formatRoroWsFailureSurface } from './roroWsFormat';

type Handler = (event: RealtimeInboundEvent) => void;
export type RealtimeWsContractMeta = { requestId?: string; code?: string };
type ErrorHandler = (reason: string, meta?: RealtimeWsContractMeta) => void;
type StatusHandler = (status: string) => void;

type AudioChunkMessage = {
  request_id: string;
  action: 'audio_chunk';
  payload: {
    session_id: string;
    chunk_id: string;
    audio_base64: string;
    audio_offset_ms: number;
    mime_type: string;
    sample_rate: number;
    channels: number;
    /** 非 PCM16：`webm_opus` 与 MediaRecorder 容器轨一致（Phase 1 契约）。 */
    audio_encoding: 'webm_opus';
  };
};

export class RealtimeWsClient {
  private socket: WebSocket | null = null;
  private url: string;
  private onMessage: Handler;
  private onContractError?: ErrorHandler;
  private onStatus?: StatusHandler;
  private sessionId: string;
  private pingTimer: ReturnType<typeof setInterval> | null = null;
  private pingSentAt = 0;
  private pongTimeoutTimer: ReturnType<typeof setTimeout> | null = null;
  private audioQueue: AudioChunkMessage[] = [];
  private readonly maxAudioQueue = 48;
  private readonly maxBufferedAmount = 512 * 1024;
  private flushAudioTimer: ReturnType<typeof setTimeout> | null = null;

  constructor(
    url: string,
    onMessage: Handler,
    onContractError?: ErrorHandler,
    onStatus?: StatusHandler,
    sessionId = 'session-1',
  ) {
    this.url = url;
    this.onMessage = onMessage;
    this.onContractError = onContractError;
    this.onStatus = onStatus;
    this.sessionId = sessionId;
  }

  setSessionId(sessionId: string) {
    this.sessionId = sessionId;
  }

  connect() {
    this.onStatus?.('connecting');
    this.socket = new WebSocket(this.url);
    this.socket.onopen = () => {
      this.onStatus?.('connected');
      this.startPing();
      this.scheduleFlushAudioQueue(0);
    };
    this.socket.onmessage = (event) => {
      try {
        const raw = JSON.parse(event.data) as unknown;
        if (!raw || typeof raw !== 'object') {
          throw new Error('INVALID_REALTIME_WS_PAYLOAD');
        }
        const obj = raw as Record<string, unknown>;
        /** 直通旧版 `{ type, payload }`，与带 `ok` 的 WS 外层信封区分 */
        if (!('ok' in obj)) {
          this.onMessage(obj as RealtimeInboundEvent);
          return;
        }
        const parsed = obj as {
          ok: boolean;
          request_id?: string;
          error?: { code?: string; message?: string };
          data: {
            event: string;
            segment?: {
              segment_id: string;
              transcript: string;
              translation?: string;
              speaker?: string;
              start_ms: number;
              end_ms: number;
            };
            anchor_id?: string;
            document_id?: string;
            audio_offset_ms?: number;
          };
        };
        if (!parsed.ok) {
          if (STRICT_BACKEND_CONTRACT) {
            const surf = formatRoroWsFailureSurface(parsed as Record<string, unknown>);
            this.onContractError?.(surf.display, {
              requestId: surf.requestId,
              code: surf.code,
            });
            return;
          }
          return;
        }

        const data = parsed.data as Record<string, unknown>;

        if (data.event === 'transcript.pending') {
          const off = data.audio_offset_ms;
          const cid = data.chunk_id;
          if (typeof off !== 'number' || typeof cid !== 'string') {
            throw new Error('REALTIME_WS_PENDING_INVALID');
          }
          this.onMessage({
            type: 'transcript.partial',
            payload: {
              segmentId: '__asr-pending',
              offsetMs: off,
              text: `… 正在转写（约 ${Math.round(off / 1000)}s · ${cid.slice(0, 12)}…）…`,
              lang: '*',
              speaker: 'ASR',
            },
          });
          return;
        }

        if (data.event === 'transcript.final') {
          const segment = data.segment as
            | {
                segment_id: string;
                transcript: string;
                translation?: string;
                speaker?: string;
                start_ms: number;
                end_ms: number;
              }
            | undefined;
          if (!segment || typeof segment.transcript !== 'string') {
            throw new Error('REALTIME_WS_MISSING_SEGMENT');
          }
          this.onMessage({
            type: 'transcript.final',
            payload: {
              segmentId: segment.segment_id,
              startMs: segment.start_ms,
              endMs: segment.end_ms,
              text: segment.transcript,
              translation: segment.translation ?? '',
              speaker: typeof segment.speaker === 'string' ? segment.speaker : 'SPEAKER',
            },
          });
          return;
        }

        if (data.event === 'note.anchor.accepted') {
          if (typeof data.document_id !== 'string' || typeof data.audio_offset_ms !== 'number') {
            throw new Error('REALTIME_WS_INVALID_ANCHOR_ACK');
          }
          this.onMessage({
            type: 'note.anchor.accepted',
            payload: {
              anchorId: typeof data.anchor_id === 'string' ? data.anchor_id : '',
              documentId: data.document_id,
              audioOffsetMs: data.audio_offset_ms,
            },
          });
          return;
        }

        if (data.event === 'pong') {
          this.handlePong();
          return;
        }

        if (STRICT_BACKEND_CONTRACT) {
          throw new Error('INVALID_REALTIME_WS_PAYLOAD');
        }
      } catch (error) {
        if (STRICT_BACKEND_CONTRACT) {
          this.onContractError?.(
            error instanceof Error ? error.message : 'REALTIME_WS_CONTRACT_ERROR',
          );
          return;
        }
      }
    };
    this.socket.onerror = () => {
      this.onStatus?.('error');
    };
    this.socket.onclose = () => {
      this.stopPing();
      this.onStatus?.('closed');
    };
  }

  sendAudioChunk(payload: {
    chunkId: string;
    audioBase64: string;
    offsetMs: number;
    mimeType?: string;
    sampleRate?: number;
    channels?: number;
  }) {
    const msg: AudioChunkMessage = {
      request_id: crypto.randomUUID(),
      action: 'audio_chunk',
      payload: {
        session_id: this.sessionId,
        chunk_id: payload.chunkId,
        audio_base64: payload.audioBase64,
        audio_offset_ms: payload.offsetMs,
        mime_type: payload.mimeType ?? 'audio/webm;codecs=opus',
        sample_rate: payload.sampleRate ?? 16000,
        channels: payload.channels ?? 1,
        audio_encoding: 'webm_opus',
      },
    };
    if (this.audioQueue.length >= this.maxAudioQueue) {
      this.audioQueue.shift();
      this.onStatus?.('audio_queue_drop');
    }
    this.audioQueue.push(msg);
    if (this.socket?.readyState === WebSocket.OPEN) {
      this.drainAudioQueue();
    }
  }

  sendNoteAnchor(payload: { noteId: string; text: string; offsetMs: number; docVersion: number }) {
    this.send({
      request_id: crypto.randomUUID(),
      action: 'note_anchor_upsert',
      payload: {
        session_id: this.sessionId,
        document_id: `doc-${payload.docVersion}`,
        audio_offset_ms: payload.offsetMs,
        anchor_id: payload.noteId,
        note_text: payload.text,
        source: 'tiptap_on_update',
      },
    });
  }

  close() {
    this.stopPing();
    this.clearPongTimeout();
    this.clearFlushAudioTimer();
    this.audioQueue = [];
    this.socket?.close();
    this.socket = null;
  }

  private startPing() {
    this.stopPing();
    this.pingTimer = setInterval(() => {
      this.pingSentAt = Date.now();
      this.send({
        request_id: crypto.randomUUID(),
        action: 'ping',
        payload: {},
      });
      this.clearPongTimeout();
      this.pongTimeoutTimer = setTimeout(() => {
        this.onStatus?.('heartbeat_timeout');
      }, 9000);
    }, 12000);
  }

  private stopPing() {
    if (this.pingTimer) {
      clearInterval(this.pingTimer);
      this.pingTimer = null;
    }
  }

  private handlePong() {
    const latency = this.pingSentAt > 0 ? Math.max(0, Date.now() - this.pingSentAt) : 0;
    this.clearPongTimeout();
    this.onStatus?.(`pong:${latency}`);
  }

  private clearPongTimeout() {
    if (this.pongTimeoutTimer) {
      clearTimeout(this.pongTimeoutTimer);
      this.pongTimeoutTimer = null;
    }
  }

  private clearFlushAudioTimer() {
    if (this.flushAudioTimer) {
      clearTimeout(this.flushAudioTimer);
      this.flushAudioTimer = null;
    }
  }

  private scheduleFlushAudioQueue(delayMs: number, replace = false) {
    if (this.flushAudioTimer && !replace) return;
    if (this.flushAudioTimer) {
      clearTimeout(this.flushAudioTimer);
      this.flushAudioTimer = null;
    }
    this.flushAudioTimer = setTimeout(() => {
      this.flushAudioTimer = null;
      this.drainAudioQueue();
    }, delayMs);
  }

  private drainAudioQueue() {
    const ws = this.socket;
    if (!ws || ws.readyState !== WebSocket.OPEN) return;
    while (this.audioQueue.length > 0) {
      if (ws.bufferedAmount > this.maxBufferedAmount) {
        this.onStatus?.('audio_backpressure');
        this.scheduleFlushAudioQueue(40, true);
        return;
      }
      const msg = this.audioQueue[0];
      try {
        ws.send(JSON.stringify(msg));
        this.audioQueue.shift();
      } catch {
        this.onStatus?.('audio_send_retry');
        this.scheduleFlushAudioQueue(80, true);
        return;
      }
    }
  }

  private send(data: unknown) {
    if (this.socket?.readyState === WebSocket.OPEN) {
      this.socket.send(JSON.stringify(data));
    }
  }
}
