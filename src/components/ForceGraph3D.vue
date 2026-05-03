<script setup lang="ts">
import ForceGraph3DFactory from '3d-force-graph';
import { onBeforeUnmount, onMounted, ref, watch } from 'vue';

type GraphNode = {
  id: string;
  label: string;
  type: string;
  __kColor?: string;
  __ghost?: boolean;
  fx?: number;
  fy?: number;
  fz?: number;
};
type GraphLink = { source: string; target: string };

const props = withDefaults(
  defineProps<{
    nodes: GraphNode[];
    links: GraphLink[];
    /** 与侧栏选中同步：略放大当前节点，便于路演定位 */
    focusedNodeId?: string;
  }>(),
  { focusedNodeId: '' },
);

const emit = defineEmits<{ nodeClick: [nodeId: string] }>();

const containerRef = ref<HTMLElement | null>(null);
let graphInstance: any = null;
let resizeObserver: ResizeObserver | null = null;
let debounceTimer: ReturnType<typeof setTimeout> | null = null;
let windowResizeHandler: (() => void) | null = null;

/** 仿真结束后把节点钉在当前坐标，避免出现「永远在飘」的视觉噪音（仍可旋转画布查看）。 */
function pinSimulationNodes(): void {
  if (!graphInstance) return;
  try {
    const { nodes } = graphInstance.graphData() as {
      nodes: Array<{ x?: number; y?: number; z?: number; fx?: number; fy?: number; fz?: number }>;
    };
    if (!nodes?.length) return;
    for (const n of nodes) {
      if (
        typeof (n as { fx?: number }).fx === 'number' &&
        typeof (n as { fy?: number }).fy === 'number' &&
        typeof (n as { fz?: number }).fz === 'number'
      ) {
        continue;
      }
      const x = Number.isFinite(Number(n.x)) ? Number(n.x) : 0;
      const y = Number.isFinite(Number(n.y)) ? Number(n.y) : 0;
      const z = Number.isFinite(Number(n.z)) ? Number(n.z) : 0;
      n.fx = x;
      n.fy = y;
      n.fz = z;
    }
  } catch {
    /* ignore pin failure */
  }
}

function applyGraphSize() {
  if (!containerRef.value || !graphInstance) return;
  graphInstance
    .width(containerRef.value.clientWidth)
    .height(containerRef.value.clientHeight);
}

/** 力导较快收敛并在 onEngineStop 后钉死节点；大图略减小球体与线宽以降低 GPU 负载。 */
function applyAdaptivePerformance(nodeCount: number) {
  if (!graphInstance) return;
  graphInstance.warmupTicks(0).d3VelocityDecay(0.78).d3AlphaDecay(0.38).linkDirectionalParticles(0);
  if (nodeCount > 220) {
    graphInstance.nodeRelSize(3).linkWidth(0.35).cooldownTicks(36);
  } else if (nodeCount > 120) {
    graphInstance.nodeRelSize(3.5).linkWidth(0.45).cooldownTicks(42);
  } else {
    graphInstance.nodeRelSize(4).linkWidth(0.6).cooldownTicks(50);
  }
}

function applyFocusedNodeVal() {
  if (!graphInstance) return;
  const focus = (props.focusedNodeId ?? '').trim();
  graphInstance.nodeVal((node: { id?: string; __ghost?: boolean }) => {
    const id = node?.id != null ? String(node.id) : '';
    const ghost = Boolean(node?.__ghost);
    const base = ghost ? 0.72 : 1;
    if (focus && id === focus) return 2.35 * base;
    return base;
  });
}

function applyNodePaint() {
  if (!graphInstance) return;
  graphInstance.nodeColor((node: GraphNode) => {
    if (node.__ghost) return 'rgba(148, 163, 184, 0.58)';
    if (node.__kColor) return node.__kColor;
    return '#64748b';
  });
}

onMounted(() => {
  if (!containerRef.value) return;
  const factory = ForceGraph3DFactory as any;
  graphInstance = factory()(containerRef.value)
    .backgroundColor('#ffffff')
    .nodeLabel('label')
    .linkColor(() => '#cbd5e1')
    .enableNodeDrag(false)
    .linkDirectionalParticles(0)
    .onEngineStop(() => {
      pinSimulationNodes();
    })
    .onNodeClick((node: { id?: string }) => {
      const id = node?.id != null ? String(node.id) : '';
      if (id) emit('nodeClick', id);
    });
  applyNodePaint();
  applyGraphSize();
  applyGraphDataFromProps();

  resizeObserver = new ResizeObserver(() => {
    applyGraphSize();
  });
  resizeObserver.observe(containerRef.value);

  windowResizeHandler = () => applyGraphSize();
  window.addEventListener('resize', windowResizeHandler, { passive: true });
});

function dedupeNodes(nodes: GraphNode[]): GraphNode[] {
  const map = new Map<string, GraphNode>();
  for (const n of nodes) {
    map.set(n.id, n);
  }
  return [...map.values()];
}

function dedupeLinks(links: GraphLink[]): GraphLink[] {
  const seen = new Set<string>();
  const out: GraphLink[] = [];
  for (const l of links) {
    const key = `${String(l.source)}\u0000${String(l.target)}`;
    if (seen.has(key)) continue;
    seen.add(key);
    out.push(l);
  }
  return out;
}

function applyGraphDataFromProps() {
  if (!graphInstance) return;
  const nd = dedupeNodes(props.nodes);
  applyAdaptivePerformance(nd.length);
  graphInstance.graphData({
    nodes: nd,
    links: dedupeLinks(props.links),
  });
  applyNodePaint();
  applyFocusedNodeVal();
}

function scheduleGraphUpdate() {
  if (debounceTimer) {
    clearTimeout(debounceTimer);
  }
  const nodeCount = dedupeNodes(props.nodes).length;
  const delay =
    nodeCount > 220 ? 220 : nodeCount > 140 ? 160 : nodeCount > 80 ? 96 : 48;
  debounceTimer = setTimeout(() => {
    debounceTimer = null;
    applyGraphDataFromProps();
  }, delay);
}

watch(
  () => [props.nodes, props.links] as const,
  () => {
    scheduleGraphUpdate();
  },
  { deep: true },
);

watch(
  () => props.focusedNodeId,
  () => {
    applyFocusedNodeVal();
  },
);

onBeforeUnmount(() => {
  if (debounceTimer) {
    clearTimeout(debounceTimer);
    debounceTimer = null;
  }
  if (windowResizeHandler) {
    window.removeEventListener('resize', windowResizeHandler);
    windowResizeHandler = null;
  }
  resizeObserver?.disconnect();
  resizeObserver = null;
  if (graphInstance) {
    graphInstance.pauseAnimation?.();
    graphInstance._destructor?.();
    graphInstance.graphData({ nodes: [], links: [] });
    graphInstance = null;
  }
});
</script>

<template>
  <div ref="containerRef" class="fg3d"></div>
</template>

<style scoped>
.fg3d {
  width: 100%;
  height: 100%;
}
</style>
