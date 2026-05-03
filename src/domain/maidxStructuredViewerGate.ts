import type { ParseResultData } from '../types';

/** 是否与当前选中文档对齐、可展示 PdfSideBySide（Run extract 成功后）。 */
export function shouldShowMaidxStructuredViewer(
  parseResult: ParseResultData | null,
  selectedDocFileName: string,
  lastParsedFileName: string,
): boolean {
  const pr = parseResult;
  if (!pr || pr.status === 'failed') return false;
  if (!selectedDocFileName.trim() || !lastParsedFileName.trim()) return false;
  return selectedDocFileName.trim() === lastParsedFileName.trim();
}
