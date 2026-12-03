import { withToken } from "../api";

export type PhotoRef = { file: string; crop?: [number, number, number, number] };

/** URL for a photo of the house (served from data/home_photos, token-protected like the rest of the API). */
export function photoUrl(file: string): string {
  return withToken(`/api/home/photo/${encodeURIComponent(file.split("/").pop() ?? file)}`);
}

/** CSS that shows just the `crop` part (fractions x0, y0, x1, y1) of a photo, filling its box. */
export function cropStyle(ref: PhotoRef): React.CSSProperties {
  const [x0, y0, x1, y1] = ref.crop ?? [0, 0, 1, 1];
  const w = x1 - x0, h = y1 - y0;
  return {
    backgroundImage: `url("${photoUrl(ref.file)}")`,
    backgroundSize: `${100 / w}% ${100 / h}%`,
    backgroundPosition: `${w >= 1 ? 0 : (x0 / (1 - w)) * 100}% ${h >= 1 ? 0 : (y0 / (1 - h)) * 100}%`,
    backgroundRepeat: "no-repeat",
  };
}
