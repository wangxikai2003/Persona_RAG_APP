<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import ForceGraph3D from '../components/ForceGraph3D.vue';
import { formatContractError } from '../domain/contractErrors';
import { isStaleGraphVersion, mergeGraphVersionCursor } from '../domain/knowledgeGraphVersion';
import {
  assistChat,
  deleteKnowledgeNode,
  fetchKnowledgeSimilarNodes,
  fetchKnowledgeSnapshot,
  getKnowledgeWsUrl,
  retrieveKnowledgeChunks,
} from '../services/api';
import { KnowledgeWsClient } from '../services/wsKnowledge';
import type { KnowledgeGraphNode3D, KnowledgeNode, KnowledgeSimilarNeighbor } from '../types';
import { matchesWorkspaceTokens, normalizeWorkspaceTokens } from '../utils/workspaceSearchFilter';
import type { WorkspaceNavigateFn } from '../workspace/navigation';

type Msg = { role: 'user' | 'ai'; text: string };

const props = withDefaults(
  defineProps<{ workspaceSearch?: string; workspaceNavigate?: WorkspaceNavigateFn }>(),
  { workspaceSearch: '' },
);
const localNodeRefine = ref('');

const nodes = ref<KnowledgeNode[]>([]);
const links = ref<Array<{ source: string; target: string }>>([]);
const selectedId = ref('');
const aiInput = ref('');
const latestGraphVersion = ref(0);
const streamStatus = ref('Knowledge stream · connected');
const heartbeatStatus = ref('Heartbeat idle');
const chats = ref<Msg[]>([
  { role: 'user', text: 'Based on this knowledge network, what are immediate action items?' },
  { role: 'ai', text: 'Workflow Audit for top 5 manual processes in Q1; align AI milestones with Project Alpha; assign owners from transcript mentions.' },
]);
/** 初次 WS open 后不重复拉 REST；仅在重连成功后再快照对齐（Phase 3）。 */
const knowledgeWsSeenConnected = ref(false);
const graphBootstrapLoading = ref(true);
const graphBootstrapError = ref('');
let wsClient: KnowledgeWsClient | null = null;

const GRAPH_SNAPSHOT_ID = 'personal-graph';

/** 与侧栏一致；力导图 WebGL 需实色 hex（不能用 CSS var()） */
const KN_GRAPH_DB = '#111827';
const KN_GRAPH_DOC = '#0d9488';
const KN_GRAPH_OTHER = '#64748b';

/** 相似度子图：中心在原点，半径 ∝ (1 - cosine_similarity)，角度按序号均分（仅本地展示，不同步服务端）。 */
const SIMILARITY_RADIUS_MAX = 78;

const similarityNeighbors = ref<KnowledgeSimilarNeighbor[]>([]);
const similarityCenterId = ref('');
const similarityLayoutEnabled = ref(false);
const similarFetchBusy = ref(false);
const similarFetchError = ref('');

const sidebarFilterTokens = computed(() =>
  normalizeWorkspaceTokens(`${props.workspaceSearch ?? ''} ${localNodeRefine.value}`),
);

const nodesForSidebarList = computed(() => {
  if (!sidebarFilterTokens.value.length) return nodes.value;
  return nodes.value.filter((n) =>
    matchesWorkspaceTokens(
      `${n.label} ${n.summary} ${n.type} ${n.id}`,
      sidebarFilterTokens.value,
    ),
  );
});

/** Tab3 顶层：每个 Structured Data 库对应一个父节点（发布后） */
const workspaceDatabaseNodes = computed(() => {
  const raw = nodes.value.filter((n) => n.type === 'database');
  if (!sidebarFilterTokens.value.length) return raw;
  return raw.filter((n) =>
    matchesWorkspaceTokens(`${n.label} ${n.summary} ${n.id}`, sidebarFilterTokens.value),
  );
});

function isWorkspaceSubtreeNode(n: KnowledgeNode): boolean {
  if (n.type === 'database') return true;
  return n.id.startsWith('db-workspace-') && n.id.includes('-doc-');
}

/** 工作区下登记的文档子节点（database 父节点下的 document） */
function isWorkspaceDocumentChild(n: KnowledgeNode): boolean {
  return (
    n.type === 'document' && n.id.startsWith('db-workspace-') && n.id.includes('-doc-')
  );
}

function knowledgeNodeColorHex(n: KnowledgeNode): string {
  if (n.type === 'database') return KN_GRAPH_DB;
  if (isWorkspaceDocumentChild(n)) return KN_GRAPH_DOC;
  return KN_GRAPH_OTHER;
}

function ghostNodeIdFromChunk(chunkId: string): string {
  return `__ghost__${chunkId.replace(/[^a-zA-Z0-9_-]/g, '_')}`;
}

function resetSimilarityView(): void {
  similarityLayoutEnabled.value = false;
  similarityNeighbors.value = [];
  similarityCenterId.value = '';
  similarFetchError.value = '';
}

function onGraphNodeClicked(nodeId: string): void {
  if (nodeId.startsWith('__ghost__')) return;
  selectedId.value = nodeId;
}

async function loadSimilarForSelected(nodeId: string): Promise<void> {
  const id = nodeId.trim();
  if (!id) return;
  similarFetchBusy.value = true;
  similarFetchError.value = '';
  try {
    const res = await fetchKnowledgeSimilarNodes(id, 14);
    similarityCenterId.value = res.center_node_id;
    similarityNeighbors.value = res.neighbors ?? [];
  } catch (e) {
    similarFetchError.value = formatContractError(e);
    similarityNeighbors.value = [];
    similarityCenterId.value = '';
  } finally {
    similarFetchBusy.value = false;
  }
}

const visualGraphNodes = computed((): KnowledgeGraphNode3D[] => {
  const paint = (n: KnowledgeNode): KnowledgeGraphNode3D => ({
    ...n,
    z: typeof n.z === 'number' ? n.z : 14 + (n.id.length % 9),
    __kColor: knowledgeNodeColorHex(n),
  });

  const base = nodes.value.map(paint);

  if (
    !similarityLayoutEnabled.value ||
    !similarityCenterId.value ||
    !similarityNeighbors.value.length
  ) {
    return base;
  }

  const centerId = similarityCenterId.value;
  const neighbors = similarityNeighbors.value;
  const nCount = Math.max(neighbors.length, 1);
  const pos = new Map<string, { x: number; y: number; z: number }>();
  pos.set(centerId, { x: 0, y: 0, z: 0 });

  neighbors.forEach((nb, i) => {
    const sim = typeof nb.similarity === 'number' ? nb.similarity : 0;
    const r = SIMILARITY_RADIUS_MAX * (1 - sim + 0.05);
    const angle = (2 * Math.PI * i) / nCount;
    const x = r * Math.cos(angle);
    const y = r * Math.sin(angle);
    const z = ((i % 9) - 4) * 4.5;
    const gid = nb.optional_graph_node_id?.trim() || '';
    if (gid) {
      pos.set(gid, { x, y, z });
    } else {
      pos.set(ghostNodeIdFromChunk(nb.chunk_id), { x, y, z });
    }
  });

  const mapped = base.map((node) => {
    const p = pos.get(node.id);
    if (!p) return node;
    return {
      ...node,
      ...p,
      fx: p.x,
      fy: p.y,
      fz: p.z,
      __kColor: knowledgeNodeColorHex(node),
    };
  });

  const ghostExtras: KnowledgeGraphNode3D[] = [];
  for (const nb of neighbors) {
    if (nb.optional_graph_node_id?.trim()) continue;
    const gid = ghostNodeIdFromChunk(nb.chunk_id);
    const p = pos.get(gid);
    if (!p) continue;
    ghostExtras.push({
      id: gid,
      label: nb.label.length > 80 ? `${nb.label.slice(0, 77)}…` : nb.label,
      type: 'entity',
      x: p.x,
      y: p.y,
      z: p.z,
      fx: p.x,
      fy: p.y,
      fz: p.z,
      summary: '',
      __ghost: true,
      __kColor: '#94a3b8',
      metadata: {
        ghost_chunk_id: nb.chunk_id,
        similarity: nb.similarity,
      },
    });
  }

  return [...mapped, ...ghostExtras];
});

const visualLinks = computed(() => {
  const raw = links.value;
  if (
    !similarityLayoutEnabled.value ||
    !similarityCenterId.value ||
    !similarityNeighbors.value.length
  ) {
    return raw;
  }
  const center = similarityCenterId.value;
  const seen = new Set<string>();
  const out: Array<{ source: string; target: string }> = [];
  for (const l of raw) {
    const k = `${l.source}\u0000${l.target}`;
    if (!seen.has(k)) {
      seen.add(k);
      out.push(l);
    }
  }
  for (const nb of similarityNeighbors.value) {
    const tid = nb.optional_graph_node_id?.trim() || ghostNodeIdFromChunk(nb.chunk_id);
    const k = `${center}\u0000${tid}`;
    if (!seen.has(k)) {
      seen.add(k);
      out.push({ source: center, target: tid });
    }
  }
  return out;
});

/** 某工作区父节点下的登记文档（子节点），用于侧栏嵌套展示 */
function workspaceDocumentsForParent(parentId: string): KnowledgeNode[] {
  const prefix = `${parentId}-doc-`;
  return nodes.value.filter((n) => n.id.startsWith(prefix) && n.type === 'document');
}

/** 抽取行级节点等（排除已归入工作区子树的节点，避免侧栏重复） */
const sidebarOtherNodes = computed(() =>
  nodesForSidebarList.value.filter((n) => !isWorkspaceSubtreeNode(n)),
);

async function hydrateGraphFromRest(): Promise<void> {
  const prevSelected = selectedId.value;
  resetSimilarityView();
  const graph = await fetchKnowledgeSnapshot(GRAPH_SNAPSHOT_ID);
  nodes.value = [];
  links.value = [];
  graph.nodes.forEach((node) => upsertNode(node));
  graph.links.forEach((link) => upsertLink(link));
  latestGraphVersion.value = graph.version;
  if (prevSelected && nodes.value.some((n) => n.id === prevSelected)) {
    selectedId.value = prevSelected;
  } else {
    selectedId.value = graph.nodes[0]?.id ?? '';
  }
}

async function resyncKnowledgeAfterReconnect(): Promise<void> {
  /** 与服务端快照对拍：若 REST 返回的版本低于断开前本地已见版本，仍以后端为准并提示观测（Gate-3）。 */
  const versionBeforeResync = latestGraphVersion.value;
  streamStatus.value = 'Knowledge stream · REST resync…';
  try {
    await hydrateGraphFromRest();
    graphBootstrapError.value = '';
    const v = latestGraphVersion.value;
    if (versionBeforeResync > 0 && v < versionBeforeResync) {
      streamStatus.value = `Knowledge stream · 已对齐 REST v${v}（断开前曾为 v${versionBeforeResync}，以服务快照为准）`;
    } else {
      streamStatus.value = `Knowledge stream · connected · REST v${v}`;
    }
  } catch (err) {
    graphBootstrapError.value = formatContractError(err);
    streamStatus.value = `REST resync · ${formatContractError(err)}`;
  }
}

function normalizeNode(nextNode: KnowledgeNode): KnowledgeNode {
  const fallbackIndex = nodes.value.length;
  return {
    ...nextNode,
    metadata:
      nextNode.metadata && typeof nextNode.metadata === 'object' ? nextNode.metadata : undefined,
    type:
      nextNode.type === 'meeting' ||
      nextNode.type === 'document' ||
      nextNode.type === 'insight' ||
      nextNode.type === 'entity' ||
      nextNode.type === 'database'
        ? nextNode.type
        : 'insight',
    x: typeof nextNode.x === 'number' ? nextNode.x : 20 + ((fallbackIndex * 17) % 60),
    y: typeof nextNode.y === 'number' ? nextNode.y : 20 + ((fallbackIndex * 23) % 60),
    ...(typeof nextNode.z === 'number' ? { z: nextNode.z } : {}),
    summary: nextNode.summary ?? '',
  };
}

function upsertNode(nextNode: KnowledgeNode) {
  const normalized = normalizeNode(nextNode);
  const idx = nodes.value.findIndex((n) => n.id === nextNode.id);
  if (idx === -1) {
    nodes.value.push(normalized);
    return;
  }
  nodes.value[idx] = { ...nodes.value[idx], ...normalized };
}

function upsertLink(nextLink: { source: string; target: string }) {
  if (!nextLink.source || !nextLink.target) return;
  const exist = links.value.some(
    (l) => l.source === nextLink.source && l.target === nextLink.target,
  );
  if (!exist) {
    links.value.push(nextLink);
  }
}

/** WS 全量快照：以服务端版本为准，重置本地图（Phase 3 / 重连一致）。 */
function replaceGraphFromBatch(
  version: number,
  nextNodes: KnowledgeNode[],
  nextLinks: Array<{ source: string; target: string }>,
) {
  resetSimilarityView();
  latestGraphVersion.value = version;
  nodes.value = [];
  links.value = [];
  nextNodes.forEach((node) => upsertNode(node));
  nextLinks.forEach((link) => upsertLink(link));
}

/** 增量：丢弃明显落后版本；允许同一 graph_version 的多条 upsert 连续应用（WS 一次广播多节点）。 */
function applyIncrementalGraphVersion(version: number): boolean {
  if (isStaleGraphVersion(latestGraphVersion.value, version)) return false;
  latestGraphVersion.value = mergeGraphVersionCursor(latestGraphVersion.value, version);
  return true;
}

onMounted(async () => {
  graphBootstrapLoading.value = true;
  graphBootstrapError.value = '';
  try {
    await hydrateGraphFromRest();
  } catch (err) {
    graphBootstrapError.value = formatContractError(err);
  } finally {
    graphBootstrapLoading.value = false;
  }

  wsClient = new KnowledgeWsClient(
    getKnowledgeWsUrl(),
    (event) => {
      if (event.type === 'graph.node.upsert') {
        if (!applyIncrementalGraphVersion(event.payload.version)) return;
        upsertNode(event.payload.node);
      }
      if (event.type === 'graph.link.upsert') {
        if (!applyIncrementalGraphVersion(event.payload.version)) return;
        upsertLink(event.payload.link);
      }
      if (event.type === 'graph.batch') {
        if (event.payload.version < latestGraphVersion.value) return;
        replaceGraphFromBatch(
          event.payload.version,
          event.payload.nodes,
          event.payload.links,
        );
      }
    },
    (reason) => {
      streamStatus.value = `Contract / WS · ${reason}`;
    },
    (status) => {
      if (status === 'connected') {
        heartbeatStatus.value = 'Heartbeat active';
        if (knowledgeWsSeenConnected.value) {
          void resyncKnowledgeAfterReconnect();
        } else {
          knowledgeWsSeenConnected.value = true;
          streamStatus.value = 'Knowledge stream · connected';
        }
        return;
      }
      if (status === 'connecting') {
        streamStatus.value = 'Knowledge stream · reconnecting...';
        return;
      }
      if (status.startsWith('reconnecting:')) {
        const attempt = status.split(':')[1] ?? '';
        streamStatus.value = `Knowledge stream · reconnecting (${attempt})`;
        return;
      }
      if (status === 'reconnect_exhausted') {
        streamStatus.value = 'Knowledge stream · disconnected';
        return;
      }
      if (status === 'error') {
        streamStatus.value = 'Knowledge stream · connection error';
        return;
      }
      if (status.startsWith('pong:')) {
        const ms = status.split(':')[1] ?? '0';
        heartbeatStatus.value = `Heartbeat · ${ms}ms`;
        return;
      }
      if (status === 'heartbeat_timeout') {
        heartbeatStatus.value = 'Heartbeat timeout';
      }
    },
  );
  wsClient.connect();
});

let similarDebounce: ReturnType<typeof setTimeout> | null = null;
watch(
  () => selectedId.value,
  (id) => {
    if (similarDebounce) clearTimeout(similarDebounce);
    const trimmed = (id ?? '').trim();
    if (!trimmed) {
      resetSimilarityView();
      return;
    }
    similarDebounce = setTimeout(() => {
      similarDebounce = null;
      void loadSimilarForSelected(trimmed);
    }, 180);
  },
);

onBeforeUnmount(() => {
  if (similarDebounce) clearTimeout(similarDebounce);
  wsClient?.close();
});

const selectedNode = computed(() => nodes.value.find((n) => n.id === selectedId.value));

const graphFootSelectedPreview = computed(() => {
  const t = selectedNode.value?.label?.trim() ?? '';
  if (!t) return '';
  return t.length <= 42 ? t : `${t.slice(0, 39)}…`;
});

const graphShowEmptyState = computed(
  () => !graphBootstrapLoading.value && !graphBootstrapError.value && nodes.value.length === 0,
);

const graphShowStatusFoot = computed(
  () => !graphBootstrapLoading.value && nodes.value.length > 0,
);

const deleteKnowledgeBusy = ref(false);

/** 侧栏多选（与图谱选中 selectedId 独立：勾选用于批量删除） */
const selectedKnowledgeNodeIds = ref<string[]>([]);
const lastKnowledgeFlatIndex = ref<number | null>(null);
const bulkKnowledgeDeleteBusy = ref(false);

const knowledgeSidebarRowsOrdered = computed((): KnowledgeNode[] => {
  const out: KnowledgeNode[] = [];
  for (const p of workspaceDatabaseNodes.value) {
    out.push(p);
    out.push(...workspaceDocumentsForParent(p.id));
  }
  for (const n of sidebarOtherNodes.value) {
    out.push(n);
  }
  return out;
});

function knowledgeIndexInOrdered(id: string): number {
  return knowledgeSidebarRowsOrdered.value.findIndex((n) => n.id === id);
}

function isKnowledgeNodeSelected(id: string): boolean {
  return selectedKnowledgeNodeIds.value.includes(id);
}

function toggleKnowledgeNodeId(id: string): void {
  if (selectedKnowledgeNodeIds.value.includes(id)) {
    selectedKnowledgeNodeIds.value = selectedKnowledgeNodeIds.value.filter((x) => x !== id);
  } else {
    selectedKnowledgeNodeIds.value = [...selectedKnowledgeNodeIds.value, id];
  }
}

function clearKnowledgeNodeSelection(): void {
  selectedKnowledgeNodeIds.value = [];
}

function selectAllKnowledgeSidebarNodes(): void {
  selectedKnowledgeNodeIds.value = knowledgeSidebarRowsOrdered.value.map((n) => n.id);
}

function onKnowledgeSidebarKeyFocus(nodeId: string): void {
  selectedId.value = nodeId;
  lastKnowledgeFlatIndex.value = knowledgeIndexInOrdered(nodeId);
}

function onKnowledgeSidebarActivate(nodeId: string, ev: MouseEvent): void {
  if ((ev.target as HTMLElement).closest('label.kn-node-check')) return;
  selectedId.value = nodeId;
  const idx = knowledgeIndexInOrdered(nodeId);
  if (idx < 0) return;
  if (ev.shiftKey && lastKnowledgeFlatIndex.value !== null) {
    const a = Math.min(lastKnowledgeFlatIndex.value, idx);
    const b = Math.max(lastKnowledgeFlatIndex.value, idx);
    const slice = knowledgeSidebarRowsOrdered.value.slice(a, b + 1).map((n) => n.id);
    selectedKnowledgeNodeIds.value = [...new Set([...selectedKnowledgeNodeIds.value, ...slice])];
    ev.preventDefault();
    return;
  }
  if (ev.metaKey || ev.ctrlKey) {
    toggleKnowledgeNodeId(nodeId);
  }
  lastKnowledgeFlatIndex.value = idx;
}

watch(
  nodes,
  () => {
    const valid = new Set(nodes.value.map((n) => n.id));
    selectedKnowledgeNodeIds.value = selectedKnowledgeNodeIds.value.filter((id) => valid.has(id));
  },
  { deep: true },
);

async function bulkDeleteSelectedKnowledgeNodes(): Promise<void> {
  const ids = selectedKnowledgeNodeIds.value.map((x) => x.trim()).filter(Boolean);
  if (!ids.length || bulkKnowledgeDeleteBusy.value) return;
  const ok = window.confirm(`确定从知识网络删除 ${ids.length} 个节点？相连的边将一并移除。`);
  if (!ok) return;
  bulkKnowledgeDeleteBusy.value = true;
  graphBootstrapError.value = '';
  try {
    for (const nid of ids) {
      await deleteKnowledgeNode(nid);
    }
    selectedKnowledgeNodeIds.value = [];
    await hydrateGraphFromRest();
    streamStatus.value = `Knowledge stream · 批量删除完成 · REST v${latestGraphVersion.value}`;
  } catch (err) {
    graphBootstrapError.value = formatContractError(err);
  } finally {
    bulkKnowledgeDeleteBusy.value = false;
  }
}

async function removeSelectedNode() {
  const nid = selectedId.value.trim();
  if (!nid || deleteKnowledgeBusy.value) return;
  const label = selectedNode.value?.label ?? nid;
  const isDbParent = selectedNode.value?.type === 'database';
  const ok = window.confirm(
    isDbParent
      ? `从知识网络中删除工作区「${label}」？\n其下所有登记文档子节点将一并移除。`
      : `从知识网络中删除节点「${label}」？\n与之相连的边会一并移除。`,
  );
  if (!ok) return;
  deleteKnowledgeBusy.value = true;
  graphBootstrapError.value = '';
  try {
    await deleteKnowledgeNode(nid);
    await hydrateGraphFromRest();
    streamStatus.value = `Knowledge stream · removed node · REST v${latestGraphVersion.value}`;
  } catch (err) {
    graphBootstrapError.value = formatContractError(err);
  } finally {
    deleteKnowledgeBusy.value = false;
  }
}

const aiAssistBusy = ref(false);
const lastRagHint = ref('');

function clipText(s: string, maxLen: number): string {
  const t = s.trim();
  if (!t) return '';
  return t.length <= maxLen ? t : `${t.slice(0, maxLen)}…`;
}

async function sendMessage() {
  const text = aiInput.value.trim();
  if (!text || aiAssistBusy.value) return;
  chats.value.push({ role: 'user', text });
  aiInput.value = '';
  aiAssistBusy.value = true;
  try {
    lastRagHint.value = '';
    let ragBlock = '';
    try {
      const { chunks, chunk_count } = await retrieveKnowledgeChunks(text, 8);
      if (chunk_count > 0 && chunks.length) {
        const method = chunks[0]?.method ?? 'unknown';
        lastRagHint.value = `RAG · ${chunks.length} chunks · ${method}`;
        ragBlock = [
          '以下为从已抽取文档向量库检索到的相关片段（优先级按 relevance 排序），请结合图谱结构一并参考：',
          ...chunks.map((c, i) => {
            const head = `[#${i + 1}] id=${c.chunk_id} relevance=${c.relevance}`;
            return `${head}\n${clipText(c.content, 900)}`;
          }),
        ].join('\n\n');
      }
    } catch {
      lastRagHint.value = 'RAG · 检索不可用（已仅用图谱上下文）';
    }
    const snapshot = nodes.value
      .slice(0, 18)
      .map((n) => `${n.label} (${n.type}): ${n.summary}`)
      .join('\n');
    const edgesBrief = links.value
      .slice(0, 24)
      .map((e) => `${e.source} → ${e.target}`)
      .join('； ');
    const system = [
      '你是知识网络分析助手：根据图中的节点摘要、连线关系以及（若有）向量库检索片段回答问题；输出简洁、可操作，可用中文作答。',
      snapshot ? `节点节选：\n${snapshot}` : '',
      edgesBrief ? `关系节选：${edgesBrief}` : '',
      `图谱上下文：版本 v${latestGraphVersion.value}`,
      ragBlock || '',
    ]
      .filter(Boolean)
      .join('\n\n');
    const msgs: { role: 'system' | 'user' | 'assistant'; content: string }[] = [
      { role: 'system', content: system },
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
</script>

<template>
  <section class="knowledge-page">
    <aside class="left">
      <div class="title">Knowledge Network</div>
      <div v-if="props.workspaceNavigate" class="workspace-crosslinks" aria-label="模块跳转">
        <button
          type="button"
          class="link-pill"
          @click="
            props.workspaceNavigate?.(
              'maidx',
              selectedNode?.label?.trim() ? { search: selectedNode.label.trim() } : undefined,
            )
          "
        >
          Structured Data · 入库
        </button>
        <button
          type="button"
          class="link-pill ghost"
          @click="
            props.workspaceNavigate?.('realtime', {
              mergeSearch: true,
              search: selectedNode?.label,
            })
          "
        >
          Voice To Task · 协作台
        </button>
      </div>
      <p v-if="graphBootstrapLoading" class="boot-hint">正在加载 REST 图谱快照…</p>
      <p v-else-if="graphBootstrapError" class="boot-error" role="alert">{{ graphBootstrapError }}</p>
      <div class="search stack">
        <input
          v-model="localNodeRefine"
          placeholder="Combine with header search · filter nodes…"
          aria-label="知识侧栏追加筛选关键字"
          autocomplete="off"
        />
        <p v-if="sidebarFilterTokens.length" class="filter-pill">
          Active: {{ sidebarFilterTokens.join(' · ') }}
        </p>
      </div>
      <div v-if="knowledgeSidebarRowsOrdered.length" class="kn-bulk-toolbar">
        <span class="kn-bulk-meta">已选 {{ selectedKnowledgeNodeIds.length }} 个节点</span>
        <button type="button" class="kn-bulk-btn" @click="selectAllKnowledgeSidebarNodes">全选侧栏</button>
        <button
          type="button"
          class="kn-bulk-btn"
          :disabled="!selectedKnowledgeNodeIds.length"
          @click="clearKnowledgeNodeSelection"
        >
          清除
        </button>
        <button
          type="button"
          class="kn-bulk-btn danger"
          :disabled="!selectedKnowledgeNodeIds.length || bulkKnowledgeDeleteBusy"
          @click="bulkDeleteSelectedKnowledgeNodes"
        >
          {{ bulkKnowledgeDeleteBusy ? '删除中…' : '批量删除' }}
        </button>
      </div>
      <div class="section">
        <div class="section-title">数据工作区（每库 = 独立 RAG Agent）</div>
        <p v-if="!workspaceDatabaseNodes.length" class="sidebar-hint subtle">
          尚无已发布的工作区。请在 Structured Data（Tab2）完成入库与抽取后，点击「同步到知识网络」生成父节点；此处将展示多个数据库对应的顶层节点。
        </p>
        <template v-else>
          <div
            v-for="p in workspaceDatabaseNodes"
            :key="p.id"
            class="workspace-tree-block"
          >
            <div class="kn-sidebar-row">
              <label class="kn-node-check" @click.stop>
                <input
                  type="checkbox"
                  :checked="isKnowledgeNodeSelected(p.id)"
                  :aria-label="`选择节点 ${p.label}`"
                  @change="toggleKnowledgeNodeId(p.id)"
                />
              </label>
              <button
                type="button"
                class="source-item workspace-parent kn-sidebar-item"
                :class="{ active: selectedId === p.id }"
                @click="onKnowledgeSidebarActivate(p.id, $event)"
                @keydown.enter.prevent="onKnowledgeSidebarKeyFocus(p.id)"
                @keydown.space.prevent="onKnowledgeSidebarKeyFocus(p.id)"
              >
                <div class="name">{{ p.label }}</div>
                <div class="meta">DATABASE · 工作区父节点</div>
              </button>
            </div>
            <div v-if="workspaceDocumentsForParent(p.id).length" class="workspace-nested">
              <div v-for="c in workspaceDocumentsForParent(p.id)" :key="c.id" class="kn-sidebar-row nested">
                <label class="kn-node-check" @click.stop>
                  <input
                    type="checkbox"
                    :checked="isKnowledgeNodeSelected(c.id)"
                    :aria-label="`选择节点 ${c.label}`"
                    @change="toggleKnowledgeNodeId(c.id)"
                  />
                </label>
                <button
                  type="button"
                  class="source-item workspace-child kn-sidebar-item"
                  :class="{ active: selectedId === c.id }"
                  @click="onKnowledgeSidebarActivate(c.id, $event)"
                  @keydown.enter.prevent="onKnowledgeSidebarKeyFocus(c.id)"
                  @keydown.space.prevent="onKnowledgeSidebarKeyFocus(c.id)"
                >
                  <div class="name">{{ c.label }}</div>
                  <div class="meta">DOC · 库内数据源</div>
                </button>
              </div>
            </div>
          </div>
        </template>
      </div>
      <div class="section">
        <div class="section-title">其他图谱节点</div>
        <p
          v-if="nodes.length && sidebarFilterTokens.length && !sidebarOtherNodes.length && !workspaceDatabaseNodes.length"
          class="sidebar-empty-filter"
          role="status"
        >
          暂无与筛选匹配的节点；请调整顶栏或侧栏关键字。
        </p>
        <p
          v-else-if="nodes.length && sidebarFilterTokens.length && !sidebarOtherNodes.length && workspaceDatabaseNodes.length"
          class="sidebar-empty-filter subtle"
          role="status"
        >
          当前筛选下仅有工作区节点；已显示于上方。
        </p>
        <div v-for="n in sidebarOtherNodes" :key="n.id" class="kn-sidebar-row">
          <label class="kn-node-check" @click.stop>
            <input
              type="checkbox"
              :checked="isKnowledgeNodeSelected(n.id)"
              :aria-label="`选择节点 ${n.label}`"
              @change="toggleKnowledgeNodeId(n.id)"
            />
          </label>
          <button
            type="button"
            class="source-item kn-sidebar-item"
            :class="{ active: n.id === selectedId }"
            @click="onKnowledgeSidebarActivate(n.id, $event)"
            @keydown.enter.prevent="onKnowledgeSidebarKeyFocus(n.id)"
            @keydown.space.prevent="onKnowledgeSidebarKeyFocus(n.id)"
          >
            <div class="name">{{ n.label }}</div>
            <div class="meta">{{ n.type.toUpperCase() }}</div>
          </button>
        </div>
      </div>
      <div class="section" v-if="selectedNode">
        <div class="section-title">Node Details</div>
        <div class="detail-card">
          <h3>{{ selectedNode.label }}</h3>
          <p>{{ selectedNode.summary }}</p>
          <p v-if="similarFetchBusy" class="similar-status">正在检索向量相似邻居…</p>
          <p v-else-if="similarFetchError" class="similar-status err">{{ similarFetchError }}</p>
          <div v-else-if="similarityNeighbors.length" class="similar-list-block">
            <div class="similar-list-title">相似节点（余弦）</div>
            <ul class="similar-list">
              <li v-for="nb in similarityNeighbors" :key="nb.chunk_id">
                <div class="sim-row-head">
                  <span class="sim-score">{{ (nb.similarity * 100).toFixed(1) }}%</span>
                  <span class="sim-target">{{ nb.optional_graph_node_id || nb.chunk_id }}</span>
                </div>
                <div class="sim-label">{{ nb.label }}</div>
              </li>
            </ul>
          </div>
          <div class="detail-actions">
            <button
              type="button"
              class="btn-node-delete"
              :disabled="deleteKnowledgeBusy || graphBootstrapLoading"
              @click="removeSelectedNode"
            >
              {{ deleteKnowledgeBusy ? '删除中…' : '从知识网络删除' }}
            </button>
          </div>
        </div>
      </div>
    </aside>

    <main class="center">
      <div class="overlay-top">
        <div class="upload-box">
          <p>Click to upload or drag and drop</p>
          <small>PDF, DOCX, TXT, CSV (Max 50MB)</small>
        </div>
        <div class="ops">
          <button>⤢</button>
          <button>⇪</button>
          <button>⚙</button>
        </div>
      </div>
      <div class="graph">
        <ForceGraph3D
          :nodes="visualGraphNodes"
          :links="visualLinks"
          :focused-node-id="selectedId"
          @node-click="onGraphNodeClicked($event)"
        />
        <div v-if="graphBootstrapLoading" class="graph-busy-overlay" aria-busy="true">
          <span>载入图谱快照…</span>
        </div>
        <div v-else-if="graphShowEmptyState" class="graph-empty-overlay" role="status">
          <p class="graph-empty-title">图谱尚无节点</p>
          <p class="graph-empty-sub">
            在 Structured Data 完成抽取并成功写回后，节点与连线会经 WebSocket 增量出现；左上角可看到 REST 快照版本对齐情况。
          </p>
        </div>
        <footer
          v-else-if="graphShowStatusFoot"
          class="graph-overlay-foot"
          aria-label="图谱版本与选中状态"
        >
          <span class="graph-version-pill">graph_version {{ latestGraphVersion }}</span>
          <span class="graph-count-line">{{ nodes.length }} nodes · {{ links.length }} links</span>
          <span v-if="selectedId" class="graph-hint">
            3D 中放大 · {{ graphFootSelectedPreview || selectedId }}
          </span>
          <span v-else class="graph-hint graph-hint-muted">点击画布或侧栏条目以选中节点</span>
          <label v-if="similarityNeighbors.length" class="sim-layout-toggle">
            <input
              v-model="similarityLayoutEnabled"
              type="checkbox"
              :disabled="similarFetchBusy"
            />
            <span>相似度球面布局</span>
          </label>
        </footer>
      </div>
    </main>

    <aside class="right">
      <div class="right-head">AI Assistant</div>
      <div class="right-meta">
        <div v-if="lastRagHint" class="rag-line">{{ lastRagHint }}</div>
        <div class="stream-status">{{ streamStatus }}</div>
        <div class="stream-status heartbeat">{{ heartbeatStatus }}</div>
      </div>
      <div class="messages">
        <div v-for="(m, i) in chats" :key="i" :class="['bubble', m.role]">{{ m.text }}</div>
      </div>
      <div class="input-row">
        <input v-model="aiInput" placeholder="Ask follow-up questions..." @keydown.enter.prevent="sendMessage" />
        <button type="button" @click="sendMessage" :disabled="aiAssistBusy">➤</button>
      </div>
    </aside>
  </section>
</template>

<style scoped>
.knowledge-page {
  height: 100%;
  display: grid;
  grid-template-columns: 320px 1fr 360px;
  background: var(--accent);
  overflow: hidden;
  min-height: 0;
  /* 与 3D 节点配色对齐（侧栏描边 / 列表提示） */
  --kn-graph-db: #111827;
  --kn-graph-doc: #0d9488;
  --kn-graph-other: #64748b;
}
.left,.center,.right { min-height: 0; min-width: 0; }
.left {
  background: var(--bg);
  border-right: 1px solid var(--line);
  padding: 16px;
  overflow-x: hidden;
  overflow-y: auto;
}
.title { font-size: 24px; font-weight: 600; letter-spacing: -.4px; margin-bottom: 10px; color: var(--text); }

.workspace-crosslinks {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-bottom: 12px;
}

.link-pill {
  border-radius: 999px;
  border: 1px solid var(--line);
  background: var(--accent);
  color: var(--text);
  font-size: 10px;
  font-weight: 600;
  padding: 6px 10px;
  cursor: pointer;
  letter-spacing: 0.03em;
}

.link-pill:hover {
  border-color: var(--primary);
  color: var(--primary);
}

.link-pill.ghost {
  background: transparent;
}
.search input {
  width: 100%;
  border: 1px solid var(--line);
  border-radius: var(--radius-sm);
  padding: 8px 10px;
  font-size: 12px;
  background: var(--bg);
  color: var(--text);
}

.search.stack {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.filter-pill {
  margin: 0;
  font-size: 10px;
  line-height: 1.35;
  color: var(--muted);
  word-break: break-word;
}

.sidebar-empty-filter {
  margin: 0 0 8px;
  font-size: 11px;
  line-height: 1.35;
  color: var(--text-subtle);
}

.kn-bulk-toolbar {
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
.kn-bulk-meta {
  font-size: 11px;
  font-weight: 600;
  color: var(--text-subtle);
  flex: 1 1 120px;
  min-width: 0;
}
.kn-bulk-btn {
  border-radius: 8px;
  border: 1px solid var(--line);
  background: var(--bg);
  font-size: 11px;
  font-weight: 600;
  padding: 5px 10px;
  cursor: pointer;
  color: var(--text);
}
.kn-bulk-btn:hover:not(:disabled) {
  border-color: var(--primary);
  color: var(--primary);
}
.kn-bulk-btn:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}
.kn-bulk-btn.danger {
  border-color: color-mix(in srgb, var(--danger) 45%, var(--line));
  background: color-mix(in srgb, var(--danger) 7%, transparent);
  color: var(--danger);
}
.kn-sidebar-row {
  display: flex;
  align-items: stretch;
  gap: 6px;
  margin-bottom: 6px;
}
.kn-sidebar-row.nested {
  margin-bottom: 4px;
}
.kn-node-check {
  display: flex;
  align-items: flex-start;
  padding-top: 10px;
  flex-shrink: 0;
  cursor: pointer;
}
.kn-node-check input {
  width: 16px;
  height: 16px;
  accent-color: var(--primary);
  cursor: pointer;
}
.kn-sidebar-item {
  flex: 1;
  min-width: 0;
}
.section { margin-top: 18px; }
.boot-hint { margin: 0 0 10px; font-size: 11px; color: var(--muted); }
.boot-error {
  margin: 0 0 10px;
  font-size: 11px;
  color: var(--danger);
  line-height: 1.35;
}
.section-title {
  font-size: 10px;
  text-transform: uppercase;
  letter-spacing: .9px;
  color: var(--muted);
  font-weight: 700;
  margin-bottom: 6px;
}

.workspace-tree-block {
  margin-bottom: 12px;
}

.workspace-tree-block:last-child {
  margin-bottom: 0;
}

.workspace-nested {
  margin-top: 4px;
  margin-left: 14px;
  padding-left: 12px;
  border-left: 2px solid var(--line);
}

.workspace-parent.source-item {
  margin-bottom: 4px;
}

.workspace-child.source-item {
  margin-bottom: 4px;
  padding-left: 12px;
}

.sidebar-hint.subtle {
  font-size: 11px;
  line-height: 1.45;
  color: var(--muted);
  margin: 0 0 10px;
}

.source-item {
  width: 100%;
  text-align: left;
  border: 1px solid transparent;
  border-left: 3px solid transparent;
  background: var(--bg);
  border-radius: 9px;
  padding: 10px;
  margin-bottom: 6px;
  cursor: pointer;
}
.source-item.active {
  border-color: var(--line);
  border-left-color: var(--kn-graph-other);
}
.workspace-parent {
  border-left-color: transparent;
}
.workspace-parent.active {
  border-left-color: var(--kn-graph-db);
}
.workspace-child.active {
  border-left-color: var(--kn-graph-doc);
}
.name { font-size: 12px; font-weight: 600; color: var(--text); }
.meta { font-size: 10px; color: var(--muted); margin-top: 2px; letter-spacing: .6px; }
.detail-card {
  background: var(--bg);
  border: 1px solid var(--line);
  border-radius: var(--radius-lg);
  padding: 12px;
}
.detail-card h3 { margin: 0 0 8px; font-size: 20px; letter-spacing: -.3px; color: var(--text); }
.detail-card p { margin: 0; color: var(--muted); font-size: 12px; line-height: 1.45; }
.similar-status {
  margin-top: 10px;
  font-size: 11px;
  color: var(--muted);
}
.similar-status.err {
  color: var(--danger);
}
.similar-list-block {
  margin-top: 12px;
  padding-top: 12px;
  border-top: 1px solid var(--line);
}
.similar-list-title {
  font-size: 10px;
  font-weight: 700;
  letter-spacing: 0.06em;
  text-transform: uppercase;
  color: var(--muted);
  margin-bottom: 8px;
}
.similar-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 8px;
  max-height: 220px;
  overflow: auto;
}
.similar-list li {
  font-size: 11px;
  line-height: 1.35;
  color: var(--text-subtle);
}
.sim-row-head {
  display: flex;
  align-items: baseline;
  gap: 8px;
  flex-wrap: wrap;
}
.sim-score {
  font-variant-numeric: tabular-nums;
  font-weight: 700;
  color: var(--rag-text);
  flex: none;
}
.sim-target {
  font-family: ui-monospace, monospace;
  font-size: 10px;
  word-break: break-all;
  color: var(--text-subtle);
}
.sim-label {
  margin-top: 4px;
  color: var(--muted);
  font-size: 10px;
}
.detail-actions {
  margin-top: 12px;
  padding-top: 12px;
  border-top: 1px solid var(--line);
}
.btn-node-delete {
  width: 100%;
  border-radius: var(--radius-md);
  border: 1px solid color-mix(in srgb, var(--danger) 45%, var(--line));
  background: color-mix(in srgb, var(--danger) 8%, transparent);
  color: var(--danger);
  font-size: 12px;
  font-weight: 600;
  padding: 9px 10px;
  cursor: pointer;
}
.btn-node-delete:hover:not(:disabled) {
  background: color-mix(in srgb, var(--danger) 14%, transparent);
}
.btn-node-delete:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
.center {
  position: relative;
  background: var(--accent);
  border-right: 1px solid var(--line);
  min-height: 0;
  overflow: hidden;
}
.overlay-top { position: absolute; left: 22px; right: 22px; top: 18px; z-index: 2; display: flex; justify-content: space-between; align-items: flex-start; }
.upload-box {
  border: 1px dashed var(--line-strong);
  border-radius: var(--radius-lg);
  padding: 12px 16px;
  background: var(--bg);
}
.upload-box p { margin: 0; font-size: 12px; font-weight: 600; color: var(--text); }
.upload-box small { display: block; margin-top: 3px; font-size: 10px; color: var(--muted); letter-spacing: .6px; }
.ops { display: flex; gap: 8px; }
.ops button {
  width: 34px;
  height: 34px;
  border-radius: 999px;
  border: 1px solid var(--line);
  background: var(--bg);
  cursor: pointer;
  color: var(--muted);
}
.ops button:hover { color: var(--text); background: var(--accent); }
.graph {
  position: absolute;
  inset: 14px;
  border-radius: var(--radius-lg);
  border: 1px solid var(--line);
  background: radial-gradient(var(--line) 1px, transparent 1px), var(--surface-graph);
  background-size: 24px 24px, auto;
  overflow: hidden;
  box-shadow: 0 1px 0 rgba(17, 24, 39, 0.04);
}

.graph-busy-overlay,
.graph-empty-overlay {
  position: absolute;
  inset: 0;
  z-index: 2;
  display: grid;
  place-items: center;
  pointer-events: none;
  padding: 20px;
  text-align: center;
  background: color-mix(in srgb, var(--surface-graph) 88%, transparent);
}

.graph-busy-overlay {
  font-size: 12px;
  font-weight: 600;
  color: var(--muted);
}

.graph-empty-title {
  margin: 0 0 8px;
  font-size: 14px;
  font-weight: 600;
  color: var(--text);
}

.graph-empty-sub {
  margin: 0;
  max-width: 320px;
  font-size: 11px;
  line-height: 1.55;
  color: var(--muted);
}

.graph-overlay-foot {
  position: absolute;
  left: 10px;
  right: 10px;
  bottom: 10px;
  z-index: 2;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px 12px;
  padding: 8px 10px;
  border-radius: var(--radius-md);
  border: 1px solid var(--line);
  background: color-mix(in srgb, var(--bg) 92%, transparent);
  backdrop-filter: blur(10px);
  font-size: 10px;
  line-height: 1.35;
  color: var(--text-subtle);
  pointer-events: none;
}

.graph-version-pill {
  display: inline-flex;
  align-items: center;
  padding: 2px 8px;
  border-radius: 999px;
  background: var(--surface-muted);
  color: var(--label-slate);
  font-weight: 700;
  letter-spacing: 0.03em;
  text-transform: uppercase;
}

.graph-count-line {
  font-variant-numeric: tabular-nums;
  font-weight: 600;
}

.graph-hint {
  flex: 1 1 160px;
  min-width: 0;
}

.graph-hint-muted {
  color: var(--muted);
}

.sim-layout-toggle {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  margin-left: auto;
  font-size: 10px;
  font-weight: 600;
  color: var(--text-subtle);
  cursor: pointer;
  pointer-events: auto;
  user-select: none;
}

.sim-layout-toggle input {
  accent-color: var(--primary);
}

@media (prefers-reduced-motion: reduce) {
  .graph-overlay-foot {
    backdrop-filter: none;
  }
}
.right {
  background: var(--surface-subtle);
  display: grid;
  grid-template-rows: 56px auto minmax(0, 1fr) auto;
  min-width: 0;
  min-height: 0;
  overflow: hidden;
}
.right-meta { display: grid; grid-template-rows: auto auto auto; border-bottom: 1px solid var(--line); background: var(--bg); }
.rag-line {
  padding: 6px 14px;
  font-size: 10px;
  font-weight: 600;
  letter-spacing: 0.06em;
  text-transform: uppercase;
  color: var(--rag-text);
  background: var(--rag-bg);
  border-bottom: 1px solid var(--rag-line);
}
.stream-status {
  padding: 8px 14px;
  font-size: 11px;
  color: var(--muted);
  border-bottom: 1px solid var(--line);
  background: var(--bg);
}
.stream-status.heartbeat { color: var(--text-subtle); }
.right-head {
  height: 56px;
  border-bottom: 1px solid var(--line);
  background: var(--bg);
  display: flex;
  align-items: center;
  padding: 0 16px;
  font-size: 14px;
  font-weight: 600;
  color: var(--text);
}
.messages {
  overflow: auto;
  padding: 14px;
  display: flex;
  flex-direction: column;
  gap: 10px;
  align-items: stretch;
  min-height: 0;
  min-width: 0;
  background: transparent;
}
.bubble {
  box-sizing: border-box;
  max-width: min(100%, 28rem);
  width: fit-content;
  border-radius: 16px;
  padding: 10px 12px;
  font-size: 12px;
  line-height: 1.45;
  color: var(--text);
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
  background: var(--bg);
  border: 1px solid var(--line);
  border-top-left-radius: 5px;
}
.input-row {
  border-top: 1px solid var(--line);
  background: var(--bg);
  padding: 10px;
  display: grid;
  grid-template-columns: 1fr 30px;
  gap: 8px;
}
.input-row input {
  border: 1px solid var(--line);
  border-radius: var(--radius-md);
  font-size: 12px;
  padding: 8px 10px;
  color: var(--text);
}
.input-row button { border: 0; border-radius: var(--radius-sm); background: var(--primary); color: var(--on-primary); cursor: pointer; }
.input-row button:hover { filter: brightness(0.94); }
</style>
