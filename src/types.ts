export interface TranscriptLine {
  time: string;
  speaker: string;
  text: string;
  translation: string;
}

export interface ApiInterfaceSettings {
  /** 覆盖 `VITE_API_BASE_URL`；留空则使用构建时环境变量 */
  apiBaseUrl: string;
  deepinfraApiKey: string;
  llmBaseUrl: string;
  llmModelName: string;
  embeddingBaseUrl: string;
  embeddingModel: string;
  embeddingFallbackModel: string;
  rerankBaseUrl: string;
  rerankModelName: string;
  ocrBaseUrl: string;
  ocrModelName: string;
  /**
   * Tab1 实时 ASR 策略偏好（预留；当前后端仍走 SenseVoice WebSocket 分片管线）。
   * streaming：低尾延迟；batch：可换整段后处理换更高准度。
   */
  asrRealtimeMode: 'streaming' | 'batch';
  /** 离线/二次转写后端说明（如 faster-whisper、sherpa-onnx；预留，供后续接入） */
  asrOfflineModelBackend: string;
  /** 可选第三方流式 ASR；自行在服务商控制台创建密钥，勿提交到仓库 */
  assemblyAiApiKey: string;
  /** 可选云端 Whisper / 兼容 OpenAI 的 ASR 端点；自行保管密钥 */
  openaiApiKey: string;
}

export interface MeetingNote {
  time: string;
  content: string;
}

export interface SchemaField {
  name: string;
  description: string;
}

export interface ExtractResult {
  headers: string[];
  rows: string[][];
  json: Record<string, unknown>[];
}

/** 后端 `runtime.extraction_jobs` 中单条任务（见 GET /api/maidx/jobs） */
export interface MaidxExtractJob {
  job_id: string;
  request_id?: string;
  /** 与 `/api/maidx/extract` 的 `database_id` 对齐；按库过滤任务列表 */
  database_id?: string | null;
  status: string;
  file_name?: string;
  started_at?: string;
  updated_at?: string;
  error?: unknown;
  result?: {
    rows?: number;
    json_records?: number;
    warnings?: number;
  };
  telemetry?: Record<string, unknown>;
}

export interface KnowledgeNode {
  id: string;
  label: string;
  /** `database`：Structured Data 整库工作区父节点（发布后）；子节点多为 `document` */
  type: 'meeting' | 'document' | 'insight' | 'entity' | 'database';
  x: number;
  y: number;
  z?: number;
  summary: string;
  metadata?: Record<string, unknown>;
}

/** 3D 力导图渲染用：与 palette / 相似度子图展示相关的临时字段（非后端契约）。 */
export interface KnowledgeGraphNode3D extends KnowledgeNode {
  __kColor?: string;
  __ghost?: boolean;
  fx?: number;
  fy?: number;
  fz?: number;
}

/** POST /api/knowledge/similar 单条相似邻居 */
export interface KnowledgeSimilarNeighbor {
  chunk_id: string;
  label: string;
  similarity: number;
  optional_graph_node_id: string | null;
}

export interface KnowledgeEdge {
  source: string;
  target: string;
}

/** POST /api/knowledge/retrieve 返回的单条向量命中 */
export interface KnowledgeRetrieveChunk {
  chunk_id: string;
  content: string;
  metadata: Record<string, unknown>;
  distance: number | null;
  relevance: number;
  method: string;
}

export interface BackendError {
  code: string;
  message: string;
  detail?: Record<string, unknown>;
}

/** 后端 RORO 失败或 HTTP 非 2xx 时抛出，便于 UI 展示 `code`（Phase 0 错误显式化）。 */
export class ApiContractError extends Error {
  readonly code: string;

  readonly requestId?: string;

  readonly detail?: Record<string, unknown>;

  readonly httpStatus?: number;

  constructor(opts: {
    message: string;
    code: string;
    requestId?: string;
    detail?: Record<string, unknown>;
    httpStatus?: number;
  }) {
    super(opts.message);
    this.name = 'ApiContractError';
    this.code = opts.code;
    this.requestId = opts.requestId;
    this.detail = opts.detail;
    this.httpStatus = opts.httpStatus;
  }
}

export interface RoroEnvelope<TData> {
  ok: boolean;
  request_id: string;
  timestamp: string;
  data: TData;
  error: BackendError | null;
}

export interface RealtimeSessionCreateData {
  meetingId: string;
  langHints: string[];
  diarization: boolean;
  sampleRate: number;
}

/** 后端 `rtc_config`：会话级采集/容器契约（Phase 1 唯一真相；禁止再大写 rtcConfig）。 */
export interface RtcConfigHint {
  codec: string;
  frame_ms: number;
  sample_rate: number;
  channels?: number;
  mime_type?: string;
  transport?: string;
  pcm16_notes?: string;
}

/** 创建会话后的连接信息；REST 若带历史别名字段 `rtcConfig`，由 `createRealtimeSession` 归并为 `rtc_config`。 */
export interface RealtimeSessionInfo {
  session_id: string;
  ws_url: string;
  rtc_config?: RtcConfigHint;
}

export interface DynamicSchemaField {
  name: string;
  type: 'string' | 'number' | 'boolean' | 'date';
  description: string;
  required: boolean;
}

export interface DynamicSchemaResult {
  schemaId: string;
  normalizedFields: DynamicSchemaField[];
}

/** 与后端 `DocumentRecord.doc_kind` 对齐 */
export type MaidxDocumentKind = 'file' | 'excel_sql';

/** 与后端 `DatabaseRecord.documents` 对齐（Structured Data · 数据源目录）。 */
export interface MaidxDocumentRecord {
  document_id: string;
  file_name: string;
  /** `excel_sql`：经 `/api/db/excel/import` 写入库内 SQLite 的条目 */
  doc_kind?: MaidxDocumentKind;
  sql_table_ref?: string | null;
  status: string;
  status_flow: string[];
  page_count: number;
  row_count: number;
  created_at: string;
  updated_at: string;
  /** 有正文落盘时才可预览/下载 */
  byte_size?: number;
  mime_type?: string;
  storage_rel_path?: string | null;
}

/** 后端 `pdf_parse_mode`：控制 MAIDX 抽取时 `ocr_mode`/深度（见 `routes/maidx.py`）。 */
export type MaidxPdfParseMode = string;

export interface MaidxDatabase {
  id: string;
  name: string;
  description: string;
  embedding_model: string;
  /** `simple` / `advanced` / `deep` 等均原样透传后端 */
  pdf_parse_mode?: MaidxPdfParseMode;
  chunk_size?: number;
  chunk_overlap?: number;
  /** Excel 导入后在库级 SQLite 中的表名列表 */
  sql_tables?: string[];
  file_count: number;
  updated_at: string;
  documents?: MaidxDocumentRecord[];
  created_at?: string;
  last_extract_at?: string | null;
}

export interface MaidxDatabaseListData {
  databases: MaidxDatabase[];
}

export interface MaidxCreateDatabaseData {
  database: MaidxDatabase;
}

export interface MaidxUploadData {
  database?: MaidxDatabase;
  file_name?: string;
}

export interface ParseStartData {
  schemaId: string;
  schemaFields?: DynamicSchemaField[];
  fileId: string;
  databaseId?: string;
  parser: {
    docling: boolean;
    ocr: boolean;
    embedModel: string;
  };
  /** Docling OCR 档位：传给后端 `ExtractOptions.ocr_mode`。 */
  ocrMode?: 'auto' | 'simple' | 'deep';
}

export interface ParseJobInfo {
  jobId: string;
}

export interface ParseResultData {
  status: 'queued' | 'running' | 'done' | 'failed';
  pages: Array<{
    page: number;
    textSnippet: string;
    bbox: [number, number, number, number];
  }>;
  tableData: {
    headers: string[];
    rows: string[][];
  };
  extractedRows: Record<string, unknown>[];
  doclingBlocks?: DoclingBlock[];
  confidence: number;
}

export interface ExtractedPageData {
  page?: number;
  page_number?: number;
  content: string;
  score?: number;
  /** 归一化页级 bbox（若后端仅在 metadata 中携带，见 `normalizeExtractResult`）。 */
  bbox?: [number, number, number, number] | number[];
  metadata?: Record<string, unknown>;
}

export interface DoclingBlock {
  id: string;
  page: number;
  block_type: string;
  text: string;
  bbox?: [number, number, number, number];
  /** 后端 DoclingBlock.meta：可含父子块、阅读顺序等拓扑证据 */
  meta?: Record<string, unknown>;
}

export interface BackendDoclingBlock {
  block_id?: string;
  page_number?: number;
  block_type: string;
  text: string;
  bbox?: [number, number, number, number] | number[];
  meta?: Record<string, unknown>;
}

export interface MaidxExtractData {
  headers: string[];
  rows: string[][];
  json: Record<string, unknown>[];
  docling_blocks?: BackendDoclingBlock[];
  extracted_pages?: ExtractedPageData[];
}

export interface KnowledgeGraphSnapshot {
  version: number;
  nodes: KnowledgeNode[];
  links: Array<{ source: string; target: string }>;
}

export type RealtimeInboundEvent =
  | { type: 'transcript.partial'; payload: { segmentId: string; offsetMs: number; text: string; lang: string; speaker: string } }
  | {
      type: 'transcript.final';
      payload: {
        segmentId: string;
        startMs: number;
        endMs: number;
        text: string;
        translation: string;
        speaker?: string;
      };
    }
  | {
      type: 'note.anchor.accepted';
      payload: {
        anchorId: string;
        documentId: string;
        audioOffsetMs: number;
      };
    }
  | { type: 'agent.hint'; payload: { type: string; message: string } };

export type KnowledgeInboundEvent =
  | { type: 'graph.node.upsert'; payload: { node: KnowledgeNode; version: number } }
  | { type: 'graph.link.upsert'; payload: { link: { source: string; target: string }; version: number } }
  | { type: 'graph.batch'; payload: { nodes: KnowledgeNode[]; links: Array<{ source: string; target: string }>; version: number } };
