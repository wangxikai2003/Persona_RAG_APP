<!--
  占位 / 草稿：未被 App.vue 挂载。
  「上传」与「Run extract」主按钮已由 MaidxTab.vue 的「运行查询」链路接管。
  RAG 三档模式、左侧「解析与分块策略」检索控件与入库侧解析卡片均以 MaidxTab.vue 为准。
-->
<script setup lang="ts">
import { computed, ref } from 'vue';
import PdfSideBySide from '../components/PdfSideBySide.vue';
import {
  buildDynamicSchema,
  runExtract as runExtractApi,
} from '../services/api';
import { getApiSettings } from '../services/apiSettings';
import type { DynamicSchemaField, ParseResultData } from '../types';

type Msg = { role: 'user' | 'ai'; text: string };

const view = ref<'grid' | 'upload'>('grid');
const dbName = ref('Q3 Financials');
const loading = ref(false);
const extraction = ref('No extraction run yet.');
const parseResult = ref<ParseResultData | null>(null);
const extractError = ref('');
const aiInput = ref('');
const schemaFields = ref<DynamicSchemaField[]>([
  { name: 'label', type: 'string', description: 'human-readable title', required: true },
  { name: 'value', type: 'string', description: 'primary value cell', required: false },
  { name: 'note', type: 'string', description: 'optional detail', required: false },
]);
const deepInfraEmbeddingModel = ref(getApiSettings().embeddingModel);

const chats = ref<Msg[]>([
  { role: 'user', text: 'Can you summarize the key revenue drivers mentioned in Q3 report?' },
  { role: 'ai', text: 'Enterprise subscriptions grew by 24% YoY, API usage exceeded projections by 15%, and professional services stabilized late in the quarter.' },
]);

const databases = [
  { title: 'Q3 Financials', files: 24, date: 'OCT 12, 2023' },
  { title: 'User Research 2024', files: 18, date: 'NOV 05, 2023' },
  { title: 'Project Alpha Specs', files: 42, date: 'JAN 18, 2024' },
  { title: 'Marketing Assets', files: 105, date: 'FEB 02, 2024' },
  { title: 'Client Logs Q1', files: 8, date: 'MAR 15, 2024' },
  { title: 'System Analytics', files: 2, date: 'APR 01, 2024' },
];

const schemaText = computed(
  () =>
    `Extract fields from ${dbName.value}: ` +
    'Management Fee, Fund Manager, Risk Level, AUM by year.',
);

async function runExtract() {
  loading.value = true;
  extractError.value = '';
  try {
    const schema = await buildDynamicSchema(schemaFields.value);
    const result = await runExtractApi({
      schemaId: schema.schemaId,
      schemaFields: schema.normalizedFields,
      fileId: 'Q3_Revenue_Report.pdf',
      parser: {
        docling: true,
        ocr: true,
        embedModel: deepInfraEmbeddingModel.value,
      },
    });
    if (result.status === 'failed') {
      extractError.value = 'Extraction request failed. Please check backend service and try again.';
    }
    parseResult.value = result;
    extraction.value = JSON.stringify(result.extractedRows, null, 2);
  } catch (error) {
    extractError.value =
      error instanceof Error ? `Extraction failed: ${error.message}` : 'Extraction failed.';
  } finally {
    loading.value = false;
  }
}

const extractBootstrapDone = ref(false);

async function sendMessage() {
  const text = aiInput.value.trim();
  if (!text) return;
  chats.value.push({ role: 'user', text });
  aiInput.value = '';
  if (!extractBootstrapDone.value) {
    extractBootstrapDone.value = true;
    await runExtract();
  }
  chats.value.push({
    role: 'ai',
    text: extractError.value
      ? `(抽取占位) ${extractError.value}`
      : parseResult.value
        ? 'Noted — extract completed for the demo fixture file.'
        : 'Noted. I will summarize and sync this into the selected database context.',
  });
}
</script>

<template>
  <section class="structured-page" v-if="view === 'grid'">
    <div class="grid-wrapper">
      <div class="hero">
        <h1>My Databases</h1>
        <p>Manage and access your data collections.</p>
      </div>
      <div class="top-actions">
        <button class="btn black">Create New Database</button>
        <div class="switch">
          <button class="active">◧</button>
          <button>☰</button>
        </div>
      </div>
      <div class="cards">
        <button v-for="db in databases" :key="db.title" class="card" @click="view = 'upload'">
          <div class="icon">📄</div>
          <h3>{{ db.title }}</h3>
          <p>{{ db.files }} FILES · {{ db.date }}</p>
        </button>
      </div>
    </div>
  </section>

  <section class="upload-page" v-else>
    <main class="upload-main">
      <button class="back" @click="view = 'grid'">← My Databases</button>
      <h2>File Upload & Chunking</h2>
      <div class="field">
        <label>Database Name</label>
        <input v-model="dbName" />
      </div>
      <div class="field">
        <label>Source Documents</label>
        <div class="dropzone">
          <p>Click to upload or drag and drop</p>
          <small>PDF, DOCX, TXT, CSV (Max 50MB)</small>
        </div>
      </div>
      <div class="field">
        <label>Schema Prompt</label>
        <textarea :value="schemaText" readonly />
      </div>
      <div class="field">
        <label>DeepInfra Embedding Model (Priority)</label>
        <input v-model="deepInfraEmbeddingModel" />
      </div>
      <div class="field">
        <label>Parsing & Chunking Strategy</label>
        <div class="strategies">
          <button class="strategy off">Deep OCR</button>
          <button class="strategy off">Excel / Table</button>
          <button class="strategy on">PDF Contextual</button>
          <button class="strategy off">Raw Text / Code</button>
        </div>
      </div>
      <!-- 无主按钮：与 MaidxTab 一致；首轮侧栏会话会触发一次占位 runExtract -->
      <p class="draft-banner">（草稿 Tab）生产环境：MaidxTab 用「运行查询」串联上传与向量化。</p>
      <p v-if="extractError" class="error-tip">{{ extractError }}</p>
      <PdfSideBySide
        v-if="parseResult"
        :pages="parseResult.pages"
        :table-data="parseResult.tableData"
      />
      <pre>{{ extraction }}</pre>
    </main>

    <aside class="assistant-pane">
      <div class="pane-head">AI Assistant</div>
      <div class="messages">
        <div v-for="(m, i) in chats" :key="i" :class="['bubble', m.role]">{{ m.text }}</div>
      </div>
      <div class="chat-input">
        <input v-model="aiInput" placeholder="Ask follow-up questions..." @keydown.enter="sendMessage" />
        <button @click="sendMessage">➤</button>
      </div>
    </aside>
  </section>
</template>

<style scoped>
.structured-page { height: 100%; overflow: auto; background: #f9fafb; }
.grid-wrapper { max-width: 1200px; margin: 0 auto; padding: 34px 56px; }
.hero h1 { margin: 0; font-size: 48px; letter-spacing: -.8px; font-weight: 600; }
.hero p { margin: 8px 0 0; color: #6b7280; font-size: 13px; }
.top-actions { margin: 34px 0 22px; display: flex; justify-content: space-between; align-items: center; }
.switch { border: 1px solid #e5e7eb; background: #fff; border-radius: 10px; padding: 2px; display: flex; gap: 2px; }
.switch button { width: 32px; height: 28px; border: 0; border-radius: 8px; background: transparent; color: #6b7280; }
.switch .active { background: #f3f4f6; color: #111; }
.cards { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 20px; }
.card { text-align: left; border: 1px solid #e5e7eb; border-radius: 16px; background: #fff; padding: 18px; cursor: pointer; transition: .2s; }
.card:hover { box-shadow: 0 6px 16px rgba(17,24,39,.08); border-color: #d1d5db; }
.icon { width: 38px; height: 38px; border-radius: 12px; background: #f9fafb; display: grid; place-items: center; margin-bottom: 18px; }
.card h3 { margin: 0 0 6px; font-size: 18px; font-weight: 600; letter-spacing: -.2px; }
.card p { margin: 0; color: #6b7280; font-size: 11px; letter-spacing: .6px; }
.upload-page { height: 100%; display: grid; grid-template-columns: 1fr 360px; }
.upload-main { overflow: auto; padding: 28px 42px; }
.back { border: 0; background: transparent; color: #6b7280; font-weight: 500; margin-bottom: 24px; cursor: pointer; }
h2 { margin: 0 0 20px; font-size: 35px; letter-spacing: -.6px; font-weight: 600; }
.field { margin-bottom: 18px; }
.field label { display: block; margin-bottom: 8px; font-size: 11px; letter-spacing: .8px; text-transform: uppercase; color: #6b7280; font-weight: 600; }
.field input,.field textarea { width: 100%; border: 1px solid #e5e7eb; border-radius: 12px; padding: 11px 12px; font-size: 13px; }
.field textarea { min-height: 72px; resize: vertical; }
.dropzone { border: 2px dashed #d1d5db; border-radius: 16px; background: #fafafa; padding: 34px; text-align: center; }
.dropzone p { margin: 0; font-size: 13px; font-weight: 500; }
.dropzone small { display: block; margin-top: 6px; color: #6b7280; font-size: 11px; text-transform: uppercase; letter-spacing: .7px; }
.strategies { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }
.strategy { border-radius: 12px; border: 1px solid #e5e7eb; background: #fff; min-height: 70px; font-size: 13px; text-align: left; padding: 12px; }
.strategy.on { border: 2px solid #111; }
.strategy.off { opacity: .6; }
.run { width: 100%; margin-top: 6px; }
.error-tip { margin: 10px 0 0; font-size: 12px; color: #b91c1c; }
.draft-banner { margin: 0; font-size: 12px; color: #6b7280; line-height: 1.45; }
pre { margin-top: 14px; background: #111827; color: #e5e7eb; border-radius: 12px; padding: 10px; font-size: 11px; max-height: 180px; overflow: auto; }
.assistant-pane { border-left: 1px solid #e5e7eb; background: #fafafa; display: grid; grid-template-rows: 56px 1fr auto; min-height: 0; }
.pane-head { height: 56px; border-bottom: 1px solid #e5e7eb; display: flex; align-items: center; padding: 0 16px; font-weight: 600; font-size: 14px; background: #fff; }
.messages { overflow: auto; padding: 14px; display: grid; gap: 10px; }
.bubble { max-width: 90%; border-radius: 16px; padding: 11px 12px; font-size: 12px; line-height: 1.45; }
.bubble.user { justify-self: end; background: #111; color: #fff; border-top-right-radius: 5px; }
.bubble.ai { justify-self: start; background: #fff; border: 1px solid #e5e7eb; border-top-left-radius: 5px; }
.chat-input { border-top: 1px solid #e5e7eb; padding: 10px; display: grid; grid-template-columns: 1fr 30px; gap: 8px; background: #fff; }
.chat-input input { border: 1px solid #e5e7eb; border-radius: 10px; font-size: 12px; padding: 8px 10px; }
.chat-input button { border: 0; border-radius: 8px; background: #111; color: #fff; }
.black { background: #111; border-color: #111; color: #fff; border-radius: 999px; padding: 10px 18px; }
</style>
