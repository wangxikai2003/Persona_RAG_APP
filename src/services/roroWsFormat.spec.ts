import { describe, expect, it } from 'vitest';
import { formatRoroWsFailurePayload, formatRoroWsFailureSurface } from './roroWsFormat';

describe('formatRoroWsFailureSurface', () => {
  it('extracts code message and full request_id', () => {
    const surf = formatRoroWsFailureSurface({
      ok: false,
      request_id: 'req-full-uuid-here-1234',
      error: { code: 'VALIDATION_ERROR', message: 'bad payload' },
    });
    expect(surf.code).toBe('VALIDATION_ERROR');
    expect(surf.message).toBe('bad payload');
    expect(surf.requestId).toBe('req-full-uuid-here-1234');
    expect(surf.display).toContain('VALIDATION_ERROR');
    expect(surf.display).toContain('bad payload');
  });
});

describe('formatRoroWsFailurePayload', () => {
  it('matches surface.display', () => {
    const raw = {
      ok: false,
      request_id: 'abc',
      error: { code: 'X', message: 'y' },
    };
    expect(formatRoroWsFailurePayload(raw)).toBe(formatRoroWsFailureSurface(raw).display);
  });
});
