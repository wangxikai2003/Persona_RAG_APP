import { describe, expect, it } from 'vitest';
import { isStaleGraphVersion, mergeGraphVersionCursor } from './knowledgeGraphVersion';

describe('knowledgeGraphVersion', () => {
  it('treats incoming < latest as stale', () => {
    expect(isStaleGraphVersion(10, 9)).toBe(true);
    expect(isStaleGraphVersion(10, 10)).toBe(false);
    expect(isStaleGraphVersion(10, 11)).toBe(false);
  });

  it('cursor bumps only forward for same-batch shared version upserts', () => {
    let latest = 4;
    const v = 5;
    expect(isStaleGraphVersion(latest, v)).toBe(false);
    latest = mergeGraphVersionCursor(latest, v);
    expect(latest).toBe(5);
    expect(isStaleGraphVersion(latest, v)).toBe(false);
    latest = mergeGraphVersionCursor(latest, v);
    expect(latest).toBe(5);
  });
});
