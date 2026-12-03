import { T } from "../tokens";
import { PUBLIC_NAME } from "../brand";

/** The Tactwell mark (handoff, Dec 2 2026): a flat ivory T with a thin sage vine climbing its stem. Used in the
 *  sidebar and inside the Today status ring. Flat on purpose: no gradient, no glow. */
export default function TactwellMark({ size = 32, className = "", label = PUBLIC_NAME }: { size?: number; className?: string; label?: string }) {
  return (
    <svg viewBox="0 0 32 32" width={size} height={size} className={className} {...(label ? { role: "img", "aria-label": label } : { "aria-hidden": true })}>
      <path d="M5.5 5.5h21v4.4h-1.6c-.4-1.4-1-2-2.3-2h-4.6v16.8c0 1.1.5 1.5 1.9 1.6v1.6h-7.8v-1.6c1.4-.1 1.9-.5 1.9-1.6V7.9H9.4c-1.3 0-1.9.6-2.3 2H5.5z" fill={T.text} />
      <g fill="none" stroke={T.sage} strokeWidth={1.1} strokeLinecap="round">
        <path d="M12.6 27C10 24 19.6 21.6 16.4 17.6C13.8 14.6 18.2 12.3 20.2 10.9" />
      </g>
      <g fill={T.sage}>
        <path d="M11.2 22.4c1.3-2.1 3.2-2.3 4.3-1.2-1.3 2-3.2 2.2-4.3 1.2z" />
        <path d="M17.4 15.3c.6-2.3 2.4-3 3.7-2.2-.6 2.3-2.4 3-3.7 2.2z" />
      </g>
    </svg>
  );
}
