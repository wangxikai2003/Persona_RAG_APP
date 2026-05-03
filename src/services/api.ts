import type {
  BackendError,
  DynamicSchemaField,
  DynamicSchemaResult,
  KnowledgeGraphSnapshot,
  KnowledgeRetrieveChunk,
  KnowledgeSimilarNeighbor,
  MaidxDatabase,
  MaidxDocumentRecord,
  MaidxExtractData,
  MaidxExtractJob,
  MaidxUploadData,
  ParseResultData,
  ParseStartData,
  RealtimeSessionCreateData,
  RealtimeSessionInfo,
  RoroEnvelope,
  RtcConfigHint,
} from '../types';
import { ApiContractError } from '../types';
import { pagePreviewBBox } from '../utils/pageBBox';
import { getApiSettings } from './apiSettings';

export const STRICT_BACKEND_CONTRACT =
  (import.meta.env.VITE_STRICT_BACKEND_CONTRACT ?? 'true') !== 'false';

/** 优先使用设置中「API Base URL」，否则 `VITE_API_BASE_URL`，不含末尾斜杠 */
export function getApiBaseUrl(): string {
  const override = getApiSettings().apiBaseUrl?.trim();
  if (override) {
    return override.replace(/\/$/, '');
  }
  const fromEnvRaw = import.meta.env.VITE_API_BASE_URL;
  const fromEnv =
    typeof fromEnvRaw === 'string' && fromEnvRaw.trim().length > 0 ? fromEnvRaw.trim() : '';
  if (fromEnv) {
    return fromEnv.replace(/\/$/, '');
  }
  /** Dev 且无配置时走同源 `/api`，由 vite.config.ts 转发到后端，避免出现 Safari「Load failed」式跨端口问题。 */
  if (import.meta.env.DEV) {
    return '';
  }
  return 'http://localhost:8000';
}

function isLikelyBrowserTransportFailure(err: unknown): boolean {
  if (!(err instanceof Error)) {
    return false;
  }
  const m = err.message.toLowerCase();
  return (
    m.includes('failed to fetch') ||
    m.includes('load failed') ||
    m.includes('networkerror') ||
    m.includes('network request failed')
  );
}

/**
 * 将 API Base URL 与服务端约定的绝对路径拼接。
 * 若 Base 末尾已含 `/api`（常见于误填 http://host:8000/api），同时 path 又以 `/api/` 开头，则去掉 Base 后缀里的这一段，避免出现 `/api/api/...` 导致 404。
 */
function backendAbsoluteUrl(path: string): string {
  const pathNorm = path.startsWith('/') ? path : `/${path}`;
  let base = getApiBaseUrl().trim();
  if (!base) {
    return pathNorm;
  }
  base = base.replace(/\/+$/, '');
  if (base.endsWith('/api') && (pathNorm === '/api' || pathNorm.startsWith('/api/'))) {
    base = base.slice(0, -'/api'.length);
  }
  if (!base) {
    return pathNorm;
  }
  return `${base}${pathNorm}`;
}

async function backendFetch(path: string, init?: RequestInit): Promise<Response> {
  const url = backendAbsoluteUrl(path);
  try {
    return await fetch(url, init);
  } catch (err) {
    if (isLikelyBrowserTransportFailure(err)) {
      throw new ApiContractError({
        code: 'NETWORK_UNAVAILABLE',
        message: `连接后端失败。当前 API Base 为「${getApiBaseUrl() || '（同源 · 已由 Vite 代理 /api）'}」。请确认：后端已监听 8000、未填错右上角 API Base URL、防火墙未拦截。（原始错误：${err instanceof Error ? err.message : String(err)}）`,
        detail: {
          attemptedUrl: url,
        },
      });
    }
    throw err instanceof Error ? err : new Error(String(err));
  }
}

async function readBackendJsonEnvelope(response: Response): Promise<unknown> {
  const txt = await response.text();
  if (!txt.trim()) {
    throw new ApiContractError({
      code: 'EMPTY_BACKEND_BODY',
      message: `后端返回空内容 (HTTP ${response.status})`,
      httpStatus: response.status,
    });
  }
  try {
    return JSON.parse(txt) as unknown;
  } catch {
    const snippet = txt.replace(/\s+/g, ' ').slice(0, 140);
    throw new ApiContractError({
      code: 'INVALID_RESPONSE_BODY',
      message: `无法解析后端 JSON (${response.status})。若为开发环境且无代理，请将 API Base URL 设为 http://127.0.0.1:8000 或清空以使用同源 /api，并确认访问的是未被 HTML 替代的接口。正文片段：${snippet}${txt.length > 140 ? '…' : ''}`,
      httpStatus: response.status,
    });
  }
}

function wsUrlFromHttpBase(httpBase: string, path: string): string {
  const normalizedPath = path.startsWith('/') ? path : `/${path}`;
  const trimmed = typeof httpBase === 'string' ? httpBase.trim() : '';
  /** 开发环境：`getApiBaseUrl()` 为空时走当前页面同源（由 Vite 代理 `/ws`） */
  if (!trimmed) {
    try {
      if (typeof globalThis !== 'undefined' && 'location' in globalThis) {
        const loc = (globalThis as unknown as Window).location;
        if (loc?.host) {
          const protocol = loc.protocol === 'https:' ? 'wss:' : 'ws:';
          return `${protocol}//${loc.host}${normalizedPath}`;
        }
      }
    } catch {
      /* ignore */
    }
    return `ws://127.0.0.1:8000${normalizedPath}`;
  }
  try {
    const api = new URL(trimmed);
    const protocol = api.protocol === 'https:' ? 'wss:' : 'ws:';
    return `${protocol}//${api.host}${normalizedPath}`;
  } catch {
    return `ws://127.0.0.1:8000${normalizedPath}`;
  }
}

/** 与当前 API Base 一致的 Realtime WS（env 中为完整 `ws(s)://` 时优先） */
export function getRealtimeWsUrl(): string {
  const env = import.meta.env.VITE_REALTIME_WS_URL as string | undefined;
  if (env?.startsWith('ws://') || env?.startsWith('wss://')) {
    return env;
  }
  if (env?.startsWith('/')) {
    return wsUrlFromHttpBase(getApiBaseUrl(), env);
  }
  return wsUrlFromHttpBase(getApiBaseUrl(), '/ws/realtime/audio');
}

/** 与当前 API Base 一致的 Knowledge WS */
export function getKnowledgeWsUrl(): string {
  const env = import.meta.env.VITE_KNOWLEDGE_WS_URL as string | undefined;
  if (env?.startsWith('ws://') || env?.startsWith('wss://')) {
    return env;
  }
  if (env?.startsWith('/')) {
    return wsUrlFromHttpBase(getApiBaseUrl(), env);
  }
  return wsUrlFromHttpBase(getApiBaseUrl(), '/ws/knowledge/updates');
}

function toAbsoluteWsUrl(url: string): string {
  if (url.startsWith('ws://') || url.startsWith('wss://')) {
    return url;
  }
  if (url.startsWith('/')) {
    return wsUrlFromHttpBase(getApiBaseUrl(), url);
  }
  return getRealtimeWsUrl();
}

function failOrFallback(error: unknown) {
  if (STRICT_BACKEND_CONTRACT) {
    throw error instanceof Error ? error : new Error(String(error));
  }
  const detail =
    error instanceof ApiContractError
      ? { code: error.code, message: error.message, requestId: error.requestId }
      : error instanceof Error
        ? { name: error.name, message: error.message }
        : { value: String(error) };
  console.warn('[Memosync API] STRICT_BACKEND_CONTRACT=false · mock/fallback path', detail);
}

async function throwApiError(response: Response): Promise<never> {
  try {
    const json = (await response.json()) as unknown;
    assertBackendEnvelope<unknown>(json);
    const err = json.error;
    if (err && typeof err === 'object' && typeof (err as BackendError).code === 'string') {
      throw new ApiContractError({
        code: (err as BackendError).code,
        message: (err as BackendError).message,
        requestId: json.request_id,
        detail: (err as BackendError).detail,
        httpStatus: response.status,
      });
    }
  } catch (e) {
    if (e instanceof ApiContractError) throw e;
  }
  throw new ApiContractError({
    code: `HTTP_${response.status}`,
    message: response.statusText || `Request failed with status ${response.status}`,
    httpStatus: response.status,
  });
}

function assertBackendEnvelope<T>(value: unknown): asserts value is RoroEnvelope<T> {
  if (!value || typeof value !== 'object') {
    throw new Error('INVALID_ENVELOPE: response is not object');
  }
  const maybe = value as Record<string, unknown>;
  if (typeof maybe.ok !== 'boolean') {
    throw new Error('INVALID_ENVELOPE: missing ok');
  }
  if (typeof maybe.request_id !== 'string') {
    throw new Error('INVALID_ENVELOPE: missing request_id');
  }
  if (typeof maybe.timestamp !== 'string') {
    throw new Error('INVALID_ENVELOPE: missing timestamp');
  }
  if (!('data' in maybe)) {
    throw new Error('INVALID_ENVELOPE: missing data');
  }
  if (!('error' in maybe)) {
    throw new Error('INVALID_ENVELOPE: missing error');
  }
  if (maybe.ok === true) {
    if (maybe.error != null) {
      throw new Error('INVALID_ENVELOPE: ok=true but error is not null');
    }
  } else {
    const err = maybe.error;
    if (err == null || typeof err !== 'object') {
      throw new Error('INVALID_ENVELOPE: ok=false requires error object');
    }
    const e = err as Record<string, unknown>;
    if (typeof e.code !== 'string' || typeof e.message !== 'string') {
      throw new Error('INVALID_ENVELOPE: error requires string code and message');
    }
  }
}

function ensureRoroSuccess<T>(env: RoroEnvelope<T>): void {
  if (!env.ok || env.error) {
    throw new ApiContractError({
      code: env.error?.code ?? 'UNKNOWN',
      message: env.error?.message ?? 'Backend returned unsuccessful envelope',
      requestId: env.request_id,
      detail: env.error?.detail,
    });
  }
}

async function requestBackendEnvelope<TReq, TRes>(
  path: string,
  payload: TReq,
  headers?: Record<string, string>,
  method: 'POST' | 'PUT' = 'POST',
): Promise<RoroEnvelope<TRes>> {
  const cfg = getApiSettings();
  const resolvedHeaders: Record<string, string> = {
    'Content-Type': 'application/json',
    ...(headers ?? {}),
  };
  if (cfg.deepinfraApiKey) {
    resolvedHeaders['X-DeepInfra-Api-Key'] = cfg.deepinfraApiKey;
  }
  if (cfg.llmBaseUrl?.trim()) {
    resolvedHeaders['X-Llm-Base-Url'] = cfg.llmBaseUrl.trim();
  }
  if (cfg.llmModelName?.trim()) {
    resolvedHeaders['X-Llm-Model'] = cfg.llmModelName.trim();
  }
  const response = await backendFetch(path, {
    method,
    headers: resolvedHeaders,
    body: JSON.stringify(payload),
  });
  if (!response.ok) {
    await throwApiError(response);
  }
  const json = await readBackendJsonEnvelope(response);
  assertBackendEnvelope<TRes>(json);
  ensureRoroSuccess(json);
  return json;
}

async function requestBackendMultipart<TRes>(
  path: string,
  formData: FormData,
  extraHeaders?: Record<string, string>,
): Promise<RoroEnvelope<TRes>> {
  const cfg = getApiSettings();
  const headers: Record<string, string> = {};
  if (cfg.embeddingBaseUrl?.trim()) {
    headers['X-Embedding-Base-Url'] = cfg.embeddingBaseUrl.trim();
  }
  if (cfg.embeddingModel?.trim()) {
    headers['X-Embedding-Model'] = cfg.embeddingModel.trim();
  }
  if (cfg.embeddingFallbackModel?.trim()) {
    headers['X-Embedding-Fallback-Model'] = cfg.embeddingFallbackModel.trim();
  }
  if (extraHeaders) {
    for (const [k, v] of Object.entries(extraHeaders)) {
      if (v != null && v !== '') headers[k] = v;
    }
  }
  if (cfg.deepinfraApiKey) {
    headers['X-DeepInfra-Api-Key'] = cfg.deepinfraApiKey;
  }
  if (cfg.llmBaseUrl?.trim()) {
    headers['X-Llm-Base-Url'] = cfg.llmBaseUrl.trim();
  }
  if (cfg.llmModelName?.trim()) {
    headers['X-Llm-Model'] = cfg.llmModelName.trim();
  }
  const response = await backendFetch(path, {
    method: 'POST',
    headers,
    body: formData,
  });
  if (!response.ok) {
    await throwApiError(response);
  }
  const json = await readBackendJsonEnvelope(response);
  assertBackendEnvelope<TRes>(json);
  ensureRoroSuccess(json);
  return json;
}

async function requestBackendGet<TRes>(path: string): Promise<RoroEnvelope<TRes>> {
  const cfg = getApiSettings();
  const headers: Record<string, string> = {};
  if (cfg.deepinfraApiKey) {
    headers['X-DeepInfra-Api-Key'] = cfg.deepinfraApiKey;
  }
  if (cfg.llmBaseUrl?.trim()) {
    headers['X-Llm-Base-Url'] = cfg.llmBaseUrl.trim();
  }
  if (cfg.llmModelName?.trim()) {
    headers['X-Llm-Model'] = cfg.llmModelName.trim();
  }
  const response = await backendFetch(path, { headers });
  if (!response.ok) {
    await throwApiError(response);
  }
  const json = await readBackendJsonEnvelope(response);
  assertBackendEnvelope<TRes>(json);
  ensureRoroSuccess(json);
  return json;
}

export type AssistChatMessage = {
  role: 'system' | 'user' | 'assistant';
  content: string;
};

/** Assistant chat (DeepInfra OpenAI-compatible); uses API settings headers or backend DEEPINFRA_API_KEY. */
export async function assistChat(
  messages: AssistChatMessage[],
): Promise<{ reply: string; model?: string }> {
  const response = await requestBackendEnvelope<
    { request_id: string; action: string; payload: { messages: AssistChatMessage[] } },
    { reply: string; model: string }
  >('/api/assist/chat', {
    request_id: crypto.randomUUID(),
    action: 'assist_chat',
    payload: { messages },
  });
  return { reply: response.data.reply, model: response.data.model };
}

/** 三类工作画像（与用户契约对齐，对应后端 `MAIDX_PRIMARY_MODES`） */
export type MaidxWorkMode = 'quick_query' | 'precise_query' | 'report';

/** 数据源检索侧重：`structured`=表格/SQL，`document`=纯向量段落，`hybrid`=混合（默认） */
export type MaidxRetrievalFocus = 'structured' | 'document' | 'hybrid';

/** 解析画像（后端 `parser_profile`，与结构化抽取 ParsingStrategy 字面量对齐） */
export type MaidxParserProfile =
  | 'deep_ocr'
  | 'excel_table'
  | 'pdf_contextual'
  | 'plain_text'
  | 'default';

const _LEGACY_TAIL_TO_FOCUS: Record<string, MaidxRetrievalFocus> = {
  sql: 'structured',
  vector: 'document',
  both: 'hybrid',
};

/** 会话里仍可能出现历史九合一或三模式别名；拆成 primary + retrieval_focus */
export function peelMaidxModeAndFocus(
  rawMode: unknown,
  rawFocus?: unknown,
): { mode: MaidxWorkMode; retrievalFocus: MaidxRetrievalFocus } {
  const m = String(rawMode ?? '')
    .trim()
    .toLowerCase()
    .replace(/-/g, '_');
  const combo = /^((?:quick_query|precise_query|report))_(sql|vector|both)$/.exec(m);
  if (combo?.[1] && combo[2]) {
    const inferred = _LEGACY_TAIL_TO_FOCUS[combo[2]] as MaidxRetrievalFocus;
    const hasRf =
      rawFocus !== undefined &&
      rawFocus !== null &&
      !(typeof rawFocus === 'string' && rawFocus.trim() === '');
    const rf = hasRf
      ? normalizeMaidxRetrievalFocusStored(rawFocus) ?? inferred
      : inferred;
    return { mode: combo[1] as MaidxWorkMode, retrievalFocus: rf };
  }

  const primaryAliases: Record<string, MaidxWorkMode> = {
    quick_query: 'quick_query',
    quick: 'quick_query',
    qq: 'quick_query',
    precise_query: 'precise_query',
    precise: 'precise_query',
    pq: 'precise_query',
    report: 'report',
  };
  const pm = primaryAliases[m] ?? (m === 'quick_query' || m === 'precise_query' || m === 'report' ? (m as MaidxWorkMode) : undefined);
  if (pm) {
    const rf = normalizeMaidxRetrievalFocusStored(rawFocus ?? 'hybrid') ?? 'hybrid';
    return { mode: pm, retrievalFocus: rf };
  }
  return { mode: 'quick_query', retrievalFocus: 'hybrid' };
}

/** Tab2「查询模式」三选一 */
export const MAIDX_WORK_MODE_OPTIONS: readonly {
  id: MaidxWorkMode;
  label: string;
  hint: string;
}[] = [
  {
    id: 'quick_query',
    label: '快速查询',
    hint: '短答；按需配合下方数据源侧重与 SQL 面板。',
  },
  {
    id: 'precise_query',
    label: '精准查询',
    hint: '多段推理；可附引用并使用仅 SELECT SQL 核验精确值。',
  },
  {
    id: 'report',
    label: '报告模式',
    hint: '结构化 Markdown；长文推导与归因。',
  },
];

/** 「解析与分块策略」数据源侧重 */
export const MAIDX_RETRIEVAL_FOCUS_OPTIONS: readonly {
  id: MaidxRetrievalFocus;
  label: string;
  hint: string;
}[] = [
  {
    id: 'structured',
    label: '结构化 / SQL 侧重',
    hint: '提示词偏表格与指标；仍可配合下方 SQLite 查询。',
  },
  {
    id: 'document',
    label: '文档 / 向量侧重',
    hint: '提示词偏向段落与原文明示内容。',
  },
  {
    id: 'hybrid',
    label: '混合（表 + 文档）',
    hint: '与历史 Web 默认行为一致。',
  },
];

export const MAIDX_PARSER_PROFILE_OPTIONS: readonly {
  id: MaidxParserProfile;
  label: string;
}[] = [
  { id: 'pdf_contextual', label: 'PDF 上下文分段' },
  { id: 'deep_ocr', label: '深度 OCR / 版面' },
  { id: 'excel_table', label: 'Excel 表结构' },
  { id: 'plain_text', label: '纯文本' },
  { id: 'default', label: '默认画像' },
];

export function maidxWorkModeLabel(mode: MaidxWorkMode): string {
  const row = MAIDX_WORK_MODE_OPTIONS.find((x) => x.id === mode);
  return row?.label ?? mode;
}

export function maidxRetrievalFocusLabel(focus: MaidxRetrievalFocus): string {
  const row = MAIDX_RETRIEVAL_FOCUS_OPTIONS.find((x) => x.id === focus);
  return row?.label ?? focus;
}

export function formatMaidxRagTurnSubtitle(
  rawModeOrTurn: MaidxWorkMode | string | { mode?: unknown; retrievalFocus?: unknown },
  rawFocusProp?: MaidxRetrievalFocus,
): string {
  const rawMode =
    typeof rawModeOrTurn === 'object' && rawModeOrTurn !== null && 'mode' in rawModeOrTurn
      ? (rawModeOrTurn as { mode?: unknown }).mode
      : rawModeOrTurn;
  const rfProp =
    typeof rawModeOrTurn === 'object' && rawModeOrTurn !== null && 'retrievalFocus' in rawModeOrTurn
      ? ((rawModeOrTurn as { retrievalFocus?: unknown }).retrievalFocus as MaidxRetrievalFocus | undefined)
      : rawFocusProp;
  const { mode, retrievalFocus } = peelMaidxModeAndFocus(rawMode, rfProp ?? 'hybrid');
  return `${maidxWorkModeLabel(mode)} · ${maidxRetrievalFocusLabel(retrievalFocus)}`;
}

/** sessionStorage 旧快照：`quick_query_both`、`quick_query`、别名等均可读 */
export function normalizeMaidxWorkModeStored(raw: unknown): MaidxWorkMode {
  return peelMaidxModeAndFocus(raw).mode;
}

export function normalizeMaidxRetrievalFocusStored(raw: unknown): MaidxRetrievalFocus | undefined {
  const key = String(raw ?? '')
    .trim()
    .toLowerCase()
    .replace(/-/g, '_');
  const map: Record<string, MaidxRetrievalFocus> = {
    structured: 'structured',
    sql: 'structured',
    table: 'structured',
    document: 'document',
    vector: 'document',
    doc: 'document',
    hybrid: 'hybrid',
    both: 'hybrid',
    mixed: 'hybrid',
  };
  return map[key];
}

export type MaidxRagCitation = {
  chunk_id: string;
  source_file: string;
  page?: unknown;
  relevance?: unknown;
  preview: string;
};

/** Tab2 中间栏：三档模式 + retrieval_focus（向量检索 + 主 LLM），作用域为当前 database_id。 */
export async function maidxRagQuery(params: {
  databaseId: string;
  mode: MaidxWorkMode;
  query: string;
  retrievalFocus?: MaidxRetrievalFocus;
  parserProfile?: MaidxParserProfile;
  chunkTargetSize?: number;
  chunkOverlap?: number;
}): Promise<{
  reply: string;
  model?: string;
  citations: MaidxRagCitation[];
  chunk_count: number;
  mode?: MaidxWorkMode;
  retrieval_focus?: MaidxRetrievalFocus;
  effective_top_k?: number;
  effective_snippet_cap?: number;
}> {
  const id = params.databaseId.trim();
  if (!id) {
    throw new Error('databaseId is required');
  }
  const pb: Record<string, unknown> = {
    database_id: id,
    mode: params.mode,
    query: params.query.trim(),
  };
  if (params.retrievalFocus != null) pb.retrieval_focus = params.retrievalFocus;
  if (params.parserProfile != null) pb.parser_profile = params.parserProfile;
  if (params.chunkTargetSize != null) pb.chunk_target_size = params.chunkTargetSize;
  if (params.chunkOverlap != null) pb.chunk_overlap = params.chunkOverlap;
  const response = await requestBackendEnvelope<
    {
      request_id: string;
      action: string;
      payload: Record<string, unknown>;
    },
    {
      mode: MaidxWorkMode;
      retrieval_focus: MaidxRetrievalFocus;
      reply: string;
      model: string;
      chunk_count: number;
      citations: MaidxRagCitation[];
      effective_top_k?: number;
      effective_snippet_cap?: number;
    }
  >('/api/maidx/rag-query', {
    request_id: crypto.randomUUID(),
    action: 'maidx_rag_query',
    payload: pb,
  });
  return {
    reply: response.data.reply,
    model: response.data.model,
    chunk_count: Number(response.data.chunk_count ?? 0),
    citations: response.data.citations ?? [],
    mode: response.data.mode,
    retrieval_focus: response.data.retrieval_focus,
    effective_top_k: response.data.effective_top_k,
    effective_snippet_cap: response.data.effective_snippet_cap,
  };
}

/** SQLite 直查：仅 SELECT，针对当前库（Excel 导入后的表可查）。 */
export async function maidxSqlSelect(params: {
  databaseId: string;
  sql: string;
}): Promise<{
  columns: string[];
  rows: unknown[][];
  row_count: number;
  truncated: boolean;
  preview_csv: string;
}> {
  const id = params.databaseId.trim();
  if (!id) {
    throw new Error('databaseId is required');
  }
  const response = await requestBackendEnvelope<
    {
      request_id: string;
      action: string;
      payload: { database_id: string; sql: string };
    },
    {
      columns: string[];
      rows: unknown[][];
      row_count: number;
      truncated: boolean;
      preview_csv: string;
    }
  >('/api/maidx/sql-select', {
    request_id: crypto.randomUUID(),
    action: 'maidx_sql_select',
    payload: { database_id: id, sql: params.sql.trim() },
  });
  return {
    columns: response.data.columns ?? [],
    rows: response.data.rows ?? [],
    row_count: Number(response.data.row_count ?? 0),
    truncated: Boolean(response.data.truncated),
    preview_csv: response.data.preview_csv ?? '',
  };
}

/** MAIDX SQLite：Kai `get_db_prompt` 布局节选（`# 数据库结构信息` · 列与样本）；Web 仅只读预览。 */
export async function fetchMaidxSqliteSchemaPrompt(params: {
  databaseId: string;
  maxChars?: number;
}): Promise<{
  prompt_excerpt: string;
  truncated: boolean;
  sqlite_ready: boolean;
  max_chars: number;
}> {
  const id = params.databaseId.trim();
  if (!id) {
    throw new Error('databaseId is required');
  }
  const qs = new URLSearchParams({ database_id: id });
  if (params.maxChars != null && Number.isFinite(params.maxChars)) {
    qs.set('max_chars', String(Math.floor(params.maxChars)));
  }
  const response = await requestBackendGet<{
    prompt_excerpt: string;
    truncated: boolean;
    sqlite_ready: boolean;
    max_chars: number;
  }>(`/api/maidx/sqlite-schema-prompt?${qs.toString()}`);
  const d = response.data;
  return {
    prompt_excerpt: d.prompt_excerpt ?? '',
    truncated: Boolean(d.truncated),
    sqlite_ready: Boolean(d.sqlite_ready),
    max_chars: Number(d.max_chars ?? 12000),
  };
}

/** Structured Data / Knowledge：从 Chroma（或内存回退）拉取与用户问题相似的抽取片段，供助手 RAG */
export async function retrieveKnowledgeChunks(
  query: string,
  topK = 8,
): Promise<{ chunks: KnowledgeRetrieveChunk[]; chunk_count: number }> {
  const response = await requestBackendEnvelope<
    { request_id: string; action: string; payload: { query: string; top_k: number } },
    {
      query: string;
      top_k: number;
      chunk_count: number;
      chunks: KnowledgeRetrieveChunk[];
    }
  >('/api/knowledge/retrieve', {
    request_id: crypto.randomUUID(),
    action: 'retrieve',
    payload: { query: query.trim(), top_k: topK },
  });
  return {
    chunks: response.data.chunks ?? [],
    chunk_count: Number(response.data.chunk_count ?? 0),
  };
}

/** 点击节点：按余弦相似度从向量库拉取最相近 chunk，并尽量映射到图谱节点 id */
export async function fetchKnowledgeSimilarNodes(
  nodeId: string,
  topK = 12,
): Promise<{
  center_node_id: string;
  neighbors: KnowledgeSimilarNeighbor[];
  top_k: number;
}> {
  const id = nodeId.trim();
  if (!id) {
    throw new ApiContractError({
      code: 'VALIDATION_ERROR',
      message: 'nodeId is empty',
    });
  }
  const response = await requestBackendEnvelope<
    { request_id: string; action: string; payload: { node_id: string; top_k: number } },
    { center_node_id: string; neighbors: KnowledgeSimilarNeighbor[]; top_k: number }
  >('/api/knowledge/similar', {
    request_id: crypto.randomUUID(),
    action: 'knowledge_similar_nodes',
    payload: { node_id: id, top_k: topK },
  });
  return {
    center_node_id: String(response.data.center_node_id ?? id),
    neighbors: response.data.neighbors ?? [],
    top_k: Number(response.data.top_k ?? topK),
  };
}

export async function createRealtimeSession(
  payload: RealtimeSessionCreateData,
): Promise<RealtimeSessionInfo> {
  try {
    const requestPayload = {
      request_id: crypto.randomUUID(),
      action: 'session_create',
      payload: {
        meeting_id: payload.meetingId,
        lang_hints: payload.langHints,
        diarization: payload.diarization,
        sample_rate: payload.sampleRate,
      },
    };
    type BackendSessionData = Omit<RealtimeSessionInfo, 'ws_url'> & {
      ws_url: string;
      /** 后端若误 camelCase（历史），仍可解析；对外只透出 rtc_config。 */
      rtcConfig?: RtcConfigHint;
    };
    const response = await requestBackendEnvelope<typeof requestPayload, BackendSessionData>(
      '/api/realtime/session/create',
      requestPayload,
    );
    const { rtc_config: snake, rtcConfig: camel, ...rest } = response.data;
    const rtc_config = snake ?? camel;
    return {
      session_id: rest.session_id,
      ws_url: toAbsoluteWsUrl(response.data.ws_url),
      ...(rtc_config ? { rtc_config } : {}),
    };
  } catch (err) {
    failOrFallback(err);
    return {
      session_id: 'mock-session',
      ws_url: getRealtimeWsUrl(),
      rtc_config: {
        codec: 'opus_webm',
        frame_ms: 200,
        sample_rate: 16000,
        channels: 1,
        mime_type: 'audio/webm;codecs=opus',
        transport: 'websocket',
        pcm16_notes:
          'Mock session: Browser sends WebM/Opus blobs; ASR adapts backend-side when strict=false.',
      },
    };
  }
}

type BackendDocumentRecord = {
  document_id: string;
  file_name: string;
  doc_kind?: string;
  sql_table_ref?: string | null;
  status: string;
  status_flow: string[];
  page_count: number;
  row_count: number;
  created_at: string;
  updated_at: string;
  byte_size?: number;
  mime_type?: string;
  storage_rel_path?: string | null;
};

type BackendDbRecord = {
  database_id: string;
  name: string;
  description: string;
  embedding_model: string;
  pdf_parse_mode?: string;
  chunk_size?: number;
  chunk_overlap?: number;
  sql_tables?: string[];
  document_count?: number;
  file_count?: number;
  updated_at: string;
  documents?: BackendDocumentRecord[];
  created_at?: string;
  last_extract_at?: string | null;
};

function mapBackendDocument(d: BackendDocumentRecord): MaidxDocumentRecord {
  const kindRaw = (d.doc_kind ?? 'file').trim().toLowerCase();
  const doc_kind = kindRaw === 'excel_sql' ? 'excel_sql' : 'file';
  return {
    document_id: d.document_id,
    file_name: d.file_name,
    doc_kind,
    sql_table_ref: d.sql_table_ref ?? undefined,
    status: d.status,
    status_flow: d.status_flow ?? [],
    page_count: d.page_count ?? 0,
    row_count: d.row_count ?? 0,
    created_at: d.created_at,
    updated_at: d.updated_at,
    byte_size: typeof d.byte_size === 'number' ? d.byte_size : 0,
    mime_type: d.mime_type,
    storage_rel_path: d.storage_rel_path ?? null,
  };
}

/** Structured Data · 预览/下载已落盘文档（`/api/db/document/file`） */
export function maidxDocumentFileHref(params: {
  databaseId: string;
  documentId?: string;
  fileName?: string;
  inline?: boolean;
}): string {
  const q = new URLSearchParams({ database_id: params.databaseId });
  if (params.documentId?.trim()) {
    q.set('document_id', params.documentId.trim());
  } else if (params.fileName?.trim()) {
    q.set('file_name', params.fileName.trim());
  }
  if (params.inline) q.set('inline', 'true');
  return `${backendAbsoluteUrl('/api/db/document/file')}?${q.toString()}`;
}

function mapBackendDbToMaidxDatabase(record: BackendDbRecord): MaidxDatabase {
  const cs =
    typeof record.chunk_size === 'number' && Number.isFinite(record.chunk_size)
      ? record.chunk_size
      : undefined;
  const co =
    typeof record.chunk_overlap === 'number' && Number.isFinite(record.chunk_overlap)
      ? record.chunk_overlap
      : undefined;
  return {
    id: record.database_id,
    name: record.name,
    description: record.description,
    embedding_model: record.embedding_model,
    pdf_parse_mode: typeof record.pdf_parse_mode === 'string' ? record.pdf_parse_mode : undefined,
    chunk_size: cs,
    chunk_overlap: co,
    sql_tables: Array.isArray(record.sql_tables) ? [...record.sql_tables] : undefined,
    file_count: record.document_count ?? record.file_count ?? 0,
    updated_at: record.updated_at,
    documents: (record.documents ?? []).map(mapBackendDocument),
    created_at: record.created_at,
    last_extract_at: record.last_extract_at ?? undefined,
  };
}

export async function listMaidxDatabases(): Promise<MaidxDatabase[]> {
  try {
    const response = await requestBackendGet<{ databases: BackendDbRecord[] }>('/api/db/list');
    return (response.data.databases ?? []).map((item) => mapBackendDbToMaidxDatabase(item));
  } catch (error) {
    failOrFallback(error);
    return [];
  }
}

/** 提取任务列表；传入 `databaseId` 时仅返回该库的抽取任务（库间隔离） */
export async function listMaidxExtractJobs(databaseId?: string): Promise<MaidxExtractJob[]> {
  try {
    const qs = new URLSearchParams();
    if (databaseId?.trim()) qs.set('database_id', databaseId.trim());
    const suffix = qs.toString() ? `?${qs.toString()}` : '';
    const response = await requestBackendGet<{ jobs: MaidxExtractJob[] }>(`/api/maidx/jobs${suffix}`);
    return response.data.jobs ?? [];
  } catch (error) {
    failOrFallback(error);
    return [];
  }
}

export async function getMaidxExtractJob(
  jobId: string,
  databaseId?: string,
): Promise<MaidxExtractJob | null> {
  try {
    const qs = new URLSearchParams();
    if (databaseId?.trim()) qs.set('database_id', databaseId.trim());
    const suffix = qs.toString() ? `?${qs.toString()}` : '';
    const response = await requestBackendGet<{ job: MaidxExtractJob }>(
      `/api/maidx/jobs/${encodeURIComponent(jobId)}${suffix}`,
    );
    return response.data.job ?? null;
  } catch (error) {
    failOrFallback(error);
    return null;
  }
}

export async function createMaidxDatabase(payload: {
  name: string;
  description: string;
  embeddingModel: string;
  pdfParseMode?: string;
  chunkSize?: number;
  chunkOverlap?: number;
}): Promise<MaidxDatabase> {
  const pl: Record<string, unknown> = {
    name: payload.name,
    description: payload.description,
    embedding_model: payload.embeddingModel,
  };
  if (payload.pdfParseMode?.trim()) pl.pdf_parse_mode = payload.pdfParseMode.trim();
  if (typeof payload.chunkSize === 'number' && Number.isFinite(payload.chunkSize)) {
    pl.chunk_size = payload.chunkSize;
  }
  if (typeof payload.chunkOverlap === 'number' && Number.isFinite(payload.chunkOverlap)) {
    pl.chunk_overlap = payload.chunkOverlap;
  }
  const requestPayload = {
    request_id: crypto.randomUUID(),
    action: 'db_create',
    payload: pl,
  };
  const response = await requestBackendEnvelope<typeof requestPayload, { database: BackendDbRecord }>(
    '/api/db/create',
    requestPayload,
  );
  return mapBackendDbToMaidxDatabase(response.data.database);
}

export async function uploadDatabaseFile(payload: {
  databaseId: string;
  file: File;
  schemaFields: DynamicSchemaField[];
}): Promise<MaidxUploadData> {
  void payload.schemaFields;
  const formData = new FormData();
  formData.set('database_id', payload.databaseId.trim());
  formData.set('file', payload.file, payload.file.name);
  const response = await requestBackendMultipart<{
    database_id: string;
    document: BackendDocumentRecord;
    database_document_count: number;
    database_updated_at: string;
  }>('/api/db/document/upload', formData);
  return {
    file_name: payload.file.name,
    database: mapBackendDbToMaidxDatabase({
      database_id: response.data.database_id,
      name: '',
      description: '',
      embedding_model: getApiSettings().embeddingModel,
      document_count: response.data.database_document_count,
      updated_at: response.data.database_updated_at,
      documents: [response.data.document],
    }),
  };
}

/** Tab1 导出的 UTF-8 文本作为 `.txt` 登记到数据库（multipart 与同上传 PDF 一致） */
export async function uploadDatabasePlainText(payload: {
  databaseId: string;
  fileName: string;
  text: string;
}): Promise<MaidxUploadData> {
  const safeName =
    payload.fileName.trim().replace(/[^\w.\-()+]+/g, '_').slice(0, 180) || 'tab1-export.txt';
  const nameExt = /\.(txt|md)$/i.test(safeName) ? safeName : `${safeName}.txt`;
  const blob = new Blob([payload.text], { type: 'text/plain;charset=utf-8' });
  const file = new File([blob], nameExt, { type: 'text/plain' });
  return uploadDatabaseFile({
    databaseId: payload.databaseId,
    file,
    schemaFields: [],
  });
}

export async function getMaidxDatabaseDetail(databaseId: string): Promise<MaidxDatabase> {
  const response = await requestBackendGet<{ database: BackendDbRecord }>(
    `/api/db/detail?database_id=${encodeURIComponent(databaseId)}`,
  );
  return mapBackendDbToMaidxDatabase(response.data.database);
}

export async function updateMaidxDatabase(payload: {
  databaseId: string;
  name?: string;
  description?: string;
  embeddingModel?: string;
  pdfParseMode?: string | null;
  chunkSize?: number | null;
  chunkOverlap?: number | null;
}): Promise<MaidxDatabase> {
  const body: Record<string, unknown> = {
    database_id: payload.databaseId,
  };
  if (payload.name !== undefined) body.name = payload.name;
  if (payload.description !== undefined) body.description = payload.description;
  if (payload.embeddingModel !== undefined) body.embedding_model = payload.embeddingModel;
  if (payload.pdfParseMode !== undefined) {
    body.pdf_parse_mode = payload.pdfParseMode === null ? '' : String(payload.pdfParseMode).trim();
  }
  if (payload.chunkSize !== undefined && payload.chunkSize !== null) {
    body.chunk_size = payload.chunkSize;
  }
  if (payload.chunkOverlap !== undefined && payload.chunkOverlap !== null) {
    body.chunk_overlap = payload.chunkOverlap;
  }
  const requestPayload = {
    request_id: crypto.randomUUID(),
    action: 'db_update',
    payload: body,
  };
  const response = await requestBackendEnvelope<typeof requestPayload, { database: BackendDbRecord }>(
    '/api/db/update',
    requestPayload,
  );
  return mapBackendDbToMaidxDatabase(response.data.database);
}

/** Excel/CSV → 库级 SQLite（`POST /api/db/excel/import`） */
export async function importMaidxExcel(payload: {
  databaseId: string;
  file: File;
  sheetName?: string;
  tableName?: string;
}): Promise<MaidxDatabase> {
  const formData = new FormData();
  formData.set('database_id', payload.databaseId.trim());
  formData.set('file', payload.file, payload.file.name);
  formData.set('sheet_name', (payload.sheetName ?? '').trim());
  formData.set('table_name', (payload.tableName ?? '').trim());
  const response = await requestBackendMultipart<{
    database: BackendDbRecord;
    table_name: string;
    row_count: number;
  }>('/api/db/excel/import', formData);
  return mapBackendDbToMaidxDatabase(response.data.database);
}

export async function deleteMaidxDatabase(databaseId: string): Promise<{ database_id: string; removed_documents: number }> {
  const requestPayload = {
    request_id: crypto.randomUUID(),
    action: 'db_delete',
    payload: { database_id: databaseId },
  };
  try {
    const response = await requestBackendEnvelope<
      typeof requestPayload,
      { database_id: string; removed_documents: number }
    >('/api/db/delete', requestPayload);
    return {
      database_id: response.data.database_id,
      removed_documents: response.data.removed_documents,
    };
  } catch (err) {
    if (err instanceof ApiContractError && err.httpStatus === 404) {
      const response = await requestBackendEnvelope<
        typeof requestPayload,
        { database_id: string; removed_documents: number }
      >('/api/db/remove', requestPayload);
      return {
        database_id: response.data.database_id,
        removed_documents: response.data.removed_documents,
      };
    }
    throw err;
  }
}

export async function removeMaidxDocument(payload: {
  databaseId: string;
  documentId?: string;
  fileName?: string;
}): Promise<MaidxDatabase> {
  const body: Record<string, unknown> = {
    database_id: payload.databaseId,
  };
  if (payload.documentId?.trim()) body.document_id = payload.documentId.trim();
  if (payload.fileName?.trim()) body.file_name = payload.fileName.trim();
  const requestPayload = {
    request_id: crypto.randomUUID(),
    action: 'db_document_remove',
    payload: body,
  };
  const response = await requestBackendEnvelope<typeof requestPayload, { database: BackendDbRecord }>(
    '/api/db/document/remove',
    requestPayload,
  );
  return mapBackendDbToMaidxDatabase(response.data.database);
}

export async function buildDynamicSchema(
  fields: DynamicSchemaField[],
): Promise<DynamicSchemaResult> {
  if (!fields.length) {
    return {
      schemaId: `schema-${Date.now()}`,
      normalizedFields: [
        {
          name: 'extracted_text',
          type: 'string',
          description: 'fallback extracted content',
          required: false,
        },
      ],
    };
  }
  return {
    schemaId: `schema-${Date.now()}`,
    normalizedFields: fields,
  };
}

function normalizeExtractResult(data: MaidxExtractData): ParseResultData {
  const pages = (data.extracted_pages ?? []).map((p) => ({
    page: p.page ?? p.page_number ?? 1,
    textSnippet: p.content ?? '',
    bbox: pagePreviewBBox({
      bbox: p.bbox,
      metadata: p.metadata,
    }),
  }));
  const doclingBlocks = (data.docling_blocks ?? []).map((block, index) => {
    const bbox =
      Array.isArray(block.bbox) && block.bbox.length >= 4
        ? [
            Number(block.bbox[0]) || 0,
            Number(block.bbox[1]) || 0,
            Number(block.bbox[2]) || 0,
            Number(block.bbox[3]) || 0,
          ] as [number, number, number, number]
        : undefined;
    const meta =
      block.meta && typeof block.meta === 'object' && !Array.isArray(block.meta)
        ? (block.meta as Record<string, unknown>)
        : undefined;
    return {
      id: block.block_id || `docling-${index}`,
      page: block.page_number ?? 1,
      block_type: block.block_type,
      text: block.text ?? '',
      ...(bbox ? { bbox } : {}),
      ...(meta && Object.keys(meta).length ? { meta } : {}),
    };
  });
  const tableHeaders = data.headers ?? [];
  const tableRows = data.rows ?? [];
  return {
    status: 'done',
    pages,
    tableData: {
      headers: tableHeaders,
      rows: tableRows,
    },
    extractedRows: data.json ?? [],
    doclingBlocks,
    confidence: 0.91,
  };
}

function normalizeSchemaFields(payload: ParseStartData): DynamicSchemaField[] {
  if (payload.schemaFields?.length) {
    return payload.schemaFields;
  }
  return [
    {
      name: 'Management Fee',
      description: 'annual fee ratio',
      type: 'number',
      required: false,
    },
    {
      name: 'Fund Manager',
      description: 'manager name',
      type: 'string',
      required: true,
    },
  ];
}

export async function runExtract(payload: ParseStartData): Promise<ParseResultData> {
  try {
    const cfg = getApiSettings();
    const schemaFields = normalizeSchemaFields(payload);
    const requestHeaders: Record<string, string> = {};
    const resolvedEmbedModel = payload.parser.embedModel.trim() || cfg.embeddingModel;
    requestHeaders['X-Embedding-Model'] = resolvedEmbedModel;
    requestHeaders['X-Embedding-Base-Url'] = cfg.embeddingBaseUrl;
    if (cfg.embeddingFallbackModel?.trim()) {
      requestHeaders['X-Embedding-Fallback-Model'] = cfg.embeddingFallbackModel.trim();
    }
    if (payload.databaseId) {
      requestHeaders['X-Database-Id'] = payload.databaseId;
    }
    const response = await requestBackendEnvelope<
      {
        request_id: string;
        action: string;
        payload: {
          file_name: string;
          database_id?: string;
          schema: DynamicSchemaField[];
          options: {
            ocr_mode: string;
            include_docling_blocks: boolean;
            include_extracted_pages: boolean;
            chunk_size: number;
            chunk_overlap: number;
          };
        };
      },
      MaidxExtractData
    >('/api/maidx/extract', {
      request_id: crypto.randomUUID(),
      action: 'extract',
      payload: {
        file_name: payload.fileId,
        ...(payload.databaseId ? { database_id: payload.databaseId } : {}),
        schema: schemaFields,
        options: {
          ocr_mode:
            payload.ocrMode ?? (payload.parser.ocr ? 'auto' : 'simple'),
          include_docling_blocks: payload.parser.docling,
          include_extracted_pages: true,
          chunk_size: 1200,
          chunk_overlap: 120,
        },
      },
    }, requestHeaders);

    return normalizeExtractResult(response.data);
  } catch (error) {
    failOrFallback(error);
    return {
      status: 'failed',
      pages: [],
      tableData: { headers: [], rows: [] },
      extractedRows: [],
      confidence: 0,
    };
  }
}

export async function extractMaidxUpload(payload: {
  file: File;
  schema: DynamicSchemaField[];
  databaseId?: string;
  /** 覆盖设置中的 Embedding Model（与 `runExtract` 行为对齐） */
  embedModel?: string;
}): Promise<ParseResultData> {
  try {
    const requestId = crypto.randomUUID();
    const formData = new FormData();
    formData.set('request_id', requestId);
    formData.set('schema_json', JSON.stringify(payload.schema));
    formData.set('file', payload.file);
    const dbId = payload.databaseId?.trim();
    if (dbId) {
      formData.set('database_id', dbId);
    }

    const modelOverride = payload.embedModel?.trim();
    const extra =
      modelOverride && modelOverride.length > 0
        ? ({ 'X-Embedding-Model': modelOverride } as Record<string, string>)
        : undefined;

    const response = await requestBackendMultipart<MaidxExtractData>(
      '/api/maidx/extract/upload',
      formData,
      extra,
    );
    return normalizeExtractResult(response.data);
  } catch (error) {
    failOrFallback(error);
    return {
      status: 'failed',
      pages: [],
      tableData: { headers: [], rows: [] },
      extractedRows: [],
      doclingBlocks: [],
      confidence: 0,
    };
  }
}

/** 将 Tab2 指定数据库作为独立 RAG 工作区发布到知识图谱（父节点 + 登记文档子节点） */
export async function publishKnowledgeWorkspace(databaseId: string): Promise<KnowledgeGraphSnapshot> {
  const response = await requestBackendEnvelope<
    { request_id: string; action: string; payload: { database_id: string } },
    KnowledgeGraphRestPayload
  >('/api/knowledge/workspace/publish', {
    request_id: crypto.randomUUID(),
    action: 'knowledge_workspace_publish',
    payload: { database_id: databaseId.trim() },
  });
  const data = response.data;
  return {
    version: data.graph_version ?? 0,
    nodes: (data.nodes ?? []).map((n, index) => ({
      id: n.id,
      label: n.label,
      type:
        n.type === 'meeting' ||
        n.type === 'document' ||
        n.type === 'insight' ||
        n.type === 'entity' ||
        n.type === 'database'
          ? n.type
          : 'insight',
      x: typeof n.x === 'number' ? n.x : 20 + ((index * 17) % 60),
      y: typeof n.y === 'number' ? n.y : 20 + ((index * 23) % 60),
      ...(typeof n.z === 'number' ? { z: n.z } : {}),
      summary: n.summary ?? '',
      ...(n.metadata && typeof n.metadata === 'object' ? { metadata: n.metadata } : {}),
    })),
    links: (data.edges ?? [])
      .map((e) => ({
        source: e.source ?? e.from ?? '',
        target: e.target ?? e.to ?? '',
      }))
      .filter((e) => e.source && e.target),
  };
}

export async function deleteKnowledgeNode(nodeId: string): Promise<void> {
  const id = nodeId.trim();
  if (!id) {
    throw new ApiContractError({
      code: 'VALIDATION_ERROR',
      message: 'nodeId is empty',
    });
  }
  await requestBackendEnvelope<
    {
      request_id: string;
      action: string;
      payload: { node_id: string };
    },
    KnowledgeGraphRestPayload
  >('/api/knowledge/node/delete', {
    request_id: crypto.randomUUID(),
    action: 'knowledge_delete_node',
    payload: { node_id: id },
  });
}

export async function fetchKnowledgeSnapshot(graphId: string): Promise<KnowledgeGraphSnapshot> {
  try {
    void graphId;
    const response = await requestBackendGet<KnowledgeGraphRestPayload>(`/api/knowledge/graph`);
    const data = response.data;
    return {
      version: data.graph_version ?? 0,
      nodes: data.nodes.map((n, index) => ({
        id: n.id,
        label: n.label,
        type:
          n.type === 'meeting' ||
          n.type === 'document' ||
          n.type === 'insight' ||
          n.type === 'entity' ||
          n.type === 'database'
            ? n.type
            : 'insight',
        x: typeof n.x === 'number' ? n.x : 20 + ((index * 17) % 60),
        y: typeof n.y === 'number' ? n.y : 20 + ((index * 23) % 60),
        ...(typeof n.z === 'number' ? { z: n.z } : {}),
        summary: n.summary ?? '',
        ...(n.metadata && typeof n.metadata === 'object' ? { metadata: n.metadata } : {}),
      })),
      links: data.edges
        .map((e) => ({
          source: e.source ?? e.from ?? '',
          target: e.target ?? e.to ?? '',
        }))
        .filter((e) => e.source && e.target),
    };
  } catch (error) {
    failOrFallback(error);
    return {
      version: 1,
      nodes: [
        {
          id: 'm1',
          label: 'VC 面谈',
          type: 'meeting',
          x: 45,
          y: 52,
          summary: '记录到产品定价与渠道策略的关键争议点。',
        },
        {
          id: 'd1',
          label: 'MPF 年报',
          type: 'document',
          x: 30,
          y: 28,
          summary: '提取了管理费、风险评级与资产规模字段。',
        },
        {
          id: 'i1',
          label: '投资策略',
          type: 'insight',
          x: 66,
          y: 32,
          summary: '建议优先布局现金流稳定行业并降低换手率。',
        },
        {
          id: 'i2',
          label: '会后纪要',
          type: 'insight',
          x: 60,
          y: 72,
          summary: '策略师 Agent 已完成术语纠错和行动项整理。',
        },
      ],
      links: [
        { source: 'm1', target: 'i1' },
        { source: 'd1', target: 'i1' },
        { source: 'm1', target: 'i2' },
      ],
    };
  }
}

type KnowledgeGraphRestPayload = {
  event?: string;
  source?: string;
  graph_version?: number;
  nodes: KnowledgeSnapshotNode[];
  edges: Array<{ source?: string; target?: string; from?: string; to?: string }>;
};

type KnowledgeSnapshotNode = {
  id: string;
  label: string;
  type: string;
  x?: number;
  y?: number;
  z?: number;
  summary?: string;
  metadata?: Record<string, unknown>;
};
