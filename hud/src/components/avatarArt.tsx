import type { ReactNode } from "react";
import { T } from "../tokens";

/** The drawn avatars other than the product's mark (a chunk of their own: most screens never need it). */
const DRAWN: Record<string, ReactNode> = {
  leaf: (
    <>
      <path d="M7 25C7 13 15 6 26 6c0 11-7 19-19 19z" fill={T.sage} />
      <path d="M7 26C12 20 17 15 22 11" fill="none" stroke={T.ink} strokeWidth={1.4} strokeLinecap="round" />
    </>
  ),
  orbit: (
    <>
      <circle cx="16" cy="16" r="5" fill={T.glow} />
      <ellipse cx="16" cy="16" rx="13" ry="6" fill="none" stroke={T.text} strokeWidth={1.4} transform="rotate(-30 16 16)" />
      <circle cx="26" cy="9" r="2" fill={T.amber} />
    </>
  ),
  house: <path d="M4 15 16 5l12 10M8 13v14h16V13M13 27v-8h6v8" fill="none" stroke={T.glow} strokeWidth={2.4} strokeLinecap="round" strokeLinejoin="round" />,
  wave: (
    <g fill="none" stroke={T.glow} strokeWidth={2.6} strokeLinecap="round">
      <path d="M5 13v6" /><path d="M10.5 9v14" /><path d="M16 5v22" /><path d="M21.5 9v14" /><path d="M27 13v6" />
    </g>
  ),
};

export default function AvatarArt({ id, size, className, label }: { id: string; size: number; className: string; label: string }) {
  return (
    <svg viewBox="0 0 32 32" width={size} height={size} className={className} {...(label ? { role: "img", "aria-label": label } : { "aria-hidden": true })}>
      {DRAWN[id]}
    </svg>
  );
}
