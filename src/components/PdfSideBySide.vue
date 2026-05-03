<script setup lang="ts">
import { computed } from 'vue';
import type { DoclingBlock } from '../types';

const props = withDefaults(
  defineProps<{
    pages: Array<{
      page: number;
      textSnippet: string;
      bbox: [number, number, number, number];
    }>;
    doclingBlocks?: DoclingBlock[];
    tableData: {
      headers: string[];
      rows: string[][];
    };
    extractedRows?: Record<string, unknown>[];
    schemaId?: string;
  }>(),
  {
    extractedRows: () => [],
    schemaId: '',
  },
);

function formatBBox(b: [number, number, number, number]): string {
  return `${b[0].toFixed(3)}, ${b[1].toFixed(3)} → ${b[2].toFixed(3)}, ${b[3].toFixed(3)}`;
}

function isTableBlock(block: DoclingBlock): boolean {
  return /table/i.test(block.block_type);
}

function tableBlockRows(text: string): string[][] {
  const lines = text.trim().split(/\r?\n/).filter(Boolean);
  if (!lines.length) return [['(empty)']];
  return lines.map((line) => line.split(/\t/).map((c) => c.trim() || '—'));
}

function metaScalar(v: unknown): string {
  if (v == null || v === '') return '';
  if (typeof v === 'string' || typeof v === 'number' || typeof v === 'boolean') return String(v);
  return '';
}

/** Docling 后端 `meta` 中的父子/顺序等拓扑证据（若有） */
function doclingTopologyLine(block: DoclingBlock): string {
  const m = block.meta;
  if (!m || typeof m !== 'object') return '';
  const parent =
    metaScalar((m as Record<string, unknown>).parent_block_id) ||
    metaScalar((m as Record<string, unknown>).parent) ||
    metaScalar((m as Record<string, unknown>).parent_id);
  const order =
    metaScalar((m as Record<string, unknown>).reading_order) ||
    metaScalar((m as Record<string, unknown>).order) ||
    metaScalar((m as Record<string, unknown>).self_ref);
  const parts: string[] = [];
  if (parent) parts.push(`parent=${parent}`);
  if (order) parts.push(`order=${order}`);
  if (!parts.length) {
    for (const k of Object.keys(m)) {
      if (!/parent|order|reading|tree|cluster|caption|level/i.test(k)) continue;
      const s = metaScalar((m as Record<string, unknown>)[k]);
      if (s) parts.push(`${k}=${s}`);
      if (parts.length >= 3) break;
    }
  }
  return parts.length ? `拓扑 · ${parts.join(' · ')}` : '';
}

const unionPageNums = computed(() => {
  const set = new Set<number>();
  props.pages.forEach((p) => set.add(p.page));
  for (const b of props.doclingBlocks ?? []) {
    set.add(b.page);
  }
  return [...set].sort((a, b) => a - b);
});

function snippetForPage(pageNum: number): string {
  return props.pages.find((p) => p.page === pageNum)?.textSnippet ?? '（该页暂无 extracted_pages 文本节选）';
}

function bboxForPage(pageNum: number): [number, number, number, number] | undefined {
  const p = props.pages.find((x) => x.page === pageNum);
  return p?.bbox?.length === 4 ? p.bbox : undefined;
}

/** 同一页内：表格拓扑块靠前，便于扫读证据 */
const blocksByPage = computed(() => {
  const map = new Map<number, DoclingBlock[]>();
  for (const b of props.doclingBlocks ?? []) {
    const list = map.get(b.page) ?? [];
    list.push(b);
    map.set(b.page, list);
  }
  for (const [, list] of map) {
    list.sort((a, b) => {
      const ta = isTableBlock(a) ? 0 : 1;
      const tb = isTableBlock(b) ? 0 : 1;
      if (ta !== tb) return ta - tb;
      return String(a.id).localeCompare(String(b.id));
    });
  }
  return map;
});

const jsonPreview = computed(() => {
  try {
    return JSON.stringify(props.extractedRows ?? [], null, 2);
  } catch {
    return '[]';
  }
});
</script>

<template>
  <div class="tri-pane" role="region" aria-label="MAIDX side-by-side: pages, docling, structured output">
    <section class="col col-pages">
      <h4>页级文本 <span class="sub">extracted_pages</span></h4>
      <div class="scroll">
        <article v-for="pn in unionPageNums" :key="'p-' + pn" class="page-card">
          <header>Page {{ pn }}</header>
          <p v-if="bboxForPage(pn)" class="bbox">BBox (norm): {{ formatBBox(bboxForPage(pn)!) }}</p>
          <p class="snippet">{{ snippetForPage(pn) }}</p>
        </article>
      </div>
    </section>

    <section class="col col-docling">
      <h4>Docling <span class="sub">按页分组</span></h4>
      <div class="scroll">
        <template v-for="pn in unionPageNums" :key="'d-' + pn">
          <div v-if="(blocksByPage.get(pn) ?? []).length" class="page-group">
            <h5>Page {{ pn }}</h5>
            <article
              v-for="block in blocksByPage.get(pn) ?? []"
              :key="block.id"
              :class="['block-card', isTableBlock(block) ? 'is-table' : '']"
            >
              <header>
                {{ block.block_type }}
                <span v-if="block.bbox?.length === 4" class="bbox-mini">{{ formatBBox(block.bbox) }}</span>
              </header>
              <p v-if="doclingTopologyLine(block)" class="topology-line">{{ doclingTopologyLine(block) }}</p>
              <div v-if="isTableBlock(block)" class="pseudo-table">
                <div v-for="(row, ri) in tableBlockRows(block.text)" :key="ri" class="pseudo-row">
                  <span v-for="(cell, ci) in row" :key="ci" class="pseudo-cell">{{ cell }}</span>
                </div>
              </div>
              <p v-else class="block-text">{{ block.text }}</p>
            </article>
          </div>
        </template>
        <p v-if="!doclingBlocks?.length" class="empty-hint">无 docling_blocks 返回。</p>
      </div>
    </section>

    <section class="col col-out">
      <h4>
        结构化输出
        <span v-if="schemaId.trim()" class="sub mono">{{ schemaId.trim() }}</span>
      </h4>
      <div class="scroll structured">
        <div class="subsection">
          <h5>表 · headers / rows</h5>
          <div class="table-wrap">
            <table>
              <thead>
                <tr>
                  <th v-for="head in tableData.headers" :key="head">{{ head }}</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="row in tableData.rows" :key="row.join('-')">
                  <td v-for="cell in row" :key="cell">{{ cell }}</td>
                </tr>
              </tbody>
            </table>
          </div>
        </div>
        <div class="subsection">
          <h5>JSON 记录 <span class="sub">{{ (extractedRows ?? []).length }} rows</span></h5>
          <pre class="json-block">{{ jsonPreview }}</pre>
        </div>
      </div>
    </section>
  </div>
</template>

<style scoped>
.tri-pane {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 1fr) minmax(0, 1fr);
  gap: 10px;
  min-height: 280px;
  margin-top: 14px;
}
.col {
  border: 1px solid var(--line);
  border-radius: 12px;
  background: var(--bg);
  padding: 10px;
  display: flex;
  flex-direction: column;
  min-height: 0;
}
h4 {
  margin: 0 0 8px;
  font-size: 12px;
  font-weight: 600;
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 6px;
}
h4 .sub {
  font-weight: 500;
  color: var(--placeholder-mute);
  font-size: 10px;
  letter-spacing: 0.03em;
}
h4 .mono {
  font-family: ui-monospace, monospace;
  font-size: 9px;
  word-break: break-all;
}
.scroll {
  flex: 1;
  overflow: auto;
  min-height: 200px;
  max-height: 420px;
}
.page-card {
  border: 1px dashed var(--line-strong);
  border-radius: 10px;
  padding: 8px;
  margin-bottom: 8px;
}
.page-card header {
  font-size: 11px;
  color: var(--muted);
  margin-bottom: 4px;
}
.snippet {
  margin: 0;
  font-size: 11px;
  line-height: 1.35;
}
.bbox {
  margin: 0 0 4px;
  font-size: 10px;
  font-family: ui-monospace, monospace;
  color: var(--text-subtle);
}
.page-group {
  margin-bottom: 12px;
}
.page-group h5 {
  margin: 0 0 6px;
  font-size: 11px;
  color: var(--label-slate);
  letter-spacing: 0.04em;
  text-transform: uppercase;
}
.block-card {
  border: 1px solid var(--line);
  border-radius: 8px;
  padding: 6px 8px;
  margin-bottom: 6px;
}
.block-card.is-table {
  border-left: 3px solid var(--text);
}
.block-card header {
  font-size: 10px;
  color: var(--muted);
  margin-bottom: 4px;
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: baseline;
}
.topology-line {
  margin: 2px 0 6px;
  font-size: 9px;
  font-family: ui-monospace, monospace;
  color: var(--text-subtle);
  letter-spacing: 0.02em;
}
.bbox-mini {
  font-family: ui-monospace, monospace;
  color: var(--placeholder-mute);
  font-size: 9px;
}
.block-text {
  margin: 0;
  font-size: 11px;
  line-height: 1.35;
}
.pseudo-table {
  display: grid;
  gap: 2px;
  font-size: 10px;
  overflow-x: auto;
}
.pseudo-row {
  display: flex;
  flex-wrap: nowrap;
  gap: 4px;
}
.pseudo-cell {
  flex: 0 0 auto;
  min-width: 48px;
  padding: 3px 5px;
  background: var(--accent);
  border-radius: 4px;
  border: 1px solid var(--line);
}
.empty-hint {
  margin: 8px 0 0;
  font-size: 11px;
  color: var(--placeholder-mute);
}
.structured .subsection h5 {
  margin: 0 0 6px;
  font-size: 11px;
  color: var(--muted);
  letter-spacing: 0.04em;
  text-transform: uppercase;
}
.table-wrap {
  overflow-x: auto;
  border-radius: 8px;
  border: 1px solid var(--line);
}
table {
  width: 100%;
  border-collapse: collapse;
  font-size: 11px;
}
th,
td {
  border: 1px solid var(--line);
  padding: 4px 6px;
  text-align: left;
}
.json-block {
  margin: 0;
  padding: 8px;
  border-radius: 8px;
  background: var(--text);
  color: var(--line);
  font-size: 10px;
  line-height: 1.35;
  max-height: 220px;
  overflow: auto;
}
@media (max-width: 1080px) {
  .tri-pane {
    grid-template-columns: 1fr;
  }
  .scroll {
    max-height: 320px;
  }
}
</style>
