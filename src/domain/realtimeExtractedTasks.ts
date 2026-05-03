export type ExtractedTaskSource = 'discussion' | 'assistant';

export type ExtractedTaskRow = {
  id: string;
  source: ExtractedTaskSource;
  /** UI 单行展示文案 */
  display: string;
  /** 讨论打点 id，可用于跳转字幕/回放 */
  noteId?: string;
};

export type DiscussionNoteBrief = {
  id: string;
  offsetMs: number;
  time: string;
  text: string;
};

export type AiMessageBrief = { role: string; text: string };

/**
 * 合并讨论笔记与助手编号/条目，供 Voice to Task 「Extracted Tasks」面板。
 * 先去重（按正文小写折叠空白），discussion 按时轴升序靠前。
 */
export function mergeRealtimeExtractedTasks(
  notes: DiscussionNoteBrief[],
  aiMessages: AiMessageBrief[],
  opts?: { maxItems?: number },
): ExtractedTaskRow[] {
  const max = opts?.maxItems ?? 18;
  const norm = (s: string) => s.replace(/\s+/g, ' ').trim().toLowerCase();
  const seen = new Set<string>();
  const out: ExtractedTaskRow[] = [];

  function dedupKeyForDiscussion(textBody: string) {
    return norm(textBody);
  }

  function dedupKeyForAssistant(line: string) {
    return norm(line);
  }

  function pushRow(row: ExtractedTaskRow, key: string) {
    const dedup = key.length >= 3 ? key : `short:${row.id}`;
    if (seen.has(dedup)) return false;
    seen.add(dedup);
    out.push(row);
    return true;
  }

  const sortedNotes = [...notes].sort((a, b) => a.offsetMs - b.offsetMs);
  for (const n of sortedNotes) {
    const body = n.text.trim();
    if (body.length < 2) continue;
    const key = dedupKeyForDiscussion(body);
    const display = `[${n.time}] ${body}`;
    pushRow(
      { id: `disc-${n.id}`, source: 'discussion', display, noteId: n.id },
      key,
    );
    if (out.length >= max) return out;
  }

  let aiLineSeq = 0;
  for (const m of aiMessages) {
    if (m.role !== 'ai' && m.role !== 'assistant') continue;
    for (const raw of m.text.split(/\r?\n/)) {
      const line = raw.trim();
      if (!line) continue;
      let item = '';
      if (/^\d+[\).\]]\s+/.test(line)) item = line.replace(/^\d+[\).\]]\s+/, '').trim();
      else if (/^[-*]\s+/.test(line)) item = line.replace(/^[-*]\s+/, '').trim();
      else continue;
      const key = dedupKeyForAssistant(item);
      if (!pushRow({ id: `ai-${aiLineSeq++}`, source: 'assistant', display: item }, key))
        continue;
      if (out.length >= max) return out;
    }
  }

  return out;
}
