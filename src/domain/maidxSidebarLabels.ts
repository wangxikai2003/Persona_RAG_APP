/** MAIDX 左侧文档列表状态徽标文案（与设计稿 PROCESSING/COMPLETED 等对齐）。 */
export function formatMaidxSidebarStatusLabel(raw: string): string {
  const s = (raw || '').toLowerCase();
  if (s === 'running' || s === 'queued' || s === 'created') return 'PROCESSING';
  if (s === 'succeeded' || s === 'done' || s === 'completed') return 'COMPLETED';
  if (s === 'failed' || s === 'error') return 'FAILED';
  if (s === 'uploaded') return 'STAGED';
  if (s === 'staged') return 'QUEUED';
  return raw ? raw.toUpperCase() : '—';
}
