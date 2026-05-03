export type Tab1RecordingHistoryEntry = {
  id: string;
  /** ISO8601 */
  isoTime: string;
  durationMs: number;
  source: 'mic' | 'import';
  /** 导入文件名等 */
  label?: string;
};

const STORAGE_KEY = 'persona_rag_tab1_recordings_v1';
const MAX = 12;

function isEntry(x: unknown): x is Tab1RecordingHistoryEntry {
  if (!x || typeof x !== 'object') return false;
  const o = x as Record<string, unknown>;
  return (
    typeof o.id === 'string' &&
    typeof o.isoTime === 'string' &&
    typeof o.durationMs === 'number' &&
    Number.isFinite(o.durationMs) &&
    (o.source === 'mic' || o.source === 'import')
  );
}

export function loadTab1RecordingHistory(): Tab1RecordingHistoryEntry[] {
  try {
    const raw = sessionStorage.getItem(STORAGE_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw) as unknown;
    if (!Array.isArray(parsed)) return [];
    return parsed.filter(isEntry).slice(0, MAX);
  } catch {
    return [];
  }
}

export function appendTab1RecordingHistory(
  partial: Omit<Tab1RecordingHistoryEntry, 'id'> & { id?: string },
): Tab1RecordingHistoryEntry[] {
  const entry: Tab1RecordingHistoryEntry = {
    id: partial.id ?? crypto.randomUUID(),
    isoTime: partial.isoTime,
    durationMs: Math.max(0, Math.round(partial.durationMs)),
    source: partial.source,
    label: partial.label,
  };
  const prev = loadTab1RecordingHistory().filter((e) => e.id !== entry.id);
  const next = [entry, ...prev].slice(0, MAX);
  sessionStorage.setItem(STORAGE_KEY, JSON.stringify(next));
  return next;
}

/** Remove entries by id and persist; returns the remaining list (same cap as load). */
export function removeTab1RecordingHistoryByIds(ids: string[]): Tab1RecordingHistoryEntry[] {
  if (!ids.length) return loadTab1RecordingHistory();
  const drop = new Set(ids);
  const next = loadTab1RecordingHistory().filter((e) => !drop.has(e.id));
  sessionStorage.setItem(STORAGE_KEY, JSON.stringify(next));
  return next;
}
