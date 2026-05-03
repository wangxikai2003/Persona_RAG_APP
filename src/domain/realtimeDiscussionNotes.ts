/**
 * 「Key Discussion Points」时间轴会话（相对录制零点的毫秒）与纯文本推导。
 */

export function formatSessionWallClock(ms: number): string {
  const totalSec = Math.max(0, Math.floor(ms / 1000));
  const h = Math.floor(totalSec / 3600);
  const m = Math.floor((totalSec % 3600) / 60);
  const s = totalSec % 60;
  return `${String(h).padStart(2, '0')}:${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
}

export function composePlainText(html: string): string {
  return html.replaceAll(/<[^>]*>/g, '').replace(/\s+/g, ' ').trim();
}

export function hasComposableText(html: string): boolean {
  return composePlainText(html).length > 0;
}

export type AddDiscussionNoteDeniedReason = 'not_recording' | 'empty_compose';

/** 打点笔记前置条件：麦克风录制或外部文件导入会话进行中，且编辑器非空 */
export function explainAddDiscussionNoteDenied(opts: {
  discussionLive: boolean;
  html: string;
}): AddDiscussionNoteDeniedReason | null {
  if (!opts.discussionLive) {
    return 'not_recording';
  }
  if (!hasComposableText(opts.html)) {
    return 'empty_compose';
  }
  return null;
}
