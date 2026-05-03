<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue';
import type { ApiInterfaceSettings } from '../types';
import {
  DEFAULT_API_INTERFACE_SETTINGS,
  getApiSettings,
  saveApiSettings,
  validateApiInterfaceSettings,
} from '../services/apiSettings';

type TabKey = 'realtime' | 'maidx' | 'knowledge';

const props = defineProps<{ activeTab: TabKey }>();
const emit = defineEmits<{ 'update:activeTab': [value: TabKey] }>();
const workspaceSearch = defineModel<string>('workspaceSearch', { default: '' });

const tabs: Array<{ key: TabKey; label: string }> = [
  { key: 'realtime', label: 'Voice To Task' },
  { key: 'maidx', label: 'Structured Data' },
  { key: 'knowledge', label: 'Knowledge Network' },
];

/** 与各 Tab 主文案对齐的简短状态说明（路演 / Gate-4 走查）。 */
const TAB_CONTEXT: Record<TabKey, string> = {
  realtime: '实时收音 · 字幕 · Key Discussion',
  maidx: '数据库 · 上传 · 结构化抽取',
  knowledge: '3D 图谱 · RAG · 增量同步',
};
const tabContextLine = computed(() => TAB_CONTEXT[props.activeTab]);

const showSettings = ref(false);
const showHelp = ref(false);
const draftSettings = ref<ApiInterfaceSettings>(getApiSettings());
const settingsValidationError = ref('');

function openSettings() {
  draftSettings.value = getApiSettings();
  settingsValidationError.value = '';
  showSettings.value = true;
}

function closeSettings() {
  showSettings.value = false;
}

function resetSettings() {
  draftSettings.value = { ...DEFAULT_API_INTERFACE_SETTINGS };
  settingsValidationError.value = '';
}

function saveSettings() {
  const result = validateApiInterfaceSettings(draftSettings.value);
  if (!result.ok) {
    settingsValidationError.value = result.message;
    return;
  }
  settingsValidationError.value = '';
  saveApiSettings(draftSettings.value);
  showSettings.value = false;
}

function openHelp() {
  showHelp.value = true;
}

function closeHelp() {
  showHelp.value = false;
}

function clearWorkspaceSearch() {
  workspaceSearch.value = '';
}

function onDocKeydown(ev: KeyboardEvent) {
  if (ev.key !== 'Escape') return;
  if (showHelp.value) {
    closeHelp();
    ev.preventDefault();
    return;
  }
  if (showSettings.value) {
    closeSettings();
    ev.preventDefault();
  }
}

onMounted(() => {
  document.addEventListener('keydown', onDocKeydown);
});

onBeforeUnmount(() => {
  document.removeEventListener('keydown', onDocKeydown);
});
</script>

<template>
  <header class="header">
    <div class="header-start">
      <div class="brand-block">
        <div class="brand-row" aria-label="Persona · XIKAI">
          <span class="brand-title">Persona</span>
          <span class="brand-author">XIKAI</span>
        </div>
        <p class="brand-context" :title="tabContextLine" aria-live="polite">
          {{ tabContextLine }}
        </p>
      </div>
    </div>
    <nav class="header-nav-kai header-nav" aria-label="Main modules">
      <button
        v-for="tab in tabs"
        :key="tab.key"
        class="tab"
        type="button"
        :aria-pressed="props.activeTab === tab.key"
        :class="{ active: tab.key === props.activeTab }"
        @click="emit('update:activeTab', tab.key)"
      >
        {{ tab.label }}
      </button>
    </nav>
    <div class="header-end">
      <div class="search-wrap">
        <span class="icon">⌕</span>
        <input
          v-model="workspaceSearch"
          type="search"
          class="header-search-input"
          placeholder="Search Persona…"
          aria-label="Search Persona：筛选当前 Tab 的列表、文档与字幕"
          autocomplete="off"
          enterkeyhint="search"
        />
        <button
          v-if="workspaceSearch.trim()"
          type="button"
          class="search-clear-btn"
          aria-label="清除全局筛选"
          title="清空顶栏筛选"
          @click="clearWorkspaceSearch"
        >
          ✕
        </button>
      </div>
      <button class="icon-btn" type="button" @click="openSettings" aria-label="API settings">⚙</button>
      <button
        class="icon-btn"
        type="button"
        title="联调要点与回归清单摘要"
        aria-label="打开帮助与测试清单摘要"
        @click="openHelp"
      >
        ?
      </button>
      <div class="avatar">U</div>
    </div>
  </header>

  <div v-if="showSettings" class="settings-mask" @click.self="closeSettings">
    <section class="settings-dialog">
      <div class="settings-head">
        <h3>API Interface Settings</h3>
        <button type="button" class="icon-btn" @click="closeSettings">✕</button>
      </div>
      <p class="settings-tip">
        Based on RAG Agent guide: DeepInfra is preferred for LLM, embedding, rerank and OCR.
        API Base URL (when set) overrides <code class="inline-code">VITE_API_BASE_URL</code> and is used to derive
        REST calls; Knowledge / Realtime WebSocket URLs follow this host unless env gives a full <code class="inline-code">ws(s)://</code> URL.
      </p>

      <p v-if="settingsValidationError" class="settings-validation" role="alert">
        {{ settingsValidationError }}
      </p>

      <div class="settings-grid">
        <label class="full-row"
          >API Base URL (optional)
          <input v-model="draftSettings.apiBaseUrl" type="url" placeholder="Empty = use VITE_API_BASE_URL" />
        </label>

        <label>DeepInfra API Key <input v-model="draftSettings.deepinfraApiKey" type="password" placeholder="sk-..." /></label>

        <label>Main LLM Base URL <input v-model="draftSettings.llmBaseUrl" /></label>
        <label>Main LLM Model <input v-model="draftSettings.llmModelName" /></label>

        <label>Embedding Base URL <input v-model="draftSettings.embeddingBaseUrl" /></label>
        <label>Embedding Model <input v-model="draftSettings.embeddingModel" /></label>
        <label>Embedding Fallback <input v-model="draftSettings.embeddingFallbackModel" /></label>

        <label>Rerank Base URL <input v-model="draftSettings.rerankBaseUrl" /></label>
        <label>Rerank Model <input v-model="draftSettings.rerankModelName" /></label>

        <label>OCR Base URL <input v-model="draftSettings.ocrBaseUrl" /></label>
        <label>OCR Model <input v-model="draftSettings.ocrModelName" /></label>

        <p class="settings-tip settings-asr-tip">
          语音 Tab（Realtime）：后端默认仍为 SenseVoice WebSocket；以下 ASR / 密钥项为<strong>预留偏好</strong
          >，保存后写入本地缓存，不改变当前 WS 行为。常见开源备选：FunASR/SenseVoice ONNX、Faster-Whisper、sherpa-onnx
          流式、whisper.cpp、Silero VAD（端点）等 — 流式偏延迟，batch/离线偏大模型准确率。
        </p>

        <label class="full-row"
          >ASR realtime mode（预留）
          <select v-model="draftSettings.asrRealtimeMode" class="settings-select">
            <option value="streaming">streaming — 优先低尾延迟</option>
            <option value="batch">batch — 优先整段/后处理准确率</option>
          </select>
        </label>

        <label class="full-row"
          >离线 / 精细转写后端偏好（预留）
          <input
            v-model="draftSettings.asrOfflineModelBackend"
            type="text"
            autocomplete="off"
            placeholder="例：faster-whisper-large-v3、sherpa-onnx-streaming"
          />
        </label>

        <label
          >AssemblyAI API Key（预留）
          <input
            v-model="draftSettings.assemblyAiApiKey"
            type="password"
            autocomplete="off"
            placeholder="在 AssemblyAI 控制台创建"
          />
        </label>
        <label
          >OpenAI-compatible API Key（预留 · Whisper 类）
          <input v-model="draftSettings.openaiApiKey" type="password" autocomplete="off" />
        </label>
      </div>

      <div class="settings-actions">
        <button type="button" class="btn ghost" @click="resetSettings">Reset Defaults</button>
        <button type="button" class="btn black" @click="saveSettings">Save Settings</button>
      </div>
    </section>
  </div>

  <div v-if="showHelp" class="settings-mask help-mask" @click.self="closeHelp">
    <section class="settings-dialog help-dialog" aria-labelledby="help-title">
      <div class="settings-head">
        <h3 id="help-title">演示与回归要点</h3>
        <button type="button" class="icon-btn" @click="closeHelp">✕</button>
      </div>
      <p class="help-lead">
        详细门禁与命令见仓库根目录
        <code class="inline-code">TEST_AGENT_PLAYBOOK.md</code>
        （与 implementation_plan Gate-4 一致）。
      </p>
      <ul class="help-list">
        <li>
          <strong>Voice To Task</strong> — 会话 → 字幕 → Key Discussion；勾选字幕与中部笔记后在顶栏「选择目标数据库」并保存到
          Tab2；若在 Structured Data 选过库会作为默认建议；停止录制后可对导入录音回放 seek；REST / WS
          契约错误横幅可复制 <code class="inline-code">request_id</code>。
        </li>
        <li>
          <strong>Structured Data</strong> — 建库 → 在工作区选题/拖拽文件后在中间栏「运行查询」（自动入库与向量化再
          RAG）；Grid 页右下角 「+」与顶部 Create 同效；成功后可用「知识网络」跳转。
        </li>
        <li>
          <strong>Knowledge Network</strong> — REST 快照 + WS 增量；画布左下角脚注展示
          <code class="inline-code">graph_version</code>
          与节点数；顶栏可与侧栏组合筛选。
        </li>
        <li><strong>顶栏搜索</strong> — 与当前 Tab 列表 / 字幕 / 要点联动；会话内切换 Tab 仍会保留（sessionStorage）。</li>
      </ul>
      <p class="help-foot">
        自动化：<code class="inline-code">cd APP &amp;&amp; npm run build</code>、
        <code class="inline-code">npm test</code>；后端
        <code class="inline-code">cd APP/backend &amp;&amp; pytest -q</code>
      </p>
    </section>
  </div>
</template>

<style scoped>
.header {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto minmax(0, 1fr);
  align-items: stretch;
  gap: 12px 16px;
  min-height: var(--header-height);
  padding: 0 22px;
  border-bottom: 1px solid var(--line);
  background: var(--card);
}

.header-start {
  justify-self: start;
  align-self: center;
  min-width: 0;
}

.header-nav {
  justify-self: center;
  max-width: 100%;
  align-self: stretch;
  display: flex;
}

.header-end {
  justify-self: end;
  align-self: center;
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
}

.brand-block {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
  max-width: min(280px, 28vw);
}

.brand-row {
  display: flex;
  flex-direction: row;
  align-items: baseline;
  flex-wrap: wrap;
  gap: 8px;
  line-height: 1.1;
}

.brand-title {
  font-size: 18px;
  font-weight: 700;
  letter-spacing: -0.2px;
  color: var(--text);
}

.brand-author {
  font-size: 13px;
  font-weight: 500;
  letter-spacing: 0.02em;
  color: var(--muted);
}

.brand-context {
  margin: 0;
  font-size: 11px;
  font-weight: 500;
  color: var(--muted);
  line-height: 1.35;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

/* 顶栏中段扁平 Tab + 选中底划线 */
.header-nav-kai {
  display: inline-flex;
  align-items: stretch;
  gap: 0;
}

.tab {
  position: relative;
  border: 0;
  background: transparent;
  color: var(--muted);
  font-size: 14px;
  font-weight: 500;
  padding: 0 18px;
  letter-spacing: -0.01em;
  border-radius: 6px;
  cursor: pointer;
  display: inline-flex;
  align-items: center;
}

.tab:hover:not(.active) {
  color: var(--text);
  background: transparent;
}

.tab.active {
  color: var(--text);
  background: transparent;
  box-shadow: none;
}

.tab.active::after {
  content: '';
  position: absolute;
  left: 6px;
  right: 6px;
  bottom: 0;
  height: 2px;
  background: var(--text);
  border-radius: 2px 2px 0 0;
}

.search-wrap {
  position: relative;
}

.search-wrap .header-search-input {
  width: min(340px, 30vw);
  min-width: 200px;
  height: 32px;
  border-radius: var(--radius-md);
  border: 1px solid transparent;
  background: color-mix(in srgb, var(--line) 45%, transparent);
  padding: 0 30px 0 28px;
  font-size: 13px;
  color: var(--text);
  transition:
    border-color 0.15s ease,
    background 0.15s ease;
}

.search-wrap .header-search-input:focus {
  outline: none;
  border-color: var(--line-strong);
  background: var(--bg);
}

.search-clear-btn {
  position: absolute;
  right: 4px;
  top: 5px;
  width: 24px;
  height: 24px;
  border: 0;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--placeholder-mute);
  font-size: 12px;
  line-height: 1;
  cursor: pointer;
  display: grid;
  place-items: center;
}

.search-clear-btn:hover {
  background: var(--surface-muted);
  color: var(--text);
}

.icon {
  position: absolute;
  left: 9px;
  top: 6px;
  font-size: 13px;
  color: var(--muted);
}

.icon-btn {
  width: 30px;
  height: 30px;
  border-radius: var(--radius-sm);
  border: 0;
  background: transparent;
  cursor: pointer;
  color: var(--muted);
}

.icon-btn:hover {
  background: var(--accent);
  color: var(--text);
}

.avatar {
  width: 30px;
  height: 30px;
  border-radius: 999px;
  background: var(--text);
  color: var(--bg);
  font-size: 12px;
  display: grid;
  place-items: center;
}

.settings-mask {
  position: fixed;
  inset: 0;
  background: rgba(17, 24, 39, 0.35);
  display: grid;
  place-items: center;
  z-index: 30;
}

.settings-dialog {
  width: min(860px, calc(100vw - 48px));
  max-height: calc(100vh - var(--header-height));
  overflow: auto;
  background: var(--bg);
  border-radius: var(--radius-lg);
  border: 1px solid var(--line);
  box-shadow: 0 20px 48px rgba(17, 24, 39, 0.18);
  padding: 18px;
}

.settings-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 8px;
}

.settings-head h3 {
  margin: 0;
  font-size: 18px;
  font-weight: 600;
  color: var(--text);
}

.settings-tip {
  margin: 0 0 12px;
  font-size: 12px;
  line-height: 1.5;
  color: var(--muted);
}

.settings-tip .inline-code {
  font-size: 11px;
  background: var(--surface-muted);
  padding: 1px 5px;
  border-radius: 4px;
  color: var(--text);
}

.settings-validation {
  margin: 0 0 12px;
  padding: 10px 12px;
  border-radius: var(--radius-sm);
  border: 1px solid #fca5a5;
  background: #fef2f2;
  color: #991b1b;
  font-size: 12px;
  line-height: 1.45;
}

.settings-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 10px;
}

.settings-grid label {
  font-size: 11px;
  color: var(--label-slate);
  text-transform: uppercase;
  letter-spacing: .45px;
  font-weight: 600;
}

.settings-grid label.full-row {
  grid-column: 1 / -1;
}

.settings-grid input {
  height: 36px;
  border: 1px solid var(--line);
  border-radius: 9px;
  padding: 0 10px;
  font-size: 12px;
  text-transform: none;
  letter-spacing: 0;
  font-weight: 500;
  color: var(--text);
  background: var(--surface-input);
}

.settings-grid select.settings-select {
  height: 36px;
  margin-top: 4px;
  width: 100%;
  border: 1px solid var(--line);
  border-radius: 9px;
  padding: 0 10px;
  font-size: 12px;
  font-weight: 500;
  color: var(--text);
  background: var(--surface-input);
}

.settings-asr-tip {
  grid-column: 1 / -1;
  margin: 4px 0 6px !important;
  font-size: 11px;
  line-height: 1.5;
}

.settings-actions {
  margin-top: 14px;
  display: flex;
  justify-content: flex-end;
  gap: 8px;
}

.btn {
  border: 1px solid var(--line);
  background: var(--bg);
  color: var(--text);
  border-radius: 999px;
  padding: 8px 14px;
  font-size: 12px;
  cursor: pointer;
}

.btn.black {
  background: var(--primary);
  border-color: var(--primary);
  color: #fff;
}

.btn.ghost:hover,
.btn.black:hover {
  filter: brightness(0.96);
}

.btn.ghost {
  background: var(--bg);
}

.help-mask {
  z-index: 31;
}

.help-dialog {
  width: min(520px, calc(100vw - 48px));
}

.help-lead {
  margin: 0 0 12px;
  font-size: 12px;
  line-height: 1.55;
  color: var(--muted);
}

.help-list {
  margin: 0 0 14px;
  padding-left: 18px;
  font-size: 12px;
  line-height: 1.55;
  color: var(--text);
}

.help-list li {
  margin-bottom: 8px;
}

.help-foot {
  margin: 0;
  font-size: 11px;
  line-height: 1.5;
  color: var(--muted);
}

@media (max-width: 900px) {
  .brand-context {
    display: none;
  }

  .brand-block {
    max-width: none;
  }

  .search-wrap .header-search-input {
    width: min(220px, 42vw);
    min-width: 0;
  }
}

@media (max-width: 760px) {
  .header {
    grid-template-columns: 1fr;
    grid-auto-rows: auto;
    min-height: 0;
    padding: 12px 14px 14px;
  }

  .header-nav {
    justify-self: stretch;
    order: 2;
    overflow-x: auto;
    -webkit-overflow-scrolling: touch;
    scrollbar-width: thin;
  }

  .header-start {
    order: 1;
  }

  .header-end {
    order: 3;
    justify-self: stretch;
    flex-wrap: wrap;
    justify-content: flex-end;
  }

  .tabs-pill {
    width: 100%;
    justify-content: center;
  }
}
</style>
