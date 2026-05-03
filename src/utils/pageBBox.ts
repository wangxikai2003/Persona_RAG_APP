/** 预览缺省占位（后端未返回页级 bbox 时与历史行为一致）。 */
export const DEFAULT_PREVIEW_PAGE_BBOX: [number, number, number, number] = [
  0.1, 0.2, 0.85, 0.45,
];

function isFiniteQuad(nums: number[]): nums is [number, number, number, number] {
  return nums.length >= 4 && nums.slice(0, 4).every((n) => Number.isFinite(n));
}

/** 规范化 0–1 归一化 bbox [x1,y1,x2,y2]；非法则返回 undefined。 */
export function coerceNormBBox4(raw: unknown): [number, number, number, number] | undefined {
  if (!Array.isArray(raw) || raw.length < 4) return undefined;
  const nums = raw.slice(0, 4).map((x) => Number(x));
  if (!isFiniteQuad(nums)) return undefined;
  return [nums[0], nums[1], nums[2], nums[3]];
}

/** 解析单页条目上的 bbox：`bbox` 优先，其次 `metadata.bbox` / `metadata.region`。 */
export function pagePreviewBBox(page: {
  bbox?: unknown;
  metadata?: Record<string, unknown>;
}): [number, number, number, number] {
  const direct = coerceNormBBox4(page.bbox);
  if (direct) return direct;
  const meta = page.metadata;
  if (meta && typeof meta === 'object') {
    const fromMeta = coerceNormBBox4(meta.bbox ?? meta.region);
    if (fromMeta) return fromMeta;
  }
  return [...DEFAULT_PREVIEW_PAGE_BBOX];
}
