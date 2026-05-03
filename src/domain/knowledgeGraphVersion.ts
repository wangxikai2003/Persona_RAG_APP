/**
 * 知识图谱 WS 事件上的 graph_version 合并规则（与后端广播一致）。
 *
 * 同一 WS 响应里可能连续推送多条 node_upsert / edge_upsert，且共享同一版本号；
 * 若要求「仅当 version > latest 才应用」，则除第一条外会被误丢弃。
 */

export function isStaleGraphVersion(currentLatest: number, incoming: number): boolean {
  return incoming < currentLatest;
}

/** 处理完一条非全量替换类事件后，将 latest 更新为 max(当前, 事件版本)。 */
export function mergeGraphVersionCursor(currentLatest: number, incoming: number): number {
  return Math.max(currentLatest, incoming);
}
