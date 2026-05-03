/**
 * 将其它 App 导出的录音文件解码并重采样为 16kHz 单声道，按固定时长切成 WAV
 * 片段，供 Realtime WS `audio_chunk` 与麦克风分片同一套契约使用。
 */

export type RealtimeAudioChunk = {
  audioBase64: string;
  offsetMs: number;
  mimeType: string;
  sampleRate: number;
  channels: number;
};

/** 解码并重采样后的单声道浮点波形（与时间轴 chunk.offsetMs 一致） */
export type DecodedMonoAudio = {
  pcm: Float32Array;
  sampleRate: number;
};

const DEFAULT_TARGET_RATE = 16_000;
const DEFAULT_CHUNK_MS = 400;
/** 防止异常长文件占满内存与 WS */
const MAX_DURATION_SEC = 3 * 60 * 60;

/**
 * 用 audio 元数据快速估计时长（与 decode 独立，用于 UI 总时长显示）。
 */
export function probeAudioFileDurationMs(file: File): Promise<number | null> {
  const url = URL.createObjectURL(file);
  return new Promise((resolve) => {
    const audio = document.createElement('audio');
    audio.preload = 'metadata';
    const finish = (ms: number | null) => {
      URL.revokeObjectURL(url);
      resolve(ms);
    };
    audio.addEventListener(
      'loadedmetadata',
      () => {
        const d = audio.duration;
        finish(Number.isFinite(d) ? Math.round(d * 1000) : null);
      },
      { once: true },
    );
    audio.addEventListener('error', () => finish(null), { once: true });
    audio.src = url;
  });
}

function floatTo16BitPCM(input: Float32Array): Int16Array {
  const out = new Int16Array(input.length);
  for (let i = 0; i < input.length; i++) {
    const x = Math.max(-1, Math.min(1, input[i]));
    out[i] = x < 0 ? x * 0x8000 : x * 0x7fff;
  }
  return out;
}

export function encodeWavMonoPcm16(pcm16: Int16Array, sampleRate: number): ArrayBuffer {
  const numChannels = 1;
  const bitsPerSample = 16;
  const blockAlign = (numChannels * bitsPerSample) / 8;
  const byteRate = sampleRate * blockAlign;
  const dataSize = pcm16.byteLength;
  const buffer = new ArrayBuffer(44 + dataSize);
  const view = new DataView(buffer);
  const writeStr = (offset: number, s: string) => {
    for (let i = 0; i < s.length; i++) view.setUint8(offset + i, s.charCodeAt(i));
  };
  writeStr(0, 'RIFF');
  view.setUint32(4, 36 + dataSize, true);
  writeStr(8, 'WAVE');
  writeStr(12, 'fmt ');
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true);
  view.setUint16(22, numChannels, true);
  view.setUint32(24, sampleRate, true);
  view.setUint32(28, byteRate, true);
  view.setUint16(32, blockAlign, true);
  view.setUint16(34, bitsPerSample, true);
  writeStr(36, 'data');
  view.setUint32(40, dataSize, true);
  new Uint8Array(buffer, 44).set(new Uint8Array(pcm16.buffer, pcm16.byteOffset, pcm16.byteLength));
  return buffer;
}

function arrayBufferToBase64(buf: ArrayBuffer): string {
  const bytes = new Uint8Array(buf);
  let binary = '';
  for (let i = 0; i < bytes.length; i++) binary += String.fromCharCode(bytes[i]);
  return btoa(binary);
}

/**
 * 解码并重采样为单声道浮点波形（仅此一次解码，可同时用于推流分片与 `<audio>` 回放）。
 */
export async function decodeAudioFileMono(
  file: File,
  targetSampleRate: number = DEFAULT_TARGET_RATE,
): Promise<DecodedMonoAudio> {
  const arrayBuffer = await file.arrayBuffer();
  const ctx = new AudioContext();
  let decoded: AudioBuffer;
  try {
    decoded = await ctx.decodeAudioData(arrayBuffer.slice(0));
  } finally {
    await ctx.close();
  }

  if (!Number.isFinite(decoded.duration) || decoded.duration <= 0) {
    throw new Error('无法解析该音频时长（文件可能损坏或格式不受支持）。');
  }
  if (decoded.duration > MAX_DURATION_SEC) {
    throw new Error(`导入音频过长（上限约 ${MAX_DURATION_SEC / 3600} 小时），请裁剪后再试。`);
  }

  const frameCount = Math.ceil(decoded.duration * targetSampleRate) + 4;
  const offline = new OfflineAudioContext(1, frameCount, targetSampleRate);
  const src = offline.createBufferSource();
  src.buffer = decoded;
  src.connect(offline.destination);
  src.start(0);
  const rendered = await offline.startRendering();
  const channel = rendered.getChannelData(0);
  if (!channel.length) {
    throw new Error('解码后无有效采样数据。');
  }

  return { pcm: channel, sampleRate: targetSampleRate };
}

/** 浏览器 `<audio>` 对原始容器（如部分 m4a/webm）支持不稳定；统一用 WAV 保证可播且与时间轴对齐。 */
export function monoAudioToReplayWavBlob(decoded: DecodedMonoAudio): Blob {
  const pcm = floatTo16BitPCM(decoded.pcm);
  const buf = encodeWavMonoPcm16(pcm, decoded.sampleRate);
  return new Blob([buf], { type: 'audio/wav' });
}

/**
 * 将已解码的单声道波形按 chunkMs 切成 WAV base64 分片（不重解码）。
 */
export async function* iterateMonoAudioAsWavChunks(
  decoded: DecodedMonoAudio,
  options?: { chunkMs?: number },
): AsyncGenerator<RealtimeAudioChunk> {
  const chunkMs = options?.chunkMs ?? DEFAULT_CHUNK_MS;
  const targetSampleRate = decoded.sampleRate;
  const channel = decoded.pcm;
  const framesPerChunk = Math.max(1, Math.floor((chunkMs / 1000) * targetSampleRate));

  for (let start = 0; start < channel.length; start += framesPerChunk) {
    const end = Math.min(start + framesPerChunk, channel.length);
    const slice = channel.subarray(start, end);
    const pcm16 = floatTo16BitPCM(slice);
    const wav = encodeWavMonoPcm16(pcm16, targetSampleRate);
    const offsetMs = Math.round((start / targetSampleRate) * 1000);
    yield {
      audioBase64: arrayBufferToBase64(wav),
      offsetMs,
      mimeType: 'audio/wav',
      sampleRate: targetSampleRate,
      channels: 1,
    };
  }
}

/**
 * 解码音频文件并重采样为 targetSampleRate 单声道，按 chunkMs 输出 WAV base64 分片。
 */
export async function* iterateFileAsWavChunks(
  file: File,
  options?: { chunkMs?: number; targetSampleRate?: number },
): AsyncGenerator<RealtimeAudioChunk> {
  const targetSampleRate = options?.targetSampleRate ?? DEFAULT_TARGET_RATE;
  const decoded = await decodeAudioFileMono(file, targetSampleRate);
  yield* iterateMonoAudioAsWavChunks(decoded, options);
}
