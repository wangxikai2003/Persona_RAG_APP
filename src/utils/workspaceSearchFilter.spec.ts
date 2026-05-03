import { describe, expect, it } from 'vitest';
import { matchesWorkspaceTokens, normalizeWorkspaceTokens } from './workspaceSearchFilter';

describe('normalizeWorkspaceTokens', () => {
  it('trims and lowercases', () => {
    expect(normalizeWorkspaceTokens('  Foo BAR  ')).toEqual(['foo', 'bar']);
  });
  it('splits on whitespace', () => {
    expect(normalizeWorkspaceTokens('a\tb\nc')).toEqual(['a', 'b', 'c']);
  });
  it('returns empty for blank', () => {
    expect(normalizeWorkspaceTokens('   ')).toEqual([]);
  });
});

describe('matchesWorkspaceTokens', () => {
  it('matches when no tokens', () => {
    expect(matchesWorkspaceTokens('anything', [])).toBe(true);
  });
  it('requires every token (AND)', () => {
    expect(matchesWorkspaceTokens('hello world foo', ['hello', 'foo'])).toBe(true);
    expect(matchesWorkspaceTokens('hello world', ['hello', 'foo'])).toBe(false);
  });
  it('is case-insensitive', () => {
    expect(matchesWorkspaceTokens('Hello', ['hello'])).toBe(true);
  });
});
