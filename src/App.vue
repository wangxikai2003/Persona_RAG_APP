<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue';
import AppHeader from './components/AppHeader.vue';
import KnowledgeTab from './tabs/KnowledgeTab.vue';
import MaidxTab from './tabs/MaidxTab.vue';
import RealtimeTab from './tabs/RealtimeTab.vue';
import {
  WORKSPACE_QUERY_STORAGE_KEY,
  WORKSPACE_TAB_STORAGE_KEY,
  type WorkspaceNavigateFn,
  type WorkspaceTabId,
  type WorkspaceNavigateOptions,
} from './workspace/navigation';

const activeTab = ref<WorkspaceTabId>('realtime');
/** 顶栏「Search Persona」与各 Tab 侧栏检索联动。 */
const workspaceSearch = ref('');

const workspaceNavigate: WorkspaceNavigateFn = (tab, opts?: WorkspaceNavigateOptions) => {
  activeTab.value = tab;
  if (opts?.search !== undefined && String(opts.search).trim() !== '') {
    const fragment = String(opts.search).trim();
    if (opts.mergeSearch && workspaceSearch.value.trim()) {
      workspaceSearch.value = `${workspaceSearch.value.trim()} ${fragment}`.trim();
    } else {
      workspaceSearch.value = fragment;
    }
  }
};

onMounted(() => {
  try {
    const savedTab = sessionStorage.getItem(WORKSPACE_TAB_STORAGE_KEY);
    if (savedTab === 'realtime' || savedTab === 'maidx' || savedTab === 'knowledge') {
      activeTab.value = savedTab;
    }
    const savedQ = sessionStorage.getItem(WORKSPACE_QUERY_STORAGE_KEY);
    if (savedQ !== null) {
      workspaceSearch.value = savedQ;
    }
  } catch {
    /* ignore */
  }
});

watch([activeTab, workspaceSearch], () => {
  try {
    sessionStorage.setItem(WORKSPACE_TAB_STORAGE_KEY, activeTab.value);
    sessionStorage.setItem(WORKSPACE_QUERY_STORAGE_KEY, workspaceSearch.value);
  } catch {
    /* ignore */
  }
});

const tabComponent = computed(() => {
  if (activeTab.value === 'maidx') {
    return MaidxTab;
  }
  if (activeTab.value === 'knowledge') {
    return KnowledgeTab;
  }
  return RealtimeTab;
});
</script>

<template>
  <div class="app-shell">
    <AppHeader v-model:active-tab="activeTab" v-model:workspace-search="workspaceSearch" />
    <main class="app-main app-bg">
      <div class="tab-viewport">
        <component
          :is="tabComponent"
          :workspace-search="workspaceSearch"
          :workspace-navigate="workspaceNavigate"
        />
      </div>
    </main>
  </div>
</template>
