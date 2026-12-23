import { NAME } from "./brand";
import { rms, toMono16k } from "./lib";

/** What went wrong with the mic, in words that say what to do. */
export function describeMicError(e: unknown): string {
  const err = e as DOMException;
  if (!window.isSecureContext) return `The mic needs a secure (https) address. Open ${NAME} through its Tailscale link.`;
  if (err?.name === "NotAllowedError" && /iPhone|iPad/.test(navigator.userAgent)) return "The microphone is off for this app. Allow it when the iPhone asks, or in Settings, Apps, Safari, Microphone. Then try again.";
  if (err?.name === "NotAllowedError") return "Microphone permission is blocked. Allow it in the browser's site settings, then try again.";
  if (err?.name === "NotFoundError") return "No microphone found on this device.";
  return `Microphone unavailable: ${err?.message ?? String(e)}`;
}

export type Mic = {
  /** resolves once sound can flow; rejects when the mic can't be had */
  ready: Promise<void>;
  /** call inside a tap: a phone may hold the sound back until then */
  wake: () => void;
  /** some sound has arrived */
  got: () => boolean;
  /** the last `seconds` so far, 16 kHz mono */
  soFar: (seconds: number) => Float32Array;
  /** closes the mic (also one still opening) and gives everything heard */
  stop: () => Promise<Float32Array>;
};

/** Open the mic. Call it straight from the press: the AudioContext must be made inside the gesture, or Android
 *  leaves it suspended and no sound ever flows. */
export function openMic(onSound: (level: number, ms: number) => void): Mic {
  const ctx = new AudioContext();
  void ctx.resume();
  const rate = ctx.sampleRate;
  const chunks: Float32Array[] = [];
  let stream: MediaStream | null = null, node: ScriptProcessorNode | null = null, stopped = false;
  const ready = navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true } }).then(async (s) => {
    if (stopped) { s.getTracks().forEach((t) => t.stop()); return; } // let go while the permission question was up
    stream = s;
    void ctx.resume();
    node = ctx.createScriptProcessor(4096, 1, 1);
    node.onaudioprocess = (e) => {
      const data = new Float32Array(e.inputBuffer.getChannelData(0));
      chunks.push(data);
      onSound(rms(data), (data.length / rate) * 1000);
    };
    ctx.createMediaStreamSource(s).connect(node);
    node.connect(ctx.destination);
  });
  return {
    ready, wake: () => void ctx.resume().catch(() => {}), got: () => chunks.length > 0,
    soFar: (seconds) => toMono16k(chunks.slice(-Math.ceil((seconds * rate) / 4096)), rate),
    stop: async () => {
      if (!stopped) {
        stopped = true;
        node?.disconnect();
        stream?.getTracks().forEach((t) => t.stop());
        await ctx.close().catch(() => {});
      }
      return toMono16k(chunks, rate);
    },
  };
}
