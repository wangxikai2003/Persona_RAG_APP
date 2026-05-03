<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, shallowRef } from 'vue';
import { EditorContent } from '@tiptap/vue-3';
import { assistChat, createRealtimeSession, listMaidxDatabases, uploadDatabasePlainText } from '../services/api';
import { readTab2RecordTarget } from '../services/recordTargetDatabase';
import { useAnchoredEditor } from '../editor/tiptap';
import {
  decodeAudioFileMono,
  iterateMonoAudioAsWavChunks,
  monoAudioToReplayWavBlob,
  probeAudioFileDurationMs,
} from '../services/audioFileImport';
import { RealtimeWsClient } from '../services/wsRealtime';
import { WebRtcCapture } from '../services/webrtcCapture';
import {
  mergeRealtimeExtractedTasks,
  type ExtractedTaskRow,
} from '../domain/realtimeExtractedTasks';
import {
  composePlainText,
  explainAddDiscussionNoteDenied,
  formatSessionWallClock,
  hasComposableText,
} from '../domain/realtimeDiscussionNotes';
import type { MaidxDatabase, RealtimeInboundEvent, RealtimeSessionInfo } from '../types';
import { ApiContractError } from '../types';
import { matchesWorkspaceTokens, normalizeWorkspaceTokens } from '../utils/workspaceSearchFilter';
import type { WorkspaceNavigateFn } from '../workspace/navigation';
import {
  appendTab1RecordingHistory,
  loadTab1RecordingHistory,
  removeTab1RecordingHistoryByIds,
  type Tab1RecordingHistoryEntry,
} from '../services/realtimeRecordingHistory';

type Msg = { role: 'user' | 'ai'; text: string };

type SubtitleRow = {
  id: string;
  /** 定稿/占位当下冻结的墙钟标签（勿再用全局会话时钟重算） */
  t: string;
  en: string;
  zh: string;
  spk: string;
  /** 插入时冻结的会话轴锚点（毫秒） */
  anchorMs?: number;
};

type NoteRow = {
  id: string;
  offsetMs: number;
  time: string;
  text: string;
};

const props = withDefaults(
  defineProps<{ workspaceSearch?: string; workspaceNavigate?: WorkspaceNavigateFn }>(),
  { workspaceSearch: '' },
);

/** WS `transcript.pending` 合成的占位字幕行 id（避免顶栏检索误淡出） */
const PENDING_SUBTITLE_ID = '__asr-pending';

const realtimeWorkspaceTokens = computed(() => normalizeWorkspaceTokens(props.workspaceSearch ?? ''));

function subtitleMatchesWorkspaceFilter(s: SubtitleRow): boolean {
  if (s.id === PENDING_SUBTITLE_ID) return true;
  return matchesWorkspaceTokens(`${s.t} ${s.en} ${s.zh} ${s.spk}`, realtimeWorkspaceTokens.value);
}

function noteMatchesWorkspaceFilter(row: NoteRow): boolean {
  return matchesWorkspaceTokens(`${row.time} ${row.text}`, realtimeWorkspaceTokens.value);
}

function taskMatchesWorkspaceFilter(row: ExtractedTaskRow): boolean {
  return matchesWorkspaceTokens(row.display, realtimeWorkspaceTokens.value);
}

function workspaceSearchFragmentFromExtracted(display: string): string {
  const line = display.split('\n')[0]?.replace(/\s+/g, ' ').trim() ?? '';
  if (!line.length) return '';
  return line.length <= 96 ? line : `${line.slice(0, 93)}…`;
}

function jumpExtractedTaskToKnowledge(row: ExtractedTaskRow): void {
  const q = workspaceSearchFragmentFromExtracted(row.display);
  if (!props.workspaceNavigate || !q) return;
  props.workspaceNavigate('knowledge', { search: q });
}

function jumpExtractedTaskToMaidx(row: ExtractedTaskRow): void {
  const q = workspaceSearchFragmentFromExtracted(row.display);
  if (!props.workspaceNavigate || !q) return;
  props.workspaceNavigate('maidx', { search: q });
}

const recording = ref(false);
const fileImportBusy = ref(false);
const fileImportFileName = ref('');
const audioFileInputRef = ref<HTMLInputElement | null>(null);

/** 麦克风流式录制或外部文件推流会话进行中（与时间轴打点门禁一致）。 */
const discussionLive = computed(() => recording.value || fileImportBusy.value);

const liveAudioOffsetMs = ref(0);
const displayElapsedMs = ref(0);
const lastAnchorOffset = ref(0);
const anchorSyncText = ref('Anchor Sync Idle');
const heartbeatText = ref('Heartbeat idle');
const aiInput = ref('');
const connectionText = ref('Disconnected');
const realtimeSessionError = ref<{ code: string; message: string; requestId?: string } | null>(
  null,
);

/** 最近一次 Realtime WS RORO 失败信封里的结构化字段（便于 Gate 抓包对照）。 */
const wsContractMeta = ref<{ requestId?: string; code?: string } | null>(null);
const copyHint = ref('');
let copyHintTimer: ReturnType<typeof setTimeout> | null = null;

const maidxDatabases = ref<MaidxDatabase[]>([]);
const saveTargetDatabaseId = ref('');
const databaseListLoading = ref(false);
const databaseSearchQuery = ref('');
const saveToTab2Busy = ref(false);
/** 待写入 Tab2 的勾选中字幕 segment id（不含占位 pending 行） */
const selectedSubtitleIds = ref(new Set<string>());
/** 待写入 Tab2 的勾选中的讨论笔记 id */
const selectedExportNoteIds = ref(new Set<string>());

const subtitles = ref<SubtitleRow[]>([]);

const notes = ref<NoteRow[]>([]);
const selectedNoteId = ref('');
/** 右侧 Extracted Tasks 当前选中（含 AI 条目高亮）；讨论类与 `disc-{noteId}` 一致。 */
const selectedExtractedTaskId = ref('');
/** 本会话内已勾选完成的任务（新开录制/导入时清空）。 */
const extractedTaskDoneIds = shallowRef(new Set<string>());
const subtitleSeekMs = ref<number | null>(null);
/** 无译文时仅在列表顶显示一次配置提示，避免每行重复长文案 */
const translationConfigHintVisible = ref(false);

const replayObjectUrl = ref<string | null>(null);
const replayAudioRef = ref<HTMLAudioElement | null>(null);
const subtitleListRef = ref<HTMLElement | null>(null);
const isPlayingReplay = ref(false);
/** 回放下载后缀：麦克风 WebM 为主，导入通常为 WAV */
const replayDownloadExt = ref('webm');
const recordingHistory = ref<Tab1RecordingHistoryEntry[]>([]);
const highlightedHistoryId = ref<string | null>(null);
/** 与当前内存中 `replayObjectUrl` 音轨对应的历史条目 id（仅元数据；删此条需释放 blob） */
const activeReplayHistoryId = ref<string | null>(null);
const selectedHistoryIds = ref(new Set<string>());

const aiMessages = ref<Msg[]>([
  { role: 'user', text: 'Please extract all tasks mentioned so far.' },
  {
    role: 'ai',
    text: '1) Review typography hierarchy.\n2) Eliminate 1px borders.\n3) Implement glassmorphism navigation.',
  },
]);

let realtimeClient: RealtimeWsClient | null = null;
const capture = new WebRtcCapture();
let draftAnchorDebounce: ReturnType<typeof setTimeout> | null = null;

function clearDraftAnchorDebounce() {
  if (draftAnchorDebounce) {
    clearTimeout(draftAnchorDebounce);
    draftAnchorDebounce = null;
  }
}

/** Stable document binding per recording segment */
let docEpoch = 0;
/** Skip redundant scroll during replay until anchor row changes */
let lastReplaySubtitleId: string | null = null;

function resetSubtitleScrollTracking() {
  lastReplaySubtitleId = null;
}

/** 会话墙钟 HH:MM:SS（相对当前录制会话零点） */
const formatWallClock = formatSessionWallClock;

const TRANSCRIPT_STICK_SCROLL_PX = 88;

function shouldAutoScrollTranscriptToLatest(): boolean {
  const el = subtitleListRef.value;
  if (!el) return true;
  return el.scrollTop <= TRANSCRIPT_STICK_SCROLL_PX;
}

function scrollTranscriptToLatest(behavior: ScrollBehavior) {
  if (!shouldAutoScrollTranscriptToLatest()) return;
  subtitleListRef.value?.scrollTo({ top: 0, behavior });
}

function mimeToReplayDownloadExt(mime: string): string {
  const m = mime.toLowerCase();
  if (m.includes('wav')) return 'wav';
  if (m.includes('webm')) return 'webm';
  if (m.includes('mp4') || m.includes('m4a')) return 'm4a';
  if (m.includes('mpeg') || m.includes('mp3')) return 'mp3';
  return 'webm';
}

function formatRecordingHistoryTime(iso: string): string {
  try {
    const d = new Date(iso);
    return d.toLocaleString(undefined, {
      month: 'short',
      day: 'numeric',
      hour: '2-digit',
      minute: '2-digit',
    });
  } catch {
    return iso.slice(0, 16);
  }
}

function refreshRecordingHistory(): void {
  recordingHistory.value = loadTab1RecordingHistory();
}

function clearReplayPlayerForDeletedCurrentEntry(): void {
  const audio = replayAudioRef.value;
  if (audio) {
    audio.pause();
    audio.removeAttribute('src');
  }
  if (replayObjectUrl.value) {
    URL.revokeObjectURL(replayObjectUrl.value);
    replayObjectUrl.value = null;
  }
  activeReplayHistoryId.value = null;
  replayDownloadExt.value = 'webm';
  isPlayingReplay.value = false;
  lastReplaySubtitleId = null;
  subtitleSeekMs.value = null;
}

function toggleHistoryRowSelected(id: string, ev?: Event): void {
  ev?.stopPropagation();
  const next = new Set(selectedHistoryIds.value);
  if (next.has(id)) next.delete(id);
  else next.add(id);
  selectedHistoryIds.value = next;
}

function selectAllRecordingHistory(): void {
  selectedHistoryIds.value = new Set(recordingHistory.value.map((e) => e.id));
}

function clearRecordingHistorySelection(): void {
  selectedHistoryIds.value = new Set();
}

const canDeleteSelectedHistory = computed(() => selectedHistoryIds.value.size > 0);

function deleteSelectedRecordingHistory(): void {
  const ids = [...selectedHistoryIds.value];
  if (!ids.length) return;
  if (!window.confirm(`确定删除选中的 ${ids.length} 条会话记录？`)) return;
  const drop = new Set(ids);
  if (activeReplayHistoryId.value && drop.has(activeReplayHistoryId.value)) {
    clearReplayPlayerForDeletedCurrentEntry();
  }
  if (highlightedHistoryId.value && drop.has(highlightedHistoryId.value)) {
    highlightedHistoryId.value = null;
  }
  const next = removeTab1RecordingHistoryByIds(ids);
  recordingHistory.value = next;
  clearRecordingHistorySelection();
  flashTransientHint(`已删除 ${ids.length} 条历史记录`, 3200);
}

function downloadCurrentReplayClip(): void {
  const url = replayObjectUrl.value;
  if (!url) return;
  const stamp = new Date().toISOString().replace(/[:.]/g, '-').slice(0, 19);
  const ext = replayDownloadExt.value || 'webm';
  const a = document.createElement('a');
  a.href = url;
  a.download = `persona-voice-task_${stamp}.${ext}`;
  a.rel = 'noopener';
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
}

function onPickHistoryRow(entry: Tab1RecordingHistoryEntry): void {
  highlightedHistoryId.value = entry.id;
  flashTransientHint(
    entry.source === 'import' && entry.label
      ? `历史：${entry.label} · ${formatWallClock(entry.durationMs)}（仅元数据）`
      : `历史条目 · ${formatRecordingHistoryTime(entry.isoTime)} · ${formatWallClock(entry.durationMs)}（回放仅限当前本条音轨）`,
    5200,
  );
}

function prepareNewRealtimeSessionArtifacts() {
  wsContractMeta.value = null;
  highlightedHistoryId.value = null;
  if (replayObjectUrl.value) {
    URL.revokeObjectURL(replayObjectUrl.value);
    replayObjectUrl.value = null;
  }
  replayDownloadExt.value = 'webm';
  isPlayingReplay.value = false;
  docEpoch = Date.now();
  resetSubtitleScrollTracking();
  subtitles.value = [];
  notes.value = [];
  selectedNoteId.value = '';
  selectedExtractedTaskId.value = '';
  liveAudioOffsetMs.value = 0;
  displayElapsedMs.value = 0;
  subtitleSeekMs.value = null;
  extractedTaskDoneIds.value = new Set();
  selectedSubtitleIds.value = new Set();
  selectedExportNoteIds.value = new Set();
  translationConfigHintVisible.value = false;
}

function stripPendingSubtitle() {
  if (!subtitles.value.some((s) => s.id === PENDING_SUBTITLE_ID)) return;
  subtitles.value = subtitles.value.filter((s) => s.id !== PENDING_SUBTITLE_ID);
}

function pickFiniteOffsetMs(v: unknown): number {
  if (typeof v !== 'number' || !Number.isFinite(v)) return 0;
  return Math.max(0, v);
}

/** 定稿轴锚点：优先 end，其次 start；避免 Math.max(0, undefined) → NaN 导致时间列漂移/错乱 */
function freezeSessionAnchorMs(startMs: unknown, endMs: unknown): number {
  const end = pickFiniteOffsetMs(endMs);
  const start = pickFiniteOffsetMs(startMs);
  if (typeof endMs === 'number' && Number.isFinite(endMs) && endMs >= 0) return end;
  if (typeof startMs === 'number' && Number.isFinite(startMs) && startMs >= 0) return start;
  return 0;
}

const PLACEHOLDER_ZH_DASH = '—';

function normalizedSubtitleBody(en: string, zh: string): { en: string; zh: string } {
  return { en: en.trim(), zh: zh.trim() };
}

/** 无英文且无有效译文（含仅有占位符）→ 不插入定稿行，避免空白/幽灵重复 */
function isDiscardableFinalBody(en: string, zh: string): boolean {
  const { en: e, zh: z } = normalizedSubtitleBody(en, zh);
  const zhEmptyOrDash = z.length === 0 || z === PLACEHOLDER_ZH_DASH;
  return e.length === 0 && zhEmptyOrDash;
}

/** 最终展示：定稿行英/中皆空则不出现在列表（已定稿行不应再出现） */
function isSubtitleRowRenderable(s: SubtitleRow): boolean {
  if (s.id === PENDING_SUBTITLE_ID) return true;
  return Boolean(s.en.trim().length || s.zh.trim().length);
}

function upsertPendingSubtitle(payload: {
  segmentId: string;
  offsetMs: number;
  text: string;
  speaker: string;
}) {
  const anchor = pickFiniteOffsetMs(payload.offsetMs);
  const timeLabel = formatWallClock(anchor);
  const row: SubtitleRow = {
    id: payload.segmentId,
    t: timeLabel,
    en: payload.text,
    zh: '本条定稿后将显示译文',
    spk: payload.speaker || 'ASR',
    anchorMs: anchor,
  };
  const rest = subtitles.value.filter((s) => s.id !== PENDING_SUBTITLE_ID);
  subtitles.value = [row, ...rest];
}

function onRealtimeInboundEvent(event: RealtimeInboundEvent) {
  if (event.type === 'transcript.partial') {
    const p = event.payload as {
      offsetMs?: unknown;
      text?: string;
      speaker?: string;
      audio_offset_ms?: unknown;
    };
    const offsetRaw = p.offsetMs ?? p.audio_offset_ms;
    const offsetMs = pickFiniteOffsetMs(offsetRaw);
    const text = (p.text ?? '').trim();
    if (!text) {
      stripPendingSubtitle();
      return;
    }
    upsertPendingSubtitle({
      segmentId: PENDING_SUBTITLE_ID,
      offsetMs,
      text,
      speaker: p.speaker ?? 'ASR',
    });
    void nextTick(() => scrollTranscriptToLatest('instant'));
    return;
  }
  if (event.type === 'transcript.final') {
    stripPendingSubtitle();
    const p = event.payload as {
      segmentId?: string;
      segment_id?: string;
      startMs?: unknown;
      start_ms?: unknown;
      endMs?: unknown;
      end_ms?: unknown;
      text?: string;
      transcript?: string;
      translation?: string;
      speaker?: string;
    };
    const segId = String(p.segmentId ?? p.segment_id ?? '').trim();
    if (!segId) return;
    if (subtitles.value.some((s) => s.id === segId)) return;

    const rawText =
      typeof p.text === 'string'
        ? p.text
        : typeof p.transcript === 'string'
          ? p.transcript
          : '';
    const rawTr =
      typeof p.translation === 'string' ? p.translation : '';

    if (isDiscardableFinalBody(rawText, rawTr)) return;

    if (!String(rawTr).trim()) {
      translationConfigHintVisible.value = true;
    }

    const sessionAnchorMs = freezeSessionAnchorMs(p.startMs ?? p.start_ms, p.endMs ?? p.end_ms);
    const timeLabel = formatWallClock(sessionAnchorMs);
    const spk = (typeof p.speaker === 'string' ? p.speaker : '').trim() || 'SPEAKER';
    const zhDisplay = String(rawTr).trim();

    subtitles.value.unshift({
      id: segId,
      t: timeLabel,
      en: rawText.trim(),
      zh: zhDisplay,
      spk,
      anchorMs: sessionAnchorMs,
    });
    void nextTick(() => scrollTranscriptToLatest('smooth'));
    return;
  }
  if (event.type === 'note.anchor.accepted') {
    anchorSyncText.value = `Anchor synced · ${formatWallClock(event.payload.audioOffsetMs)}`;
  }
}

async function copyPlain(text: string, okMsg = '已复制到剪贴板') {
  const t = text.trim();
  if (!t) return;
  try {
    await navigator.clipboard.writeText(t);
    if (copyHintTimer) clearTimeout(copyHintTimer);
    copyHint.value = okMsg;
    copyHintTimer = setTimeout(() => {
      copyHint.value = '';
      copyHintTimer = null;
    }, 2200);
  } catch {
    copyHint.value = '复制失败（请检查浏览器剪贴板权限）';
    if (copyHintTimer) clearTimeout(copyHintTimer);
    copyHintTimer = setTimeout(() => {
      copyHint.value = '';
      copyHintTimer = null;
    }, 2800);
  }
}

function flashTransientHint(message: string, ms = 3200): void {
  if (copyHintTimer) clearTimeout(copyHintTimer);
  copyHint.value = message;
  copyHintTimer = setTimeout(() => {
    copyHint.value = '';
    copyHintTimer = null;
  }, ms);
}

const exportPickSummary = computed(() => {
  const subN = subtitles.value.filter(
    (s) => s.id !== PENDING_SUBTITLE_ID && selectedSubtitleIds.value.has(s.id),
  ).length;
  const noteN = notes.value.filter((n) => selectedExportNoteIds.value.has(n.id)).length;
  return { subN, noteN };
});

const showDatabaseSearch = computed(() => maidxDatabases.value.length > 10);

const filteredMaidxDatabases = computed(() => {
  const q = databaseSearchQuery.value.trim().toLowerCase();
  let list = maidxDatabases.value;
  if (q) {
    list = list.filter(
      (db) => db.name.toLowerCase().includes(q) || db.id.toLowerCase().includes(q),
    );
  }
  const selId = saveTargetDatabaseId.value;
  if (selId && !list.some((d) => d.id === selId)) {
    const sel = maidxDatabases.value.find((d) => d.id === selId);
    if (sel) list = [sel, ...list];
  }
  return list;
});

const visibleFinalSubtitleCount = computed(
  () =>
    subtitles.value.filter(
      (s) => s.id !== PENDING_SUBTITLE_ID && isSubtitleRowRenderable(s),
    ).length,
);

const hasRenderableSubtitles = computed(() => subtitles.value.some(isSubtitleRowRenderable));

const transcriptWorkspaceFilterStale = computed(() => {
  if (realtimeWorkspaceTokens.value.length === 0) return false;
  return !subtitles.value.some(
    (s) =>
      s.id !== PENDING_SUBTITLE_ID &&
      isSubtitleRowRenderable(s) &&
      subtitleMatchesWorkspaceFilter(s),
  );
});

const saveTargetSummaryLine = computed(() => {
  if (databaseListLoading.value) return '加载数据库列表…';
  if (!maidxDatabases.value.length) {
    return '暂无可用数据库（请先在 Structured Data 建库后点「刷新列表」）';
  }
  const id = saveTargetDatabaseId.value.trim();
  if (!id) {
    return '未选择目标数据库（下拉中选择；曾在 Tab2 选库时会预填为建议）';
  }
  const db = maidxDatabases.value.find((d) => d.id === id);
  return db ? `目标：${db.name}` : `目标 id：${id}`;
});

function syncSaveTargetAfterListLoad(rows: MaidxDatabase[]): void {
  const valid = new Set(rows.map((r) => r.id));
  if (saveTargetDatabaseId.value && !valid.has(saveTargetDatabaseId.value)) {
    saveTargetDatabaseId.value = '';
  }
  if (!saveTargetDatabaseId.value) {
    const hint = readTab2RecordTarget();
    const hid = hint?.databaseId?.trim() ?? '';
    if (hid && valid.has(hid)) saveTargetDatabaseId.value = hid;
  }
}

async function loadMaidxDatabaseOptions(): Promise<void> {
  databaseListLoading.value = true;
  try {
    const rows = await listMaidxDatabases();
    maidxDatabases.value = rows;
    syncSaveTargetAfterListLoad(rows);
  } finally {
    databaseListLoading.value = false;
  }
}

function toggleSubtitleExportSelected(id: string): void {
  if (id === PENDING_SUBTITLE_ID) return;
  const next = new Set(selectedSubtitleIds.value);
  if (next.has(id)) next.delete(id);
  else next.add(id);
  selectedSubtitleIds.value = next;
}

function toggleNoteExportSelected(id: string): void {
  const next = new Set(selectedExportNoteIds.value);
  if (next.has(id)) next.delete(id);
  else next.add(id);
  selectedExportNoteIds.value = next;
}

function selectAllFilteredSubtitlesForExport(): void {
  const next = new Set(selectedSubtitleIds.value);
  for (const s of subtitles.value) {
    if (s.id === PENDING_SUBTITLE_ID) continue;
    if (realtimeWorkspaceTokens.value.length > 0 && !subtitleMatchesWorkspaceFilter(s)) continue;
    next.add(s.id);
  }
  selectedSubtitleIds.value = next;
}

function clearExportPicks(): void {
  selectedSubtitleIds.value = new Set();
  selectedExportNoteIds.value = new Set();
}

function composeTab1ExportDocument(): string {
  const lines: string[] = ['# Persona RAG · Voice To Task export', 'source=tab1', ''];
  const pickedSubs = subtitles.value
    .filter((s) => s.id !== PENDING_SUBTITLE_ID && selectedSubtitleIds.value.has(s.id))
    .slice()
    .sort((a, b) => (a.anchorMs ?? 0) - (b.anchorMs ?? 0));
  if (pickedSubs.length) {
    lines.push('## Subtitles');
    for (const s of pickedSubs) {
      lines.push(`- [${s.t}] ${s.spk}: ${s.en}`);
      lines.push(`  zh: ${s.zh}`);
    }
    lines.push('');
  }
  const pickedNotes = notes.value
    .filter((n) => selectedExportNoteIds.value.has(n.id))
    .slice()
    .sort((a, b) => a.offsetMs - b.offsetMs);
  if (pickedNotes.length) {
    lines.push('## Discussion notes');
    for (const n of pickedNotes) {
      lines.push(`- [${n.time}] ${n.text}`);
    }
  }
  return lines.join('\n');
}

async function saveToTab2SelectedDatabase(): Promise<void> {
  const targetId = saveTargetDatabaseId.value.trim();
  if (!targetId) {
    anchorSyncText.value = '未保存：请先在顶栏选择目标数据库。';
    flashTransientHint('请选择目标数据库', 4200);
    return;
  }
  const hasSub = subtitles.value.some(
    (s) => s.id !== PENDING_SUBTITLE_ID && selectedSubtitleIds.value.has(s.id),
  );
  const hasNote = notes.value.some((n) => selectedExportNoteIds.value.has(n.id));
  if (!hasSub && !hasNote) {
    anchorSyncText.value = '未保存：请勾选左侧字幕行与/或中部时间轴笔记。';
    flashTransientHint('请勾选字幕或笔记', 3800);
    return;
  }
  const targetMeta = maidxDatabases.value.find((d) => d.id === targetId);
  saveToTab2Busy.value = true;
  try {
    const stamp = new Date().toISOString().replace(/[:.]/g, '-').slice(0, 19);
    await uploadDatabasePlainText({
      databaseId: targetId,
      fileName: `realtime-tab1_${stamp}.txt`,
      text: composeTab1ExportDocument(),
    });
    const label = targetMeta?.name || targetId;
    anchorSyncText.value = `已保存到「${label}」`;
    flashTransientHint('已写入所选数据库 · 可在 Tab2 文档列表查看', 3600);
  } catch (error) {
    const msg =
      error instanceof ApiContractError
        ? `[${error.code}] ${error.message}`
        : error instanceof Error
          ? error.message
          : '保存失败';
    anchorSyncText.value = `保存失败：${msg}`;
    flashTransientHint(`保存失败：${msg}`, 5200);
  } finally {
    saveToTab2Busy.value = false;
  }
}

async function copyWsContractDebug() {
  const m = wsContractMeta.value;
  const parts = [
    m?.code ? `error.code=${m.code}` : '',
    m?.requestId ? `request_id=${m.requestId}` : '',
    `connection=${connectionText.value}`,
  ].filter(Boolean);
  await copyPlain(parts.join('\n'));
}

function connectRealtimeWsForSession(session: RealtimeSessionInfo) {
  const statusHandler = (status: string) => {
    if (status === 'connecting') connectionText.value = 'Connecting…';
    if (status === 'connected') {
      connectionText.value = `Connected · ${session.session_id}`;
      wsContractMeta.value = null;
    }
    if (status === 'error') connectionText.value = 'Connection error';
    if (status === 'closed') connectionText.value = 'Disconnected';
    if (status.startsWith('pong:')) {
      const ms = status.split(':')[1] ?? '0';
      heartbeatText.value = `Heartbeat · ${ms}ms`;
    }
    if (status === 'heartbeat_timeout') heartbeatText.value = 'Heartbeat timeout';
    if (status === 'audio_backpressure') heartbeatText.value = 'Upload buffered · catching up';
    if (status === 'audio_queue_drop') heartbeatText.value = 'Audio queue trimmed (latency)';
    if (status === 'audio_send_retry') heartbeatText.value = 'Retrying audio send…';
  };

  realtimeClient = new RealtimeWsClient(
    session.ws_url,
    onRealtimeInboundEvent,
    (reason, meta) => {
      connectionText.value = `Contract Error · ${reason}`;
      wsContractMeta.value =
        meta && (meta.requestId != null || meta.code != null)
          ? { requestId: meta.requestId, code: meta.code }
          : null;
    },
    statusHandler,
    session.session_id,
  );

  capture.configureHints(session.rtc_config ?? null);
  realtimeClient.connect();
}

/** 编辑器失焦时同步草稿快照（不按字符流 spam WS） */
function persistDiscussionDraftAnchor(html: string, offsetMs: number) {
  if (!discussionLive.value || !realtimeClient) return;
  if (!hasComposableText(html)) return;
  clearDraftAnchorDebounce();
  draftAnchorDebounce = setTimeout(() => {
    draftAnchorDebounce = null;
    if (!discussionLive.value || !realtimeClient) return;
    anchorSyncText.value = '草稿锚点排队同步…';
    realtimeClient.sendNoteAnchor({
      noteId: `draft-${docEpoch}-${offsetMs}-${Date.now().toString(36)}`,
      text: html,
      offsetMs,
      docVersion: docEpoch,
    });
  }, 450);
}

const editor = useAnchoredEditor({
  initialHtml: '<p></p>',
  getAudioOffsetMs: () => liveAudioOffsetMs.value,
  onComposeUpdate(payload) {
    lastAnchorOffset.value = payload.audioOffsetMs;
  },
  onComposeBlur(payload) {
    lastAnchorOffset.value = payload.audioOffsetMs;
    persistDiscussionDraftAnchor(payload.html, payload.audioOffsetMs);
  },
});

/** TipTap StarterKit：粗体/斜体/删除线 + 无序/有序列表（无单独下划线扩展） */
function tiptapBold() {
  editor.value?.chain().focus().toggleBold().run();
}
function tiptapItalic() {
  editor.value?.chain().focus().toggleItalic().run();
}
function tiptapStrike() {
  editor.value?.chain().focus().toggleStrike().run();
}
function tiptapBulletList() {
  editor.value?.chain().focus().toggleBulletList().run();
}
function tiptapOrderedList() {
  editor.value?.chain().focus().toggleOrderedList().run();
}

const durationLabel = computed(() => formatWallClock(displayElapsedMs.value));

/** 顶部状态文案：麦克风 / 导入 / 空闲 */
const sessionActivityLabel = computed(() => {
  if (recording.value) return 'Live Session Active · 麦克风';
  if (fileImportBusy.value) return '正在导入外部录音 · ASR 处理中';
  return 'Session Idle';
});

const sessionActivityLive = computed(
  () => recording.value || fileImportBusy.value,
);

/** 讨论时间轴要点 + AI 编号行，对齐稿面右侧「Extracted Tasks」。 */
const extractedTaskRows = computed(() =>
  mergeRealtimeExtractedTasks(notes.value, aiMessages.value, { maxItems: 18 }),
);

const extractedTasksDoneCount = computed(
  () => extractedTaskRows.value.filter((r) => extractedTaskDoneIds.value.has(r.id)).length,
);

function toggleExtractedTaskDone(rowId: string, ev: Event) {
  ev.stopPropagation();
  const next = new Set(extractedTaskDoneIds.value);
  if (next.has(rowId)) next.delete(rowId);
  else next.add(rowId);
  extractedTaskDoneIds.value = next;
}

function subtitleHighlighted(row: SubtitleRow): boolean {
  if (subtitleSeekMs.value == null || row.anchorMs == null) return false;
  return Math.abs(row.anchorMs - subtitleSeekMs.value) <= 2800;
}

function closestAnchoredSubtitle(ms: number): SubtitleRow | null {
  let best: SubtitleRow | null = null;
  let bestDist = Infinity;
  for (const s of subtitles.value) {
    if (s.anchorMs == null) continue;
    const d = Math.abs(s.anchorMs - ms);
    if (d < bestDist) {
      bestDist = d;
      best = s;
    }
  }
  return best;
}

async function scrollSubtitleToMs(ms: number, force = false) {
  await nextTick();
  const container = subtitleListRef.value;
  if (!container) return;
  const target = closestAnchoredSubtitle(ms);
  if (!target) return;
  if (!force && lastReplaySubtitleId === target.id) return;
  lastReplaySubtitleId = target.id;
  const escaped =
    typeof CSS !== 'undefined' && typeof CSS.escape === 'function'
      ? CSS.escape(target.id)
      : target.id.replace(/\\/g, '\\\\').replace(/"/g, '\\"');
  const el = container.querySelector(`[data-subtitle-id="${escaped}"]`);
  el?.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
}

function onReplayTimeUpdate() {
  const audio = replayAudioRef.value;
  if (!audio || audio.paused) return;
  const ms = Math.round(audio.currentTime * 1000);
  subtitleSeekMs.value = ms;
  void scrollSubtitleToMs(ms, false);
}

function onReplayEnded() {
  isPlayingReplay.value = false;
  lastReplaySubtitleId = null;
}

async function seekToNote(row: NoteRow) {
  selectedNoteId.value = row.id;
  selectedExtractedTaskId.value = `disc-${row.id}`;
  subtitleSeekMs.value = row.offsetMs;
  await scrollSubtitleToMs(row.offsetMs, true);
  const audio = replayAudioRef.value;
  if (!replayObjectUrl.value || !audio) {
    anchorSyncText.value = `定位笔记 · ${row.time}（字幕已滚动；停止录制后可回放录音）`;
    return;
  }
  await nextTick();
  audio.currentTime = row.offsetMs / 1000;
  audio.play().catch(() => {});
  isPlayingReplay.value = true;
  anchorSyncText.value = `回放 · ${row.time}`;
}

function activateExtractedTaskRow(row: ExtractedTaskRow) {
  selectedExtractedTaskId.value = row.id;
  if (!row.noteId) return;
  const n = notes.value.find((x) => x.id === row.noteId);
  if (n) void seekToNote(n);
}

async function toggleReplayPlayback() {
  const audio = replayAudioRef.value;
  if (!replayObjectUrl.value || !audio) return;
  await nextTick();
  if (audio.paused) {
    try {
      await audio.play();
      isPlayingReplay.value = true;
    } catch (e) {
      const msg = e instanceof Error ? e.message : String(e);
      anchorSyncText.value = `回放无法播放：${msg}`;
      isPlayingReplay.value = false;
    }
  } else {
    audio.pause();
    isPlayingReplay.value = false;
  }
}

function onReplayAudioError(ev: Event) {
  const el = ev.target as HTMLAudioElement;
  const code = el.error?.code;
  const map: Record<number, string> = {
    1: 'ABORTED',
    2: 'NETWORK',
    3: 'DECODE',
    4: 'SRC_NOT_SUPPORTED',
  };
  const label = code != null ? map[code] ?? `${code}` : 'unknown';
  anchorSyncText.value = `回放音轨错误（${label}），请尝试重新导入或换格式`;
  isPlayingReplay.value = false;
}

function addNote() {
  const html = editor.value?.getHTML() ?? '';
  const denied = explainAddDiscussionNoteDenied({
    discussionLive: discussionLive.value,
    html,
  });
  if (denied === 'not_recording') {
    anchorSyncText.value = '请先开始麦克风录制或导入外部录音，再使用时间戳打点。';
    return;
  }
  if (denied === 'empty_compose') {
    anchorSyncText.value = '请先在编辑器中输入讨论要点正文。';
    return;
  }
  if (!realtimeClient) {
    anchorSyncText.value = '尚未连接实时通道（请等待连接成功后再打点）。';
    return;
  }
  const offsetMs = liveAudioOffsetMs.value;
  const noteId = `note-${crypto.randomUUID()}`;
  const plain = composePlainText(html);
  realtimeClient.sendNoteAnchor({
    noteId,
    text: html,
    offsetMs,
    docVersion: docEpoch,
  });
  notes.value.unshift({
    id: noteId,
    offsetMs,
    time: formatWallClock(offsetMs),
    text: plain.slice(0, 160),
  });
  selectedNoteId.value = noteId;
  selectedExtractedTaskId.value = `disc-${noteId}`;
  editor.value?.chain().focus().clearContent().run();
  anchorSyncText.value = `笔记已打点 · ${formatWallClock(offsetMs)}（已同步服务端锚点）`;
}

const aiAssistBusy = ref(false);

async function sendAiMessage() {
  const text = aiInput.value.trim();
  if (!text || aiAssistBusy.value) return;
  aiMessages.value.push({ role: 'user', text });
  aiInput.value = '';
  aiAssistBusy.value = true;
  try {
    const subBrief = subtitles.value
      .slice(0, 10)
      .map((s) => `${s.spk}: ${s.en}`)
      .join('\n');
    const notesBrief = notes.value
      .slice(0, 8)
      .map((n) => `[${n.time}] ${n.text}`)
      .join('\n');
    const systemLines = [
      '你是企业会议协作助手。根据下方字幕与笔记摘要回答用户问题；回答简洁、可执行，优先使用中文。',
      subBrief ? `字幕节选：\n${subBrief}` : '',
      notesBrief ? `时间轴笔记节选：\n${notesBrief}` : '',
    ].filter(Boolean);
    const msgs: { role: 'system' | 'user' | 'assistant'; content: string }[] = [
      { role: 'system', content: systemLines.join('\n\n') },
    ];
    for (const row of aiMessages.value) {
      msgs.push(
        row.role === 'ai'
          ? { role: 'assistant', content: row.text }
          : { role: 'user', content: row.text },
      );
    }
    const { reply } = await assistChat(msgs);
    aiMessages.value.push({ role: 'ai', text: reply.trim() || '（模型返回为空）' });
  } catch (error) {
    const text =
      error instanceof ApiContractError
        ? `[${error.code}] ${error.message}`
        : error instanceof Error
          ? error.message
          : 'Assist request failed.';
    aiMessages.value.push({ role: 'ai', text });
  } finally {
    aiAssistBusy.value = false;
  }
}

async function toggleRealtime() {
  if (!recording.value && fileImportBusy.value) {
    anchorSyncText.value = '外部录音导入进行中，请先完成或稍后再开启麦克风录制。';
    return;
  }
  recording.value = !recording.value;
  if (!recording.value) {
    await capture.stop();
    stripPendingSubtitle();
    /** 再等一帧 ACK，避免停录瞬间立刻关 WS 丢掉尾包转写结果 */
    await new Promise<void>((r) => setTimeout(r, 950));
    realtimeClient?.close();
    realtimeClient = null;
    connectionText.value = 'Disconnected';
    heartbeatText.value = 'Heartbeat idle';

    const blob = capture.getReplayBlob();
    if (replayObjectUrl.value) URL.revokeObjectURL(replayObjectUrl.value);
    replayObjectUrl.value = blob && blob.size > 0 ? URL.createObjectURL(blob) : null;
    if (replayObjectUrl.value && blob && blob.size > 0) {
      replayDownloadExt.value = mimeToReplayDownloadExt(blob.type || 'audio/webm');
      const next = appendTab1RecordingHistory({
        isoTime: new Date().toISOString(),
        durationMs: displayElapsedMs.value,
        source: 'mic',
      });
      recordingHistory.value = next;
      highlightedHistoryId.value = next[0]?.id ?? null;
      activeReplayHistoryId.value = next[0]?.id ?? null;
    } else {
      activeReplayHistoryId.value = null;
    }
    isPlayingReplay.value = false;
    resetSubtitleScrollTracking();

    anchorSyncText.value = replayObjectUrl.value ? 'Recording stopped · replay ready' : 'Anchor Sync Idle';
    return;
  }

  prepareNewRealtimeSessionArtifacts();

  realtimeSessionError.value = null;

  try {
    const session = await createRealtimeSession({
      meetingId: 'demo-meeting',
      langHints: ['en', 'zh', 'yue'],
      diarization: true,
      sampleRate: 16000,
    });

    connectRealtimeWsForSession(session);
    anchorSyncText.value = 'Anchor sync active';

    await capture.start((chunk) => {
      liveAudioOffsetMs.value = chunk.offsetMs;
      displayElapsedMs.value = chunk.offsetMs;
      realtimeClient?.sendAudioChunk({
        chunkId: `chunk-${Date.now()}`,
        audioBase64: chunk.audioBase64,
        offsetMs: chunk.offsetMs,
        mimeType: chunk.mimeType,
        sampleRate: chunk.sampleRate,
        channels: chunk.channels,
      });
    });
  } catch (e) {
    clearDraftAnchorDebounce();
    await capture.stop().catch(() => {});
    realtimeClient?.close();
    realtimeClient = null;
    recording.value = false;
    if (e instanceof ApiContractError) {
      realtimeSessionError.value = {
        code: e.code,
        message: e.message,
        requestId: e.requestId,
      };
      connectionText.value = e.code;
    } else {
      const msg = e instanceof Error ? e.message : String(e);
      realtimeSessionError.value = { code: 'SESSION_START_FAILED', message: msg };
      connectionText.value = 'Session start failed';
    }
    heartbeatText.value = 'Heartbeat idle';
    anchorSyncText.value = 'Realtime unavailable · fix error and retry';
  }
}

function triggerExternalAudioPick() {
  audioFileInputRef.value?.click();
}

async function onExternalAudioSelected(ev: Event) {
  const input = ev.target as HTMLInputElement;
  const file = input.files?.[0];
  input.value = '';
  if (!file) return;
  const importLabel = file.name;

  if (recording.value) {
    anchorSyncText.value = '请先停止麦克风录制，再导入外部录音文件。';
    return;
  }
  if (fileImportBusy.value) return;

  clearDraftAnchorDebounce();
  prepareNewRealtimeSessionArtifacts();
  realtimeSessionError.value = null;
  heartbeatText.value = 'Heartbeat idle';
  fileImportBusy.value = true;
  fileImportFileName.value = file.name;
  anchorSyncText.value = `正在打开实时通道并解码「${file.name}」…`;

  try {
    const [hintedDurationMs, session] = await Promise.all([
      probeAudioFileDurationMs(file),
      createRealtimeSession({
        meetingId: 'demo-meeting',
        langHints: ['en', 'zh', 'yue'],
        diarization: true,
        sampleRate: 16000,
      }),
    ]);

    connectRealtimeWsForSession(session);
    anchorSyncText.value = '正在解码并重采样 · 就绪后将推流至 ASR';

    const decoded = await decodeAudioFileMono(file);
    if (replayObjectUrl.value) URL.revokeObjectURL(replayObjectUrl.value);
    replayObjectUrl.value = URL.createObjectURL(monoAudioToReplayWavBlob(decoded));
    replayDownloadExt.value = 'wav';

    anchorSyncText.value = '推流中 · 浏览器将按片段上传至 ASR';

    let chunkIdx = 0;
    let lastOffsetMs = 0;
    for await (const chunk of iterateMonoAudioAsWavChunks(decoded)) {
      lastOffsetMs = chunk.offsetMs;
      liveAudioOffsetMs.value = chunk.offsetMs;
      displayElapsedMs.value = chunk.offsetMs;
      realtimeClient?.sendAudioChunk({
        chunkId: `upload-${chunkIdx++}-${chunk.offsetMs}`,
        audioBase64: chunk.audioBase64,
        offsetMs: chunk.offsetMs,
        mimeType: chunk.mimeType,
        sampleRate: chunk.sampleRate,
        channels: chunk.channels,
      });
      await new Promise<void>((r) => setTimeout(r, 40));
    }

    stripPendingSubtitle();
    /** 转写异步返回：此前立即 close 会导致大量 transcript.final 收不到 */
    const drainMs = Math.min(24_000, 1200 + chunkIdx * 150);
    await new Promise<void>((r) => setTimeout(r, drainMs));

    realtimeClient?.close();
    realtimeClient = null;
    connectionText.value = 'Disconnected';
    heartbeatText.value = 'Heartbeat idle';

    const endMs = hintedDurationMs ?? lastOffsetMs;
    displayElapsedMs.value = endMs > 0 ? endMs : displayElapsedMs.value;
    liveAudioOffsetMs.value = endMs;

    if (replayObjectUrl.value) {
      const next = appendTab1RecordingHistory({
        isoTime: new Date().toISOString(),
        durationMs: displayElapsedMs.value,
        source: 'import',
        label: importLabel,
      });
      recordingHistory.value = next;
      highlightedHistoryId.value = next[0]?.id ?? null;
      activeReplayHistoryId.value = next[0]?.id ?? null;
    }
    anchorSyncText.value = '导入完成 · 可回放原文件并对照下方字幕时间轴';
  } catch (e) {
    clearDraftAnchorDebounce();
    stripPendingSubtitle();
    realtimeClient?.close();
    realtimeClient = null;
    connectionText.value = 'Disconnected';
    heartbeatText.value = 'Heartbeat idle';

    if (e instanceof ApiContractError) {
      realtimeSessionError.value = {
        code: e.code,
        message: e.message,
        requestId: e.requestId,
      };
    } else {
      const msg = e instanceof Error ? e.message : String(e);
      realtimeSessionError.value = { code: 'FILE_IMPORT_FAILED', message: msg };
    }
    anchorSyncText.value = '外部录音导入失败 · 请更换格式或缩短文件后重试';
  } finally {
    fileImportBusy.value = false;
    fileImportFileName.value = '';
  }
}

onMounted(() => {
  refreshRecordingHistory();
  void loadMaidxDatabaseOptions();
});

onBeforeUnmount(() => {
  if (copyHintTimer) {
    clearTimeout(copyHintTimer);
    copyHintTimer = null;
  }
  clearDraftAnchorDebounce();
  capture.stop().catch(() => {});
  realtimeClient?.close();
  editor.value?.destroy();
  if (replayObjectUrl.value) URL.revokeObjectURL(replayObjectUrl.value);
});
</script>

<template>
  <section class="voice-page">
    <audio
      ref="replayAudioRef"
      class="replay-audio"
      :src="replayObjectUrl ?? undefined"
      preload="auto"
      @timeupdate="onReplayTimeUpdate"
      @ended="onReplayEnded"
      @error="onReplayAudioError"
    />

    <header class="status-stack">
      <div v-if="realtimeSessionError" class="roro-alert" role="alert">
        <div class="roro-alert-copy">
          <span class="roro-alert-code">{{ realtimeSessionError.code }}</span>
          <span class="roro-alert-msg">{{ realtimeSessionError.message }}</span>
          <span v-if="realtimeSessionError.requestId" class="roro-alert-rid"
            >request_id {{ realtimeSessionError.requestId }}</span
          >
        </div>
        <div class="roro-alert-actions">
          <button
            v-if="realtimeSessionError.requestId"
            type="button"
            class="roro-copy"
            @click="copyPlain(realtimeSessionError.requestId!, '已复制 request_id')"
          >
            复制 ID
          </button>
          <button type="button" class="roro-dismiss" @click="realtimeSessionError = null">
            Dismiss
          </button>
        </div>
      </div>
      <div
        v-if="wsContractMeta && (wsContractMeta.requestId || wsContractMeta.code)"
        class="ws-contract-strip"
        role="region"
        aria-label="Realtime WebSocket 契约错误（可抄录）"
      >
        <span v-if="wsContractMeta.code" class="ws-contract-code">{{ wsContractMeta.code }}</span>
        <code v-if="wsContractMeta.requestId" class="ws-contract-rid">{{
          wsContractMeta.requestId
        }}</code>
        <button type="button" class="ws-contract-copy" @click="copyWsContractDebug">
          复制调试信息
        </button>
      </div>
      <p v-if="copyHint" class="copy-hint" aria-live="polite">{{ copyHint }}</p>
      <div class="status-bar">
        <div class="live">
          <span class="dot" :class="{ idle: !sessionActivityLive }" />
          {{ sessionActivityLabel }} · {{ connectionText }}
          <span v-if="fileImportFileName && fileImportBusy" class="file-import-name">{{ fileImportFileName }}</span>
        </div>
        <div class="heartbeat-status">{{ heartbeatText }}</div>
        <div class="anchor-status">{{ anchorSyncText }}</div>
        <div class="kai-save-toolbar" role="group" aria-label="选择 Structured Data 目标数据库并保存">
          <div class="kai-save-row">
            <span class="kai-label-tab1">保存到库</span>
            <input
              v-if="showDatabaseSearch"
              v-model="databaseSearchQuery"
              type="search"
              class="kai-input-tab1-search"
              placeholder="筛选数据库…"
              aria-label="按名称或 ID 筛选数据库"
            />
            <select
              v-model="saveTargetDatabaseId"
              class="kai-select-tab1 font-mono-kai"
              :disabled="databaseListLoading || saveToTab2Busy || maidxDatabases.length === 0"
              aria-label="选择目标数据库"
            >
              <option value="">{{ databaseListLoading ? '加载中…' : '选择目标数据库…' }}</option>
              <option v-for="db in filteredMaidxDatabases" :key="db.id" :value="db.id">
                {{ db.name }} · {{ db.id }}
              </option>
            </select>
            <button
              type="button"
              class="btn-kai-tiny ghost"
              :disabled="databaseListLoading"
              @click="loadMaidxDatabaseOptions"
            >
              刷新
            </button>
            <button
              type="button"
              class="btn-kai-tiny primary"
              :disabled="saveToTab2Busy || databaseListLoading"
              @click="saveToTab2SelectedDatabase"
            >
              {{ saveToTab2Busy ? '保存中…' : '保存勾选' }}
            </button>
          </div>
          <div class="kai-save-meta-row">
            <code v-if="saveTargetDatabaseId.trim()" class="kai-id-chip font-mono-kai">{{ saveTargetDatabaseId }}</code>
            <span class="kai-hint-tab1" :title="saveTargetSummaryLine">{{ saveTargetSummaryLine }}</span>
          </div>
        </div>
      </div>
    </header>

    <div class="middle">
      <aside class="left-pane transcript-pane">
        <div class="pane-head">
          <div class="pane-head-title-stack">
            <span>Live Transcript</span>
            <span
              v-if="realtimeWorkspaceTokens.length"
              class="pane-micro-hint"
              title="已定稿字幕行若与关键字不匹配会变淡（占位草稿行不受影响）"
            >
              顶栏检索：不匹配行已淡化
            </span>
          </div>
          <div class="pane-head-controls">
            <button type="button" class="link-mini ghost" @click="selectAllFilteredSubtitlesForExport">
              全选可见字幕
            </button>
            <button type="button" class="link-mini ghost" @click="clearExportPicks">清除勾选</button>
            <button type="button" class="icon-btn" title="节选依赖左侧勾选与中部笔记">⇩</button>
          </div>
        </div>
        <div v-if="props.workspaceNavigate" class="pane-crosslink-strip" aria-label="模块跳转">
          <button type="button" class="link-mini" @click="props.workspaceNavigate?.('maidx')">
            结构化入库
          </button>
          <button type="button" class="link-mini" @click="props.workspaceNavigate?.('knowledge')">
            知识网络
          </button>
        </div>
        <p
          v-if="translationConfigHintVisible"
          class="subtitle-trans-hint-banner"
          role="status"
        >
          未返回译文：请在后端设置 <code class="subtitle-trans-hint-code">DEEPINFRA_API_KEY</code> 或在应用设置中填写 DeepInfra Key。
        </p>
        <div ref="subtitleListRef" class="subtitle-list transcript-scroll" aria-label="实时字幕列表">
          <p v-if="!hasRenderableSubtitles" class="subtitle-empty">
            开始麦克风录制或导入外部录音后，定稿字幕会出现在此列表：<strong>最新在上</strong>；正在进行识别时顶部会有一条虚线占位草稿。
          </p>
          <p v-else-if="visibleFinalSubtitleCount > 0 && transcriptWorkspaceFilterStale" class="subtitle-filter-empty">
            当前关键字未匹配任何<strong>已定稿</strong>字幕；请调整「Search Persona」或在下方查看淡化行。（占位草稿仍显示在顶端时不受筛选淡出影响。）
          </p>
          <div
            v-for="s in subtitles"
            v-show="isSubtitleRowRenderable(s)"
            :key="s.id"
            :data-subtitle-id="s.id"
            class="subtitle-item"
            :class="{
              flash: subtitleHighlighted(s),
              'subtitle-pending': s.id === PENDING_SUBTITLE_ID,
              'export-picked': selectedSubtitleIds.has(s.id),
              'search-muted':
                realtimeWorkspaceTokens.length > 0 && !subtitleMatchesWorkspaceFilter(s),
            }"
          >
            <label
              class="subtitle-pick"
              :aria-label="s.id === PENDING_SUBTITLE_ID ? '定稿后再勾选' : '勾选以写入 Tab2'"
              @click.stop
            >
              <input
                type="checkbox"
                :checked="selectedSubtitleIds.has(s.id)"
                :disabled="s.id === PENDING_SUBTITLE_ID"
                @change="toggleSubtitleExportSelected(s.id)"
              />
            </label>
            <div class="t" dir="ltr">{{ s.t }}</div>
            <div class="text" dir="auto">
              <p
                v-if="s.en.trim().length || s.id === PENDING_SUBTITLE_ID"
                class="subtitle-line-en"
                dir="auto"
              >
                {{ s.en.trim() ? s.en : '…' }}
              </p>
              <p
                v-if="s.id === PENDING_SUBTITLE_ID || s.zh.trim().length"
                class="zh subtitle-line-zh"
                dir="auto"
              >
                {{ s.zh }}
              </p>
            </div>
            <div class="spk" dir="ltr" :title="s.spk">{{ s.spk }}</div>
          </div>
        </div>
      </aside>

      <main class="center-pane">
        <div class="toolbar">
          <div class="format-toolbar" role="toolbar" aria-label="笔记格式快捷键">
            <span class="format-toolbar-hint">格式：</span>
            <button
              type="button"
              class="tb-btn"
              :disabled="!editor"
              title="粗体（Ctrl+B / ⌘B）"
              @click.prevent="tiptapBold"
            >
              粗体
            </button>
            <button
              type="button"
              class="tb-btn"
              :disabled="!editor"
              title="斜体（Ctrl+I / ⌘I）"
              @click.prevent="tiptapItalic"
            >
              斜体
            </button>
            <button
              type="button"
              class="tb-btn"
              :disabled="!editor"
              title="删除线（无下划线扩展时可用于划掉文字）"
              @click.prevent="tiptapStrike"
            >
              删除线
            </button>
            <span class="format-sep" aria-hidden="true">|</span>
            <button
              type="button"
              class="tb-btn"
              :disabled="!editor"
              title="无序列表 · 快捷键与常见编辑器类似"
              @click.prevent="tiptapBulletList"
            >
              • 列表
            </button>
            <button
              type="button"
              class="tb-btn"
              :disabled="!editor"
              title="编号列表"
              @click.prevent="tiptapOrderedList"
            >
              1. 编号
            </button>
          </div>
          <div class="toolbar-session">
            时长 {{ durationLabel }} · 已打点 {{ notes.length }} 条 · 待入库勾选
            {{ exportPickSummary.subN }} 字幕 / {{ exportPickSummary.noteN }} 笔记 · 草稿 @{{
              formatWallClock(lastAnchorOffset)
            }}
          </div>
        </div>
        <div class="editor">
          <h2>Key Discussion Points</h2>
          <p class="hint">
            打点的时间戳与字幕均相对「本会话零点」。可选用麦克风实时录制，或使用下方「导入外部录音」上传其它 App
            导出的 m4a/mp3/wav 等常见格式；系统将解码为 16kHz WAV 分段走同一实时 ASR
            通道。勾选左侧已定稿字幕与本列表中的笔记后，在顶栏「选择目标数据库」并保存到 Structured Data（列表由服务端拉取；若曾在
            Tab2 选过库会预填为建议，可在保存前改选）。
          </p>
          <div class="lines">
            <div
              v-for="row in notes"
              :key="row.id"
              class="line-wrap"
              :class="{ 'export-picked': selectedExportNoteIds.has(row.id) }"
            >
              <label class="line-pick-note" @click.stop>
                <input
                  type="checkbox"
                  :checked="selectedExportNoteIds.has(row.id)"
                  :aria-label="`勾选笔记 ${row.time}`"
                  @change="toggleNoteExportSelected(row.id)"
                />
              </label>
              <button
                type="button"
                class="line"
                :class="{
                  active: selectedNoteId === row.id,
                  'search-muted':
                    realtimeWorkspaceTokens.length > 0 && !noteMatchesWorkspaceFilter(row),
                }"
                @click="seekToNote(row)"
              >
                <span>[{{ row.time }}]</span>
                <p>{{ row.text }}</p>
              </button>
            </div>
          </div>
          <div class="compose">
            <EditorContent :editor="editor" class="tiptap-shell" />
            <button type="button" class="btn black" @click="addNote">Add Timestamp Note</button>
          </div>
        </div>
      </main>

      <aside class="right-pane">
        <section class="recording-console" aria-label="当前会话录音回放">
          <div class="rec-head-row">
            <span class="rec-console-label">回放</span>
            <span class="rec-console-duration">{{ durationLabel }}</span>
          </div>
          <div class="rec-wave-mini" :class="{ live: sessionActivityLive }" aria-hidden="true">
            <span v-for="i in 16" :key="'rw-' + i" class="rec-wave-mini-bar" :style="{ animationDelay: `${i * 40}ms` }" />
          </div>
          <div class="rec-console-actions">
            <button
              type="button"
              class="btn-kai-tiny primary"
              :disabled="!replayObjectUrl || fileImportBusy"
              title="回放当前本条音轨"
              @click="toggleReplayPlayback"
            >
              {{ isPlayingReplay ? 'Pause' : 'Replay' }}
            </button>
            <button
              type="button"
              class="btn-kai-tiny ghost"
              :disabled="!replayObjectUrl"
              title="下载当前浏览器中的回放文件（麦克风多为 WebM，导入解码为 WAV）"
              @click="downloadCurrentReplayClip"
            >
              Download
            </button>
          </div>
          <div v-if="recordingHistory.length" class="rec-history-block">
            <div class="rec-history-toolbar">
              <span class="rec-history-label">最近会话</span>
              <div class="rec-history-toolbar-actions">
                <button type="button" class="link-mini ghost" @click="selectAllRecordingHistory">
                  全选
                </button>
                <button type="button" class="link-mini ghost" @click="clearRecordingHistorySelection">
                  清除选择
                </button>
                <button
                  type="button"
                  class="btn-kai-tiny ghost"
                  :disabled="!canDeleteSelectedHistory"
                  @click="deleteSelectedRecordingHistory"
                >
                  删除
                </button>
              </div>
            </div>
            <p class="rec-history-use-hint">
              勾选条目后点「删除」；若选中包含当前回放对应会话，将清空播放器。
            </p>
            <div class="rec-history-list">
              <div
                v-for="h in recordingHistory"
                :key="h.id"
                class="rec-history-row"
                :class="{ 'history-row-picked': selectedHistoryIds.has(h.id) }"
              >
                <label class="rec-history-check" @click.stop>
                  <input
                    type="checkbox"
                    :checked="selectedHistoryIds.has(h.id)"
                    :aria-label="`选择会话 ${formatRecordingHistoryTime(h.isoTime)}`"
                    @change="toggleHistoryRowSelected(h.id, $event)"
                  />
                </label>
                <button
                  type="button"
                  class="rec-history-btn font-mono-kai"
                  :class="{ active: highlightedHistoryId === h.id }"
                  :title="
                    (h.source === 'import' && h.label ? h.label + ' · ' : '') +
                    `${formatRecordingHistoryTime(h.isoTime)}`
                  "
                  @click="onPickHistoryRow(h)"
                >
                  <span class="rec-history-source">{{ h.source === 'mic' ? 'MIC' : '导入' }}</span>
                  {{ formatWallClock(h.durationMs) }}
                  <span class="rec-history-dot"> · </span>
                  <span>{{ formatRecordingHistoryTime(h.isoTime) }}</span>
                </button>
              </div>
            </div>
          </div>
          <p v-else class="rec-history-empty kai-hint-tab1">
            停止录制或完成导入后出现条目（仅存时长与来源摘要；回放始终在「当前本条音轨」）。
          </p>
        </section>

        <section class="tasks-panel">
          <div class="tasks-head-row">
            <span class="tasks-head">Extracted Tasks</span>
            <span v-if="extractedTaskRows.length" class="tasks-progress"
              >{{ extractedTasksDoneCount }}/{{ extractedTaskRows.length }}</span
            >
          </div>
          <ul v-if="extractedTaskRows.length" class="tasks-list">
            <li
              v-for="row in extractedTaskRows"
              :key="row.id"
              role="button"
              tabindex="0"
              class="tasks-row"
              :class="{
                'is-discussion': row.source === 'discussion',
                clickable: !!row.noteId || row.source === 'assistant',
                active: selectedExtractedTaskId === row.id,
                done: extractedTaskDoneIds.has(row.id),
                'search-muted':
                  realtimeWorkspaceTokens.length > 0 && !taskMatchesWorkspaceFilter(row),
              }"
              :aria-current="
                selectedExtractedTaskId === row.id && row.noteId ? 'location' : undefined
              "
              @click="activateExtractedTaskRow(row)"
              @keydown.enter.prevent="activateExtractedTaskRow(row)"
              @keydown.space.prevent="activateExtractedTaskRow(row)"
            >
              <label class="task-check" @click.stop>
                <input
                  type="checkbox"
                  :checked="extractedTaskDoneIds.has(row.id)"
                  :aria-label="`已完成：${row.display.slice(0, 80)}`"
                  @change="toggleExtractedTaskDone(row.id, $event)"
                />
              </label>
              <span v-if="row.source === 'discussion'" class="task-pill">Note</span>
              <span v-else class="task-pill ai">AI</span>
              <span class="task-text">{{ row.display }}</span>
              <span
                v-if="
                  props.workspaceNavigate &&
                  workspaceSearchFragmentFromExtracted(row.display).length > 0
                "
                class="tasks-row-cross"
              >
                <button
                  type="button"
                  class="task-cross-btn"
                  aria-label="在知识网络中用此任务关键字筛选"
                  title="知识网络 Tab + 搜索"
                  @click.stop="jumpExtractedTaskToKnowledge(row)"
                >
                  KN
                </button>
                <button
                  type="button"
                  class="task-cross-btn"
                  aria-label="在结构化数据中筛选数据库列表"
                  title="Structured Data Tab + 搜索"
                  @click.stop="jumpExtractedTaskToMaidx(row)"
                >
                  SD
                </button>
              </span>
            </li>
          </ul>
          <p v-else class="tasks-placeholder">
            使用中部「Add Timestamp Note」打点，或向 AI 助手提问并要求用编号 / 条目回复，任务会聚合在此。
          </p>
        </section>
        <div class="pane-head assistant-head">AI Assistant</div>
        <div class="messages">
          <div
            v-for="(m, i) in aiMessages"
            :key="i"
            :class="[
              'bubble',
              m.role,
              {
                'search-muted':
                  realtimeWorkspaceTokens.length > 0 &&
                  !matchesWorkspaceTokens(m.text, realtimeWorkspaceTokens),
              },
            ]"
          >
            {{ m.text }}
          </div>
        </div>
        <div class="chat-input">
          <input v-model="aiInput" placeholder="Ask follow-up questions..." @keydown.enter.prevent="sendAiMessage" />
          <button type="button" @click="sendAiMessage" :disabled="aiAssistBusy">➤</button>
        </div>
      </aside>
    </div>

    <footer class="bottom-bar">
      <div class="wave-slot">
        <div class="waveform" :class="{ active: sessionActivityLive }">
          <span
            v-for="i in 32"
            :key="'w-' + i"
            class="wave-bar"
            :style="{ animationDelay: `${i * 32}ms` }"
          />
        </div>
        <span class="wave-caption">Session waveform</span>
      </div>
      <div class="bottom-meta">
        <strong>{{ durationLabel }}</strong>
        <span class="meta-sub">recording wall clock</span>
      </div>
      <div class="buttons">
        <input
          ref="audioFileInputRef"
          class="audio-file-input"
          type="file"
          accept="audio/*,.m4a,.mp3,.aac,.caf,.wav,.opus,.ogg,.webm,.flac"
          @change="onExternalAudioSelected"
        />
        <button type="button" class="btn" :disabled="recording || fileImportBusy" @click="triggerExternalAudioPick">
          Import
        </button>
        <button type="button" class="btn" title="麦克风由 Start Recording 自动启用">Mic</button>
        <button type="button" class="btn black" :disabled="fileImportBusy" @click="toggleRealtime">
          {{ recording ? 'Stop Recording' : 'Start Recording' }}
        </button>
      </div>
    </footer>
  </section>
</template>

<style scoped>
.replay-audio {
  position: absolute;
  width: 0;
  height: 0;
  opacity: 0;
  pointer-events: none;
}

.voice-page {
  height: 100%;
  min-height: 0;
  display: grid;
  grid-template-rows: auto minmax(0, 1fr) auto;
  background: var(--accent);
  position: relative;
  overflow: hidden;
}

.status-stack {
  border-bottom: 1px solid var(--line);
  display: flex;
  flex-direction: column;
}

.ws-contract-strip {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px 12px;
  padding: 6px 12px 8px;
  background: #fffbeb;
  border-bottom: 1px solid #fcd34d;
  font-size: 11px;
  color: var(--label-slate);
}

.ws-contract-code {
  font-weight: 700;
  font-family: ui-monospace, monospace;
  font-size: 10px;
  padding: 2px 6px;
  border-radius: 4px;
  background: #fef3c7;
  color: #92400e;
}

.ws-contract-rid {
  flex: 1 1 200px;
  min-width: 0;
  font-family: ui-monospace, monospace;
  font-size: 10px;
  padding: 4px 8px;
  border-radius: 6px;
  background: var(--surface-muted);
  color: var(--text);
  word-break: break-all;
}

.ws-contract-copy {
  flex-shrink: 0;
  border: 1px solid var(--line-strong);
  background: var(--bg);
  border-radius: 6px;
  padding: 4px 10px;
  font-size: 11px;
  font-weight: 600;
  cursor: pointer;
  color: var(--text);
}

.ws-contract-copy:hover {
  border-color: var(--text-subtle);
}

.copy-hint {
  margin: 0;
  padding: 4px 12px 6px;
  font-size: 10px;
  color: var(--ok-text);
  background: var(--badge-success-bg);
}

.roro-alert {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  padding: 8px 12px;
  background: var(--roro-surface);
  border-bottom: 1px solid var(--roro-border);
  font-size: 12px;
}
.roro-alert-copy {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 8px;
  color: var(--roro-text);
  min-width: 0;
}
.roro-alert-code {
  font-weight: 700;
  font-family: ui-monospace, monospace;
  background: var(--roro-code-bg);
  padding: 2px 6px;
  border-radius: 4px;
}
.roro-alert-msg {
  flex: 1;
  word-break: break-word;
}
.roro-alert-rid {
  flex-basis: 100%;
  font-size: 10px;
  color: var(--roro-muted);
  font-family: ui-monospace, monospace;
}

.roro-alert-actions {
  display: flex;
  flex-shrink: 0;
  gap: 6px;
  align-items: flex-start;
}

.roro-copy {
  border: 1px solid var(--roro-dismiss-border);
  background: var(--bg);
  border-radius: 6px;
  padding: 4px 10px;
  font-size: 11px;
  cursor: pointer;
  color: var(--roro-text);
  white-space: nowrap;
}

.roro-copy:hover {
  border-color: var(--roro-muted);
}

.roro-dismiss {
  flex-shrink: 0;
  border: 1px solid var(--roro-dismiss-border);
  background: var(--bg);
  border-radius: 6px;
  padding: 4px 10px;
  font-size: 11px;
  cursor: pointer;
  color: var(--roro-muted);
}

.status-bar {
  flex-shrink: 0;
  min-height: 40px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px 10px;
  padding: 0 12px;
  font-size: 12px;
  background: var(--bg);
}

.live {
  color: var(--live);
  font-weight: 600;
  text-transform: uppercase;
  letter-spacing: 0.4px;
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
  min-width: 0;
}

.heartbeat-status {
  color: var(--muted);
  font-size: 11px;
  margin-left: auto;
  margin-right: 10px;
}

.anchor-status {
  color: var(--muted);
  font-size: 11px;
  margin-right: 12px;
  flex: 1;
  min-width: 120px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.kai-save-toolbar {
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  gap: 6px;
  flex-shrink: 0;
  max-width: min(400px, 46vw);
  min-width: 0;
}

.kai-save-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: flex-end;
  gap: 6px;
  width: 100%;
}

.kai-label-tab1 {
  font-size: 9px;
  font-weight: 800;
  letter-spacing: 0.28em;
  text-transform: uppercase;
  color: var(--muted);
  flex-shrink: 0;
  margin-right: 2px;
}

.kai-input-tab1-search {
  flex: 1 1 120px;
  min-width: 0;
  max-width: 100%;
  box-sizing: border-box;
  font-size: 11px;
  padding: 6px 8px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--line);
  background: var(--surface-input);
  color: var(--text);
}

.kai-select-tab1 {
  flex: 1 1 160px;
  min-width: 0;
  max-width: 100%;
  font-size: 11px;
  padding: 6px 8px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--line-strong);
  background: var(--card);
  color: var(--text);
}

.btn-kai-tiny {
  flex-shrink: 0;
  font-size: 11px;
  font-weight: 600;
  padding: 6px 10px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--line-strong);
  background: var(--card);
  color: var(--text);
  cursor: pointer;
}

.btn-kai-tiny:disabled {
  opacity: 0.42;
  cursor: not-allowed;
}

.btn-kai-tiny.ghost:hover:not(:disabled) {
  border-color: var(--text-subtle);
  background: var(--surface-subtle);
}

.btn-kai-tiny.primary {
  background: var(--primary);
  border-color: var(--primary);
  color: var(--on-primary);
}

.btn-kai-tiny.primary:hover:not(:disabled) {
  opacity: 0.92;
}

.kai-save-meta-row {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  justify-content: flex-end;
  gap: 8px;
  width: 100%;
  max-width: 100%;
}

.kai-id-chip {
  font-size: 10px;
  padding: 2px 6px;
  border-radius: 6px;
  background: var(--surface-muted);
  color: var(--label-slate);
  max-width: 100%;
  overflow: hidden;
  text-overflow: ellipsis;
}

.kai-hint-tab1 {
  flex: 1 1 140px;
  min-width: 0;
  font-size: 10px;
  line-height: 1.35;
  color: var(--placeholder-mute);
  text-align: right;
  overflow: hidden;
  display: -webkit-box;
  -webkit-box-orient: vertical;
  line-clamp: 2;
  -webkit-line-clamp: 2;
}

.dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--recording-dot);
}

.dot.idle {
  background: var(--dot-idle);
}

.file-import-name {
  flex: 0 1 auto;
  max-width: 160px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-weight: 500;
  color: var(--text-subtle);
  margin-left: 6px;
  text-transform: none;
}

.audio-file-input {
  position: absolute;
  width: 0;
  height: 0;
  opacity: 0;
  pointer-events: none;
}

.middle {
  min-height: 0;
  overflow: hidden;
  display: grid;
  grid-template-columns: minmax(252px, 28%) minmax(0, 1fr) minmax(296px, 26%);
}

.transcript-pane {
  display: flex;
  flex-direction: column;
  background: var(--bg);
}

.transcript-scroll {
  flex: 1;
  min-height: 0;
  padding: 6px 10px 12px !important;
}

.left-pane,
.center-pane,
.right-pane {
  border-right: 1px solid var(--line);
  min-height: 0;
}

.pane-head {
  height: 48px;
  border-bottom: 1px solid var(--line);
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 12px;
  font-size: 13px;
  font-weight: 600;
  gap: 8px;
}

.pane-head-title-stack {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 2px;
  min-width: 0;
}

.pane-micro-hint {
  font-size: 9px;
  font-weight: 600;
  color: var(--placeholder-mute);
  letter-spacing: 0.02em;
  max-width: 240px;
  line-height: 1.2;
}

.pane-head-controls {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
  justify-content: flex-end;
}

.link-mini.ghost {
  background: transparent;
  border: 1px dashed color-mix(in srgb, var(--line-strong) 55%, transparent);
  color: var(--muted);
}

.pane-crosslink-strip {
  flex-shrink: 0;
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  padding: 6px 12px 8px;
  border-bottom: 1px solid var(--line);
  background: var(--surface-subtle, var(--bg));
}

.link-mini {
  font-size: 10px;
  font-weight: 600;
  padding: 5px 10px;
  border-radius: 999px;
  border: 1px solid var(--line);
  background: var(--bg);
  color: var(--text);
  cursor: pointer;
}

.link-mini:hover {
  border-color: var(--primary);
  color: var(--primary);
}

.icon-btn {
  border: 0;
  background: transparent;
  color: var(--muted);
  cursor: pointer;
}

.center-pane {
  display: grid;
  grid-template-rows: auto minmax(0, 1fr);
  background: var(--bg);
  overflow: hidden;
}

.toolbar {
  border-bottom: 1px solid var(--line);
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  padding: 6px 12px;
  color: var(--muted);
  font-size: 12px;
}

.format-toolbar {
  display: inline-flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 4px;
  color: var(--text, #374151);
}

.format-toolbar-hint {
  margin-right: 2px;
  font-size: 11px;
  color: var(--muted);
}

.format-sep {
  margin: 0 4px;
  color: var(--line);
  user-select: none;
}

.toolbar-session {
  text-align: right;
  flex: 1 1 240px;
  min-width: 0;
}

.tb-btn {
  border: 1px solid var(--line);
  background: var(--surface-subtle);
  border-radius: 8px;
  padding: 4px 9px;
  font-size: 11px;
  font-weight: 600;
  color: inherit;
  cursor: pointer;
  line-height: 1.35;
}

.tb-btn:hover:not(:disabled) {
  border-color: var(--primary, #111827);
}

.tb-btn:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}

.editor {
  min-height: 0;
  overflow: auto;
  padding: 20px;
}

.hint {
  margin: 0 0 12px;
  font-size: 12px;
  color: var(--muted);
  line-height: 1.45;
}

h2 {
  margin: 0 0 14px;
  font-size: 31px;
  font-weight: 600;
  letter-spacing: -0.4px;
}

.lines {
  display: grid;
  gap: 8px;
  margin-bottom: 12px;
}

.line-wrap {
  display: grid;
  grid-template-columns: 28px minmax(0, 1fr);
  gap: 6px;
  align-items: stretch;
}

.line-pick-note {
  display: flex;
  align-items: flex-start;
  justify-content: center;
  padding-top: 10px;
}

.line-pick-note input {
  cursor: pointer;
}

.line-wrap.export-picked .line {
  border-color: color-mix(in srgb, var(--primary) 45%, transparent);
}

.line {
  display: grid;
  grid-template-columns: 76px 1fr;
  gap: 10px;
  font-size: 13px;
  text-align: left;
  border: 1px solid transparent;
  background: var(--surface-subtle);
  border-radius: 10px;
  padding: 8px 10px;
  cursor: pointer;
  width: 100%;
  min-width: 0;
}

.line:hover {
  border-color: var(--line);
}

.line.active {
  border-color: var(--primary);
  background: var(--bg);
}

.line.search-muted {
  opacity: 0.35;
}

.line.search-muted.active {
  opacity: 1;
}

.line span {
  color: var(--muted);
  font-size: 11px;
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  padding-top: 2px;
}

.line p {
  margin: 0;
  line-height: 1.45;
}

.compose textarea {
  width: 100%;
  min-height: 84px;
  border: 1px solid var(--line);
  border-radius: 10px;
  padding: 10px;
  font-size: 13px;
  margin-bottom: 8px;
  resize: vertical;
}

.tiptap-shell {
  border: 1px solid var(--line);
  border-radius: 10px;
  min-height: 84px;
  padding: 10px;
  margin-bottom: 8px;
  background: var(--bg);
}

.right-pane {
  border-right: 0;
  background: var(--surface-subtle);
  display: grid;
  grid-template-rows: auto auto 48px minmax(0, 1fr) auto;
  min-height: 0;
  min-width: 0;
}

.recording-console {
  flex-shrink: 0;
  border-bottom: 1px solid var(--line);
  background: var(--bg);
  padding: 10px 12px 12px;
  display: flex;
  flex-direction: column;
  gap: 10px;
  max-height: 220px;
  min-height: 0;
  overflow: hidden;
}

.rec-head-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  min-width: 0;
}

.rec-console-label {
  font-size: 10px;
  font-weight: 800;
  letter-spacing: 0.35em;
  text-transform: uppercase;
  color: var(--muted);
}

.rec-console-duration {
  font-variant-numeric: tabular-nums;
  font-size: 12px;
  font-weight: 700;
  color: var(--text);
}

.rec-wave-mini {
  display: flex;
  align-items: flex-end;
  gap: 2px;
  height: 32px;
  opacity: 0.35;
  transition: opacity 0.2s ease;
}

.rec-wave-mini.live {
  opacity: 0.85;
}

.rec-wave-mini-bar {
  flex: 0 0 3px;
  height: 30%;
  border-radius: 2px;
  background: linear-gradient(180deg, var(--muted), var(--line-strong));
  transform-origin: bottom;
  animation: rec-mini-idle 1.2s ease-in-out infinite alternate;
}

.rec-wave-mini.live .rec-wave-mini-bar {
  background: linear-gradient(180deg, var(--label-slate), var(--text));
  animation-name: rec-mini-live;
}

@keyframes rec-mini-idle {
  0% {
    transform: scaleY(0.25);
  }
  100% {
    transform: scaleY(0.45);
  }
}

@keyframes rec-mini-live {
  0% {
    transform: scaleY(0.12);
  }
  100% {
    transform: scaleY(1);
  }
}

.rec-console-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.rec-history-block {
  min-height: 0;
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.rec-history-label {
  font-size: 9px;
  font-weight: 700;
  letter-spacing: 0.06em;
  text-transform: uppercase;
  color: var(--placeholder-mute);
}

.rec-history-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
}

.rec-history-toolbar-actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
}

.rec-history-use-hint {
  margin: 0;
  font-size: 10px;
  line-height: 1.35;
  color: var(--placeholder-mute);
}

.rec-history-row {
  display: grid;
  grid-template-columns: 26px minmax(0, 1fr);
  gap: 4px;
  align-items: stretch;
}

.rec-history-check {
  display: flex;
  align-items: flex-start;
  justify-content: center;
  padding-top: 8px;
  cursor: default;
}

.rec-history-check input {
  width: 14px;
  height: 14px;
  cursor: pointer;
  accent-color: var(--text);
}

.rec-history-row.history-row-picked .rec-history-btn {
  border-color: color-mix(in srgb, var(--primary) 35%, transparent);
  background: color-mix(in srgb, var(--primary) 5%, transparent);
}

.rec-history-list {
  display: flex;
  flex-direction: column;
  gap: 4px;
  overflow-y: auto;
  max-height: 120px;
  padding-right: 2px;
  scrollbar-gutter: stable;
}

.rec-history-empty {
  margin: 0;
}

.rec-history-btn {
  display: block;
  width: 100%;
  box-sizing: border-box;
  text-align: left;
  font-size: 10px;
  padding: 6px 8px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--line);
  background: var(--surface-muted);
  color: var(--text-subtle);
  cursor: pointer;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.rec-history-btn:hover {
  border-color: var(--text-subtle);
  color: var(--text);
}

.rec-history-btn.active {
  border-color: var(--primary);
  background: color-mix(in srgb, var(--primary) 6%, transparent);
  color: var(--text);
}

.rec-history-source {
  display: inline-block;
  margin-right: 6px;
  padding: 1px 4px;
  border-radius: 4px;
  font-size: 8px;
  font-weight: 800;
  letter-spacing: 0.04em;
  background: var(--accent);
  color: var(--muted);
}

.rec-history-dot {
  opacity: 0.5;
  font-weight: 400;
}

.tasks-panel {
  border-bottom: 1px solid var(--line);
  background: var(--bg);
  padding: 10px 12px;
  max-height: 200px;
  min-height: 0;
  overflow: auto;
}

.tasks-head-row {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 8px;
}

.tasks-head {
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 0.4px;
  text-transform: uppercase;
  color: var(--muted);
}

.tasks-progress {
  font-size: 10px;
  font-weight: 700;
  color: var(--placeholder-mute);
  letter-spacing: 0.35px;
  font-variant-numeric: tabular-nums;
}

.tasks-list {
  list-style: none;
  margin: 0;
  padding: 0;
  font-size: 12px;
  line-height: 1.45;
  color: var(--text);
}

.tasks-row {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  cursor: pointer;
}

.tasks-row + .tasks-row {
  margin-top: 8px;
}

.tasks-row:not(.done):hover .task-text {
  text-decoration: underline;
}

.tasks-row-cross {
  display: inline-flex;
  flex-shrink: 0;
  gap: 4px;
  align-items: flex-start;
  margin-left: auto;
  padding-left: 4px;
}

.task-cross-btn {
  border: 1px solid var(--line);
  background: var(--bg);
  color: var(--muted);
  font-size: 9px;
  font-weight: 700;
  letter-spacing: 0.02em;
  border-radius: 6px;
  padding: 2px 5px;
  cursor: pointer;
  line-height: 1.2;
}

.task-cross-btn:hover {
  border-color: var(--primary);
  color: var(--primary);
}

.task-text {
  flex: 1;
  min-width: 0;
}

.tasks-row:focus-visible {
  outline: 2px solid var(--text);
  outline-offset: 2px;
  border-radius: 6px;
}

.tasks-row.active {
  background: rgba(17, 24, 39, 0.04);
  margin-left: -6px;
  margin-right: -6px;
  padding-left: 6px;
  padding-right: 6px;
  border-radius: 8px;
  border: 1px solid var(--text);
}

.tasks-row.active .task-text {
  text-decoration: none;
}

.tasks-row.done .task-text {
  text-decoration: line-through;
  color: var(--placeholder-mute);
}

.tasks-row.search-muted {
  opacity: 0.35;
}

.tasks-row.search-muted.active {
  opacity: 1;
}

.task-check {
  flex-shrink: 0;
  display: grid;
  place-items: center;
  padding-top: 1px;
  cursor: default;
}

.task-check input[type='checkbox'] {
  width: 14px;
  height: 14px;
  accent-color: var(--text);
  cursor: pointer;
}

.task-pill {
  flex-shrink: 0;
  margin-top: 1px;
  font-size: 8px;
  font-weight: 800;
  letter-spacing: 0.35px;
  padding: 2px 5px;
  border-radius: 4px;
  background: var(--insight-bg);
  color: var(--insight-text);
}

.task-pill.ai {
  background: var(--surface-muted);
  color: var(--text-subtle);
}

.tasks-placeholder {
  margin: 0;
  font-size: 11px;
  line-height: 1.45;
  color: var(--placeholder-mute);
}

.assistant-head {
  background: var(--surface-subtle);
}

.messages {
  overflow: auto;
  padding: 12px;
  display: flex;
  flex-direction: column;
  gap: 10px;
  align-items: stretch;
  min-height: 0;
  min-width: 0;
}

.bubble {
  box-sizing: border-box;
  max-width: min(100%, 28rem);
  width: fit-content;
  border-radius: 15px;
  padding: 10px 12px;
  font-size: 12px;
  white-space: pre-line;
  line-height: 1.45;
  overflow-wrap: anywhere;
  word-break: break-word;
}

.bubble.user {
  align-self: flex-end;
  margin-left: auto;
  background: var(--primary);
  color: var(--on-primary);
  border-top-right-radius: 5px;
}

.bubble.ai {
  align-self: flex-start;
  margin-right: auto;
  border: 1px solid var(--line);
  background: var(--bg);
  border-top-left-radius: 5px;
}

.messages .bubble.search-muted {
  opacity: 0.38;
}

.chat-input {
  border-top: 1px solid var(--line);
  padding: 10px;
  display: grid;
  grid-template-columns: 1fr 30px;
  gap: 8px;
  background: var(--bg);
}

.chat-input input {
  border: 1px solid var(--line);
  border-radius: 10px;
  font-size: 12px;
  padding: 8px 10px;
}

.chat-input button {
  border: 0;
  border-radius: 8px;
  background: var(--primary);
  color: var(--on-primary);
}

.subtitle-list {
  overflow: auto;
  overscroll-behavior: contain;
  padding: 0 12px 6px;
  display: grid;
  gap: 8px;
  scrollbar-gutter: stable;
}

.subtitle-trans-hint-banner {
  margin: 0 12px 8px;
  padding: 8px 10px;
  border-radius: 10px;
  border: 1px dashed color-mix(in srgb, var(--line-strong) 70%, transparent);
  background: var(--badge-warn-bg);
  color: var(--badge-warn-fg);
  font-size: 12px;
  line-height: 1.45;
}

.subtitle-trans-hint-code {
  font-size: 11px;
  padding: 1px 4px;
  border-radius: 4px;
  background: color-mix(in srgb, var(--surface) 85%, transparent);
}

.subtitle-empty,
.subtitle-filter-empty {
  margin: 8px 0;
  padding: 10px;
  border-radius: 10px;
  background: var(--accent);
  color: var(--muted);
  font-size: 12px;
  line-height: 1.4;
}

.subtitle-filter-empty {
  border: 1px dashed color-mix(in srgb, var(--line-strong) 80%, transparent);
  background: var(--badge-warn-bg);
  color: var(--badge-warn-fg);
}

.subtitle-item {
  display: grid;
  grid-template-columns: 28px 64px minmax(0, 1fr) minmax(0, 92px);
  gap: 10px;
  font-size: 12px;
  border-radius: 8px;
  padding: 4px 6px;
  min-width: 0;
}

.subtitle-pick {
  display: flex;
  align-items: flex-start;
  justify-content: center;
  padding-top: 6px;
}

.subtitle-pick input {
  cursor: pointer;
}

.subtitle-item.export-picked:not(.subtitle-pending) {
  outline: 1px solid color-mix(in srgb, var(--primary) 45%, transparent);
  background: color-mix(in srgb, var(--primary) 5%, transparent);
}

.subtitle-item.flash {
  background: var(--composer-warn);
}

.subtitle-item.search-muted {
  opacity: 0.35;
}

.subtitle-item.search-muted.flash {
  opacity: 1;
}

.subtitle-item.subtitle-pending {
  background: linear-gradient(
    90deg,
    color-mix(in srgb, var(--primary) 6%, transparent),
    color-mix(in srgb, var(--accent) 100%, transparent)
  );
  border: 1px dashed color-mix(in srgb, var(--text) 12%, transparent);
  animation: live-caption-pulse 1.35s ease-in-out infinite;
}

@keyframes live-caption-pulse {
  0%,
  100% {
    opacity: 0.92;
  }
  50% {
    opacity: 1;
  }
}

.text {
  min-width: 0;
}

.subtitle-line-en {
  margin: 0;
  font-size: 13px;
  line-height: 1.42;
  color: var(--text);
}

.subtitle-line-zh {
  margin: 4px 0 0;
  font-size: 11px;
  line-height: 1.4;
}

.t,
.spk,
.zh {
  color: var(--muted);
}

.t {
  font-size: 11px;
  font-variant-numeric: tabular-nums;
}

.spk {
  font-size: 10px;
  text-align: right;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.bottom-bar {
  border-top: 1px solid var(--line);
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 10px 14px;
  background: var(--bg);
  flex-shrink: 0;
}

.wave-slot {
  display: flex;
  flex-direction: column;
  gap: 4px;
  min-width: 180px;
  flex: 1;
  max-width: min(480px, 42vw);
}

.waveform {
  display: flex;
  align-items: flex-end;
  gap: 2px;
  height: 44px;
  opacity: 0.38;
  transition: opacity 0.25s ease;
}

.waveform.active {
  opacity: 1;
}

.wave-caption {
  font-size: 10px;
  color: var(--placeholder-mute);
  text-transform: uppercase;
  letter-spacing: 0.45px;
  font-weight: 600;
}

.wave-bar {
  flex: 0 0 3px;
  height: 40%;
  border-radius: 2px;
  background: linear-gradient(180deg, var(--placeholder-mute), var(--line-strong));
  transform-origin: bottom;
  animation: realtime-wave-idle 1.35s ease-in-out infinite alternate;
}

.waveform.active .wave-bar {
  background: linear-gradient(180deg, var(--label-slate), var(--text));
  animation-name: realtime-wave-live;
}

.bottom-meta {
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  font-size: 12px;
  color: var(--text);
}

.meta-sub {
  font-size: 10px;
  color: var(--placeholder-mute);
  margin-top: 2px;
}

@keyframes realtime-wave-idle {
  0% {
    transform: scaleY(0.35);
  }
  100% {
    transform: scaleY(0.55);
  }
}

@keyframes realtime-wave-live {
  0% {
    transform: scaleY(0.2);
  }
  100% {
    transform: scaleY(1);
  }
}

.buttons {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  justify-content: flex-end;
}

.black {
  background: var(--primary);
  border-color: var(--primary);
  color: var(--on-primary);
}

@media (max-width: 960px) {
  .middle {
    grid-template-columns: 1fr;
    grid-template-rows: minmax(200px, 34vh) minmax(0, 1fr) minmax(220px, 32vh);
  }

  .transcript-pane,
  .center-pane {
    border-right: 0;
    border-bottom: 1px solid var(--line);
  }

  .right-pane {
    border-top: 0;
  }

  .wave-slot {
    max-width: none;
    width: 100%;
  }
}
</style>
