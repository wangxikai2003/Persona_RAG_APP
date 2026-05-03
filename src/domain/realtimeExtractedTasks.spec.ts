import { describe, expect, it } from 'vitest';
import { mergeRealtimeExtractedTasks } from './realtimeExtractedTasks';

describe('mergeRealtimeExtractedTasks', () => {
  it('orders discussion notes by offsetMs and parses assistant bullets', () => {
    const rows = mergeRealtimeExtractedTasks(
      [
        { id: 'b', offsetMs: 2000, time: '00:00:02', text: 'Beta' },
        { id: 'a', offsetMs: 1000, time: '00:00:01', text: 'Alpha' },
      ],
      [{ role: 'ai', text: 'Prep:\n1) Ship build\n2) Fix CI\n- Docs' }],
      { maxItems: 10 },
    );
    expect(rows[0]?.display).toBe('[00:00:01] Alpha');
    expect(rows[1]?.display).toBe('[00:00:02] Beta');
    expect(rows.map((r) => r.display)).toContain('Ship build');
    expect(rows.map((r) => r.display)).toContain('Fix CI');
    expect(rows.map((r) => r.display)).toContain('Docs');
  });

  it('dedupes identical discussion text and assistant line', () => {
    const rows = mergeRealtimeExtractedTasks(
      [{ id: 'n1', offsetMs: 0, time: '00:00:00', text: 'Same item' }],
      [{ role: 'ai', text: '1) Same item' }],
    );
    expect(rows.length).toBe(1);
    expect(rows[0]?.source).toBe('discussion');
  });

  it('respects maxItems cap', () => {
    const many = Array.from({ length: 12 }, (_, i) => ({
      id: `n${i}`,
      offsetMs: i * 100,
      time: '00:00:00',
      text: `Task marker ${i}`, // ≥3 字符，避免被合并逻辑过滤
    }));
    const rows = mergeRealtimeExtractedTasks(many, [], { maxItems: 5 });
    expect(rows.length).toBe(5);
  });
});
