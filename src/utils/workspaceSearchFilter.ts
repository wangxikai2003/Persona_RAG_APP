/** 顶栏筛选：拆成空格分词 AND 命中（中英大小写不敏感）。 */
export function normalizeWorkspaceTokens(combinedRaw: string): string[] {
  return combinedRaw
    .trim()
    .toLowerCase()
    .split(/\s+/)
    .map((t) => t.trim())
    .filter(Boolean);
}

/** 每一段 token 均需出现在 haystack 的子串命中中。 */
export function matchesWorkspaceTokens(haystack: string, tokens: string[]): boolean {
  if (!tokens.length) return true;
  const h = haystack.toLowerCase();
  return tokens.every((tok) => h.includes(tok));
}
