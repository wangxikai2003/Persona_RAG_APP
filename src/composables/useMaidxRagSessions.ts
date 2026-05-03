import { computed, ref, watch, type Ref } from 'vue';
import {
  normalizeMaidxRetrievalFocusStored,
  peelMaidxModeAndFocus,
  type MaidxParserProfile,
  type MaidxRetrievalFocus,
  type MaidxWorkMode,
} from '../services/api';

const STORAGE_VERSION = 'v1';
const STORAGE_PREFIX = `maidx.tab2.ragSessions.${STORAGE_VERSION}:`;

/**
 * Kai `FileGroupManager` 将对话历史写在 file_groups.json；Web 无桌面路径与会话文件，
 * 用 sessionStorage + 当前 database_id 隔离，等价实现「每库多会话、刷新即丢」的语义。
 */
export type MaidxRagMsg = { role: 'user' | 'ai'; text: string };

export type MaidxRagCitation = {
  chunk_id: string;
  source_file: string;
  page?: unknown;
  preview: string;
  relevance?: unknown;
};

/** Tab2 中间栏 RAG 一轮问答（对齐 Kai 聊天区按轮展示，非流式单条覆盖）。 */
export type MaidxRagTurn = {
  query: string;
  reply: string;
  /** 历史快照可能出现九合一字面量字符串 */
  mode: MaidxWorkMode | string;
  /** 缺省时由 peelMaidxModeAndFocus(mode) 推断（兼容旧快照） */
  retrievalFocus?: MaidxRetrievalFocus;
  chunkCount: number;
  at: string;
  citations: MaidxRagCitation[];
};

export type MaidxRagSession = {
  id: string;
  title: string;
  titleUserEdited: boolean;
  updatedAt: string;
  workMode: MaidxWorkMode;
  retrievalFocus: MaidxRetrievalFocus;
  ragParserProfile: MaidxParserProfile;
  ragChunkTargetSize: number;
  ragChunkOverlap: number;
  chats: MaidxRagMsg[];
  centerQuery: string;
  sqlInput: string;
  ragReply: string;
  ragCitations: MaidxRagCitation[];
  /** Kai 中心对话多轮；旧快照无此字段时由 normalize 补空数组。 */
  ragTurns: MaidxRagTurn[];
  ragModel: string;
  ragError: string;
};

function storageKey(dbId: string): string {
  return `${STORAGE_PREFIX}${dbId}`;
}

function newId(): string {
  return `sess_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 9)}`;
}

function defaultSession(): MaidxRagSession {
  const id = newId();
  const now = new Date().toISOString();
  return {
    id,
    title: '新对话',
    titleUserEdited: false,
    updatedAt: now,
    workMode: 'quick_query',
    retrievalFocus: 'hybrid',
    ragParserProfile: 'pdf_contextual',
    ragChunkTargetSize: 1200,
    ragChunkOverlap: 120,
    chats: [],
    centerQuery: '',
    sqlInput: 'SELECT 1',
    ragReply: '',
    ragCitations: [],
    ragTurns: [],
    ragModel: '',
    ragError: '',
  };
}

function truncateTitle(text: string, max = 42): string {
  const t = text.replace(/\s+/g, ' ').trim();
  if (!t) return '新对话';
  return t.length <= max ? t : `${t.slice(0, max - 1)}…`;
}

function parseStored(raw: string | null): { sessions: MaidxRagSession[]; activeId: string } | null {
  if (!raw) return null;
  try {
    const data = JSON.parse(raw) as { sessions?: MaidxRagSession[]; activeId?: string };
    const sessions = Array.isArray(data.sessions) ? data.sessions : [];
    const activeId = typeof data.activeId === 'string' ? data.activeId : '';
    return { sessions, activeId };
  } catch {
    return null;
  }
}

function normalizeTurn(t: MaidxRagTurn): MaidxRagTurn {
  const peeled = peelMaidxModeAndFocus(t.mode, t.retrievalFocus);
  return {
    ...t,
    mode: peeled.mode,
    retrievalFocus: peeled.retrievalFocus,
  };
}

function normalizeSession(s: Partial<MaidxRagSession> & { id: string }): MaidxRagSession {
  const base = defaultSession();
  const wmStored = peelMaidxModeAndFocus(
    s.workMode ?? base.workMode,
    (s as Partial<MaidxRagSession>).retrievalFocus,
  );
  const rfStored = normalizeMaidxRetrievalFocusStored(
    (s as Partial<MaidxRagSession>).retrievalFocus,
  );

  let chunkSz = typeof s.ragChunkTargetSize === 'number' ? s.ragChunkTargetSize : base.ragChunkTargetSize;
  if (!Number.isFinite(chunkSz)) chunkSz = base.ragChunkTargetSize;
  chunkSz = Math.max(200, Math.min(8192, Math.round(chunkSz)));

  let chunkOv = typeof s.ragChunkOverlap === 'number' ? s.ragChunkOverlap : base.ragChunkOverlap;
  if (!Number.isFinite(chunkOv)) chunkOv = base.ragChunkOverlap;
  chunkOv = Math.max(0, Math.min(2048, Math.round(chunkOv)));
  if (chunkOv >= chunkSz) chunkOv = Math.max(0, chunkSz - 1);

  const allowedPf = ['deep_ocr', 'excel_table', 'pdf_contextual', 'plain_text', 'default'] as const;
  let ragPf = (typeof s.ragParserProfile === 'string' ? s.ragParserProfile : base.ragParserProfile) as MaidxParserProfile;
  if (!allowedPf.includes(ragPf as (typeof allowedPf)[number]))
    ragPf = base.ragParserProfile;

  return {
    ...base,
    ...s,
    id: s.id,
    title: (s.title ?? base.title).trim() || base.title,
    titleUserEdited: Boolean(s.titleUserEdited),
    updatedAt: s.updatedAt ?? base.updatedAt,
    workMode: wmStored.mode,
    retrievalFocus: rfStored ?? wmStored.retrievalFocus ?? 'hybrid',
    ragParserProfile: ragPf,
    ragChunkTargetSize: chunkSz,
    ragChunkOverlap: chunkOv,
    chats: Array.isArray(s.chats) ? s.chats : [],
    centerQuery: typeof s.centerQuery === 'string' ? s.centerQuery : '',
    sqlInput: typeof s.sqlInput === 'string' ? s.sqlInput : base.sqlInput,
    ragReply: typeof s.ragReply === 'string' ? s.ragReply : '',
    ragCitations: Array.isArray(s.ragCitations) ? s.ragCitations : [],
    ragTurns: Array.isArray(s.ragTurns)
      ? (s.ragTurns as MaidxRagTurn[]).map((t) => normalizeTurn(t as MaidxRagTurn))
      : [],
    ragModel: typeof s.ragModel === 'string' ? s.ragModel : '',
    ragError: typeof s.ragError === 'string' ? s.ragError : '',
  };
}

/**
 * 按数据库 ID 在 sessionStorage 中隔离存取多会话（Tab2 中间栏 RAG + 右侧助手）。
 */
export function useMaidxRagSessions(databaseId: Ref<string | undefined>) {
  const sessions = ref<MaidxRagSession[]>([]);
  const activeSessionId = ref<string>('');

  const workMode = ref<MaidxWorkMode>('quick_query');
  const retrievalFocus = ref<MaidxRetrievalFocus>('hybrid');
  const ragParserProfile = ref<MaidxParserProfile>('pdf_contextual');
  const ragChunkTargetSize = ref(1200);
  const ragChunkOverlap = ref(120);
  const chats = ref<MaidxRagMsg[]>([]);
  const centerQuery = ref('');
  const sqlInput = ref('SELECT 1');
  const ragReply = ref('');
  const ragCitations = ref<MaidxRagCitation[]>([]);
  const ragTurns = ref<MaidxRagTurn[]>([]);
  const ragModel = ref('');
  const ragError = ref('');

  const activeSession = computed(() =>
    sessions.value.find((s) => s.id === activeSessionId.value),
  );

  function persist(): void {
    const dbId = databaseId.value?.trim();
    if (!dbId) return;
    try {
      sessionStorage.setItem(
        storageKey(dbId),
        JSON.stringify({
          sessions: sessions.value,
          activeId: activeSessionId.value,
        }),
      );
    } catch {
      /* ignore quota */
    }
  }

  function readSnapshotFromRefs(): MaidxRagSession {
    const cur = activeSession.value ?? defaultSession();
    return {
      ...cur,
      workMode: workMode.value,
      retrievalFocus: retrievalFocus.value,
      ragParserProfile: ragParserProfile.value,
      ragChunkTargetSize: ragChunkTargetSize.value,
      ragChunkOverlap: ragChunkOverlap.value,
      chats: chats.value.map((m) => ({ ...m })),
      centerQuery: centerQuery.value,
      sqlInput: sqlInput.value,
      ragReply: ragReply.value,
      ragCitations: ragCitations.value.map((c) => ({ ...c })),
      ragTurns: ragTurns.value.map((t) => ({
        ...t,
        citations: (t.citations ?? []).map((c) => ({ ...c })),
      })),
      ragModel: ragModel.value,
      ragError: ragError.value,
      updatedAt: new Date().toISOString(),
    };
  }

  function commitActiveToList(): void {
    const id = activeSessionId.value;
    if (!id) return;
    const snap = readSnapshotFromRefs();
    const idx = sessions.value.findIndex((s) => s.id === id);
    if (idx === -1) return;
    sessions.value[idx] = snap;
  }

  function maybeAutoTitle(snap: MaidxRagSession): MaidxRagSession {
    if (snap.titleUserEdited) return snap;
    const firstUser = snap.chats.find((m) => m.role === 'user');
    const nextTitle = firstUser?.text ? truncateTitle(firstUser.text) : '新对话';
    return { ...snap, title: nextTitle };
  }

  function applyRefsFromSession(s: MaidxRagSession): void {
    workMode.value = s.workMode;
    retrievalFocus.value = s.retrievalFocus;
    ragParserProfile.value = s.ragParserProfile;
    ragChunkTargetSize.value = s.ragChunkTargetSize;
    ragChunkOverlap.value = s.ragChunkOverlap;
    chats.value = s.chats.map((m) => ({ ...m }));
    centerQuery.value = s.centerQuery;
    sqlInput.value = s.sqlInput;
    ragReply.value = s.ragReply;
    ragCitations.value = (s.ragCitations ?? []).map((c) => ({ ...c }));
    ragTurns.value = (s.ragTurns ?? []).map((t) => ({
      ...t,
      citations: (t.citations ?? []).map((c) => ({ ...c })),
    }));
    ragModel.value = s.ragModel;
    ragError.value = s.ragError;
  }

  function hydrateForDb(dbId: string | undefined): void {
    if (!dbId?.trim()) {
      sessions.value = [];
      activeSessionId.value = '';
      applyRefsFromSession(defaultSession());
      return;
    }
    const raw = sessionStorage.getItem(storageKey(dbId.trim()));
    const parsed = parseStored(raw);
    if (!parsed || !parsed.sessions.length) {
      const one = defaultSession();
      sessions.value = [one];
      activeSessionId.value = one.id;
      applyRefsFromSession(one);
      persist();
      return;
    }
    sessions.value = parsed.sessions.map((s) => normalizeSession(s));
    let aid = parsed.activeId;
    if (!sessions.value.some((s) => s.id === aid)) {
      aid = sessions.value[0]?.id ?? '';
    }
    activeSessionId.value = aid;
    const active = sessions.value.find((s) => s.id === aid);
    if (active) applyRefsFromSession(active);
    else {
      const one = defaultSession();
      sessions.value = [one];
      activeSessionId.value = one.id;
      applyRefsFromSession(one);
    }
  }

  function switchSession(nextId: string): void {
    if (!nextId || nextId === activeSessionId.value) return;
    commitActiveToList();
    const finalized = maybeAutoTitle(readSnapshotFromRefs());
    const idx = sessions.value.findIndex((s) => s.id === activeSessionId.value);
    if (idx !== -1) sessions.value[idx] = finalized;

    activeSessionId.value = nextId;
    const next = sessions.value.find((s) => s.id === nextId);
    if (next) applyRefsFromSession(next);
    persist();
  }

  function newSession(): void {
    commitActiveToList();
    const idx = sessions.value.findIndex((s) => s.id === activeSessionId.value);
    if (idx !== -1) {
      sessions.value[idx] = maybeAutoTitle(readSnapshotFromRefs());
    }
    const s = defaultSession();
    sessions.value = [s, ...sessions.value];
    activeSessionId.value = s.id;
    applyRefsFromSession(s);
    persist();
  }

  function deleteSession(id: string): void {
    if (!sessions.value.some((s) => s.id === id)) return;
    if (sessions.value.length <= 1) {
      const s = defaultSession();
      sessions.value = [s];
      activeSessionId.value = s.id;
      applyRefsFromSession(s);
      persist();
      return;
    }
    const wasActive = activeSessionId.value === id;
    if (wasActive) commitActiveToList();
    sessions.value = sessions.value.filter((s) => s.id !== id);
    if (wasActive) {
      activeSessionId.value = sessions.value[0]!.id;
      applyRefsFromSession(sessions.value[0]!);
    }
    persist();
  }

  function renameSession(id: string, title: string): void {
    const t = title.trim();
    if (!t) return;
    const idx = sessions.value.findIndex((s) => s.id === id);
    if (idx === -1) return;
    sessions.value[idx] = {
      ...sessions.value[idx],
      title: t,
      titleUserEdited: true,
      updatedAt: new Date().toISOString(),
    };
    persist();
  }

  watch(
    databaseId,
    (next, prev) => {
      if (prev?.trim()) {
        commitActiveToList();
        const db = prev.trim();
        try {
          const idx = sessions.value.findIndex((s) => s.id === activeSessionId.value);
          if (idx !== -1) {
            sessions.value[idx] = maybeAutoTitle(readSnapshotFromRefs());
          }
          sessionStorage.setItem(
            storageKey(db),
            JSON.stringify({
              sessions: sessions.value,
              activeId: activeSessionId.value,
            }),
          );
        } catch {
          /* ignore */
        }
      }
      hydrateForDb(next?.trim());
    },
    { flush: 'pre' },
  );

  watch(
    [
      workMode,
      retrievalFocus,
      ragParserProfile,
      ragChunkTargetSize,
      ragChunkOverlap,
      chats,
      centerQuery,
      sqlInput,
      ragReply,
      ragCitations,
      ragTurns,
      ragModel,
      ragError,
    ],
    () => {
      const dbId = databaseId.value?.trim();
      if (!dbId || !activeSessionId.value) return;
      commitActiveToList();
      const idx = sessions.value.findIndex((s) => s.id === activeSessionId.value);
      if (idx !== -1) {
        sessions.value[idx] = maybeAutoTitle(readSnapshotFromRefs());
      }
      persist();
    },
    { deep: true },
  );

  return {
    sessions,
    activeSessionId,
    activeSession,
    workMode,
    retrievalFocus,
    ragParserProfile,
    ragChunkTargetSize,
    ragChunkOverlap,
    chats,
    centerQuery,
    sqlInput,
    ragReply,
    ragCitations,
    ragTurns,
    ragModel,
    ragError,
    persist,
    switchSession,
    newSession,
    deleteSession,
    renameSession,
    commitActiveToList,
  };
}
