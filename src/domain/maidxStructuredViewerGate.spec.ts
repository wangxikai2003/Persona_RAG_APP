import { describe, expect, it } from 'vitest';
import type { ParseResultData } from '../types';
import { shouldShowMaidxStructuredViewer } from './maidxStructuredViewerGate';

function minimalParse(overrides: Partial<ParseResultData> = {}): ParseResultData {
  return {
    status: 'done',
    pages: [],
    tableData: { headers: [], rows: [] },
    extractedRows: [],
    confidence: 0,
    ...overrides,
  };
}

describe('shouldShowMaidxStructuredViewer', () => {
  it('requires successful parse and matching file names', () => {
    const ok = minimalParse({ status: 'done' });
    expect(shouldShowMaidxStructuredViewer(null, 'a.pdf', 'a.pdf')).toBe(false);
    expect(shouldShowMaidxStructuredViewer(ok, '', 'a.pdf')).toBe(false);
    expect(shouldShowMaidxStructuredViewer(ok, 'a.pdf', '')).toBe(false);
    expect(shouldShowMaidxStructuredViewer(minimalParse({ status: 'failed' }), 'a.pdf', 'a.pdf')).toBe(false);
    expect(shouldShowMaidxStructuredViewer(ok, 'a.pdf', 'b.pdf')).toBe(false);
    expect(shouldShowMaidxStructuredViewer(ok, 'a.pdf', 'a.pdf')).toBe(true);
  });
});
