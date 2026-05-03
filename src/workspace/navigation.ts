/** 顶栏 Tab 与全局搜索联动（App 壳注入，各 Tab 可选消费） */

export type WorkspaceTabId = 'realtime' | 'maidx' | 'knowledge';

export type WorkspaceNavigateOptions = {
  /** 写入顶栏全局搜索，用于各 Tab 列表/字幕过滤 */
  search?: string;
  /** true：追加空格拼接到当前搜索词之后 */
  mergeSearch?: boolean;
};

export type WorkspaceNavigateFn = (
  tab: WorkspaceTabId,
  opts?: WorkspaceNavigateOptions,
) => void;

export const WORKSPACE_TAB_STORAGE_KEY = 'memosync_workspace_tab';
export const WORKSPACE_QUERY_STORAGE_KEY = 'memosync_workspace_query';
