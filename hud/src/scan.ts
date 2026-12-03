// Pure helpers for Scan with the tablet: the size a camera frame is sent at.

export type ScanResult = {
  readable: boolean; summary: string; name?: string; kind?: string; from?: string;
  due?: string | null; total?: number | null; keydate?: boolean;
  proposals?: { date: string; line: string; mission: string; added: boolean }[];
};

/** A frame scaled so its long side is at most `max` px (the vision read needs no more), never upscaled. */
export function frameSize(w: number, h: number, max = 2000): { w: number; h: number } {
  const k = Math.min(1, max / Math.max(w, h, 1));
  return { w: Math.round(w * k), h: Math.round(h * k) };
}
