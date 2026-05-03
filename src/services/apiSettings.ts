import type { ApiInterfaceSettings } from '../types';

const STORAGE_KEY = 'persona_rag_api_interface_settings_v1';

export const DEFAULT_API_INTERFACE_SETTINGS: ApiInterfaceSettings = {
  apiBaseUrl: '',
  deepinfraApiKey: '',
  llmBaseUrl: 'https://api.deepinfra.com/v1/openai/chat/completions',
  llmModelName: 'Qwen/Qwen3-Max',
  embeddingBaseUrl: 'https://api.deepinfra.com/v1/openai/embeddings',
  embeddingModel: 'Qwen/Qwen3-Embedding-8B',
  embeddingFallbackModel: 'BAAI/bge-m3',
  rerankBaseUrl: 'https://api.deepinfra.com/v1/inference/Qwen/Qwen3-Reranker-4B',
  rerankModelName: 'Qwen/Qwen3-Reranker-4B',
  ocrBaseUrl: 'https://api.deepinfra.com/v1/openai/chat/completions',
  ocrModelName: 'allenai/olmOCR-2-7B-1025',
  asrRealtimeMode: 'streaming',
  asrOfflineModelBackend: '',
  assemblyAiApiKey: '',
  openaiApiKey: '',
};

export function getApiSettings(): ApiInterfaceSettings {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (!raw) return { ...DEFAULT_API_INTERFACE_SETTINGS };
    const parsed = JSON.parse(raw) as Partial<ApiInterfaceSettings>;
    return {
      ...DEFAULT_API_INTERFACE_SETTINGS,
      ...parsed,
    };
  } catch {
    return { ...DEFAULT_API_INTERFACE_SETTINGS };
  }
}

export function saveApiSettings(next: ApiInterfaceSettings): void {
  localStorage.setItem(STORAGE_KEY, JSON.stringify(next));
}

export type ApiSettingsValidationResult =
  | { ok: true }
  | { ok: false; message: string };

function checkAbsoluteOrPathUrl(raw: string, label: string, allowLeadingPath: boolean): string | null {
  const value = raw.trim();
  if (!value) return null;
  if (allowLeadingPath && value.startsWith('/')) {
    return value.length > 1 ? null : `${label}：路径过短`;
  }
  try {
    const u = new URL(value);
    if (u.protocol !== 'http:' && u.protocol !== 'https:') {
      return `${label}：仅支持 http(s)，当前为 ${u.protocol}`;
    }
    return null;
  } catch {
    return `${label}：不是合法 URL（可留空；相对路径请以 / 开头）`;
  }
}

/** 保存前校验，避免写入无法用于 fetch / WS 派生的字符串（§6.4）。 */
export function validateApiInterfaceSettings(settings: ApiInterfaceSettings): ApiSettingsValidationResult {
  const parts: string[] = [];

  const baseErr = checkAbsoluteOrPathUrl(settings.apiBaseUrl, 'API Base URL', true);
  if (baseErr) parts.push(baseErr);

  const urlFields: Array<[string, keyof ApiInterfaceSettings]> = [
    ['Main LLM Base URL', 'llmBaseUrl'],
    ['Embedding Base URL', 'embeddingBaseUrl'],
    ['Rerank Base URL', 'rerankBaseUrl'],
    ['OCR Base URL', 'ocrBaseUrl'],
  ];
  for (const [label, key] of urlFields) {
    const msg = checkAbsoluteOrPathUrl(settings[key] as string, label, false);
    if (msg) parts.push(msg);
  }

  if (parts.length) {
    return { ok: false, message: parts.join(' ') };
  }
  return { ok: true };
}

