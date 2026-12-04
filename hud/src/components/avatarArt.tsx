import type { ReactNode } from "react";
import { T } from "../tokens";
import wave from "../assets/avatars/wave.svg";
import sprout from "../assets/avatars/sprout.svg";
import lantern from "../assets/avatars/lantern.svg";
import owl from "../assets/avatars/owl.svg";
import moon from "../assets/avatars/moon.svg";
import kite from "../assets/avatars/kite.svg";
import pebble from "../assets/avatars/pebble.svg";
import acorn from "../assets/avatars/acorn.svg";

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
};

/** Whole badge files, shown as images so each keeps its own colours and embedded record byte for byte. */
const FILES: Record<string, string> = { wave, sprout, lantern, owl, moon, kite, pebble, acorn };

export default function AvatarArt({ id, size, className, label }: { id: string; size: number; className: string; label: string }) {
  if (FILES[id]) return <img src={FILES[id]} width={size} height={size} className={className} alt={label} />;
  return (
    <svg viewBox="0 0 32 32" width={size} height={size} className={className} {...(label ? { role: "img", "aria-label": label } : { "aria-hidden": true })}>
      {DRAWN[id]}
    </svg>
  );
}
