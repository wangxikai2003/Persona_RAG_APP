<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import PdfSideBySide from '../components/PdfSideBySide.vue';
import {
  assistChat,
  buildDynamicSchema,
  createMaidxDatabase,
  deleteMaidxDatabase,
  fetchMaidxSqliteSchemaPrompt,
  getMaidxDatabaseDetail,
  listMaidxDatabases,
  getMaidxExtractJob,
  importMaidxExcel,
  listMaidxExtractJobs,
  maidxDocumentFileHref,
  publishKnowledgeWorkspace,
  removeMaidxDocument,
  runExtract as runExtractApi,
  updateMaidxDatabase,
  uploadDatabaseFile,
  maidxRagQuery,
  maidxSqlSelect,
  MAIDX_PARSER_PROFILE_OPTIONS,
  MAIDX_RETRIEVAL_FOCUS_OPTIONS,
  MAIDX_WORK_MODE_OPTIONS,
  formatMaidxRagTurnSubtitle,
} from '../services/api';
import { getApiSettings } from '../services/apiSettings';
import type {
  DynamicSchemaField,
  MaidxDatabase,
  MaidxExtractJob,
  ParseResultData,
  ParseStartData,
} from '../types';
import { formatContractError } from '../domain/contractErrors';
import { formatMaidxSidebarStatusLabel } from '../domain/maidxSidebarLabels';
import { shouldShowMaidxStructuredViewer } from '../domain/maidxStructuredViewerGate';
import { matchesWorkspaceTokens, normalizeWorkspaceTokens } from '../utils/workspaceSearchFilter';
import { writeTab2RecordTarget } from '../services/recordTargetDatabase';
import type { WorkspaceNavigateFn } from '../workspace/navigation';
import { useMaidxRagSessions } from '../composables/useMaidxRagSessions';
import {
  TAB2_WORKSPACE_FLOW_STEP_META,
  useMaidxTab2WorkspaceFlow,
} from '../composables/useMaidxTab2WorkspaceFlow';

function formatJobDetailError(err: unknown): string {
  if (err == null) return '';
  if (typeof err === 'string') return err;
  try {
    return JSON.stringify(err, null, 2);
  } catch {
    return String(err);
  }
}

const props = withDefaults(
  defineProps<{ workspaceSearch?: string; workspaceNavigate?: WorkspaceNavigateFn }>(),
  { workspaceSearch: '' },
);

const view = ref<'grid' | 'upload'>('grid');
/** Maidx：数据库卡片列表视图（栅格）。 */
const databaseLayout = ref<'grid' | 'list'>('grid');
const showCreateModal = ref(false);
const cardMenuOpenId = ref('');
const showRenameModal = ref(false);
const renameSaving = ref(false);
const renameError = ref('');
const renameName = ref('');
const renameDescription = ref('');
const renameTargetId = ref('');
const detailSyncLoading = ref(false);
type ParsingStrategy = 'deep_ocr' | 'excel_table' | 'pdf_contextual' | 'plain_text';
const parsingStrategy = ref<ParsingStrategy>('pdf_contextual');
const showAdvancedExtraction = ref(false);
const isDragOver = ref(false);

const dbName = ref('Q3 Financials');
const selectedDatabase = ref<MaidxDatabase | null>(null);
const databases = ref<MaidxDatabase[]>([]);

watch(
  selectedDatabase,
  (db) => {
    writeTab2RecordTarget(
      db?.id ? { databaseId: db.id, databaseName: (db.name ?? '').trim() } : null,
    );
  },
  { immediate: true },
);

const maidxDbId = computed(() => selectedDatabase.value?.id?.trim());
const {
  sessions: ragSessions,
  activeSessionId: ragActiveSessionId,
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
  switchSession,
  newSession,
  deleteSession,
  renameSession,
} = useMaidxRagSessions(maidxDbId);

const ragSessionsSorted = computed(() =>
  [...ragSessions.value].sort((a, b) =>
    (b.updatedAt ?? '').localeCompare(a.updatedAt ?? ''),
  ),
);

function formatSessionListTime(iso: string): string {
  if (!iso) return '';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso.replace('T', ' ').slice(0, 16);
  return d.toLocaleString(undefined, {
    month: 'short',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  });
}

function onRagSessionPick(ev: Event) {
  const v = (ev.target as HTMLSelectElement).value;
  if (v) switchSession(v);
}

function promptRenameRagSession() {
  const cur = ragSessions.value.find((s) => s.id === ragActiveSessionId.value);
  const name = window.prompt('重命名对话', cur?.title ?? '');
  if (name?.trim()) renameSession(ragActiveSessionId.value, name.trim());
}

function promptDeleteRagSession() {
  if (!ragActiveSessionId.value) return;
  if (!window.confirm('删除该对话？其中的助手消息与查询草稿将不再保留。')) return;
  deleteSession(ragActiveSessionId.value);
}

const headerSearchTokens = computed(() => normalizeWorkspaceTokens(props.workspaceSearch ?? ''));

const databasesMatchingSearch = computed(() => {
  if (!headerSearchTokens.value.length) return databases.value;
  return databases.value.filter((db) =>
    matchesWorkspaceTokens(
      `${db.name} ${db.description} ${db.id} ${db.embedding_model} ${db.file_count} ${db.updated_at} ${(db.sql_tables ?? []).join(' ')} ${db.pdf_parse_mode ?? ''}`,
      headerSearchTokens.value,
    ),
  );
});

const noDatabasesMatchSearch = computed(
  () =>
    Boolean(
      databases.value.length &&
        headerSearchTokens.value.length &&
        !databasesMatchingSearch.value.length,
    ),
);

const loadingDatabases = ref(false);
const listError = ref('');
const loading = ref(false);
const extraction = ref('No extraction run yet.');
const extractWriteback = ref('');
const parseResult = ref<ParseResultData | null>(null);
const extractError = ref('');
const aiInput = ref('');
const schemaFields = ref<DynamicSchemaField[]>([
  { name: 'label', type: 'string', description: 'human-readable title', required: true },
  { name: 'value', type: 'string', description: 'primary value cell', required: false },
  { name: 'note', type: 'string', description: 'optional detail', required: false },
]);
const deepInfraEmbeddingModel = ref(getApiSettings().embeddingModel);
const createLoading = ref(false);
const createStatus = ref('');
const createName = ref('');
const createDescription = ref('');
const createEmbeddingModel = ref(getApiSettings().embeddingModel);
const showCreateAdvanced = ref(false);
const createPdfParseMode = ref('simple');
const createChunkSize = ref(1200);
const createChunkOverlap = ref(120);
const renamePdfParseMode = ref('simple');
const renameChunkSize = ref(1200);
const renameChunkOverlap = ref(120);
const excelImportSheet = ref('');
const excelImportTable = ref('');
const excelImportLoading = ref(false);
const excelImportStatus = ref('');
const excelFileInput = ref<HTMLInputElement | null>(null);
const fileInput = ref<HTMLInputElement | null>(null);
/** 待上传队列（支持多文件选择 / 拖拽累加）；上传成功会从队列移除，失败条目保留便于重试。 */
const pickedFiles = ref<File[]>([]);

function stageFileFinger(f: File): string {
  return `${f.name}:${f.size}:${f.lastModified}`;
}

/** 追加或覆盖同名指纹，避免队列里重复选同一本地文件 */
function mergeIntoPickedFiles(incoming: File[]): void {
  if (!incoming.length) return;
  const map = new Map<string, File>();
  for (const f of pickedFiles.value) map.set(stageFileFinger(f), f);
  for (const f of incoming) {
    if (!(f instanceof File)) continue;
    map.set(stageFileFinger(f), f);
  }
  pickedFiles.value = Array.from(map.values());
  const firstName = pickedFiles.value[0]?.name?.trim();
  if (firstName && !selectedDocFileName.value.trim()) {
    selectedDocFileName.value = firstName;
  }
}
const uploadLoading = ref(false);
const uploadStatus = ref('');
/** 左侧源文档多选：SourceRow.key */
const selectedSourceKeys = ref<string[]>([]);
const lastSourceRowIndex = ref<number | null>(null);
const bulkSourceActionBusy = ref(false);
const extractBatchProgress = ref('');
const publishKnowledgeBusy = ref(false);
const publishKnowledgeStatus = ref('');
/** Tab3 发布门槛：≥2 个 Maidx RAG 会话，或当前会话已完成 ≥2 轮中心栏查询后再允许「同步到知识网络」。 */
const knowledgeNetworkPublishEligible = computed(
  () => ragSessions.value.length >= 2 || ragTurns.value.length >= 2,
);
const lastExtractSchemaId = ref('');
const extractJobs = ref<MaidxExtractJob[]>([]);
const jobsLoading = ref(false);
const jobsError = ref('');
const expandedJobId = ref('');
const jobDetail = ref<MaidxExtractJob | null>(null);
const jobDetailLoading = ref(false);
const jobDetailError = ref('');
let jobsPollTimer: ReturnType<typeof setInterval> | null = null;

/** 左侧文档列表所选文件名（对齐 UI 稿：先选文档再看重构结果）。 */
const selectedDocFileName = ref('');
/** 最近一次向量化抽取所对应的文件名；仅当与 selected 一致时显示 PdfSideBySide。 */
const lastParsedFileName = ref('');

/** 跳到「知识网络」时填入顶栏搜索，便于图谱侧栏与高亮对上当前文档关键词。 */
const knowledgeJumpQuery = computed(() => {
  const raw = lastParsedFileName.value.trim() || selectedDatabase.value?.name?.trim() || '';
  if (!raw) return '';
  const noExt = raw.replace(/\.[^/.]+$/, '');
  return noExt || raw;
});

/** Kai `get_db_prompt` 中文版式节选（只读预览；由 GET /api/maidx/sqlite-schema-prompt 生成）。 */
const kaiSchemaPromptBody = ref('');
const kaiSchemaPromptLoading = ref(false);
const kaiSchemaPromptTruncated = ref(false);

async function refreshKaiSchemaPromptExcerpt(): Promise<void> {
  const id = selectedDatabase.value?.id?.trim();
  if (!id) {
    kaiSchemaPromptBody.value = '';
    kaiSchemaPromptTruncated.value = false;
    return;
  }
  kaiSchemaPromptLoading.value = true;
  try {
    const out = await fetchMaidxSqliteSchemaPrompt({ databaseId: id, maxChars: 12_000 });
    kaiSchemaPromptBody.value = out.prompt_excerpt;
    kaiSchemaPromptTruncated.value = out.truncated;
  } catch (error) {
    kaiSchemaPromptBody.value = `（加载节选失败）\n${formatContractError(error)}`;
    kaiSchemaPromptTruncated.value = false;
  } finally {
    kaiSchemaPromptLoading.value = false;
  }
}

type SidebarDocRow = {
  fileName: string;
  status: string;
  updated_at: string;
  documentId?: string;
  /** 数据源目录：仅注册表文档可移除目录与向量分段 */
  inRegistry?: boolean;
  page_count?: number;
  row_count?: number;
  byte_size?: number;
  doc_kind?: 'file' | 'excel_sql';
  sql_table_ref?: string;
};

const documentSidebarRows = computed((): SidebarDocRow[] => {
  const byFile = new Map<string, SidebarDocRow>();
  for (const d of selectedDatabase.value?.documents ?? []) {
    const fn = (d.file_name || '').trim();
    if (!fn) continue;
    byFile.set(fn, {
      fileName: fn,
      status: d.status,
      updated_at: d.updated_at ?? '',
      documentId: d.document_id,
      inRegistry: true,
      page_count: d.page_count,
      row_count: d.row_count,
      byte_size: typeof d.byte_size === 'number' ? d.byte_size : 0,
      doc_kind: d.doc_kind === 'excel_sql' ? 'excel_sql' : 'file',
      sql_table_ref: (d.sql_table_ref ?? '').trim(),
    });
  }
  for (const j of extractJobs.value) {
    const fn = (j.file_name || '').trim() || '(unnamed)';
    const existing = byFile.get(fn);
    const ts = j.updated_at || '';
    if (!existing) {
      byFile.set(fn, { fileName: fn, status: j.status, updated_at: ts, inRegistry: false });
      continue;
    }
    const mergedTs =
      ts && (!existing.updated_at || ts.localeCompare(existing.updated_at) > 0)
        ? ts
        : existing.updated_at;
    const live = j.status === 'running' || j.status === 'queued' || j.status === 'failed';
    byFile.set(fn, {
      ...existing,
      status: live ? j.status : existing.status,
      updated_at: mergedTs || existing.updated_at,
    });
  }
  const fromJobs = [...byFile.values()].sort((a, b) =>
    (b.updated_at || '').localeCompare(a.updated_at || ''),
  );
  /** 已进入目录或任务列表的文件名不参与「待上传」行前插，避免重复行。 */
  const stagedPrefixes: SidebarDocRow[] = [];
  const stagedSeen = new Set<string>();
  for (const f of pickedFiles.value) {
    const fn = (f.name || '').trim();
    if (!fn || byFile.has(fn)) continue;
    const id = stageFileFinger(f);
    if (stagedSeen.has(id)) continue;
    stagedSeen.add(id);
    stagedPrefixes.push({
      fileName: fn,
      status: 'staged',
      updated_at: '',
    });
  }
  return stagedPrefixes.length ? [...stagedPrefixes, ...fromJobs] : fromJobs;
});

const databaseContextBadge = computed(() => {
  const db = selectedDatabase.value;
  if (!db) return '未绑定工作区';
  const nm = (db.name ?? '').trim() || db.id.slice(0, 10);
  return nm.length > 24 ? `${nm.slice(0, 22)}…` : nm;
});

const sqliteTablesSummary = computed(() => {
  const t = selectedDatabase.value?.sql_tables ?? [];
  return t.filter((x) => String(x ?? '').trim().length > 0);
});

/** 服务端在带 `database_id` 抽取时以库为准覆盖 OCR 深浅与 chunk 参数 */
const maidxCatalogHintLine = computed(() => {
  const db = selectedDatabase.value;
  if (!db?.id) return '';
  const ppm = (db.pdf_parse_mode ?? 'simple').trim() || 'simple';
  const cs = typeof db.chunk_size === 'number' ? db.chunk_size : '—';
  const co = typeof db.chunk_overlap === 'number' ? db.chunk_overlap : '—';
  return `库级解析 · ${ppm} · chunk ${cs}/${co}`;
});

function formatBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes < 0) return '—';
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

type SourceRow = {
  key: string;
  name: string;
  status: string;
  sub: string;
  inRegistry?: boolean;
  documentId?: string;
  /** 后端已写入 `documents_storage_root` 时可预览/下载 */
  hasStoredFile?: boolean;
  doc_kind?: 'file' | 'excel_sql';
  sql_table_ref?: string;
};

const displayedSourceFiles = computed((): SourceRow[] => {
  const out: SourceRow[] = [];
  const names = new Set<string>();
  for (const pf of pickedFiles.value) {
    const nm = pf.name.trim();
    if (!nm) continue;
    const sk = stageFileFinger(pf);
    names.add(nm);
    out.push({
      key: `pick-${sk}`,
      name: nm,
      status: 'staged',
      sub: `${formatBytes(pf.size)} · Ready to upload${pickedFiles.value.length > 1 ? ` (${pickedFiles.value.length} queued)` : ''}`,
    });
  }
  for (const r of documentSidebarRows.value) {
    if (!r.fileName || names.has(r.fileName)) continue;
    names.add(r.fileName);
    const ts = r.updated_at ? r.updated_at.replace('T', ' ').slice(0, 19) : '';
    const pr = typeof r.page_count === 'number' ? r.page_count : 0;
    const rr = typeof r.row_count === 'number' ? r.row_count : 0;
    const meta =
      r.inRegistry && (pr || rr)
        ? ` · Pages ${pr} · Rows ${rr}`
        : '';
    const sqliteMeta =
      r.doc_kind === 'excel_sql'
        ? ` · SQLite 表 · ${r.sql_table_ref?.trim() || '?'}`
        : '';
    const bs = typeof r.byte_size === 'number' ? r.byte_size : 0;
    out.push({
      key: `${r.inRegistry ? 'reg' : 'job'}-${r.fileName}`,
      name: r.fileName,
      status: r.status,
      sub: ts
        ? `${formatMaidxSidebarStatusLabel(r.status)} • ${ts}${meta}${sqliteMeta}${bs ? ` • ${formatBytes(bs)}` : ''}`
        : `${formatMaidxSidebarStatusLabel(r.status)}${meta}${sqliteMeta}${bs ? ` • ${formatBytes(bs)}` : ''}`,
      inRegistry: Boolean(r.inRegistry),
      documentId: r.documentId,
      hasStoredFile: Boolean(r.inRegistry && bs > 0),
      doc_kind: r.doc_kind,
      sql_table_ref: r.sql_table_ref,
    });
  }
  return out;
});

const displayedSourceFilesMatchingSearch = computed((): SourceRow[] => {
  const rows = displayedSourceFiles.value;
  if (!headerSearchTokens.value.length) return rows;
  return rows.filter((item) =>
    matchesWorkspaceTokens(
      `${item.name} ${item.sub} ${item.status} ${item.key}`,
      headerSearchTokens.value,
    ),
  );
});

const noSourceFilesMatchWorkspaceSearch = computed(
  () =>
    Boolean(
      displayedSourceFiles.value.length &&
        headerSearchTokens.value.length &&
        !displayedSourceFilesMatchingSearch.value.length,
    ),
);

function isSourceKeySelected(key: string): boolean {
  return selectedSourceKeys.value.includes(key);
}

function toggleSourceKey(key: string): void {
  if (selectedSourceKeys.value.includes(key)) {
    selectedSourceKeys.value = selectedSourceKeys.value.filter((k) => k !== key);
  } else {
    selectedSourceKeys.value = [...selectedSourceKeys.value, key];
  }
}

function clearSourceSelection(): void {
  selectedSourceKeys.value = [];
}

function selectAllVisibleSourceKeys(): void {
  selectedSourceKeys.value = displayedSourceFilesMatchingSearch.value.map((r) => r.key);
}

/** 抽取目标：优先勾选集；否则全部「待上传队列」行；否则当前选中文件名（兼容单文件）。 */
function resolveExtractFileNames(): string[] {
  const rows = displayedSourceFiles.value;
  const pickedKeys = selectedSourceKeys.value;
  let targets: SourceRow[];
  if (pickedKeys.length) {
    const ps = new Set(pickedKeys);
    targets = rows.filter((r) => ps.has(r.key));
  } else {
    targets = rows.filter((r) => r.status === 'staged');
  }
  const names = targets.map((r) => r.name.trim()).filter(Boolean);
  if (names.length) return [...new Set(names)];
  const one = selectedDocFileName.value.trim();
  return one ? [one] : [];
}

watch(
  displayedSourceFiles,
  () => {
    const valid = new Set(displayedSourceFiles.value.map((r) => r.key));
    selectedSourceKeys.value = selectedSourceKeys.value.filter((k) => valid.has(k));
  },
  { deep: true },
);

function parserOptionsFromStrategy(): { docling: boolean; ocr: boolean } {
  switch (parsingStrategy.value) {
    case 'deep_ocr':
      return { docling: true, ocr: true };
    case 'excel_table':
      return { docling: true, ocr: false };
    case 'pdf_contextual':
      return { docling: true, ocr: true };
    case 'plain_text':
      return { docling: false, ocr: false };
    default:
      return { docling: true, ocr: true };
  }
}

/** 映射到后端 ExtractOptions.ocr_mode（Docling OCR 档位）。 */
function ocrModeFromStrategy(): ParseStartData['ocrMode'] {
  switch (parsingStrategy.value) {
    case 'deep_ocr':
      return 'deep';
    case 'excel_table':
      return 'simple';
    case 'pdf_contextual':
      return 'auto';
    case 'plain_text':
      return 'simple';
    default:
      return 'auto';
  }
}

function onDragOverZone(e: DragEvent) {
  e.preventDefault();
  isDragOver.value = true;
}

function onDragLeaveZone(e: DragEvent) {
  e.preventDefault();
  isDragOver.value = false;
}

function onDropZone(e: DragEvent) {
  e.preventDefault();
  isDragOver.value = false;
  const list = e.dataTransfer?.files;
  if (!list?.length) return;
  mergeIntoPickedFiles(Array.from(list));
  const first = pickedFiles.value[0]?.name?.trim();
  if (first) {
    selectedDocFileName.value = first;
  }
}

const showStructuredViewer = computed(() =>
  shouldShowMaidxStructuredViewer(
    parseResult.value,
    selectedDocFileName.value,
    lastParsedFileName.value,
  ),
);

function formatCardDate(value: string) {
  if (!value) return 'N/A';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date
    .toLocaleDateString('en-US', {
      month: 'short',
      day: '2-digit',
      year: 'numeric',
    })
    .toUpperCase();
}

function patchDatabaseInList(next: MaidxDatabase) {
  const idx = databases.value.findIndex((d) => d.id === next.id);
  if (idx === -1) {
    databases.value.unshift(next);
    return;
  }
  databases.value[idx] = next;
}

async function refreshDatabases() {
  loadingDatabases.value = true;
  listError.value = '';
  try {
    const rows = await listMaidxDatabases();
    databases.value = rows;
  } catch (error) {
    listError.value = formatContractError(error);
  } finally {
    loadingDatabases.value = false;
  }
}

function stopJobsPoll() {
  if (jobsPollTimer) {
    clearInterval(jobsPollTimer);
    jobsPollTimer = null;
  }
}

function maybeStartJobsPoll() {
  stopJobsPoll();
  const hasRunning = extractJobs.value.some((j: MaidxExtractJob) => j.status === 'running');
  if (!hasRunning) return;
  jobsPollTimer = setInterval(() => {
    void refreshExtractJobs();
  }, 2500);
}

async function loadJobDetail(jobId: string, mode: 'toggle' | 'refresh' = 'toggle') {
  if (!jobId) return;
  if (mode === 'toggle' && expandedJobId.value === jobId) {
    expandedJobId.value = '';
    jobDetail.value = null;
    jobDetailError.value = '';
    return;
  }
  if (mode === 'refresh') {
    if (!expandedJobId.value || expandedJobId.value !== jobId) return;
  }
  expandedJobId.value = jobId;
  jobDetailLoading.value = true;
  jobDetailError.value = '';
  const listRow = extractJobs.value.find((j) => j.job_id === jobId) ?? null;
  try {
    const fresh = await getMaidxExtractJob(jobId, selectedDatabase.value?.id);
    jobDetail.value = fresh ?? listRow;
    if (!jobDetail.value) {
      jobDetailError.value = '未发现该任务（可能已服务端清理）。';
    }
  } catch (error) {
    jobDetailError.value = formatContractError(error);
    jobDetail.value = listRow;
  } finally {
    jobDetailLoading.value = false;
  }
}

async function refreshExtractJobs() {
  const dbId = selectedDatabase.value?.id?.trim();
  if (!dbId) {
    extractJobs.value = [];
    jobsError.value = '';
    jobsLoading.value = false;
    stopJobsPoll();
    if (expandedJobId.value) {
      expandedJobId.value = '';
      jobDetail.value = null;
      jobDetailError.value = '';
    }
    return;
  }
  jobsLoading.value = true;
  jobsError.value = '';
  try {
    extractJobs.value = await listMaidxExtractJobs(dbId);
  } catch (error) {
    jobsError.value = formatContractError(error);
    extractJobs.value = [];
  } finally {
    jobsLoading.value = false;
    maybeStartJobsPoll();
    if (expandedJobId.value) {
      const still = extractJobs.value.some((x) => x.job_id === expandedJobId.value);
      if (!still) {
        expandedJobId.value = '';
        jobDetail.value = null;
        jobDetailError.value = '';
      } else {
        void loadJobDetail(expandedJobId.value, 'refresh');
      }
    }
  }
}

async function selectDatabase(db: MaidxDatabase) {
  cardMenuOpenId.value = '';
  selectedDatabase.value = db;
  dbName.value = db.name;
  view.value = 'upload';
  uploadStatus.value = '';
  excelImportStatus.value = '';
  extractWriteback.value = '';
  extractError.value = '';
  parseResult.value = null;
  extraction.value = 'No extraction run yet.';
  selectedDocFileName.value = '';
  lastParsedFileName.value = '';
  pickedFiles.value = [];
  selectedSourceKeys.value = [];
  lastSourceRowIndex.value = null;
  excelImportSheet.value = '';
  excelImportTable.value = '';
  expandedJobId.value = '';
  jobDetail.value = null;
  jobDetailError.value = '';
  detailSyncLoading.value = true;
  try {
    const detail = await getMaidxDatabaseDetail(db.id);
    selectedDatabase.value = detail;
    patchDatabaseInList(detail);
    dbName.value = detail.name;
  } catch (error) {
    uploadStatus.value = `Failed to load catalog: ${formatContractError(error)}`;
  } finally {
    detailSyncLoading.value = false;
    void refreshExtractJobs();
    void refreshKaiSchemaPromptExcerpt();
  }
}

function openDbCardMenu(db: MaidxDatabase, e: MouseEvent) {
  e.stopPropagation();
  e.preventDefault();
  cardMenuOpenId.value = cardMenuOpenId.value === db.id ? '' : db.id;
}

function beginRenameDatabase(db: MaidxDatabase, e?: MouseEvent) {
  e?.stopPropagation();
  e?.preventDefault();
  cardMenuOpenId.value = '';
  renameTargetId.value = db.id;
  renameName.value = db.name;
  renameDescription.value = db.description ?? '';
  renamePdfParseMode.value = (db.pdf_parse_mode ?? 'simple').trim() || 'simple';
  renameChunkSize.value =
    typeof db.chunk_size === 'number' && Number.isFinite(db.chunk_size) ? db.chunk_size : 1200;
  renameChunkOverlap.value =
    typeof db.chunk_overlap === 'number' && Number.isFinite(db.chunk_overlap) ? db.chunk_overlap : 120;
  renameError.value = '';
  showRenameModal.value = true;
}

async function submitRenameDatabase() {
  if (!renameTargetId.value.trim() || !renameName.value.trim()) {
    renameError.value = '请输入名称。';
    return;
  }
  renameSaving.value = true;
  renameError.value = '';
  try {
    const updated = await updateMaidxDatabase({
      databaseId: renameTargetId.value,
      name: renameName.value.trim(),
      description: renameDescription.value.trim(),
      pdfParseMode: renamePdfParseMode.value.trim() || undefined,
      chunkSize: renameChunkSize.value,
      chunkOverlap: renameChunkOverlap.value,
    });
    patchDatabaseInList(updated);
    if (selectedDatabase.value?.id === updated.id) {
      selectedDatabase.value = updated;
      dbName.value = updated.name;
    }
    showRenameModal.value = false;
    renameTargetId.value = '';
    await refreshDatabases();
  } catch (error) {
    renameError.value = formatContractError(error);
  } finally {
    renameSaving.value = false;
  }
}

async function confirmDeleteDatabase(db: MaidxDatabase, e?: MouseEvent) {
  e?.stopPropagation();
  e?.preventDefault();
  cardMenuOpenId.value = '';
  const ok = window.confirm(
    `确定删除数据库「${db.name}」？\n其登记文档与向量分段将一并移除，此操作不可恢复。`,
  );
  if (!ok) return;
  try {
    await deleteMaidxDatabase(db.id);
    if (selectedDatabase.value?.id === db.id) {
      selectedDatabase.value = null;
      view.value = 'grid';
    }
    databases.value = databases.value.filter((d) => d.id !== db.id);
    await refreshDatabases();
  } catch (error) {
    listError.value = formatContractError(error);
  }
}

function documentInlineHref(row: SourceRow): string {
  const dbId = selectedDatabase.value?.id;
  if (!dbId || !row.inRegistry || !row.hasStoredFile) return '#';
  if (row.documentId?.trim()) {
    return maidxDocumentFileHref({ databaseId: dbId, documentId: row.documentId.trim(), inline: true });
  }
  return maidxDocumentFileHref({ databaseId: dbId, fileName: row.name, inline: true });
}

function documentDownloadHref(row: SourceRow): string {
  const dbId = selectedDatabase.value?.id;
  if (!dbId || !row.inRegistry || !row.hasStoredFile) return '#';
  if (row.documentId?.trim()) {
    return maidxDocumentFileHref({ databaseId: dbId, documentId: row.documentId.trim(), inline: false });
  }
  return maidxDocumentFileHref({ databaseId: dbId, fileName: row.name, inline: false });
}

/** 与左侧所选文档对齐；用于中栏底部 iframe 原文预览（非新标签打开）。 */
const selectedSourceRowForPreview = computed((): SourceRow | null => {
  const name = selectedDocFileName.value.trim();
  if (!name) return null;
  return displayedSourceFiles.value.find((r) => r.name === name) ?? null;
});

const centerDocumentPreviewHref = computed(() => {
  const row = selectedSourceRowForPreview.value;
  if (!row?.inRegistry || !row.hasStoredFile) return '';
  const href = documentInlineHref(row);
  return href === '#' ? '' : href;
});

function removeStagedFileByKey(key: string): void {
  const prefix = 'pick-';
  if (!key.startsWith(prefix)) return;
  const finger = key.slice(prefix.length);
  pickedFiles.value = pickedFiles.value.filter((f) => stageFileFinger(f) !== finger);
}

function activateSourceRowPreview(item: SourceRow, index: number): void {
  selectedDocFileName.value = item.name;
  lastSourceRowIndex.value = index;
}

function onSourceFileRowClick(item: SourceRow, index: number, ev: MouseEvent): void {
  if ((ev.target as HTMLElement).closest('label.kai-file-check')) return;
  selectedDocFileName.value = item.name;
  const list = displayedSourceFilesMatchingSearch.value;
  if (ev.shiftKey && lastSourceRowIndex.value !== null) {
    const a = Math.min(lastSourceRowIndex.value, index);
    const b = Math.max(lastSourceRowIndex.value, index);
    const slice = list.slice(a, b + 1).map((r) => r.key);
    selectedSourceKeys.value = [...new Set([...selectedSourceKeys.value, ...slice])];
    ev.preventDefault();
    return;
  }
  if (ev.metaKey || ev.ctrlKey) {
    toggleSourceKey(item.key);
  }
  lastSourceRowIndex.value = index;
}

async function bulkRemoveSelectedSources(): Promise<void> {
  if (!selectedDatabase.value || !selectedSourceKeys.value.length || bulkSourceActionBusy.value) return;
  const keySet = new Set(selectedSourceKeys.value);
  const rows = displayedSourceFiles.value.filter((r) => keySet.has(r.key));
  const deletable = rows.filter((r) => r.status === 'staged' || r.inRegistry);
  if (!deletable.length) {
    uploadStatus.value = '所选条目中无可删除项（仅待上传队列或已登记文档可删）。';
    return;
  }
  const ok = window.confirm(
    `确定移除 ${deletable.length} 个源文档？\n已登记文件将删除关联向量分段；待上传队列中的文件将从本地队列移除。`,
  );
  if (!ok) return;
  bulkSourceActionBusy.value = true;
  uploadStatus.value = '';
  try {
    let db = selectedDatabase.value;
    for (const row of deletable) {
      if (row.status === 'staged' && row.key.startsWith('pick-')) {
        removeStagedFileByKey(row.key);
        if (selectedDocFileName.value === row.name) selectedDocFileName.value = '';
        if (lastParsedFileName.value === row.name) {
          lastParsedFileName.value = '';
          parseResult.value = null;
          extraction.value = 'No extraction run yet.';
        }
        continue;
      }
      if (row.inRegistry) {
        const next = await removeMaidxDocument({
          databaseId: db!.id,
          fileName: row.name,
          documentId: row.documentId,
        });
        db = next;
        selectedDatabase.value = next;
        patchDatabaseInList(next);
        if (selectedDocFileName.value === row.name) selectedDocFileName.value = '';
        if (lastParsedFileName.value === row.name) {
          lastParsedFileName.value = '';
          parseResult.value = null;
          extraction.value = 'No extraction run yet.';
        }
      }
    }
    clearSourceSelection();
    await refreshExtractJobs();
  } catch (error) {
    uploadStatus.value = `Remove failed: ${formatContractError(error)}`;
  } finally {
    bulkSourceActionBusy.value = false;
  }
}

async function submitCreateDatabase() {
  if (!createName.value.trim()) {
    createStatus.value = 'Please enter database name.';
    return;
  }
  createLoading.value = true;
  createStatus.value = 'Creating database...';
  try {
    const created = await createMaidxDatabase({
      name: createName.value.trim(),
      description: createDescription.value.trim(),
      embeddingModel: createEmbeddingModel.value.trim() || deepInfraEmbeddingModel.value,
      pdfParseMode: createPdfParseMode.value.trim(),
      chunkSize: createChunkSize.value,
      chunkOverlap: createChunkOverlap.value,
    });
    patchDatabaseInList(created);
    selectedDatabase.value = created;
    dbName.value = created.name;
    createStatus.value = `Created: ${created.name}`;
    showCreateModal.value = false;
    createName.value = '';
    createDescription.value = '';
    showCreateAdvanced.value = false;
    createPdfParseMode.value = 'simple';
    createChunkSize.value = 1200;
    createChunkOverlap.value = 120;
    await refreshDatabases();
  } catch (error) {
    createStatus.value = `Create failed: ${formatContractError(error)}`;
  } finally {
    createLoading.value = false;
  }
}

function triggerPickFile() {
  fileInput.value?.click();
}

function onPickFile(event: Event) {
  const target = event.target as HTMLInputElement;
  const batch = Array.from(target.files ?? []);
  target.value = '';
  mergeIntoPickedFiles(batch);
  const sel = batch[0]?.name?.trim() ?? pickedFiles.value[0]?.name?.trim();
  if (sel) {
    selectedDocFileName.value = sel;
  }
}

function triggerExcelImportPick() {
  excelFileInput.value?.click();
}

async function onExcelFilePicked(ev: Event) {
  const input = ev.target as HTMLInputElement;
  const file = input.files?.[0];
  input.value = '';
  if (!file) return;
  if (!selectedDatabase.value) {
    excelImportStatus.value = '请先选择一个数据库。';
    return;
  }
  const low = (file.name ?? '').toLowerCase();
  if (!low.endsWith('.xlsx') && !low.endsWith('.csv')) {
    excelImportStatus.value = '仅支持 .xlsx 或 .csv。';
    return;
  }
  excelImportLoading.value = true;
  excelImportStatus.value = `正在导入「${file.name}」…`;
  try {
    const next = await importMaidxExcel({
      databaseId: selectedDatabase.value.id,
      file,
      sheetName: excelImportSheet.value,
      tableName: excelImportTable.value,
    });
    selectedDatabase.value = next;
    patchDatabaseInList(next);
    excelImportStatus.value = `已写入 SQLite：${(next.sql_tables ?? []).slice(-1)[0] ?? '表已更新'}`;
    void refreshKaiSchemaPromptExcerpt();
  } catch (error) {
    excelImportStatus.value = formatContractError(error);
  } finally {
    excelImportLoading.value = false;
  }
}

/**
 * 将待上传队列登记到数据源目录。
 * 「上传」无独立主按钮（见 kai-actions-stack 注释），由「运行查询」链路在需要时触发。
 */
async function submitUpload(): Promise<{ successNames: string[] }> {
  if (!selectedDatabase.value) {
    uploadStatus.value = 'Please select a database first.';
    return { successNames: [] };
  }
  if (!pickedFiles.value.length) {
    uploadStatus.value = 'Please choose one or more files.';
    return { successNames: [] };
  }
  uploadLoading.value = true;
  uploadStatus.value = 'Uploading…';
  const pending = [...pickedFiles.value];
  let lastOkName = '';
  const successNames: string[] = [];
  const failed: File[] = [];
  const failSnips: string[] = [];
  try {
    let i = 0;
    for (const file of pending) {
      i += 1;
      uploadStatus.value = `Uploading ${i}/${pending.length}: ${file.name}`;
      try {
        await uploadDatabaseFile({
          databaseId: selectedDatabase.value.id,
          file,
          schemaFields: schemaFields.value,
        });
        const nm = file.name.trim();
        if (nm) successNames.push(nm);
        lastOkName = file.name.trim() || lastOkName;
      } catch (error) {
        failed.push(file);
        const msg = formatContractError(error);
        failSnips.push(`${file.name}: ${msg}`);
      }
    }
    const detail = await getMaidxDatabaseDetail(selectedDatabase.value.id);
    selectedDatabase.value = detail;
    patchDatabaseInList(detail);
    dbName.value = detail.name;
    pickedFiles.value = failed;
    const okCount = pending.length - failed.length;
    if (failed.length === 0) {
      uploadStatus.value =
        okCount > 1 ? `Successfully uploaded ${okCount} files.` : `Uploaded: ${pending[0]?.name ?? ''}`;
    } else if (okCount === 0) {
      uploadStatus.value = `Upload failed for all files. ${failSnips[0] ?? ''}`;
    } else {
      uploadStatus.value = `Uploaded ${okCount} file(s); ${failed.length} failed. ${failSnips[0] ?? ''}`;
    }
    if (lastOkName) {
      selectedDocFileName.value = lastOkName;
    } else if (!selectedDocFileName.value.trim() && detail.documents?.length) {
      selectedDocFileName.value = detail.documents[detail.documents.length - 1]?.file_name ?? '';
    }
  } catch (error) {
    pickedFiles.value = failed;
    uploadStatus.value = `Catalog refresh failed: ${formatContractError(error)}`;
  } finally {
    uploadLoading.value = false;
  }
  return { successNames };
}

/**
 * `explicitFileNames`：由查询链路传入（上传成功文件名或行前快照）；不传则沿用左侧勾选/staged/fallback。
 * 传空数组：跳过抽取（不产生错误）。
 */
async function runExtract(explicitFileNames?: string[] | null) {
  if (!selectedDatabase.value) {
    extractError.value = 'Please select a database.';
    return;
  }
  let names: string[];
  if (explicitFileNames != null) {
    names = [...new Set(explicitFileNames.map((n) => String(n ?? '').trim()).filter(Boolean))];
    if (!names.length) return;
  } else {
    names = resolveExtractFileNames();
    if (!names.length) {
      extractError.value = '请选择左侧源文档、勾选多文件，或保留至少一个已登记/待上传文件后再抽取。';
      return;
    }
  }
  loading.value = true;
  extractError.value = '';
  extractWriteback.value = '';
  extractBatchProgress.value = '';
  const failLines: string[] = [];
  let lastOk: ParseResultData | null = null;
  let lastOkName = '';
  try {
    const schema = await buildDynamicSchema(schemaFields.value);
    lastExtractSchemaId.value = schema.schemaId;
    const parserOpts = parserOptionsFromStrategy();
    const total = names.length;
    for (let i = 0; i < names.length; i++) {
      const fileId = names[i]!;
      extractBatchProgress.value = `${i + 1}/${total}`;
      try {
        const result = await runExtractApi({
          schemaId: schema.schemaId,
          schemaFields: schema.normalizedFields,
          fileId,
          databaseId: selectedDatabase.value.id,
          parser: {
            docling: parserOpts.docling,
            ocr: parserOpts.ocr,
            embedModel: deepInfraEmbeddingModel.value,
          },
          ocrMode: ocrModeFromStrategy(),
        });
        if (result.status === 'failed') {
          failLines.push(`${fileId}：抽取请求未成功（status=failed）`);
        } else {
          lastOk = result;
          lastOkName = fileId;
          parseResult.value = result;
          extraction.value = JSON.stringify(result.extractedRows, null, 2);
        }
      } catch (error) {
        failLines.push(`${fileId}：${formatContractError(error)}`);
      }
    }
    if (lastOk) {
      lastParsedFileName.value = lastOkName;
      selectedDocFileName.value = lastOkName;
    }
    const okCount = total - failLines.length;
    if (failLines.length) {
      extractError.value = failLines.join('\n');
    }
    if (okCount > 0) {
      extractWriteback.value =
        total > 1
          ? `已完成 ${okCount}/${total} 个文件的向量写入 · ${selectedDatabase.value.name}`
          : `已写入数据库 ${selectedDatabase.value.name}`;
      try {
        const detail = await getMaidxDatabaseDetail(selectedDatabase.value.id);
        selectedDatabase.value = detail;
        patchDatabaseInList(detail);
      } catch {
        /* 目录刷新失败不阻塞主流程 */
      }
    }
    void refreshExtractJobs();
  } catch (error) {
    extractError.value = `Extraction failed: ${formatContractError(error)}`;
  } finally {
    loading.value = false;
    extractBatchProgress.value = '';
  }
}

async function syncWorkspaceToKnowledgeGraph() {
  const id = selectedDatabase.value?.id?.trim();
  if (!id) return;
  publishKnowledgeBusy.value = true;
  publishKnowledgeStatus.value = '';
  try {
    await publishKnowledgeWorkspace(id);
    publishKnowledgeStatus.value =
      '已同步：Tab3 中当前库为父节点，登记文档为子节点（contains）；不含会话/聊天记录。';
  } catch (error) {
    publishKnowledgeStatus.value = formatContractError(error);
  } finally {
    publishKnowledgeBusy.value = false;
  }
}

const aiAssistBusy = ref(false);

/** 中间栏：workMode / centerQuery / RAG 结果由多会话 composable 管理 */
const ragBusy = ref(false);
/** RAG 前链路上传、向量化阶段的简短状态（展示在面板内，不写死独立 Upload/Extract 按钮） */
const ragPrepStatus = ref('');

/** Tab2 主线编排（数据源→登记→查询→图谱）— 单一状态源，联动侧栏与中栏控件说明 */
const registeredWorkspaceDocCount = computed(
  () => selectedDatabase.value?.documents?.length ?? 0,
);
const stagedWorkspaceFileCount = computed(() => pickedFiles.value.length);
const hasMaidxWorkspaceDb = computed(() => Boolean(maidxDbId.value));
const {
  workspaceFlowRailStates,
  workspaceFlowBanner,
  syncToKnowledgeTooltip,
  syncToKnowledgeBlockedReason,
  runCenterQueryTooltip,
} = useMaidxTab2WorkspaceFlow({
  registeredDocCount: registeredWorkspaceDocCount,
  stagedFileCount: stagedWorkspaceFileCount,
  ragTurnCount: computed(() => ragTurns.value.length),
  ragSessionCount: computed(() => ragSessions.value.length),
  publishEligible: knowledgeNetworkPublishEligible,
  ragBusy,
  uploadLoading,
  extractLoading: loading,
  publishBusy: publishKnowledgeBusy,
  hasDatabase: hasMaidxWorkspaceDb,
});
const sqlBusy = ref(false);
const sqlError = ref('');
const sqlColumns = ref<string[]>([]);
const sqlRows = ref<unknown[][]>([]);
const sqlRowCount = ref(0);
const sqlTruncated = ref(false);

const workModeOptions = MAIDX_WORK_MODE_OPTIONS;

const activeWorkModeHint = computed(
  () => workModeOptions.find((x) => x.id === workMode.value)?.hint ?? '',
);

function ragModeUsesSqlAssist(): boolean {
  return retrievalFocus.value === 'structured' || retrievalFocus.value === 'hybrid';
}

function formatRagTurnTime(iso: string): string {
  if (!iso) return '';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso.replace('T', ' ').slice(0, 19);
  return d.toLocaleString(undefined, {
    month: 'short',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  });
}

function ragTurnSummary(turn: { mode?: unknown; retrievalFocus?: unknown }) {
  return formatMaidxRagTurnSubtitle(turn);
}

async function runCenterRag() {
  const q = centerQuery.value.trim();
  if (!q || ragBusy.value) return;
  const dbId = selectedDatabase.value?.id?.trim();
  if (!dbId) {
    ragError.value = '请先选择一个数据库。';
    return;
  }
  const snapshotRows = [...displayedSourceFiles.value];
  const preSelectedKeys = [...selectedSourceKeys.value];

  ragBusy.value = true;
  ragPrepStatus.value = '';
  ragError.value = '';
  ragReply.value = '';
  ragCitations.value = [];
  ragModel.value = '';
  try {
    const hadQueued = pickedFiles.value.length > 0;
    let uploadSuccessNames: string[] = [];

    if (hadQueued) {
      ragPrepStatus.value = '入库：上传所选文件…';
      uploadSuccessNames = (await submitUpload()).successNames;
    }

    let extractExplicit: string[] | undefined;

    if (uploadSuccessNames.length > 0) {
      extractExplicit = [...new Set(uploadSuccessNames.map((s) => s.trim()).filter(Boolean))];
      ragPrepStatus.value = '入库：正在为刚上传的文档建立向量…';
    } else if (preSelectedKeys.length > 0) {
      const nameSet = new Set(
        preSelectedKeys
          .map((key) => snapshotRows.find((r) => r.key === key)?.name?.trim())
          .filter((n): n is string => Boolean(n)),
      );
      if (nameSet.size > 0) {
        extractExplicit = [...nameSet];
        ragPrepStatus.value = '入库：正在为所选文档建立向量…';
      }
    }

    if (extractExplicit?.length) {
      await runExtract(extractExplicit);
    }

    ragPrepStatus.value = '检索与生成回答…';

    const out = await maidxRagQuery({
      databaseId: dbId,
      mode: workMode.value,
      query: q,
      retrievalFocus: retrievalFocus.value,
      parserProfile: ragParserProfile.value,
      chunkTargetSize: ragChunkTargetSize.value,
      chunkOverlap: ragChunkOverlap.value,
    });
    const replyText = out.reply.trim();
    ragReply.value = replyText;
    ragCitations.value = out.citations ?? [];
    ragTurns.value = [
      ...ragTurns.value,
      {
        query: q,
        reply: replyText,
        mode: workMode.value,
        retrievalFocus: retrievalFocus.value,
        chunkCount: out.chunk_count,
        at: new Date().toISOString(),
        citations: [...(out.citations ?? [])],
      },
    ];
    ragModel.value = out.model?.trim() ?? '';
  } catch (error) {
    ragError.value = formatContractError(error);
  } finally {
    ragBusy.value = false;
    ragPrepStatus.value = '';
  }
}

async function runCenterSql() {
  const dbId = selectedDatabase.value?.id?.trim();
  if (!dbId) {
    sqlError.value = '请先选择一个数据库。';
    return;
  }
  const raw = sqlInput.value.trim();
  if (!raw || sqlBusy.value) return;
  sqlBusy.value = true;
  sqlError.value = '';
  sqlColumns.value = [];
  sqlRows.value = [];
  try {
    const out = await maidxSqlSelect({ databaseId: dbId, sql: raw });
    sqlColumns.value = out.columns;
    sqlRows.value = out.rows;
    sqlRowCount.value = out.row_count;
    sqlTruncated.value = out.truncated;
  } catch (error) {
    sqlError.value = formatContractError(error);
  } finally {
    sqlBusy.value = false;
  }
}

async function sendMessage() {
  const text = aiInput.value.trim();
  if (!text || aiAssistBusy.value) return;
  chats.value.push({ role: 'user', text });
  aiInput.value = '';
  aiAssistBusy.value = true;
  try {
    const excerpt = extraction.value.trim();
    const docs = selectedDatabase.value?.documents ?? [];
    const docLines =
      docs.length === 0
        ? ''
        : `登记文档（${docs.length}）· 数据源目录概览：\n${docs
            .slice(0, 14)
            .map(
              (d) =>
                `- ${d.file_name} · ${d.status} · pages ${d.page_count} · rows ${d.row_count}`,
            )
            .join('\n')}${docs.length > 14 ? '\n…' : ''}`;
    const ctx = [
      `当前数据库：${dbName.value}`,
      selectedDatabase.value ? `已选库 ID：${selectedDatabase.value.id}` : '',
      docLines,
      excerpt ? `最近一次抽取文本（截取前 1600 字）：\n${excerpt.slice(0, 1600)}` : '',
    ]
      .filter(Boolean)
      .join('\n');
    const msgs: { role: 'system' | 'user' | 'assistant'; content: string }[] = [
      { role: 'system', content: `你是 MAIDX / 文档结构化助手。\n${ctx}` },
    ];
    for (const row of chats.value) {
      msgs.push(
        row.role === 'ai'
          ? { role: 'assistant', content: row.text }
          : { role: 'user', content: row.text },
      );
    }
    const { reply } = await assistChat(msgs);
    chats.value.push({ role: 'ai', text: reply.trim() || '（模型返回为空）' });
  } catch (error) {
    chats.value.push({
      role: 'ai',
      text: formatContractError(error),
    });
  } finally {
    aiAssistBusy.value = false;
  }
}

onMounted(() => {
  refreshDatabases();
});

watch(
  () => view.value,
  (v: 'grid' | 'upload') => {
    if (v === 'upload') void refreshExtractJobs();
    else stopJobsPoll();
  },
);

watch(
  documentSidebarRows,
  (rows) => {
    if (!rows.length) return;
    if (!selectedDocFileName.value.trim()) {
      selectedDocFileName.value = rows[0].fileName;
    }
  },
  { immediate: true },
);

onBeforeUnmount(() => {
  stopJobsPoll();
});
</script>

<template>
  <section class="structured-page" v-if="view === 'grid'">
    <div class="grid-wrapper kai-grid">
      <div class="hero kai-hero">
        <h1>My Databases</h1>
        <p class="kai-sub">Manage and access your data collections.</p>
      </div>
      <div class="top-actions kai-toolbar">
        <button type="button" class="btn-kai-create" @click="showCreateModal = true">
          <span class="plus">+</span> Create New Database
        </button>
        <div class="kai-view-switch">
          <button
            type="button"
            class="kai-vs-btn"
            :class="{ active: databaseLayout === 'grid' }"
            aria-label="Grid view"
            @click="databaseLayout = 'grid'"
          >
            ▦
          </button>
          <button
            type="button"
            class="kai-vs-btn"
            :class="{ active: databaseLayout === 'list' }"
            aria-label="List view"
            @click="databaseLayout = 'list'"
          >
            ☰
          </button>
        </div>
      </div>

      <p v-if="createStatus" class="kai-inline-status">{{ createStatus }}</p>
      <p v-if="loadingDatabases" class="kai-inline-status">Loading databases…</p>
      <p v-else-if="listError" class="kai-inline-status error">{{ listError }}</p>
      <p v-else-if="!databases.length" class="kai-inline-status subtle">
        No databases yet — create one to start uploading documents.
      </p>
      <p v-else-if="noDatabasesMatchSearch" class="kai-inline-status subtle">
        No databases match your header filter — try other keywords or clear the top bar search.
      </p>

      <div v-if="databaseLayout === 'grid'" class="cards kai-cards">
        <article
          v-for="db in databasesMatchingSearch"
          :key="db.id"
          role="button"
          tabindex="0"
          class="kai-card group kai-card-wrap"
          @click="selectDatabase(db)"
          @keydown.enter.prevent="selectDatabase(db)"
          @keydown.space.prevent="selectDatabase(db)"
        >
          <div class="kai-card-head">
            <div class="kai-card-icon-wrap">
              <span class="kai-card-icon" aria-hidden="true">▣</span>
            </div>
            <button
              type="button"
              class="kai-card-more"
              aria-label="More actions"
              @click.prevent.stop="openDbCardMenu(db, $event)"
            >
              ···
            </button>
            <div
              v-if="cardMenuOpenId === db.id"
              class="kai-card-menu"
              role="presentation"
              @click.stop.prevent
            >
              <button type="button" class="kai-menu-btn" @click.prevent.stop="beginRenameDatabase(db, $event)">
                Rename
              </button>
              <button
                type="button"
                class="kai-menu-btn danger"
                @click.prevent.stop="confirmDeleteDatabase(db, $event)"
              >
                Delete
              </button>
            </div>
          </div>
          <h3>{{ db.name }}</h3>
          <div class="kai-card-meta">
            <span>{{ db.file_count }} FILES</span>
            <span class="kai-meta-dot" />
            <span>{{ formatCardDate(db.updated_at) }}</span>
          </div>
          <p v-if="db.description" class="kai-card-desc">{{ db.description }}</p>
        </article>
      </div>

      <div v-else class="kai-db-list-wrap">
        <div
          v-for="db in databasesMatchingSearch"
          :key="db.id"
          role="button"
          tabindex="0"
          class="kai-db-row kai-db-row-wrap"
          @click="selectDatabase(db)"
          @keydown.enter.prevent="selectDatabase(db)"
          @keydown.space.prevent="selectDatabase(db)"
        >
          <span class="kai-db-row-icon" aria-hidden="true">▣</span>
          <div class="kai-db-row-main">
            <div class="kai-db-row-title">{{ db.name }}</div>
            <div class="kai-db-row-sub">{{ db.file_count }} files · Updated {{ formatCardDate(db.updated_at) }}</div>
          </div>
          <button
            type="button"
            class="kai-row-more"
            aria-label="数据库操作"
            @click.prevent.stop="openDbCardMenu(db, $event)"
          >
            ···
          </button>
          <span class="kai-db-row-chevron" aria-hidden="true">›</span>
          <div
            v-if="cardMenuOpenId === db.id"
            class="kai-row-menu"
            role="presentation"
            @click.stop.prevent
          >
            <button type="button" class="kai-menu-btn" @click.prevent.stop="beginRenameDatabase(db, $event)">
              Rename
            </button>
            <button type="button" class="kai-menu-btn danger" @click.prevent.stop="confirmDeleteDatabase(db, $event)">
              Delete
            </button>
          </div>
        </div>
      </div>
    </div>

    <button
      type="button"
      class="maidx-grid-fab"
      aria-label="Create New Database"
      title="新建数据库（与顶部 Create 相同）"
      @click="showCreateModal = true"
    >
      <span class="maidx-grid-fab-icon" aria-hidden="true">+</span>
    </button>

    <!-- 弹层创建数据库，避免挤占卡片栅格 -->
    <div v-if="showCreateModal" class="create-modal-mask" @click.self="showCreateModal = false">
      <div class="create-modal" role="dialog" aria-labelledby="create-db-title">
        <div class="create-modal-head">
          <h3 id="create-db-title">Create New Database</h3>
          <button type="button" class="icon-close" aria-label="Close" @click="showCreateModal = false">✕</button>
        </div>
        <p class="modal-hint">Set a display name and embedding model; documents are uploaded after you enter the workspace.</p>
        <label class="modal-field"><span>Name</span><input v-model="createName" placeholder="e.g. Q3 Financials" /></label>
        <label class="modal-field"><span>Description</span><input v-model="createDescription" placeholder="Optional" /></label>
        <label class="modal-field"><span>Embedding model</span><input v-model="createEmbeddingModel" /></label>
        <button type="button" class="kai-link-muted modal-advanced-toggle" @click="showCreateAdvanced = !showCreateAdvanced">
          {{ showCreateAdvanced ? '▼' : '▶' }} 库级解析与分块（可选）
        </button>
        <div v-show="showCreateAdvanced" class="modal-advanced-fields">
          <label class="modal-field"><span>pdf_parse_mode</span>
            <select v-model="createPdfParseMode" class="modal-select">
              <option value="simple">simple（轻 OCR）</option>
              <option value="advanced">advanced</option>
              <option value="deep">deep / 深 OCR</option>
              <option value="deep_ocr">deep_ocr（深度 OCR）</option>
            </select>
          </label>
          <label class="modal-field"><span>chunk_size</span>
            <input v-model.number="createChunkSize" type="number" min="64" max="50000" step="64" /></label>
          <label class="modal-field"><span>chunk_overlap</span>
            <input v-model.number="createChunkOverlap" type="number" min="0" max="10000" /></label>
        </div>
        <div class="create-modal-actions">
          <button type="button" class="btn-outline" @click="showCreateModal = false">Cancel</button>
          <button type="button" class="btn-kai-submit" :disabled="createLoading" @click="submitCreateDatabase">
            {{ createLoading ? 'Creating…' : 'Create' }}
          </button>
        </div>
      </div>
    </div>

    <div v-if="showRenameModal" class="create-modal-mask" @click.self="showRenameModal = false">
      <div class="create-modal" role="dialog" aria-labelledby="rename-db-title">
        <div class="create-modal-head">
          <h3 id="rename-db-title">Rename database</h3>
          <button type="button" class="icon-close" aria-label="Close" @click="showRenameModal = false">✕</button>
        </div>
        <p class="modal-hint">数据源分组：仅修改展示名称与说明，不影响已向量化文件名。</p>
        <label class="modal-field"><span>Name</span><input v-model="renameName" placeholder="Name" autocomplete="off" /></label>
        <label class="modal-field"><span>Description</span><input v-model="renameDescription" placeholder="Optional" /></label>
        <p class="modal-hint">以下设置会在该库下通过「运行查询」触发的向量化阶段覆盖 chunk 与 OCR 深度。</p>
        <label class="modal-field"><span>pdf_parse_mode</span>
          <select v-model="renamePdfParseMode" class="modal-select">
            <option value="simple">simple</option>
            <option value="advanced">advanced</option>
            <option value="deep">deep</option>
            <option value="deep_ocr">deep_ocr</option>
          </select>
        </label>
        <label class="modal-field"><span>chunk_size</span>
          <input v-model.number="renameChunkSize" type="number" min="64" max="50000" step="64" /></label>
        <label class="modal-field"><span>chunk_overlap</span>
          <input v-model.number="renameChunkOverlap" type="number" min="0" max="10000" /></label>
        <p v-if="renameError" class="kai-inline-status error">{{ renameError }}</p>
        <div class="create-modal-actions">
          <button type="button" class="btn-outline" @click="showRenameModal = false">Cancel</button>
          <button type="button" class="btn-kai-submit" :disabled="renameSaving" @click="submitRenameDatabase">
            {{ renameSaving ? 'Saving…' : 'Save' }}
          </button>
        </div>
      </div>
    </div>
  </section>

  <section class="upload-page kai-upload-page" v-else>
    <div class="kai-upload-column">
      <div class="kai-upload-scroll-inner">
        <button type="button" class="kai-back-link" @click="view = 'grid'">
          ← My Databases
        </button>

        <div class="kai-sidebar-context">
          <h2 class="kai-context-h2">文档与分块</h2>
          <p class="kai-context-dbline">
            <strong>{{ selectedDatabase?.name ?? '—' }}</strong>
            · {{ selectedDatabase?.file_count ?? 0 }} 个登记文件
          </p>
          <label class="kai-context-namelbl">
            <span class="kai-context-mini">本地显示名称（发往助手的上下文）</span>
            <div class="kai-input-wrap kai-input-wrap-tight">
              <input v-model="dbName" type="text" class="kai-input-lg" autocomplete="off" />
            </div>
          </label>
          <p v-if="detailSyncLoading" class="kai-inline-status subtle">正在同步数据源目录…</p>
          <div v-else class="kai-context-tech">
            <span v-if="maidxCatalogHintLine" class="kai-context-chip">{{ maidxCatalogHintLine }}</span>
            <template v-if="sqliteTablesSummary.length">
              <span class="kai-context-chip mono"
                >SQLite：
                <code v-for="(t, idx) in sqliteTablesSummary" :key="String(t)" class="kai-code-inline"
                  >{{ idx > 0 ? ', ' : '' }}{{ t }}</code
                ></span
              >
            </template>
            <span v-else class="kai-context-chip muted">SQLite：暂无导入表</span>
          </div>
          <nav class="kai-tab2-flow-rail" aria-label="本地工作区与知识网络">
            <ol class="kai-tab2-flow-rail-list">
              <li
                v-for="(step, idx) in TAB2_WORKSPACE_FLOW_STEP_META"
                :key="step.id"
                class="kai-tab2-flow-item"
                :data-flow-state="workspaceFlowRailStates[idx]"
                :title="step.label"
              >
                <span class="kai-tab2-flow-disc" aria-hidden="true" />
                <span class="kai-tab2-flow-label">{{ step.short }}</span>
              </li>
            </ol>
            <p class="kai-tab2-flow-banner">{{ workspaceFlowBanner }}</p>
          </nav>
          <button
            type="button"
            class="btn-kai-full"
            :disabled="!selectedDatabase || publishKnowledgeBusy || !knowledgeNetworkPublishEligible"
            :title="syncToKnowledgeTooltip"
            @click="syncWorkspaceToKnowledgeGraph"
          >
            {{ publishKnowledgeBusy ? '同步中…' : '同步到知识网络' }}
          </button>
          <p v-if="syncToKnowledgeBlockedReason" class="kai-context-one muted kai-tab2-sync-hint">
            {{ syncToKnowledgeBlockedReason }}
          </p>
          <p class="kai-context-one muted">
            图谱仅反映登记目录（库与文档元数据、contains），不含对话与聊天记录；仅本按钮会写入 Tab3。
          </p>
          <p
            v-if="publishKnowledgeStatus"
            class="kai-status-mini"
            :class="{ error: !publishKnowledgeStatus.startsWith('已') }"
          >
            {{ publishKnowledgeStatus }}
          </p>
        </div>

        <div class="kai-field-group kai-field-group-tight-top">
          <label class="kai-label-upper">源文档</label>
          <div
            class="kai-dropzone"
            :class="{ dragging: isDragOver }"
            role="button"
            tabindex="0"
            @click="triggerPickFile"
            @keydown.enter.prevent="triggerPickFile"
            @keydown.space.prevent="triggerPickFile"
            @dragenter.prevent="onDragOverZone"
            @dragover.prevent="onDragOverZone"
            @dragleave.prevent="onDragLeaveZone"
            @drop.prevent="onDropZone"
          >
            <div class="kai-drop-icon" aria-hidden="true">↑</div>
            <p class="kai-drop-title">Click to upload or drag and drop</p>
            <p class="kai-drop-meta font-mono-kai">
              支持一次多文件选择或多文件拖拽 · PDF, DOCX, TXT, CSV, XLSX · Max 50MB
            </p>
          </div>
          <input
            ref="fileInput"
            class="hidden-file"
            type="file"
            multiple
            accept=".pdf,.docx,.txt,.csv,.xlsx,.xls"
            @change="onPickFile"
          />

          <div v-if="displayedSourceFilesMatchingSearch.length" class="kai-source-toolbar">
            <span class="kai-source-toolbar-meta"
              >已选 {{ selectedSourceKeys.length }} 项<span v-if="selectedSourceKeys.length"
                > · 批量操作将作用于所选</span
              ></span
            >
            <button
              type="button"
              class="kai-source-toolbar-btn"
              :disabled="!displayedSourceFilesMatchingSearch.length"
              @click="selectAllVisibleSourceKeys"
            >
              全选可见
            </button>
            <button
              type="button"
              class="kai-source-toolbar-btn"
              :disabled="!selectedSourceKeys.length"
              @click="clearSourceSelection"
            >
              清除选择
            </button>
            <button
              type="button"
              class="kai-source-toolbar-btn danger"
              :disabled="!selectedSourceKeys.length || bulkSourceActionBusy"
              @click="bulkRemoveSelectedSources"
            >
              {{ bulkSourceActionBusy ? '删除中…' : '删除所选' }}
            </button>
          </div>
          <ul v-if="displayedSourceFilesMatchingSearch.length" class="kai-file-cards">
            <li
              v-for="(item, idx) in displayedSourceFilesMatchingSearch"
              :key="item.key"
              tabindex="0"
              class="kai-file-card"
              :class="{ active: selectedDocFileName === item.name }"
              @click="onSourceFileRowClick(item, idx, $event)"
              @keydown.enter.prevent="activateSourceRowPreview(item, idx)"
              @keydown.space.prevent="activateSourceRowPreview(item, idx)"
            >
              <label class="kai-file-check" @click.stop>
                <input
                  type="checkbox"
                  :checked="isSourceKeySelected(item.key)"
                  :aria-label="`选择 ${item.name}`"
                  @change="toggleSourceKey(item.key)"
                />
              </label>
              <span class="kai-file-card-icon" aria-hidden="true">▤</span>
              <div class="kai-file-card-text">
                <p class="kai-file-card-name">
                  {{ item.name }}
                  <span v-if="item.doc_kind === 'excel_sql'" class="kai-badge-sqlite" title="Excel 导入 · SQLite"
                    >SQL</span
                  >
                </p>
                <p class="kai-file-card-sub">{{ item.sub }}</p>
              </div>
              <div class="kai-file-card-actions">
                <a
                  v-if="item.inRegistry && item.hasStoredFile"
                  class="kai-doc-action"
                  :href="documentDownloadHref(item)"
                  download
                  @click.stop
                  >下载</a>
              </div>
            </li>
          </ul>
          <p
            v-else-if="noSourceFilesMatchWorkspaceSearch"
            class="kai-hint-muted"
            role="status"
          >
            顶栏筛选下没有匹配的源文档；请调整关键字或清空「Search Persona」。
          </p>
          <p v-else class="kai-hint-muted">
            <!-- 无独立「上传」主按钮：拖入/多选进入待上传队列后，在右侧点「运行查询」将先完成上传与向量化再检索。 -->
            可多选上传或拖入一批文件；随后在中栏「运行查询」会依次完成上传、向量化与 RAG。
          </p>

          <details class="kai-excel-details">
            <summary class="kai-excel-details-summary">Excel / CSV → SQLite（高级，默认折叠）</summary>
            <div class="kai-excel-import-block">
              <p class="kai-hint-muted">
                将工作表导入当前库绑定的 SQLite（默认首表；仅 .xlsx / .csv）。导入后可在数据源目录中以
                <span class="kai-badge-sqlite">excel_sql</span>
                类型管理。
              </p>
              <div class="kai-excel-import-row">
                <label class="kai-excel-field"><span>表单名 / 索引</span>
                  <input v-model="excelImportSheet" placeholder="留空为首表；可填 0 或 Sheet1" />
                </label>
                <label class="kai-excel-field"><span>表名（可选）</span>
                  <input v-model="excelImportTable" placeholder="后端自动生成时可留空" />
                </label>
              </div>
              <button
                type="button"
                class="btn-outline kai-excel-btn"
                :disabled="excelImportLoading || !selectedDatabase"
                @click="triggerExcelImportPick"
              >
                {{ excelImportLoading ? '导入中…' : '选择表格文件并导入 SQLite' }}
              </button>
              <input
                ref="excelFileInput"
                class="hidden-file"
                type="file"
                accept=".xlsx,.csv"
                @change="onExcelFilePicked"
              />
              <p v-if="excelImportStatus" class="kai-status-mini">{{ excelImportStatus }}</p>
            </div>
          </details>
        </div>

        <section class="kai-strategies-section">
          <div class="kai-strategies-head">
            <h3 class="kai-strategies-title">Parsing & Chunking Strategy</h3>
            <button type="button" class="kai-link-muted" @click="showAdvancedExtraction = !showAdvancedExtraction">
              Advanced Settings
            </button>
          </div>
          <div class="kai-strategies-grid">
            <article
              role="button"
              tabindex="0"
              class="kai-strategy-card"
              :class="{ active: parsingStrategy === 'deep_ocr', dim: parsingStrategy !== 'deep_ocr' }"
              @click="parsingStrategy = 'deep_ocr'"
              @keydown.enter.prevent="parsingStrategy = 'deep_ocr'"
            >
              <span class="kai-str-badge" v-if="parsingStrategy === 'deep_ocr'">✓</span>
              <div class="kai-str-icon">◎</div>
              <h4>Deep OCR</h4>
              <p>For scanned PDFs & images; heavier OCR pipeline.</p>
            </article>
            <article
              role="button"
              tabindex="0"
              class="kai-strategy-card"
              :class="{ active: parsingStrategy === 'excel_table', dim: parsingStrategy !== 'excel_table' }"
              @click="parsingStrategy = 'excel_table'"
              @keydown.enter.prevent="parsingStrategy = 'excel_table'"
            >
              <span class="kai-str-badge" v-if="parsingStrategy === 'excel_table'">✓</span>
              <div class="kai-str-icon">▦</div>
              <h4>Excel / Table</h4>
              <p>Structured rows & columns via Docling (no OCR emphasis).</p>
            </article>
            <article
              role="button"
              tabindex="0"
              class="kai-strategy-card"
              :class="{ active: parsingStrategy === 'pdf_contextual', dim: parsingStrategy !== 'pdf_contextual' }"
              @click="parsingStrategy = 'pdf_contextual'"
              @keydown.enter.prevent="parsingStrategy = 'pdf_contextual'"
            >
              <span class="kai-str-badge" v-if="parsingStrategy === 'pdf_contextual'">✓</span>
              <div class="kai-str-icon">▣</div>
              <h4>PDF Contextual</h4>
              <p>Preserve layout & reading order; default for complex PDFs.</p>
            </article>
            <article
              role="button"
              tabindex="0"
              class="kai-strategy-card"
              :class="{ active: parsingStrategy === 'plain_text', dim: parsingStrategy !== 'plain_text' }"
              @click="parsingStrategy = 'plain_text'"
              @keydown.enter.prevent="parsingStrategy = 'plain_text'"
            >
              <span class="kai-str-badge" v-if="parsingStrategy === 'plain_text'">✓</span>
              <div class="kai-str-icon mono">&lt;/&gt;</div>
              <h4>Raw Text / Code</h4>
              <p>Minimal structure; disables Docling for plain text–first chunking.</p>
            </article>
          </div>
        </section>

        <details class="kai-excel-details kai-sidebar-rag-chunk-details" open>
          <summary class="kai-excel-details-summary">解析与分块策略 · 检索（RAG）</summary>
          <div class="kai-sidebar-rag-chunk-body">
            <p class="kai-hint-muted kai-sidebar-rag-chunk-intro">
              数据源侧重、解析画像与本轮<strong>缩放检索广度</strong>的分块参数；作用于中间栏「运行查询」链路。
            </p>
            <label class="kai-label-upper" for="kai-maidx-retrieval-focus">数据源侧重（retrieval_focus）</label>
            <select
              id="kai-maidx-retrieval-focus"
              v-model="retrievalFocus"
              class="kai-workmode-select"
              aria-label="数据源侧重"
            >
              <option v-for="t in MAIDX_RETRIEVAL_FOCUS_OPTIONS" :key="t.id" :value="t.id">
                {{ t.label }}
              </option>
            </select>
            <p class="kai-rag-hint">
              {{
                MAIDX_RETRIEVAL_FOCUS_OPTIONS.find((x) => x.id === retrievalFocus)?.hint ??
                ''
              }}
            </p>

            <label class="kai-label-upper" for="kai-maidx-parser-profile">解析画像（parser_profile）</label>
            <select
              id="kai-maidx-parser-profile"
              v-model="ragParserProfile"
              class="kai-workmode-select"
              aria-label="解析画像"
            >
              <option v-for="t in MAIDX_PARSER_PROFILE_OPTIONS" :key="t.id" :value="t.id">
                {{ t.label }}
              </option>
            </select>

            <div class="kai-chunk-hints kai-chunk-two-col kai-chunk-sidebar">
              <label class="kai-label-upper" for="kai-maidx-chunk-size">目标分块长度（chunk_target_size）</label>
              <input
                id="kai-maidx-chunk-size"
                v-model.number="ragChunkTargetSize"
                type="number"
                min="200"
                max="8192"
                step="50"
                class="kai-num-input"
              />
              <label class="kai-label-upper" for="kai-maidx-chunk-overlap">分块重叠（chunk_overlap）</label>
              <input
                id="kai-maidx-chunk-overlap"
                v-model.number="ragChunkOverlap"
                type="number"
                min="0"
                max="2048"
                step="10"
                class="kai-num-input"
              />
            </div>
            <p class="kai-hint-muted">
              索引仍以入库切片为准；上述目标分块主要用于<strong>缩放本轮检索广度</strong>（top_k / 片段上限）。
            </p>
          </div>
        </details>

        <div v-show="showAdvancedExtraction" class="kai-advanced-block">
          <label class="kai-label-upper">数据库结构信息（节选 · 只读 · Kai）</label>
          <p v-if="kaiSchemaPromptLoading" class="kai-hint-muted">
            正在生成 Kai 对齐节选（`get_db_prompt` 版式）…
          </p>
          <p v-else-if="kaiSchemaPromptTruncated" class="kai-hint-muted">
            已截断：`max_chars=12000`；字符串枚举阈值 10 · 随机样本每表 3 条 — 与 Kai 默认一致。
          </p>
          <textarea :value="kaiSchemaPromptBody" readonly class="kai-textarea-readonly" />
          <label class="kai-label-upper">Embedding model override</label>
          <input v-model="deepInfraEmbeddingModel" class="kai-input-lg" />
        </div>

        <!-- UX：不向用户展示醒目「上传 / Run extract」主按钮；见 runCenterRag 内 submitUpload → runExtract 串联 -->
        <div class="kai-actions-stack">
          <p class="kai-hint-muted kai-extract-hint">
            主线第 ③ 步：中间栏<strong>运行查询</strong>会串联入库（若有待上传队列）→ 勾选文档向量化 → RAG；
            <template v-if="pickedFiles.length">当前将先处理<strong>待上传队列</strong>；</template
            ><template v-else-if="selectedSourceKeys.length">将向<strong>勾选</strong>文档建向量；</template
            ><template v-else>仅对已登记文档检索；</template>
            <span v-if="uploadLoading || loading">{{ uploadLoading ? '（上传中）' : '（向量化中）' }}</span>
          </p>
          <p v-if="uploadStatus" class="kai-status-mini">{{ uploadStatus }}</p>
          <p v-if="extractError" class="kai-status-mini error">{{ extractError }}</p>
          <p v-if="extractWriteback" class="kai-status-mini ok">{{ extractWriteback }}</p>
          <div
            v-if="props.workspaceNavigate && parseResult?.status === 'done' && extractWriteback"
            class="kai-cross-actions"
            role="group"
            aria-label="后续步骤"
          >
            <button
              type="button"
              class="btn-cross"
              @click="props.workspaceNavigate?.('knowledge', { search: knowledgeJumpQuery || undefined })"
            >
              在「知识网络」查看图谱
            </button>
            <button type="button" class="btn-cross ghost" @click="props.workspaceNavigate?.('realtime')">
              转到「协作台」
            </button>
          </div>
        </div>
      </div>
    </div>

    <main class="upload-center">
      <div class="kai-session-bar" role="region" aria-label="RAG 对话会话">
        <div class="kai-session-bar-row">
          <label class="kai-session-select-lbl">
            <span class="kai-session-select-cap">会话</span>
            <select
              class="kai-session-select"
              :value="ragActiveSessionId"
              :disabled="!selectedDatabase"
              @change="onRagSessionPick"
            >
              <option v-for="s in ragSessionsSorted" :key="s.id" :value="s.id">
                {{ s.title }} — {{ formatSessionListTime(s.updatedAt) }}
              </option>
            </select>
          </label>
          <div class="kai-session-actions">
            <button
              type="button"
              class="btn-kai-session"
              :disabled="!selectedDatabase"
              title="新建对话"
              @click="newSession"
            >
              新建
            </button>
            <button
              type="button"
              class="btn-kai-session ghost"
              :disabled="!selectedDatabase || !ragActiveSessionId"
              title="重命名当前对话"
              @click="promptRenameRagSession"
            >
              重命名
            </button>
            <button
              type="button"
              class="btn-kai-session danger"
              :disabled="!selectedDatabase || !ragActiveSessionId"
              title="删除当前对话"
              @click="promptDeleteRagSession"
            >
              删除
            </button>
          </div>
        </div>
        <p class="kai-session-scope-hint kai-hint-muted">
          会话保存在本标签页的 <strong>sessionStorage</strong>，并按数据库 ID 隔离。
          <template v-if="selectedDatabase">
            当前：<code class="kai-code-inline">{{ selectedDatabase.id.slice(0, 10) }}</code>
          </template>
          <template v-else> 进入工作区后自动关联所选库。 </template>
        </p>
      </div>

      <section class="kai-rag-modes" aria-label="MAIDX RAG 查询">
        <div class="kai-rag-modes-head">
          <h2 class="kai-rag-title">RAG 查询</h2>
          <p class="kai-rag-sub">
            三类查询画像；参数在左侧「解析与分块 · 检索」。结果与抽取留在本库会话，不向知识网络写入；发布图谱请回左侧第四步。
          </p>
        </div>
        <label class="kai-label-upper kai-workmode-select-label" for="kai-maidx-mode-select">查询模式</label>
        <select
          id="kai-maidx-mode-select"
          v-model="workMode"
          class="kai-workmode-select"
          aria-label="查询模式"
        >
          <option v-for="t in workModeOptions" :key="t.id" :value="t.id">{{ t.label }}</option>
        </select>
        <p class="kai-rag-hint">{{ activeWorkModeHint }}</p>

        <label class="kai-label-upper">问题 / 指令</label>
        <textarea
          v-model="centerQuery"
          class="kai-rag-textarea"
          rows="3"
          placeholder="例如：上季度收入同比变化？或：列出涉及久期的段落。"
          @keydown.enter.exact.prevent="runCenterRag"
        />
        <div class="kai-rag-actions">
          <button
            type="button"
            class="btn-kai-full black"
            :disabled="ragBusy || !selectedDatabase"
            :title="runCenterQueryTooltip"
            @click="runCenterRag"
          >
            {{ ragBusy ? '查询中…' : '运行查询' }}
          </button>
        </div>
        <p v-if="ragPrepStatus" class="kai-status-mini">{{ ragPrepStatus }}</p>
        <p v-if="ragError" class="kai-status-mini error">{{ ragError }}</p>
        <p v-else-if="ragModel" class="kai-rag-model">模型：{{ ragModel }}</p>
        <!-- Kai 中心对话：按轮展示；新数据走 ragTurns，旧快照仅有 ragReply 时仍显示单行 -->
        <div v-if="ragTurns.length" class="kai-rag-thread">
          <div v-for="(turn, tidx) in ragTurns" :key="`${turn.at}-${tidx}`" class="kai-rag-turn-block">
            <p class="kai-rag-turn-meta">
              {{ formatRagTurnTime(turn.at) }} · {{ ragTurnSummary(turn) }}
              <span v-if="turn.chunkCount != null" class="kai-rag-turn-chunks"
                >· 片段 {{ turn.chunkCount }}</span
              >
            </p>
            <p class="kai-rag-turn-q">{{ turn.query }}</p>
            <div class="kai-rag-result-wrap inner">
              <h3 class="kai-rag-result-title">回答</h3>
              <div class="kai-rag-result-body">{{ turn.reply }}</div>
            </div>
            <div v-if="turn.citations?.length" class="kai-rag-cites">
              <h4 class="kai-rag-cites-title">引用片段（{{ turn.citations.length }}）</h4>
              <ul class="kai-rag-cites-list">
                <li
                  v-for="(c, idx) in turn.citations"
                  :key="c.chunk_id || idx"
                  class="kai-rag-cite-row"
                >
                  <span class="kai-rag-cite-meta"
                    >{{ c.source_file || '—'
                    }}<template v-if="c.page != null"> · p.{{ c.page }}</template></span
                  >
                  <p class="kai-rag-cite-prev">{{ c.preview }}</p>
                </li>
              </ul>
            </div>
          </div>
        </div>
        <template v-else>
          <div v-if="ragReply" class="kai-rag-result-wrap">
            <h3 class="kai-rag-result-title">回答</h3>
            <div class="kai-rag-result-body">{{ ragReply }}</div>
          </div>
          <div v-if="ragCitations.length" class="kai-rag-cites">
            <h4 class="kai-rag-cites-title">引用片段（{{ ragCitations.length }}）</h4>
            <ul class="kai-rag-cites-list">
              <li v-for="(c, idx) in ragCitations" :key="c.chunk_id || idx" class="kai-rag-cite-row">
                <span class="kai-rag-cite-meta"
                  >{{ c.source_file || '—'
                  }}<template v-if="c.page != null"> · p.{{ c.page }}</template></span
                >
                <p class="kai-rag-cite-prev">{{ c.preview }}</p>
              </li>
            </ul>
          </div>
        </template>

        <details v-if="ragModeUsesSqlAssist()" class="kai-sql-details">
          <summary class="kai-sql-summary">SQLite · SELECT（可选直查）</summary>
          <p class="kai-hint-muted">
            库内表：<span v-if="!(sqliteTablesSummary.length)">尚无导入表</span
            ><template v-else
              ><code v-for="(tbl, i) in sqliteTablesSummary" :key="tbl" class="kai-code-inline"
                >{{ i > 0 ? ', ' : '' }}{{ tbl }}</code
              ></template
            >
          </p>
          <textarea v-model="sqlInput" class="kai-rag-textarea mono" rows="4" spellcheck="false" />
          <button
            type="button"
            class="btn-kai-full"
            :disabled="sqlBusy || !selectedDatabase"
            @click="runCenterSql"
          >
            {{ sqlBusy ? '执行中…' : '执行 SQL（仅 SELECT）' }}
          </button>
          <p v-if="sqlError" class="kai-status-mini error">{{ sqlError }}</p>
          <div v-else-if="sqlColumns.length" class="kai-sql-table-wrap">
            <p class="kai-sql-meta">
              共 {{ sqlRowCount }} 行<span v-if="sqlTruncated">（仅展示前 500 行）</span>
            </p>
            <div class="kai-sql-scroll">
              <table class="kai-sql-table">
                <thead>
                  <tr>
                    <th v-for="col in sqlColumns" :key="col">{{ col }}</th>
                  </tr>
                </thead>
                <tbody>
                  <tr v-for="(row, ri) in sqlRows" :key="ri">
                    <td v-for="(cell, ci) in row" :key="ci">{{ cell }}</td>
                  </tr>
                </tbody>
              </table>
            </div>
          </div>
        </details>
      </section>

      <div class="viewer-shell">
        <div v-if="loading" class="viewer-state">
          <div class="state-icon spinner" aria-hidden="true" />
          <p class="state-title">Extracting structured data…</p>
          <p class="state-hint">This mirrors the PROCESSING badge in the document list.</p>
        </div>

        <template v-else-if="showStructuredViewer && parseResult">
          <PdfSideBySide
            :pages="parseResult.pages"
            :docling-blocks="parseResult.doclingBlocks"
            :table-data="parseResult.tableData"
            :extracted-rows="parseResult.extractedRows"
            :schema-id="lastExtractSchemaId"
          />
        </template>

        <div v-else-if="!selectedDocFileName.trim()" class="viewer-state">
          <div class="state-icon doc-ghost">📋</div>
          <p class="state-title">Select a document to view its structure.</p>
          <p class="state-hint">Choose a row on the left, or upload a source file.</p>
        </div>

        <div v-else class="viewer-state">
          <div class="state-icon doc-ghost">⏳</div>
          <p class="state-title">Structure not loaded for this file yet.</p>
          <p class="state-hint">选择 schema 后在中间栏<strong>运行查询</strong>，或勾选该文档后对同一库触发查询即可加载结构视图。</p>
        </div>
      </div>

      <section v-if="selectedDatabase" class="kai-center-doc-preview" aria-label="原文预览">
        <div class="kai-center-doc-preview-head">
          <h3 class="kai-center-doc-preview-title">原文预览</h3>
          <span v-if="selectedDocFileName.trim()" class="kai-center-doc-preview-name mono">{{
            selectedDocFileName.trim()
          }}</span>
        </div>
        <div class="kai-center-doc-preview-scroll">
          <iframe
            v-if="centerDocumentPreviewHref"
            :key="centerDocumentPreviewHref"
            class="kai-center-doc-preview-frame"
            title="文档原文预览"
            :src="centerDocumentPreviewHref"
          />
          <div v-else class="kai-center-doc-preview-empty">
            <p v-if="!selectedDocFileName.trim()">
              在左侧选择数据源目录中的文档；已入库且存在文件的条目将在此处显示 PDF / 浏览器可预览类型。
            </p>
            <p v-else-if="selectedSourceRowForPreview?.key.startsWith('pick-')">
              当前为待上传队列中的本地文件；上传并成功入库后可在此预览服务端副本。
            </p>
            <p v-else-if="selectedSourceRowForPreview && !selectedSourceRowForPreview.hasStoredFile">
              该文档尚无可用服务端文件（或未落盘）；请先上传或等待入库完成。
            </p>
            <p v-else>当前选择无法生成预览链接。</p>
          </div>
        </div>
      </section>

      <details v-if="extraction !== 'No extraction run yet.' && parseResult" class="raw-extraction center-raw">
        <summary>Debug · last extraction excerpt</summary>
        <pre>{{ extraction }}</pre>
      </details>

      <div class="jobs-panel">
        <div class="jobs-head">
          <span class="jobs-title">Extraction jobs</span>
          <button type="button" class="btn-link" :disabled="jobsLoading" @click="refreshExtractJobs">
            {{ jobsLoading ? 'Loading…' : 'Refresh' }}
          </button>
        </div>
        <p v-if="jobsError" class="error-tip">{{ jobsError }}</p>
        <p v-else-if="!extractJobs.length" class="status-line subtle">
          No jobs yet, or backend returned an empty list. Run a query that uploads or indexes documents to record jobs here.
        </p>
        <template v-else>
          <p class="hint-line subtle">
            点击行加载 <span class="mono">GET /api/maidx/jobs/{id}</span>；再次点击收起。
          </p>
          <ul class="jobs-list">
            <li
              v-for="j in extractJobs.slice(0, 24)"
              :key="j.job_id"
              role="button"
              tabindex="0"
              :class="['job-row', j.status, { active: expandedJobId === j.job_id }]"
              @click="loadJobDetail(j.job_id)"
              @keydown.enter.prevent="loadJobDetail(j.job_id)"
              @keydown.space.prevent="loadJobDetail(j.job_id)"
            >
              <span class="job-id" :title="j.job_id">{{ (j.job_id || '').slice(0, 10) }}…</span>
              <span class="job-file">{{ j.file_name ?? '—' }}</span>
              <span class="job-status">{{ formatMaidxSidebarStatusLabel(j.status) }}</span>
              <span class="job-time">{{ j.updated_at?.replace('T', ' ').slice(0, 19) ?? '' }}</span>
            </li>
          </ul>
        </template>
        <div v-if="expandedJobId" class="job-detail">
          <div class="job-detail-head">
            <span class="jobs-title">Job detail</span>
            <span v-if="jobDetailLoading" class="status-line subtle">Loading…</span>
          </div>
          <p v-if="jobDetailError" class="error-tip tight">{{ jobDetailError }}</p>
          <dl v-if="jobDetail && !jobDetailLoading" class="detail-grid">
            <dt>job_id</dt>
            <dd class="mono">{{ jobDetail.job_id }}</dd>
            <dt>status</dt>
            <dd>{{ formatMaidxSidebarStatusLabel(jobDetail.status) }}</dd>
            <dt>file_name</dt>
            <dd>{{ jobDetail.file_name ?? '—' }}</dd>
            <dt>started_at</dt>
            <dd>{{ jobDetail.started_at ?? '—' }}</dd>
            <dt>updated_at</dt>
            <dd>{{ jobDetail.updated_at ?? '—' }}</dd>
            <dt v-if="jobDetail.result">result</dt>
            <dd v-if="jobDetail.result">{{ JSON.stringify(jobDetail.result) }}</dd>
          </dl>
          <pre v-if="jobDetail?.error != null && !jobDetailLoading" class="job-json">{{ formatJobDetailError(jobDetail.error) }}</pre>
          <pre v-if="jobDetail?.telemetry && !jobDetailLoading" class="job-json muted">{{
            JSON.stringify(jobDetail.telemetry, null, 2)
          }}</pre>
        </div>
      </div>
    </main>

    <aside class="assistant-pane kai-assistant">
      <header class="kai-asst-head">
        <div class="kai-asst-brand">
          <span class="kai-asst-dot" aria-hidden="true"><span class="kai-asst-dot-inner"></span></span>
          <span>AI Assistant</span>
        </div>
        <div class="kai-asst-badge">
          <span class="kai-live-dot" />
          {{ databaseContextBadge }}
        </div>
      </header>
      <div class="messages kai-messages">
        <div v-for="(m, i) in chats" :key="i" class="kai-msg-wrap" :class="m.role">
          <div class="bubble" :class="m.role">{{ m.text }}</div>
          <span class="kai-msg-cap">{{ m.role === 'user' ? 'YOU' : 'MEMOSYNC AI' }}</span>
        </div>
        <div v-if="loading" class="kai-synth">
          <div class="kai-synth-spinner" />
          <span>Synthesizing structured data…</span>
        </div>
        <div v-if="loading" class="kai-progress-track">
          <div class="kai-progress-bar indeterminate" />
        </div>
      </div>
      <footer class="kai-asst-footer">
        <div class="kai-chat-row">
          <input
            v-model="aiInput"
            class="kai-chat-field"
            placeholder="Ask follow-up questions..."
            @keydown.enter.prevent="sendMessage"
          />
          <button type="button" class="kai-chat-send" :disabled="aiAssistBusy" aria-label="Send" @click="sendMessage">
            ➤
          </button>
        </div>
        <p class="kai-chat-disclaimer">AI can make mistakes. Verify important info.</p>
      </footer>
    </aside>
  </section>
</template>

<style scoped>
/* My Databases：外层不滚动，仅列表区纵向滚动 */
.structured-page {
  height: 100%;
  min-height: 0;
  display: flex;
  flex-direction: column;
  overflow: hidden;
  background: var(--kai-canvas, var(--accent));
}

/* UI design · 右下角快速创建数据库（Grid / List 均可用） */
.maidx-grid-fab {
  position: fixed;
  right: clamp(18px, 4vw, 32px);
  bottom: clamp(18px, 4vw, 32px);
  width: 56px;
  height: 56px;
  padding: 0;
  border: none;
  border-radius: 999px;
  background: var(--primary);
  color: var(--on-primary);
  cursor: pointer;
  z-index: 24;
  box-shadow:
    0 4px 14px rgba(17, 24, 39, 0.12),
    0 14px 36px rgba(17, 24, 39, 0.16);
  display: grid;
  place-items: center;
  transition:
    transform 0.18s ease,
    box-shadow 0.18s ease;
}

.maidx-grid-fab:hover {
  transform: scale(1.06);
  box-shadow:
    0 8px 20px rgba(17, 24, 39, 0.14),
    0 18px 44px rgba(17, 24, 39, 0.2);
}

.maidx-grid-fab:focus-visible {
  outline: 2px solid var(--text);
  outline-offset: 3px;
}

.maidx-grid-fab-icon {
  font-size: 28px;
  font-weight: 300;
  line-height: 1;
  translate: 0 -1px;
}

@media (prefers-reduced-motion: reduce) {
  .maidx-grid-fab {
    transition: none;
  }

  .maidx-grid-fab:hover {
    transform: none;
  }
}

.kai-grid {
  flex: 1;
  min-height: 0;
  overflow-x: hidden;
  overflow-y: auto;
  max-width: 1280px;
  margin: 0 auto;
  width: 100%;
  padding: clamp(16px, 2.5vw, 28px) clamp(18px, 4vw, 64px) clamp(20px, 3vw, 32px);
}
.kai-hero {
  margin-top: 10px;
  margin-bottom: 8px;
}
.kai-hero h1 {
  margin: 0;
  font-size: clamp(2rem, 3.8vw, 2.375rem);
  font-weight: 600;
  letter-spacing: -0.03em;
  color: var(--text);
}
.kai-sub {
  margin: 10px 0 0;
  font-size: 14px;
  color: var(--muted);
}
.kai-toolbar {
  margin: 14px 0 32px;
  display: flex;
  justify-content: space-between;
  align-items: center;
}
.btn-kai-create {
  border: none;
  border-radius: 999px;
  background: var(--primary);
  color: var(--on-primary);
  font-size: 14px;
  font-weight: 600;
  padding: 10px 22px;
  cursor: pointer;
  display: inline-flex;
  align-items: center;
  gap: 8px;
  box-shadow:
    0 1px 2px rgba(15, 23, 42, 0.06),
    0 4px 12px rgba(15, 23, 42, 0.08);
}
.btn-kai-create:hover {
  background: color-mix(in srgb, var(--primary) 92%, var(--bg) 8%);
}
.btn-kai-create .plus {
  font-weight: 300;
  font-size: 18px;
}
.kai-view-switch {
  border: 1px solid var(--line);
  background: var(--bg);
  border-radius: 10px;
  padding: 4px;
  display: inline-flex;
  gap: 2px;
  box-shadow: 0 1px 2px rgba(15, 23, 42, 0.05);
}
.kai-vs-btn {
  width: 38px;
  height: 32px;
  border: none;
  border-radius: 8px;
  background: transparent;
  cursor: pointer;
  color: var(--placeholder-mute);
}
.kai-vs-btn.active {
  background: var(--surface-muted);
  color: var(--text);
}
.kai-inline-status {
  margin: 8px 0 16px;
  font-size: 12px;
  color: var(--muted);
}
.kai-inline-status.error {
  color: var(--danger);
}
.kai-inline-status.subtle {
  color: var(--placeholder-mute);
}
.kai-cards {
  display: grid;
  gap: 24px;
  grid-template-columns: repeat(auto-fill, minmax(280px, 1fr));
}
.kai-card {
  background: var(--bg);
  border: 1px solid color-mix(in srgb, var(--text) 7%, transparent);
  border-radius: 16px;
  padding: 24px;
  cursor: pointer;
  transition:
    border-color 0.2s,
    box-shadow 0.22s ease,
    translate 0.2s ease;
  box-shadow: 0 1px 2px rgba(15, 23, 42, 0.05);
}
.kai-card:hover {
  translate: 0 -2px;
  box-shadow:
    0 4px 12px rgba(15, 23, 42, 0.08),
    0 12px 28px rgba(15, 23, 42, 0.06);
  border-color: color-mix(in srgb, var(--text) 11%, transparent);
}
.kai-card:focus-visible {
  outline: 2px solid var(--primary);
  outline-offset: 2px;
}
.kai-card-wrap {
  position: relative;
  overflow: visible;
}
.kai-card-head {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  margin-bottom: 24px;
  position: relative;
}
.kai-card-icon-wrap {
  width: 40px;
  height: 40px;
  border-radius: 12px;
  background: #fafafa;
  border: 1px solid rgba(15, 23, 42, 0.06);
  display: grid;
  place-items: center;
}
.kai-card:hover .kai-card-icon-wrap {
  background: var(--primary);
  border-color: var(--primary);
}
.kai-card-icon {
  font-size: 13px;
  color: color-mix(in srgb, var(--text) 65%, transparent);
  letter-spacing: 0;
}
.kai-card:hover .kai-card-icon {
  color: var(--on-primary);
}
.kai-card-more {
  opacity: 0;
  transition: opacity 0.2s;
  border: none;
  background: none;
  color: color-mix(in srgb, var(--text) 35%, transparent);
  cursor: pointer;
  font-weight: 800;
}
.kai-card:hover .kai-card-more,
.kai-card:focus-within .kai-card-more {
  opacity: 1;
}
.kai-card-menu {
  position: absolute;
  right: 0;
  top: 100%;
  margin-top: 4px;
  z-index: 8;
  min-width: 136px;
  padding: 6px;
  border-radius: 12px;
  border: 1px solid var(--line);
  background: var(--bg);
  box-shadow: 0 12px 34px color-mix(in srgb, var(--text) 16%, transparent);
  display: grid;
  gap: 2px;
}
.kai-menu-btn {
  width: 100%;
  text-align: left;
  border: none;
  border-radius: 9px;
  background: transparent;
  font-size: 12px;
  font-weight: 600;
  padding: 8px 10px;
  color: var(--text);
  cursor: pointer;
}
.kai-menu-btn:hover {
  background: var(--surface-subtle);
}
.kai-menu-btn.danger {
  color: var(--danger);
}
.kai-card h3 {
  margin: 0 0 8px;
  font-size: 18px;
  font-weight: 600;
}
.kai-card-meta {
  display: flex;
  align-items: center;
  gap: 10px;
  font-size: 10px;
  font-weight: 700;
  letter-spacing: 0.08em;
  text-transform: uppercase;
  color: var(--placeholder-mute);
}
.kai-meta-dot {
  width: 5px;
  height: 5px;
  border-radius: 99px;
  background: color-mix(in srgb, var(--text) 22%, transparent);
}
.kai-card-desc {
  margin: 12px 0 0;
  font-size: 12px;
  line-height: 1.35;
  color: var(--muted);
  display: -webkit-box;
  -webkit-box-orient: vertical;
  line-clamp: 2;
  -webkit-line-clamp: 2;
  overflow: hidden;
}

.kai-db-list-wrap {
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.kai-db-row {
  border: 1px solid var(--line);
  border-radius: 14px;
  background: var(--bg);
  padding: 14px 16px;
  display: flex;
  gap: 12px;
  align-items: center;
  cursor: pointer;
}
.kai-db-row-wrap {
  position: relative;
}
.kai-row-more {
  border: none;
  background: transparent;
  color: var(--placeholder-mute);
  font-weight: 800;
  cursor: pointer;
  padding: 4px 8px;
  flex-shrink: 0;
}
.kai-row-more:hover {
  color: var(--text);
}
.kai-row-menu {
  position: absolute;
  right: 40px;
  top: 48px;
  z-index: 8;
  min-width: 136px;
  padding: 6px;
  border-radius: 12px;
  border: 1px solid var(--line);
  background: var(--bg);
  box-shadow: 0 12px 34px color-mix(in srgb, var(--text) 16%, transparent);
  display: grid;
  gap: 2px;
}
.kai-db-row:focus-visible {
  outline: 2px solid var(--primary);
}
.kai-db-row:hover {
  border-color: var(--line-strong);
}
.kai-db-row-icon {
  width: 36px;
  height: 36px;
  border-radius: 10px;
  background: var(--surface-subtle);
  border: 1px solid var(--line);
  display: grid;
  place-items: center;
  font-size: 12px;
  color: var(--muted);
}
.kai-db-row-main {
  flex: 1;
  min-width: 0;
}
.kai-db-row-title {
  font-size: 14px;
  font-weight: 600;
  color: var(--text);
}
.kai-db-row-sub {
  margin-top: 2px;
  font-size: 11px;
  color: var(--placeholder-mute);
}
.kai-db-row-chevron {
  font-size: 22px;
  color: var(--line-strong);
}

.create-modal-mask {
  position: fixed;
  inset: 0;
  z-index: 50;
  background: color-mix(in srgb, var(--text) 35%, transparent);
  display: grid;
  place-items: center;
  padding: 20px;
}
.create-modal {
  width: min(440px, 100%);
  border-radius: 16px;
  background: var(--bg);
  padding: 22px 22px 20px;
  border: 1px solid color-mix(in srgb, var(--line) 90%, transparent);
  box-shadow:
    0 1px 2px rgba(15, 23, 42, 0.05),
    0 24px 54px rgba(15, 23, 42, 0.12);
}
.create-modal-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
}
.create-modal-head h3 {
  margin: 0;
  font-size: 17px;
  font-weight: 600;
}
.icon-close {
  border: none;
  background: var(--surface-muted);
  width: 32px;
  height: 32px;
  border-radius: 8px;
  cursor: pointer;
  color: var(--muted);
}
.modal-hint {
  margin: 10px 0 14px;
  font-size: 12px;
  color: var(--muted);
  line-height: 1.4;
}
.modal-field {
  display: flex;
  flex-direction: column;
  gap: 6px;
  margin-bottom: 12px;
  font-size: 11px;
  font-weight: 700;
  text-transform: uppercase;
  letter-spacing: 0.04em;
  color: var(--placeholder-mute);
}
.modal-field input {
  height: 40px;
  border: 1px solid var(--line);
  border-radius: 11px;
  padding: 0 12px;
  font-weight: 500;
  font-size: 13px;
  text-transform: none;
}
.create-modal-actions {
  display: flex;
  gap: 8px;
  justify-content: flex-end;
  margin-top: 16px;
}
.btn-outline {
  border-radius: 10px;
  border: 1px solid var(--line);
  background: var(--bg);
  padding: 8px 14px;
  cursor: pointer;
  font-weight: 600;
  font-size: 12px;
}
.btn-kai-submit {
  border-radius: 10px;
  border: none;
  background: var(--primary);
  color: var(--on-primary);
  padding: 8px 16px;
  cursor: pointer;
  font-weight: 600;
  font-size: 12px;
}
.btn-kai-submit:disabled {
  opacity: 0.5;
}

.upload-page.kai-upload-page {
  height: 100%;
  display: grid;
  grid-template-columns: minmax(280px, min(460px, 44vw)) minmax(0, 1fr) 360px;
  min-height: 0;
  overflow: hidden;
  background: var(--kai-canvas, var(--accent));
}

.kai-upload-column {
  border-right: 1px solid var(--line);
  background: var(--bg);
  overflow-x: hidden;
  overflow-y: auto;
  min-height: 0;
}
.kai-upload-scroll-inner {
  width: 100%;
  max-width: min(960px, 100%);
  margin: 0 auto;
  padding: 24px clamp(16px, 4vw, 32px) 48px;
}
.kai-back-link {
  border: none;
  background: none;
  color: var(--muted);
  font-size: 13px;
  font-weight: 600;
  cursor: pointer;
  padding: 0;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  margin-bottom: 22px;
}
.kai-back-link:hover {
  color: var(--text);
}
.kai-page-title {
  margin: 0 0 10px;
  font-size: clamp(1.6rem, 2.8vw, 1.875rem);
  font-weight: 600;
  letter-spacing: -0.03em;
  color: var(--text);
}
.kai-page-sub {
  margin: 0 0 26px;
  font-size: 13px;
  color: var(--muted);
  line-height: 1.45;
}
.kai-page-sub strong {
  color: var(--text);
}
.kai-field-group {
  margin-bottom: 26px;
}
.kai-label-upper {
  display: block;
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 0.08em;
  text-transform: uppercase;
  color: var(--placeholder-mute);
  margin-bottom: 8px;
}
.kai-input-wrap {
  position: relative;
}
.kai-input-lg {
  width: 100%;
  height: 48px;
  border: 1px solid var(--line);
  border-radius: 12px;
  padding: 0 40px 0 14px;
  font-size: 13px;
  font-weight: 500;
  background: var(--surface-subtle);
}
.kai-input-lg:focus {
  outline: none;
  border-color: color-mix(in srgb, var(--text) 24%, var(--line));
  box-shadow: 0 0 0 1px color-mix(in srgb, var(--text) 10%, transparent);
}
.kai-input-chevron {
  position: absolute;
  right: 14px;
  top: 50%;
  translate: 0 -50%;
  font-size: 18px;
  color: var(--placeholder-mute);
  pointer-events: none;
}
.kai-dropzone {
  border: 2px dashed color-mix(in srgb, var(--line-strong) 88%, transparent);
  border-radius: 16px;
  background: #fafafa;
  padding: 48px 24px;
  text-align: center;
  cursor: pointer;
  transition:
    background 0.2s ease,
    border-color 0.2s ease;
}
.kai-dropzone:hover,
.kai-dropzone:focus-visible {
  background: color-mix(in srgb, var(--text) 2.5%, #fafafa);
}
.kai-dropzone.dragging {
  border-color: var(--primary);
  background: var(--surface-muted);
}
.kai-drop-icon {
  width: 52px;
  height: 52px;
  margin: 0 auto 16px;
  border-radius: 999px;
  background: var(--bg);
  border: 1px solid rgba(15, 23, 42, 0.08);
  box-shadow: 0 1px 2px rgba(15, 23, 42, 0.05);
  display: grid;
  place-items: center;
  font-weight: 700;
  font-size: 18px;
  color: var(--muted);
  transition: transform 0.22s ease, color 0.2s ease, border-color 0.2s ease;
}
.kai-dropzone:hover .kai-drop-icon,
.kai-dropzone:focus-visible .kai-drop-icon {
  transform: scale(1.05);
  color: var(--text);
}
.kai-drop-title {
  margin: 0;
  font-size: 14px;
  font-weight: 600;
  color: var(--text);
}
.kai-drop-meta {
  margin: 8px 0 0;
  font-size: 10px;
  letter-spacing: 0.1em;
  text-transform: uppercase;
  color: var(--muted);
}
.kai-file-cards {
  list-style: none;
  padding: 0;
  margin: 14px 0 0;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.kai-source-toolbar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px 10px;
  margin-top: 12px;
  padding: 8px 10px;
  border-radius: 10px;
  background: var(--surface-subtle);
  border: 1px solid var(--line);
}
.kai-source-toolbar-meta {
  font-size: 11px;
  font-weight: 600;
  color: var(--text-subtle);
  flex: 1 1 140px;
  min-width: 0;
}
.kai-source-toolbar-btn {
  border-radius: 8px;
  border: 1px solid var(--line);
  background: var(--bg);
  font-size: 11px;
  font-weight: 600;
  padding: 5px 10px;
  cursor: pointer;
  color: var(--text);
}
.kai-source-toolbar-btn:hover:not(:disabled) {
  border-color: var(--primary);
  color: var(--primary);
}
.kai-source-toolbar-btn:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}
.kai-source-toolbar-btn.danger {
  border-color: color-mix(in srgb, var(--danger) 45%, var(--line));
  background: color-mix(in srgb, var(--danger) 7%, transparent);
  color: var(--danger);
}
.kai-file-check {
  display: flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
  cursor: pointer;
}
.kai-file-check input {
  width: 16px;
  height: 16px;
  accent-color: var(--primary);
  cursor: pointer;
}
.kai-extract-hint {
  margin-top: 8px;
}
.kai-excel-details {
  margin-top: 18px;
  border-radius: 12px;
  border: 1px dashed color-mix(in srgb, var(--line) 90%, transparent);
  padding: 0 12px 12px;
  background: color-mix(in srgb, var(--surface-subtle) 40%, transparent);
}
.kai-excel-details-summary {
  cursor: pointer;
  font-size: 12px;
  font-weight: 600;
  color: var(--muted);
  padding: 12px 4px 10px;
  list-style: none;
}
.kai-excel-details-summary::-webkit-details-marker {
  display: none;
}
.kai-sidebar-rag-chunk-details {
  margin-top: 16px;
}
.kai-sidebar-rag-chunk-body {
  padding: 2px 0 4px;
}
.kai-sidebar-rag-chunk-intro {
  margin: 0 0 14px;
  font-size: 11px;
  line-height: 1.45;
}
.kai-chunk-hints.kai-chunk-two-col.kai-chunk-sidebar {
  grid-template-columns: 1fr;
  gap: 6px 0;
}
.kai-file-card {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 12px;
  border: 1px solid var(--line);
  border-radius: 14px;
  background: var(--bg);
  cursor: pointer;
  text-align: left;
}
.kai-file-card.active {
  border-color: var(--primary);
  box-shadow: 0 0 0 1px var(--primary);
}
.kai-file-card-icon {
  width: 32px;
  height: 32px;
  border-radius: 10px;
  background: var(--surface-subtle);
  border: 1px solid var(--line);
  display: grid;
  place-items: center;
  font-size: 12px;
  color: var(--muted);
}
.kai-file-card-text {
  flex: 1;
  min-width: 0;
}
.kai-file-card-name {
  margin: 0;
  font-size: 13px;
  font-weight: 600;
  color: var(--text);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.kai-file-card-sub {
  margin: 2px 0 0;
  font-size: 11px;
  color: var(--placeholder-mute);
}
.kai-file-more {
  border: none;
  background: transparent;
  color: var(--line-strong);
  cursor: pointer;
  padding: 4px;
  font-size: 16px;
  line-height: 1;
}
.kai-file-more:hover {
  color: var(--recording-dot);
}
.kai-file-card-actions {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-shrink: 0;
  margin-left: auto;
}
.kai-doc-action {
  font-size: 11px;
  font-weight: 600;
  padding: 4px 8px;
  border-radius: 8px;
  border: 1px solid var(--line);
  background: var(--surface-subtle);
  color: var(--text);
  text-decoration: none;
  white-space: nowrap;
}
.kai-doc-action:hover {
  border-color: var(--primary);
  color: var(--primary);
}
.kai-file-remove {
  flex-shrink: 0;
  width: 28px;
  height: 28px;
  border-radius: 8px;
  border: 1px solid var(--line);
  background: var(--surface-subtle);
  color: var(--danger);
  font-size: 13px;
  line-height: 1;
  cursor: pointer;
}
.kai-file-remove:hover {
  filter: brightness(0.97);
}
.kai-hint-muted {
  margin: 10px 0 0;
  font-size: 12px;
  color: var(--placeholder-mute);
}
.kai-hint-inline {
  margin: 6px 0 0;
}
.kai-code-inline {
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
  font-size: 11px;
  padding: 1px 6px;
  border-radius: 6px;
  background: var(--surface-subtle);
  border: 1px solid var(--line);
}
.kai-badge-sqlite {
  margin-left: 8px;
  display: inline-flex;
  align-items: center;
  font-size: 9px;
  font-weight: 800;
  letter-spacing: 0.04em;
  padding: 2px 6px;
  border-radius: 6px;
  background: color-mix(in srgb, var(--primary) 12%, transparent);
  color: var(--primary);
  vertical-align: middle;
}
.kai-excel-import-block {
  margin-top: 0;
  padding-top: 0;
  border-top: none;
}
.kai-excel-import-title {
  margin: 0 0 8px;
  font-size: 12px;
  font-weight: 700;
  letter-spacing: 0.04em;
  text-transform: uppercase;
  color: var(--muted);
}
.kai-excel-import-row {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 10px;
  margin-bottom: 10px;
}
.kai-excel-field {
  display: flex;
  flex-direction: column;
  gap: 6px;
  font-size: 10px;
  font-weight: 700;
  text-transform: uppercase;
  letter-spacing: 0.04em;
  color: var(--placeholder-mute);
}
.kai-excel-field input {
  height: 36px;
  border: 1px solid var(--line);
  border-radius: 10px;
  padding: 0 10px;
  font-size: 13px;
  font-weight: 500;
}
.kai-excel-btn {
  width: 100%;
  justify-content: center;
  margin-top: 4px;
}
.modal-advanced-toggle {
  display: block;
  margin: 4px 0 8px;
  padding: 0;
  font-size: 11px;
}
.modal-advanced-fields {
  margin-bottom: 4px;
  padding-bottom: 4px;
  border-bottom: 1px dashed var(--line);
}
.modal-select {
  height: 40px;
  border: 1px solid var(--line);
  border-radius: 11px;
  padding: 0 10px;
  font-weight: 500;
  font-size: 13px;
  background: var(--bg);
  color: var(--text);
}
.modal-field input[type='number'] {
  height: 40px;
  border: 1px solid var(--line);
  border-radius: 11px;
  padding: 0 12px;
  font-weight: 500;
  font-size: 13px;
  text-transform: none;
}
.kai-strategies-section {
  margin-bottom: 20px;
  padding-top: 20px;
  border-top: 1px solid var(--surface-muted);
}
.kai-strategies-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 10px;
  margin-bottom: 14px;
}
.kai-strategies-title {
  margin: 0;
  font-size: 14px;
  font-weight: 600;
  letter-spacing: -0.01em;
}
.kai-link-muted {
  border: none;
  background: none;
  font-size: 11px;
  font-weight: 600;
  color: var(--placeholder-mute);
  cursor: pointer;
  text-decoration: underline;
}
.kai-strategies-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 16px;
}
.kai-strategy-card {
  position: relative;
  padding: 16px;
  border-radius: 14px;
  border: 1px solid var(--line);
  background: var(--bg);
  cursor: pointer;
  transition:
    opacity 0.18s ease,
    border-color 0.18s ease;
  box-shadow: 0 1px 2px rgba(15, 23, 42, 0.04);
}
.kai-strategy-card.dim {
  opacity: 0.6;
}
.kai-strategy-card.active {
  opacity: 1;
  border: 2px solid var(--primary);
}
.kai-str-badge {
  position: absolute;
  top: 10px;
  right: 10px;
  font-size: 14px;
  color: var(--text);
}
.kai-str-icon {
  font-size: 16px;
  margin-bottom: 8px;
  color: var(--muted);
}
.kai-strategy-card.active .kai-str-icon {
  color: var(--text);
}
.kai-str-icon.mono {
  font-family: ui-monospace, monospace;
  font-size: 12px;
  width: 28px;
  height: 28px;
  display: grid;
  place-items: center;
  border-radius: 8px;
  background: var(--surface-muted);
}
.kai-strategy-card h4 {
  margin: 0 0 6px;
  font-size: 13px;
  font-weight: 600;
  color: var(--text);
}
.kai-strategy-card p {
  margin: 0;
  font-size: 11px;
  line-height: 1.45;
  color: var(--muted);
}
.kai-advanced-block {
  margin-bottom: 18px;
  padding: 12px;
  border-radius: 12px;
  background: var(--accent);
  border: 1px dashed var(--line-strong);
}
.kai-textarea-readonly {
  width: 100%;
  min-height: 64px;
  border: 1px solid var(--line);
  border-radius: 12px;
  padding: 8px 10px;
  font-size: 11px;
  resize: vertical;
  background: var(--bg);
  color: var(--text-subtle);
  margin-bottom: 12px;
}
.kai-actions-stack {
  margin-top: 8px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.btn-kai-full {
  width: 100%;
  padding: 16px 18px;
  border-radius: 12px;
  border: 1px solid var(--line);
  background: var(--bg);
  font-size: 13px;
  font-weight: 600;
  cursor: pointer;
  color: var(--text);
}
.btn-kai-full.black {
  background: var(--text);
  color: var(--on-primary);
  border-color: var(--text);
  box-shadow: 0 4px 14px rgba(15, 23, 42, 0.12);
}
.btn-kai-full:hover:not(:disabled) {
  filter: brightness(0.98);
}
.btn-kai-full:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}
.kai-workspace-kg-block {
  display: flex;
  flex-direction: column;
  gap: 10px;
  margin-bottom: 18px;
}

.kai-status-mini {
  margin: 0;
  font-size: 11px;
  color: var(--muted);
}
.kai-status-mini.error {
  color: var(--danger);
}
.kai-status-mini.ok {
  color: var(--ok-text);
}

.kai-cross-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 10px;
}

.btn-cross {
  flex: 1 1 auto;
  min-width: 0;
  border-radius: 10px;
  border: 1px solid var(--line);
  background: var(--bg);
  color: var(--text);
  font-size: 11px;
  font-weight: 600;
  padding: 8px 10px;
  cursor: pointer;
}

.btn-cross:hover {
  border-color: var(--primary);
  color: var(--primary);
}

.btn-cross.ghost {
  background: transparent;
}

.kai-assistant.assistant-pane {
  border-left: 1px solid var(--line);
  background: var(--surface-subtle);
  display: flex;
  flex-direction: column;
  min-height: 0;
  min-width: 0;
  overflow: hidden;
}
.kai-asst-head {
  flex-shrink: 0;
  height: 56px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 20px;
  background: var(--bg);
  border-bottom: 1px solid var(--line);
  font-weight: 600;
  font-size: 14px;
  color: var(--text);
}
.kai-asst-brand {
  display: inline-flex;
  align-items: center;
  gap: 8px;
}
.kai-asst-dot {
  width: 20px;
  height: 20px;
  border-radius: 999px;
  background: var(--primary);
  display: inline-flex;
  align-items: center;
  justify-content: center;
}
.kai-asst-dot-inner {
  width: 8px;
  height: 8px;
  background: var(--on-primary);
  border-radius: 1px;
}
.kai-asst-badge {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  font-size: 9px;
  font-weight: 800;
  letter-spacing: 0.12em;
  text-transform: uppercase;
  color: var(--muted);
  background: var(--surface-muted);
  padding: 5px 10px;
  border-radius: 9px;
}
.kai-live-dot {
  width: 6px;
  height: 6px;
  border-radius: 99px;
  background: var(--ok-live);
}
.kai-messages {
  flex: 1;
  display: flex;
  flex-direction: column;
  gap: 12px;
  padding: 14px 16px;
  min-height: 0;
  min-width: 0;
  overflow: auto;
}
.kai-msg-wrap {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
  width: 100%;
}
.kai-msg-wrap .bubble {
  box-sizing: border-box;
  max-width: min(100%, 28rem);
  width: fit-content;
  overflow-wrap: anywhere;
  word-break: break-word;
  font-size: 12px;
  line-height: 1.45;
  border-radius: 16px;
  padding: 11px 12px;
}
.kai-msg-wrap .bubble.user {
  align-self: flex-end;
  margin-left: auto;
  background: var(--primary);
  color: var(--on-primary);
  border-top-right-radius: 5px;
  box-shadow: 0 2px 6px rgba(15, 23, 42, 0.08);
}
.kai-msg-wrap .bubble.ai {
  align-self: flex-start;
  margin-right: auto;
  background: var(--bg);
  border: 1px solid var(--line);
  border-top-left-radius: 5px;
  box-shadow: 0 1px 2px rgba(15, 23, 42, 0.04);
  font-size: 13px;
  line-height: 1.5;
}
.kai-msg-cap {
  font-size: 9px;
  font-weight: 800;
  letter-spacing: 0.08em;
  color: var(--line-strong);
  text-transform: uppercase;
}
.kai-msg-wrap.user {
  align-items: flex-end;
}
.kai-msg-wrap.user .kai-msg-cap {
  margin-right: 2px;
}
.kai-msg-wrap.ai {
  align-items: flex-start;
}
.kai-msg-wrap.ai .kai-msg-cap {
  margin-left: 2px;
}
.kai-synth {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-top: 8px;
  font-size: 9px;
  font-weight: 800;
  letter-spacing: 0.12em;
  text-transform: uppercase;
  color: var(--text);
}
.kai-synth-spinner {
  width: 16px;
  height: 16px;
  border-radius: 50%;
  border: 2px solid var(--line-strong);
  border-top-color: var(--primary);
  animation: maidx-spin 0.75s linear infinite;
}
.kai-progress-track {
  height: 5px;
  background: color-mix(in srgb, var(--text) 10%, transparent);
  border-radius: 999px;
  overflow: hidden;
  margin-top: 6px;
}
.kai-progress-bar.indeterminate {
  height: 100%;
  width: 40%;
  background: var(--primary);
  animation: kai-indet 1s ease-in-out infinite;
}
@keyframes kai-indet {
  0% {
    transform: translateX(-120%);
  }
  100% {
    transform: translateX(320%);
  }
}
.kai-asst-footer {
  flex-shrink: 0;
  padding: 14px;
  background: color-mix(in srgb, var(--bg) 92%, transparent);
  backdrop-filter: blur(12px);
  border-top: 1px solid color-mix(in srgb, var(--line) 80%, transparent);
}
.kai-chat-row {
  display: flex;
  gap: 10px;
  align-items: center;
  position: relative;
}
.kai-chat-field {
  flex: 1;
  border-radius: 12px;
  border: 1px solid var(--line);
  padding: 12px 14px;
  min-height: 44px;
  font-size: 13px;
  background: var(--bg);
}
.kai-chat-field:focus {
  outline: none;
  border-color: color-mix(in srgb, var(--text) 18%, var(--line));
}
.kai-chat-send {
  flex-shrink: 0;
  width: 34px;
  height: 34px;
  border: none;
  border-radius: 8px;
  background: var(--primary);
  color: var(--on-primary);
  cursor: pointer;
  font-size: 13px;
  line-height: 1;
  display: inline-flex;
  align-items: center;
  justify-content: center;
}
.kai-chat-send:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}
.kai-chat-disclaimer {
  margin: 8px 0 0;
  text-align: center;
  font-size: 9px;
  font-weight: 700;
  letter-spacing: 0.1em;
  text-transform: uppercase;
  color: var(--placeholder-mute);
}

.db-head .db-title {
  margin: 0;
  font-size: 22px;
  font-weight: 600;
  letter-spacing: -0.4px;
  line-height: 1.25;
}

.db-meta {
  margin: 4px 0 0;
  font-size: 11px;
  color: var(--muted);
  line-height: 1.35;
}

.sidebar-settings {
  border: 1px solid var(--line);
  border-radius: 12px;
  background: var(--bg);
}

.sidebar-settings > summary {
  cursor: pointer;
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 0.36px;
  text-transform: uppercase;
  color: var(--muted);
  padding: 10px 12px;
  list-style: none;
}

.sidebar-settings > summary::-webkit-details-marker {
  display: none;
}

.sidebar-settings-body {
  padding: 0 12px 12px;
  border-top: 1px solid var(--surface-muted);
}

.doc-panel-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-top: 4px;
}

.muted-count {
  font-size: 11px;
  font-weight: 600;
  color: var(--placeholder-mute);
  background: var(--surface-muted);
  border-radius: 999px;
  padding: 2px 8px;
}

.doc-empty {
  margin: 0;
}

.doc-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: grid;
  gap: 6px;
}

.doc-list li {
  cursor: pointer;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 10px 10px;
  border-radius: 10px;
  border: 1px solid var(--line);
  background: var(--bg);
  font-size: 12px;
}

.doc-list li:focus-visible {
  outline: 2px solid var(--text);
  outline-offset: 1px;
}

.doc-list li.active {
  border-color: var(--text);
  box-shadow: 0 0 0 1px var(--text);
}

.doc-name {
  flex: 1;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: var(--text);
}

.doc-badge {
  flex-shrink: 0;
  font-size: 9px;
  font-weight: 700;
  letter-spacing: 0.5px;
  padding: 3px 7px;
  border-radius: 6px;
  text-transform: uppercase;
}

.doc-badge.processing {
  background: var(--badge-warn-bg);
  color: var(--badge-warn-fg);
}

.doc-badge.completed {
  background: var(--badge-success-bg);
  color: var(--badge-success-fg);
}

.doc-badge.failed {
  background: var(--roro-code-bg);
  color: var(--roro-muted);
}

.doc-badge.staged {
  background: var(--line);
  color: var(--label-slate);
}

.upload-center {
  overflow: auto;
  padding: 20px 24px;
  min-height: 0;
  display: flex;
  flex-direction: column;
  gap: 16px;
  background: var(--kai-canvas, var(--accent));
}

.kai-session-bar {
  flex-shrink: 0;
  padding: 12px 14px;
  border-radius: 14px;
  border: 1px solid var(--line);
  background: color-mix(in srgb, var(--bg) 92%, var(--surface-muted));
}

.kai-session-bar-row {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-end;
  gap: 10px 12px;
  justify-content: space-between;
}

.kai-session-select-lbl {
  display: flex;
  flex-direction: column;
  gap: 6px;
  flex: 1 1 200px;
  min-width: min(280px, 100%);
}

.kai-session-select-cap {
  font-size: 10px;
  font-weight: 700;
  letter-spacing: 0.28px;
  text-transform: uppercase;
  color: var(--placeholder-mute);
}

.kai-session-select {
  font: inherit;
  font-size: 13px;
  padding: 8px 10px;
  border-radius: 10px;
  border: 1px solid var(--line);
  background: var(--bg);
  color: var(--text);
  width: 100%;
}

.kai-session-actions {
  display: inline-flex;
  flex-wrap: wrap;
  gap: 6px;
}

.btn-kai-session {
  border: 1px solid var(--line);
  background: var(--bg);
  color: var(--text);
  border-radius: 999px;
  padding: 7px 12px;
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
}

.btn-kai-session:hover:not(:disabled) {
  border-color: color-mix(in srgb, var(--primary) 40%, var(--line));
}

.btn-kai-session:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}

.btn-kai-session.ghost {
  background: transparent;
}

.btn-kai-session.danger {
  border-color: color-mix(in srgb, var(--danger, #b91c1c) 55%, var(--line));
  color: var(--danger, #b91c1c);
}

.kai-session-scope-hint {
  margin: 10px 0 0;
  font-size: 11px;
  line-height: 1.45;
  color: var(--muted);
}

.kai-sidebar-context {
  padding-bottom: 4px;
  margin-bottom: 6px;
  border-bottom: 1px solid color-mix(in srgb, var(--line) 70%, transparent);
}

/** Tab2 结构化数据编排：四步进度点 + 单行说明（与 Tab3 「仅同步写入」对齐） */
.kai-tab2-flow-rail {
  margin: 0 0 12px;
}

.kai-tab2-flow-rail-list {
  list-style: none;
  margin: 0 0 8px;
  padding: 0;
  display: flex;
  flex-wrap: wrap;
  align-items: stretch;
  gap: 6px;
}

.kai-tab2-flow-item {
  flex: 1 1 auto;
  min-width: 3.75rem;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 4px;
  padding: 6px 4px;
  border-radius: 10px;
  border: 1px solid color-mix(in srgb, var(--line) 85%, transparent);
  background: var(--surface-muted);
  font-size: 10px;
  font-weight: 600;
  letter-spacing: 0.03em;
  color: var(--muted);
}

.kai-tab2-flow-item[data-flow-state='past'] .kai-tab2-flow-disc {
  background: color-mix(in srgb, var(--primary, #6366f1) 72%, var(--muted));
}

.kai-tab2-flow-item[data-flow-state='here'] {
  border-color: color-mix(in srgb, var(--primary, #6366f1) 45%, var(--line));
  color: var(--text);
}

.kai-tab2-flow-item[data-flow-state='here'] .kai-tab2-flow-disc {
  box-shadow: 0 0 0 3px color-mix(in srgb, var(--primary, #6366f1) 35%, transparent);
}

.kai-tab2-flow-disc {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--muted);
  opacity: 0.72;
}

.kai-tab2-flow-label {
  text-align: center;
  line-height: 1.2;
}

.kai-tab2-flow-banner {
  margin: 0;
  padding: 8px 10px;
  border-radius: 10px;
  font-size: 11px;
  line-height: 1.48;
  color: var(--text-subtle, var(--muted));
  background: color-mix(in srgb, var(--surface-muted) 92%, var(--bg));
  border-left: 3px solid color-mix(in srgb, var(--primary, #6366f1) 55%, transparent);
}

.kai-tab2-sync-hint {
  margin-top: 4px !important;
  font-size: 11px !important;
}

.kai-context-h2 {
  margin: 0 0 6px;
  font-size: clamp(1.05rem, 2.2vw, 1.2rem);
  font-weight: 600;
  color: var(--text);
}

.kai-context-dbline {
  margin: 0 0 8px;
  font-size: 13px;
  color: var(--muted);
}

.kai-context-namelbl {
  display: flex;
  flex-direction: column;
  gap: 4px;
  margin-bottom: 8px;
}

.kai-context-mini {
  font-size: 11px;
  color: var(--placeholder-mute);
}

.kai-input-wrap-tight {
  margin-top: 0;
}

.kai-context-tech {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin: 10px 0 12px;
}

.kai-context-chip {
  display: inline-flex;
  align-items: baseline;
  font-size: 11px;
  line-height: 1.35;
  padding: 5px 8px;
  border-radius: 8px;
  background: var(--surface-muted);
  color: var(--muted);
}

.kai-context-chip.mono {
  font-family: ui-monospace, monospace;
}

.kai-context-chip.muted {
  opacity: 0.92;
}

.kai-context-one {
  margin: 8px 0 4px;
  font-size: 11px;
  line-height: 1.4;
}

.kai-context-one.muted {
  color: var(--placeholder-mute);
}

.kai-field-group-tight-top {
  padding-top: 4px;
}

.kai-rag-modes {
  flex-shrink: 0;
  padding: 14px 16px;
  border: 1px solid var(--line);
  border-radius: 14px;
  background: var(--bg);
  box-shadow: 0 1px 2px rgba(15, 23, 42, 0.04);
}

.kai-rag-modes-head {
  margin-bottom: 12px;
}

.kai-rag-title {
  margin: 0;
  font-size: 15px;
  font-weight: 600;
  letter-spacing: -0.02em;
  color: var(--text);
}

.kai-rag-sub {
  margin: 6px 0 0;
  font-size: 11px;
  line-height: 1.45;
  color: var(--muted);
}

.kai-rag-subsection-title {
  margin: 16px 0 8px;
  font-size: 12px;
  font-weight: 600;
  color: var(--text);
}

.kai-chunk-hints.kai-chunk-two-col {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 8px 12px;
  align-items: end;
  margin-top: 8px;
}

.kai-num-input {
  width: 100%;
  box-sizing: border-box;
  border: 1px solid var(--line);
  border-radius: 10px;
  padding: 10px 12px;
  font-size: 12px;
  background: var(--surface-subtle);
  color: var(--text);
}

.kai-num-input:focus {
  outline: none;
  border-color: color-mix(in srgb, var(--primary) 45%, var(--line));
}

.kai-workmode-select-label {
  margin-bottom: 6px;
}

.kai-workmode-select {
  width: 100%;
  box-sizing: border-box;
  margin-bottom: 10px;
  border: 1px solid var(--line);
  border-radius: 10px;
  padding: 10px 12px;
  font-size: 12px;
  font-weight: 600;
  background: var(--surface-subtle);
  color: var(--text);
  cursor: pointer;
}

.kai-workmode-select:focus {
  outline: none;
  border-color: color-mix(in srgb, var(--primary) 45%, var(--line));
  box-shadow: 0 0 0 1px color-mix(in srgb, var(--primary) 20%, transparent);
}

.kai-workmode-seg {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-bottom: 10px;
}

.kai-wm-btn {
  flex: 1 1 auto;
  min-width: 0;
  border: 1px solid var(--line);
  border-radius: 10px;
  padding: 9px 12px;
  font-size: 12px;
  font-weight: 600;
  background: var(--surface-subtle);
  color: var(--muted);
  cursor: pointer;
  transition:
    border-color 0.15s ease,
    background 0.15s ease,
    color 0.15s ease;
}

.kai-wm-btn:hover {
  border-color: color-mix(in srgb, var(--primary) 35%, var(--line));
  color: var(--text);
}

.kai-wm-btn.active {
  border-color: var(--primary);
  background: color-mix(in srgb, var(--primary) 10%, var(--bg));
  color: var(--text);
  box-shadow: 0 0 0 1px color-mix(in srgb, var(--primary) 25%, transparent);
}

.kai-rag-hint {
  margin: 0 0 12px;
  font-size: 11px;
  line-height: 1.45;
  color: var(--placeholder-mute);
}

.kai-rag-textarea {
  width: 100%;
  box-sizing: border-box;
  border: 1px solid var(--line);
  border-radius: 12px;
  padding: 10px 12px;
  font-size: 13px;
  line-height: 1.45;
  resize: vertical;
  min-height: 72px;
  background: var(--surface-subtle);
  color: var(--text);
}

.kai-rag-textarea.mono {
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
  font-size: 12px;
}

.kai-rag-textarea:focus {
  outline: none;
  border-color: color-mix(in srgb, var(--text) 18%, var(--line));
}

.kai-rag-actions {
  margin-top: 10px;
}

.kai-rag-model {
  margin: 8px 0 0;
  font-size: 10px;
  color: var(--placeholder-mute);
}

.kai-rag-thread {
  margin-top: 14px;
  display: flex;
  flex-direction: column;
  gap: 16px;
  max-height: min(70vh, 720px);
  overflow: auto;
  padding-right: 4px;
}

.kai-rag-turn-block {
  padding-bottom: 12px;
  border-bottom: 1px dashed var(--line);
}

.kai-rag-turn-block:last-child {
  border-bottom: none;
  padding-bottom: 0;
}

.kai-rag-turn-meta {
  margin: 0 0 4px;
  font-size: 10px;
  color: var(--placeholder-mute);
}

.kai-rag-turn-chunks {
  font-weight: 600;
}

.kai-rag-turn-q {
  margin: 0 0 8px;
  font-size: 12px;
  font-weight: 600;
  color: var(--text);
  white-space: pre-wrap;
  word-break: break-word;
}

.kai-rag-result-wrap.inner {
  margin-top: 0;
  padding-top: 0;
  border-top: none;
}

.kai-rag-result-wrap {
  margin-top: 14px;
  padding-top: 12px;
  border-top: 1px dashed var(--line);
}

.kai-rag-result-title {
  margin: 0 0 8px;
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 0.06em;
  text-transform: uppercase;
  color: var(--muted);
}

.kai-rag-result-body {
  font-size: 13px;
  line-height: 1.55;
  white-space: pre-wrap;
  word-break: break-word;
  color: var(--text);
}

.kai-rag-cites {
  margin-top: 12px;
}

.kai-rag-cites-title {
  margin: 0 0 8px;
  font-size: 11px;
  font-weight: 700;
  color: var(--muted);
}

.kai-rag-cites-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 8px;
  max-height: 200px;
  overflow: auto;
}

.kai-rag-cite-row {
  padding: 8px 10px;
  border-radius: 10px;
  border: 1px solid var(--line);
  background: var(--surface-muted);
}

.kai-rag-cite-meta {
  font-size: 10px;
  font-weight: 700;
  color: var(--primary);
}

.kai-rag-cite-prev {
  margin: 4px 0 0;
  font-size: 11px;
  line-height: 1.4;
  color: var(--muted);
  display: -webkit-box;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 4;
  overflow: hidden;
}

.kai-sql-details {
  margin-top: 14px;
  padding-top: 12px;
  border-top: 1px dashed var(--line-strong);
}

.kai-sql-summary {
  cursor: pointer;
  font-size: 12px;
  font-weight: 600;
  color: var(--text);
}

.kai-sql-table-wrap {
  margin-top: 10px;
}

.kai-sql-meta {
  margin: 0 0 6px;
  font-size: 10px;
  color: var(--placeholder-mute);
}

.kai-sql-scroll {
  max-height: 220px;
  overflow: auto;
  border: 1px solid var(--line);
  border-radius: 10px;
  background: var(--bg);
}

.kai-sql-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 11px;
}

.kai-sql-table th,
.kai-sql-table td {
  border-bottom: 1px solid var(--line);
  padding: 6px 8px;
  text-align: left;
  vertical-align: top;
}

.kai-sql-table th {
  position: sticky;
  top: 0;
  background: var(--surface-subtle);
  font-weight: 600;
  z-index: 1;
}

.viewer-shell {
  flex: 1;
  min-height: 260px;
  border: 1px solid var(--line);
  border-radius: 14px;
  background: var(--bg);
  overflow: hidden;
}

.viewer-state {
  min-height: 280px;
  display: grid;
  place-content: center;
  justify-items: center;
  text-align: center;
  padding: 32px 24px;
  color: var(--text-subtle);
}

.viewer-shell :deep(.tri-pane) {
  min-height: 320px;
}

.kai-center-doc-preview {
  flex-shrink: 0;
  display: flex;
  flex-direction: column;
  gap: 0;
  border: 1px solid var(--line);
  border-radius: 14px;
  background: var(--bg);
  overflow: hidden;
  min-height: 0;
}

.kai-center-doc-preview-head {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  justify-content: space-between;
  gap: 8px 12px;
  padding: 10px 14px;
  border-bottom: 1px solid var(--line);
  background: color-mix(in srgb, var(--surface-muted) 88%, var(--bg));
}

.kai-center-doc-preview-title {
  margin: 0;
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 0.06em;
  text-transform: uppercase;
  color: var(--muted);
}

.kai-center-doc-preview-name {
  font-size: 11px;
  color: var(--placeholder-mute);
  max-width: 100%;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.kai-center-doc-preview-scroll {
  height: 240px;
  max-height: min(240px, 40vh);
  overflow: auto;
  background: var(--surface-muted);
  min-height: 0;
}

.kai-center-doc-preview-frame {
  width: 100%;
  height: 100%;
  min-height: 200px;
  border: 0;
  display: block;
}

.kai-center-doc-preview-empty {
  min-height: 180px;
  padding: 20px 16px;
  display: grid;
  place-content: center;
  text-align: center;
}

.kai-center-doc-preview-empty p {
  margin: 0;
  max-width: 360px;
  font-size: 12px;
  line-height: 1.5;
  color: var(--muted);
}

.state-icon.doc-ghost {
  font-size: 28px;
  opacity: 0.72;
}

.state-icon.spinner {
  width: 40px;
  height: 40px;
  border-radius: 50%;
  border: 3px solid var(--line);
  border-top-color: var(--text);
  animation: maidx-spin 0.85s linear infinite;
}

@keyframes maidx-spin {
  to {
    transform: rotate(360deg);
  }
}

.state-title {
  margin: 12px 0 6px;
  font-size: 15px;
  font-weight: 600;
  color: var(--text);
}

.state-hint {
  margin: 0;
  max-width: 360px;
  font-size: 12px;
  line-height: 1.45;
  color: var(--muted);
}

.center-raw {
  margin-top: 0;
}

.back {
  border: 0;
  background: transparent;
  color: var(--muted);
  font-weight: 500;
  margin-bottom: 0;
  cursor: pointer;
  text-align: left;
  padding: 0;
  font-size: 13px;
}

.back:hover {
  color: var(--text);
}
.field { margin-bottom: 18px; }
.field.tight { margin-bottom: 12px; }
.field label { display: block; margin-bottom: 8px; font-size: 11px; letter-spacing: .8px; text-transform: uppercase; color: var(--muted); font-weight: 600; }
.field input,.field textarea { width: 100%; border: 1px solid var(--line); border-radius: 12px; padding: 11px 12px; font-size: 13px; }
.field textarea { min-height: 72px; resize: vertical; }
.field textarea.schema-readonly {
  min-height: 54px;
  font-size: 11px;
  line-height: 1.35;
  color: var(--text-subtle);
  background: var(--accent);
}
.status-line.tight {
  margin: 6px 0 0;
}
.dropzone { border: 2px dashed var(--line-strong); border-radius: 16px; background: var(--surface-subtle); padding: 34px; text-align: center; cursor: pointer; }
.dropzone.compact { padding: 14px 10px; }
.dropzone.compact p { margin: 0; font-size: 12px; font-weight: 500; word-break: break-all; line-height: 1.35; }
.dropzone.compact small { margin-top: 4px; }
.dropzone p { margin: 0; font-size: 13px; font-weight: 500; }
.dropzone small { display: block; margin-top: 6px; color: var(--muted); font-size: 11px; text-transform: uppercase; letter-spacing: .7px; }
.hidden-file { display: none; }
.upload-btn { margin-top: 10px; }
.strategies { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }
.strategies.slim { gap: 6px; }
.strategies.slim .strategy { min-height: 0; min-height: 36px; padding: 8px 6px; font-size: 10px; text-align: center; border-radius: 8px; }
.strategy { border-radius: 12px; border: 1px solid var(--line); background: var(--bg); min-height: 70px; font-size: 13px; text-align: left; padding: 12px; }
.strategy.on { border: 2px solid var(--primary); }
.strategy.off { opacity: .6; }
.run { width: 100%; margin-top: 6px; }
.run.slim { padding: 8px 12px; font-size: 12px; margin-top: 8px; }
.upload-center .jobs-panel {
  margin-top: 0;
}

.jobs-panel {
  margin-top: 16px;
  padding: 12px 14px;
  border: 1px solid var(--line);
  border-radius: 12px;
  background: var(--surface-subtle);
}
.jobs-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 8px;
}
.jobs-title {
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 0.45px;
  text-transform: uppercase;
  color: var(--muted);
}
.btn-link {
  border: 0;
  background: transparent;
  color: var(--text);
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
  text-decoration: underline;
}
.btn-link:disabled {
  opacity: 0.45;
  cursor: not-allowed;
  text-decoration: none;
}
.status-line.subtle {
  margin: 0;
  color: var(--placeholder-mute);
  font-size: 11px;
}
.jobs-list {
  list-style: none;
  margin: 0;
  padding: 0;
  max-height: 200px;
  overflow: auto;
}
.job-row {
  cursor: pointer;
  display: grid;
  grid-template-columns: 84px 1fr 88px 128px;
  gap: 8px;
  align-items: center;
  font-size: 11px;
  padding: 6px 4px;
  border-bottom: 1px solid var(--line);
}
.job-row:focus-visible {
  outline: 2px solid var(--text);
  outline-offset: 1px;
}
.job-row.active {
  background: var(--surface-muted);
}
.hint-line {
  margin: 0 0 8px;
  font-size: 11px;
  line-height: 1.4;
}
.hint-line.subtle {
  color: var(--placeholder-mute);
}
.mono {
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, monospace;
  font-size: 10px;
}
.job-detail {
  margin-top: 12px;
  padding-top: 10px;
  border-top: 1px dashed var(--line-strong);
}
.job-detail-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.detail-grid {
  display: grid;
  grid-template-columns: 100px 1fr;
  gap: 6px 10px;
  margin: 8px 0 0;
  font-size: 11px;
}
.detail-grid dt {
  color: var(--muted);
  font-weight: 600;
  text-transform: uppercase;
  letter-spacing: 0.35px;
}
.detail-grid dd {
  margin: 0;
  word-break: break-all;
}
.job-json {
  margin: 8px 0 0;
  padding: 8px;
  border-radius: 8px;
  background: var(--text);
  color: var(--line);
  font-size: 10px;
  max-height: 160px;
  overflow: auto;
}
.job-json.muted {
  background: var(--surface-muted);
  color: var(--label-slate);
  border: 1px solid var(--line);
}
.error-tip.tight {
  margin: 8px 0 0;
}
.job-row:last-child {
  border-bottom: 0;
}
.job-row.running .job-status {
  color: var(--status-running);
  font-weight: 600;
}
.job-row.succeeded .job-status {
  color: var(--ok-text);
}
.job-row.failed .job-status {
  color: var(--danger);
}
.job-id {
  font-family: ui-monospace, monospace;
  color: var(--text-subtle);
}
.job-file {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.job-time {
  font-size: 10px;
  color: var(--placeholder-mute);
}
.extract-placeholder {
  margin: 16px 0;
  padding: 16px 14px;
  border: 1px dashed var(--line-strong);
  border-radius: 12px;
  background: var(--surface-subtle);
}
.extract-placeholder-title {
  margin: 0 0 6px;
  font-size: 13px;
  font-weight: 600;
  color: var(--label-slate);
}
.extract-placeholder-hint {
  margin: 0;
  font-size: 12px;
  line-height: 1.45;
  color: var(--muted);
}
.extract-placeholder-hint code {
  font-size: 11px;
  background: var(--line);
  padding: 1px 5px;
  border-radius: 4px;
}
.raw-extraction {
  margin-top: 14px;
  font-size: 12px;
}
.raw-extraction summary {
  cursor: pointer;
  color: var(--muted);
  margin-bottom: 6px;
}
.raw-extraction pre {
  margin: 0;
  max-height: 200px;
  overflow: auto;
  font-size: 10px;
  padding: 10px;
  background: var(--surface-muted);
  border-radius: 8px;
  border: 1px solid var(--line);
}
.error-tip { margin: 10px 0 0; font-size: 12px; color: var(--danger); }
pre { margin-top: 14px; background: var(--text); color: var(--line); border-radius: 12px; padding: 10px; font-size: 11px; max-height: 180px; overflow: auto; }
.black { background: var(--primary); border-color: var(--primary); color: var(--on-primary); border-radius: 999px; padding: 10px 18px; }

@media (max-width: 1080px) {
  .upload-page.kai-upload-page {
    grid-template-columns: 1fr;
    grid-template-rows: auto minmax(0, 1fr) minmax(220px, 36vh);
  }
  .kai-upload-column {
    border-right: none;
    border-bottom: 1px solid var(--line);
    max-height: min(520px, 52vh);
  }
  .kai-assistant.assistant-pane {
    border-left: 0;
    border-top: 1px solid var(--line);
    min-height: 220px;
  }
}
</style>
