type OnChunk = (chunk: {
  audioBase64: string;
  offsetMs: number;
  mimeType: string;
  sampleRate: number;
  channels: number;
}) => void;

type RtcHints = {
  mime_type?: string;
  sample_rate?: number;
  channels?: number;
  frame_ms?: number;
};

export class WebRtcCapture {
  private stream: MediaStream | null = null;
  private recorder: MediaRecorder | null = null;
  private startTs = 0;
  private sampleRate = 16000;
  private channels = 1;
  private mimeType = 'audio/webm;codecs=opus';
  private chunks: Blob[] = [];
  private rtcMimePreferred: string | null = null;
  /** 对齐后端 `rtc_config.frame_ms`，默认与 session/create 约定一致 */
  private frameMs = 200;

  /**
   * 对齐 `rtc_config`：浏览器仍输出容器轨（WebM/Opus 等），实际编码以每帧 `mime_type` 为准；
   * PCM16 转换与解码由后端/ASR 负责（参见后端 `pcm16_notes`）。
   */
  configureHints(rtc?: RtcHints | null) {
    const hint = rtc?.mime_type?.trim();
    this.rtcMimePreferred =
      hint && typeof MediaRecorder !== 'undefined' && MediaRecorder.isTypeSupported(hint)
        ? hint
        : null;
    if (rtc?.frame_ms != null && Number.isFinite(rtc.frame_ms)) {
      const fm = Math.round(rtc.frame_ms);
      if (fm >= 50 && fm <= 1000) {
        this.frameMs = fm;
      }
    }
  }

  private resolveMimeType(): string {
    const fallback = ['audio/webm;codecs=opus', 'audio/webm', 'audio/mp4'];
    const preferred = this.rtcMimePreferred ? [this.rtcMimePreferred, ...fallback] : fallback;
    const seen = new Set<string>();
    for (const candidate of preferred) {
      if (!candidate || seen.has(candidate)) continue;
      seen.add(candidate);
      if (typeof MediaRecorder !== 'undefined' && MediaRecorder.isTypeSupported(candidate)) {
        return candidate;
      }
    }
    return 'audio/webm';
  }

  async start(onChunk: OnChunk) {
    this.chunks = [];
    this.stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    this.mimeType = this.resolveMimeType();
    this.recorder = new MediaRecorder(this.stream, { mimeType: this.mimeType });
    this.startTs = Date.now();
    const trackSettings = this.stream.getAudioTracks()[0]?.getSettings();
    this.sampleRate = trackSettings?.sampleRate ?? 16000;
    this.channels = trackSettings?.channelCount ?? 1;

    this.recorder.ondataavailable = async (event) => {
      if (event.data.size === 0) return;
      this.chunks.push(event.data);
      const buffer = await event.data.arrayBuffer();
      const bytes = new Uint8Array(buffer);
      const binary = bytes.reduce((acc, b) => acc + String.fromCharCode(b), '');
      onChunk({
        audioBase64: btoa(binary),
        offsetMs: Date.now() - this.startTs,
        mimeType: event.data.type || this.recorder?.mimeType || this.mimeType,
        sampleRate: this.sampleRate,
        channels: this.channels,
      });
    };

    this.recorder.start(this.frameMs);
  }

  /**
   * Full recording blob after stop(); mime matches captured chunks when available.
   */
  getReplayBlob(): Blob | null {
    if (!this.chunks.length) return null;
    const type = this.chunks[this.chunks.length - 1]?.type || this.mimeType;
    return new Blob(this.chunks, { type: type || this.mimeType });
  }

  async stop(): Promise<void> {
    return new Promise((resolve) => {
      if (!this.recorder) {
        this.stream?.getTracks().forEach((track) => track.stop());
        this.stream = null;
        resolve();
        return;
      }
      const recorder = this.recorder;
      recorder.onstop = () => {
        this.recorder = null;
        this.stream?.getTracks().forEach((track) => track.stop());
        this.stream = null;
        resolve();
      };
      recorder.stop();
    });
  }
}
