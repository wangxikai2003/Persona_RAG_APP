import { describe, expect, it } from 'vitest';
import { DEFAULT_API_INTERFACE_SETTINGS, validateApiInterfaceSettings } from './apiSettings';

describe('validateApiInterfaceSettings', () => {
  it('accepts defaults and empty overrides', () => {
    expect(validateApiInterfaceSettings(DEFAULT_API_INTERFACE_SETTINGS)).toEqual({ ok: true });
    expect(
      validateApiInterfaceSettings({
        ...DEFAULT_API_INTERFACE_SETTINGS,
        apiBaseUrl: '',
        llmBaseUrl: '   ',
      }),
    ).toEqual({ ok: true });
  });

  it('accepts api base as path prefix', () => {
    const r = validateApiInterfaceSettings({
      ...DEFAULT_API_INTERFACE_SETTINGS,
      apiBaseUrl: '/backend-api',
    });
    expect(r).toEqual({ ok: true });
  });

  it('rejects malformed absolute api base', () => {
    const r = validateApiInterfaceSettings({
      ...DEFAULT_API_INTERFACE_SETTINGS,
      apiBaseUrl: 'not-a-url',
    });
    expect(r.ok).toBe(false);
    if (!r.ok) expect(r.message).toContain('API Base URL');
  });

  it('rejects ftp LLM URL', () => {
    const r = validateApiInterfaceSettings({
      ...DEFAULT_API_INTERFACE_SETTINGS,
      llmBaseUrl: 'ftp://evil.example/chat',
    });
    expect(r.ok).toBe(false);
    if (!r.ok) expect(r.message).toContain('LLM');
  });
});
