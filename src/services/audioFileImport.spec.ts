import { describe, expect, it } from 'vitest';
import { encodeWavMonoPcm16 } from './audioFileImport';

describe('encodeWavMonoPcm16', () => {
  it('writes RIFF WAVE PCM16 mono header matching sample payload', () => {
    const pcm = new Int16Array([1000, -1000]);
    const buf = encodeWavMonoPcm16(pcm, 16_000);
    const u8 = new Uint8Array(buf);
    expect(String.fromCharCode(...u8.subarray(0, 4))).toBe('RIFF');
    expect(String.fromCharCode(...u8.subarray(8, 12))).toBe('WAVE');
    expect(String.fromCharCode(...u8.subarray(36, 40))).toBe('data');
    expect(buf.byteLength).toBe(44 + 4);
    const dv = new DataView(buf);
    expect(dv.getUint32(24, true)).toBe(16_000);
    expect(dv.getUint16(20, true)).toBe(1);
    expect(dv.getUint16(22, true)).toBe(1);
  });
});
