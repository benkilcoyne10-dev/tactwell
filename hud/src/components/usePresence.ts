import { useEffect, useRef, useState } from "react";
import { FRAME_H, FRAME_W, lightLevel, motionShare, presence, screenBrightness, toGray } from "../presence";

const SAMPLE_MS = 700;
const MOVED = 0.04; // 4% of the frame changing is someone moving, not sensor noise

/** The station tablet's front camera as a presence and light sensor. Frames are 32x24 gray, compared in memory
 *  and dropped; nothing is stored or sent. Off unless `enabled` (station mode, the switch on, a secure address). */
export function usePresence(enabled: boolean, onArrive: () => void) {
  const [state, setState] = useState({ present: true, brightness: 1, live: false });
  const arrive = useRef(onArrive);
  arrive.current = onArrive;
  useEffect(() => {
    if (!enabled || !window.isSecureContext || !navigator.mediaDevices?.getUserMedia) return;
    let stream: MediaStream | null = null;
    let timer: number | undefined;
    let stopped = false;
    let prev: Uint8Array | null = null;
    let lastMotion = Date.now();
    const video = document.createElement("video");
    video.muted = true;
    video.playsInline = true;
    const canvas = document.createElement("canvas");
    canvas.width = FRAME_W;
    canvas.height = FRAME_H;
    const ctx = canvas.getContext("2d", { willReadFrequently: true });
    const sample = () => {
      if (!ctx || video.readyState < 2) return;
      ctx.drawImage(video, 0, 0, FRAME_W, FRAME_H);
      const gray = toGray(ctx.getImageData(0, 0, FRAME_W, FRAME_H).data);
      const now = Date.now();
      const moved = prev !== null && motionShare(prev, gray) >= MOVED;
      const p = presence({ moved, nowMs: now, lastMotionMs: lastMotion });
      if (moved) lastMotion = now;
      prev = gray;
      if (p.arrived) arrive.current();
      setState({ present: p.present, brightness: screenBrightness(lightLevel(gray)), live: true });
    };
    navigator.mediaDevices.getUserMedia({ video: { facingMode: "user", width: { ideal: 160 }, height: { ideal: 120 } }, audio: false })
      .then((s) => {
        if (stopped) { s.getTracks().forEach((t) => t.stop()); return; }
        stream = s;
        video.srcObject = s;
        void video.play();
        timer = window.setInterval(sample, SAMPLE_MS);
      })
      .catch(() => setState((x) => ({ ...x, live: false })));  // no camera or no permission: the screen just stays on
    return () => {
      stopped = true;
      window.clearInterval(timer);
      stream?.getTracks().forEach((t) => t.stop());
      video.srcObject = null;
      prev = null;
    };
  }, [enabled]);
  return state;
}
