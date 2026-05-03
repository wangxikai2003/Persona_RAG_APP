import { describe, expect, it } from 'vitest';
import {
  DEFAULT_PREVIEW_PAGE_BBOX,
  coerceNormBBox4,
  pagePreviewBBox,
} from './pageBBox';

describe('coerceNormBBox4', () => {
  it('accepts quad tuple', () => {
    expect(coerceNormBBox4([0, 0.1, 0.9, 1])).toEqual([0, 0.1, 0.9, 1]);
  });
  it('rejects short arrays', () => {
    expect(coerceNormBBox4([0, 1, 2])).toBeUndefined();
  });
  it('rejects NaN', () => {
    expect(coerceNormBBox4([0, 1, NaN, 3])).toBeUndefined();
  });
});

describe('pagePreviewBBox', () => {
  it('uses top-level bbox', () => {
    expect(pagePreviewBBox({ bbox: [0.05, 0.1, 0.95, 0.88] })).toEqual([
      0.05, 0.1, 0.95, 0.88,
    ]);
  });
  it('reads metadata.bbox', () => {
    expect(
      pagePreviewBBox({
        metadata: { bbox: [0.1, 0.2, 0.3, 0.4] },
      }),
    ).toEqual([0.1, 0.2, 0.3, 0.4]);
  });
  it('reads metadata.region as alias', () => {
    expect(
      pagePreviewBBox({
        metadata: { region: [1, 2, 3, 4] },
      }),
    ).toEqual([1, 2, 3, 4]);
  });
  it('defaults when missing', () => {
    expect(pagePreviewBBox({})).toEqual([...DEFAULT_PREVIEW_PAGE_BBOX]);
  });
});
