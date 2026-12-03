/** A progress ring (HUD 2.0, the Arise / Fitia pattern): a faint track and a filled arc, with whatever sits in the
 *  middle passed as children. The arc filling is the data moving, so it may take the long, 700 ms ease. */
export default function Ring({ value, max, size = 22, stroke = 3, color = "var(--color-glow)", label, children }: {
  value: number; max: number; size?: number; stroke?: number; color?: string; label?: string; children?: React.ReactNode;
}) {
  const r = (size - stroke) / 2;
  const c = 2 * Math.PI * r;
  const pct = max > 0 ? Math.max(0, Math.min(1, value / max)) : 0;
  return (
    <span className="relative inline-grid shrink-0 place-items-center" style={{ width: size, height: size }}
      role={label ? "img" : undefined} aria-label={label} aria-hidden={label ? undefined : true}>
      <svg width={size} height={size} viewBox={`0 0 ${size} ${size}`} className="absolute inset-0 -rotate-90">
        <circle cx={size / 2} cy={size / 2} r={r} fill="none" stroke="rgba(255,255,255,0.1)" strokeWidth={stroke} />
        <circle cx={size / 2} cy={size / 2} r={r} fill="none" stroke={color} strokeWidth={stroke} strokeLinecap="round"
          strokeDasharray={`${c * pct} ${c}`} className="transition-[stroke-dasharray] duration-700" />
      </svg>
      {children && <span className="relative">{children}</span>}
    </span>
  );
}
