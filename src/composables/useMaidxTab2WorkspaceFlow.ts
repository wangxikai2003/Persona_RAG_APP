import { computed, type ComputedRef, type Ref } from 'vue';

/** 允许传入 ref 或 computed，避免与 MaidxTab 中混用 ref/computed 的类型冲突 */
type BoolSource = Ref<boolean> | ComputedRef<boolean>;

/** Tab2 工作区主线：数据源 → 登记 → 检索（含向量化）→ 显式同步 Tab3 图谱 */
export const TAB2_WORKSPACE_FLOW_STEP_META = [
  {
    id: 'sources',
    label: '准备数据源',
    short: '数据源',
  },
  {
    id: 'catalog',
    label: '入库登记',
    short: '登记',
  },
  {
    id: 'rag',
    label: '检索与对话',
    short: '查询',
  },
  {
    id: 'graph',
    label: '同步知识网络',
    short: '图谱',
  },
] as const;

export type Tab2WorkspaceFlowInputs = {
  registeredDocCount: ComputedRef<number>;
  stagedFileCount: ComputedRef<number>;
  ragTurnCount: ComputedRef<number>;
  ragSessionCount: ComputedRef<number>;
  publishEligible: BoolSource;
  ragBusy: BoolSource;
  uploadLoading: BoolSource;
  extractLoading: BoolSource;
  publishBusy: BoolSource;
  hasDatabase: BoolSource;
};

export type FlowStepUiState = 'past' | 'here' | 'upcoming';

/**
 * Tab2 「结构化数据」与 Tab3 联动的编排：单一状态源，映射 UI 与禁用说明。
 */
export function useMaidxTab2WorkspaceFlow(input: Tab2WorkspaceFlowInputs) {
  /**
   * 用户当前应聚焦的环节下标（0–3）。
   * 门槛与后端契约无关；「同步图谱」始终在环节 3，未满足时用文案说明原因。
   */
  const workspaceFlowActiveIndex = computed(() => {
    if (!input.hasDatabase.value) return 0;
    const reg = input.registeredDocCount.value;
    const staged = input.stagedFileCount.value;
    const turns = input.ragTurnCount.value;

    if (reg === 0 && staged === 0) return 0;
    if (reg === 0 && staged > 0) return 1;
    if (reg > 0 && turns === 0) return 2;
    return 3;
  });

  const workspaceFlowRailStates = computed((): FlowStepUiState[] => {
    const cur = workspaceFlowActiveIndex.value;
    return [0, 1, 2, 3].map((i) => {
      if (i < cur) return 'past';
      if (i === cur) return 'here';
      return 'upcoming';
    });
  });

  /** 当前环节下的单行说明（与左侧进度轨对齐，替代散落长段落）。 */
  const workspaceFlowBanner = computed(() => {
    const turns = input.ragTurnCount.value;
    const eligible = input.publishEligible.value;
    const busyPrep = input.uploadLoading.value || input.extractLoading.value;
    const busyQ = input.ragBusy.value && !busyPrep;

    const idx = workspaceFlowActiveIndex.value;

    if (idx === 0) {
      return 'Step ①：在本页加入待分析文件（拖拽或选取）；不向 Tab3 写任何内容。';
    }
    if (idx === 1) {
      return 'Step ②：在中间栏点击「运行查询」会先上传并完成登记目录；仍为本地与目录数据，不写图谱。';
    }
    if (idx === 2) {
      if (busyPrep) return '（进行中）正在为所选或刚上传的文件建立向量，随后检索…';
      if (busyQ) return '（进行中）检索与生成回答…';
      return 'Step ③：在中间栏发起「运行查询」即可完成向量化与 RAG；可选下方 SQLite。查询与抽取不会自动同步到图谱。';
    }
    // graph step
    if (eligible)
      return 'Step ④：点此「同步到知识网络」。图谱仅存登记侧的库与文档元数据（父子 contains），不包含会话或聊天记录。';
    return `Step ④：开放平台同步前请先满足：本库≥2 个会话，或当前会话≥2 轮「运行_query」（当前 ${input.ragSessionCount.value} 会话 / ${turns} 轮）。仍为显式写入，查询路径不会触碰图谱。`;
  });

  const syncToKnowledgeTooltip = computed(() => {
    if (!input.hasDatabase.value) return '请先选择并进入一个数据库工作区';
    if (input.publishBusy.value) return '正在同步…';
    if (!input.publishEligible.value) {
      return `${workspaceFlowBanner.value} 图谱仅含登记目录与库元数据，不含对话内容。`;
    }
    return '将当前库的登记文档发布为 Tab3 父节点与子文档（contains）。查询与抽取不会自动写入。';
  });

  /** 图谱同步按钮不可用时的短语（与 toast/title 一致）。 */
  const syncToKnowledgeBlockedReason = computed(() => {
    if (!input.hasDatabase.value) return '未选择数据库';
    if (input.publishBusy.value) return '同步进行中';
    if (!input.publishEligible.value)
      return '需≥2 会话或当前会话≥2 轮查询';
    return '';
  });

  const centerRunQueryBusyHint = computed(() => {
    if (input.uploadLoading.value) return '正在上传并完成登记…';
    if (input.extractLoading.value) return '正在为文档建立向量（抽取）…';
    if (input.ragBusy.value) return '正在检索并生成回答…';
    return '';
  });

  const centerRunQueryDisabledReason = computed(() => {
    if (!input.hasDatabase.value) return '请先选择数据库';
    if (input.ragBusy.value) return '上次查询尚在执行';
    return '';
  });

  /** 中间栏「运行查询」指针悬停说明 */
  const runCenterQueryTooltip = computed(() => {
    if (!input.hasDatabase.value) return centerRunQueryDisabledReason.value;
    if (input.ragBusy.value || input.uploadLoading.value || input.extractLoading.value)
      return centerRunQueryBusyHint.value || '链路执行中…';
    return '依左侧进度：可先完成上传/勾选，再在查询中触发向量化与 RAG（不会写入 Tab3；仅「同步」会发布图谱）。';
  });

  return {
    workspaceFlowActiveIndex,
    workspaceFlowRailStates,
    workspaceFlowBanner,
    syncToKnowledgeTooltip,
    syncToKnowledgeBlockedReason,
    centerRunQueryBusyHint,
    centerRunQueryDisabledReason,
    runCenterQueryTooltip,
  };
}
