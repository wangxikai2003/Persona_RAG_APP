export type RoroWsFailureSurface = {
  /** 状态栏展示用短文案（含截断 request_id） */
  display: string;
  requestId?: string;
  code?: string;
  message?: string;
};

/**
 * 解析 WS 失败信封，供 UI 展示完整 request_id（抄录联调）与 error.code。
 */
export function formatRoroWsFailureSurface(raw: Record<string, unknown>): RoroWsFailureSurface {
  const errUnknown = raw.error;
  if (errUnknown && typeof errUnknown === 'object' && errUnknown !== null && 'code' in errUnknown) {
    const e = errUnknown as { code?: unknown; message?: unknown };
    const code = typeof e.code === 'string' ? e.code : String(e.code ?? 'UNKNOWN');
    const message = typeof e.message === 'string' ? e.message : '';
    const rid = typeof raw.request_id === 'string' ? raw.request_id : undefined;
    const head = message ? `[${code}] ${message}` : `[${code}]`;
    const display = rid
      ? `${head} · req ${rid.slice(0, 16)}${rid.length > 16 ? '…' : ''}`
      : head;
    return { display, requestId: rid, code, message };
  }
  return { display: 'WS_FAILURE_ENVELOPE' };
}

/**
 * Parse RORO failure envelopes received over WebSocket JSON frames so UI shows `error.code`.
 */
export function formatRoroWsFailurePayload(raw: Record<string, unknown>): string {
  return formatRoroWsFailureSurface(raw).display;
}
