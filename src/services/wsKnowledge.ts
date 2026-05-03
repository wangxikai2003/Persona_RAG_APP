import type { KnowledgeInboundEvent, KnowledgeNode } from '../types';
import { STRICT_BACKEND_CONTRACT } from './api';
import { formatRoroWsFailurePayload } from './roroWsFormat';

type Handler = (event: KnowledgeInboundEvent) => void;
type ErrorHandler = (reason: string) => void;
type StatusHandler = (status: string) => void;

type ReconnectOptions = {
  maxReconnectAttempts?: number;
  reconnectBaseDelayMs?: number;
  reconnectMaxDelayMs?: number;
};

export class KnowledgeWsClient {
  private socket: WebSocket | null = null;
  private url: string;
  private onMessage: Handler;
  private onContractError?: ErrorHandler;
  private onStatus?: StatusHandler;
  private manuallyClosed = false;
  private reconnectAttempts = 0;
  private reconnectTimer: ReturnType<typeof setTimeout> | null = null;
  private maxReconnectAttempts: number;
  private reconnectBaseDelayMs: number;
  private reconnectMaxDelayMs: number;
  private pingTimer: ReturnType<typeof setInterval> | null = null;
  private pingSentAt = 0;
  private pongTimeoutTimer: ReturnType<typeof setTimeout> | null = null;

  constructor(
    url: string,
    onMessage: Handler,
    onContractError?: ErrorHandler,
    onStatus?: StatusHandler,
    options?: ReconnectOptions,
  ) {
    this.url = url;
    this.onMessage = onMessage;
    this.onContractError = onContractError;
    this.onStatus = onStatus;
    this.maxReconnectAttempts = options?.maxReconnectAttempts ?? 6;
    this.reconnectBaseDelayMs = options?.reconnectBaseDelayMs ?? 1000;
    this.reconnectMaxDelayMs = options?.reconnectMaxDelayMs ?? 10000;
  }

  connect() {
    this.manuallyClosed = false;
    this.clearReconnectTimer();
    this.openSocket();
  }

  private openSocket() {
    this.onStatus?.('connecting');
    this.socket = new WebSocket(this.url);
    this.socket.onopen = () => {
      this.reconnectAttempts = 0;
      this.onStatus?.('connected');
      this.startPing();
    };
    this.socket.onmessage = (event) => {
      try {
        const raw = JSON.parse(event.data) as unknown;
        if (!raw || typeof raw !== 'object') {
          throw new Error('INVALID_KNOWLEDGE_WS_PAYLOAD');
        }
        const obj = raw as Record<string, unknown>;
        /** 直通旧版 `{ type, payload }`：与带 `ok` 的 RORO 区分开，便于 TS 收窄。 */
        if (!('ok' in obj)) {
          this.onMessage(obj as KnowledgeInboundEvent);
          return;
        }
        const parsed = obj as {
          ok: boolean;
          request_id?: string;
          error?: { code?: string; message?: string };
          data: {
            event: 'node_upsert' | 'edge_upsert' | 'snapshot_replace' | 'pong';
            graph_version: number;
            nodes: Array<{
              id: string;
              label: string;
              type: string;
              x?: number;
              y?: number;
              summary?: string;
              metadata?: Record<string, unknown>;
            }>;
            edges: Array<{ source?: string; target?: string; from?: string; to?: string }>;
          };
        };
        if (!parsed.ok) {
          if (STRICT_BACKEND_CONTRACT) {
            throw new Error(formatRoroWsFailurePayload(parsed as Record<string, unknown>));
          }
          return;
        }
        const data = parsed.data;
        if (data.event === 'pong') {
          this.handlePong();
          return;
        }
        if (!Array.isArray(data.nodes) || typeof data.graph_version !== 'number') {
          throw new Error('INVALID_KNOWLEDGE_WS_PAYLOAD');
        }
        const edges = Array.isArray(data.edges) ? data.edges : [];
        if (data.event === 'node_upsert') {
          data.nodes.forEach((node) => {
            this.onMessage({
              type: 'graph.node.upsert',
              payload: {
                node: node as KnowledgeNode,
                version: data.graph_version,
              },
            });
          });
          /** MAIDX 等场景在同一 envelope 中带 row→row 边，此前被忽略会导致知识网络缺边 */
          edges.forEach((link) => {
            this.onMessage({
              type: 'graph.link.upsert',
              payload: {
                link: { source: link.source ?? link.from ?? '', target: link.target ?? link.to ?? '' },
                version: data.graph_version,
              },
            });
          });
        } else if (data.event === 'edge_upsert') {
          edges.forEach((link) => {
            this.onMessage({
              type: 'graph.link.upsert',
              payload: {
                link: { source: link.source ?? link.from ?? '', target: link.target ?? link.to ?? '' },
                version: data.graph_version,
              },
            });
          });
        } else {
          this.onMessage({
            type: 'graph.batch',
            payload: {
              nodes: data.nodes as KnowledgeNode[],
              links: edges.map((e) => ({ source: e.source ?? e.from ?? '', target: e.target ?? e.to ?? '' })),
              version: data.graph_version,
            },
          });
        }
      } catch (error) {
        if (STRICT_BACKEND_CONTRACT) {
          this.onContractError?.(
            error instanceof Error ? error.message : 'KNOWLEDGE_WS_CONTRACT_ERROR',
          );
        }
        // ignore malformed packet
      }
    };
    this.socket.onclose = () => {
      this.stopPing();
      this.clearPongTimeout();
      this.socket = null;
      if (this.manuallyClosed) {
        this.onStatus?.('closed');
        return;
      }
      this.scheduleReconnect();
    };
    this.socket.onerror = () => {
      this.onStatus?.('error');
    };
  }

  private scheduleReconnect() {
    if (this.reconnectAttempts >= this.maxReconnectAttempts) {
      this.onStatus?.('reconnect_exhausted');
      return;
    }
    this.reconnectAttempts += 1;
    const delay = Math.min(
      this.reconnectBaseDelayMs * 2 ** (this.reconnectAttempts - 1),
      this.reconnectMaxDelayMs,
    );
    this.onStatus?.(`reconnecting:${this.reconnectAttempts}`);
    this.clearReconnectTimer();
    this.reconnectTimer = setTimeout(() => {
      this.openSocket();
    }, delay);
  }

  private clearReconnectTimer() {
    if (this.reconnectTimer) {
      clearTimeout(this.reconnectTimer);
      this.reconnectTimer = null;
    }
  }

  close() {
    this.manuallyClosed = true;
    this.clearReconnectTimer();
    this.stopPing();
    this.clearPongTimeout();
    this.socket?.close();
    this.socket = null;
  }

  private startPing() {
    this.stopPing();
    this.pingTimer = setInterval(() => {
      this.pingSentAt = Date.now();
      if (this.socket?.readyState === WebSocket.OPEN) {
        this.socket.send('ping');
      }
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
}
