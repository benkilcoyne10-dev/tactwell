import Icon from "./Icon";

/** A HUD 2.0 tile: one solid surface, 22 px corners (deck-card); `glow` for the one that matters now. */
export function Card({ children, className = "", glow = false }: { children: React.ReactNode; className?: string; glow?: boolean }) {
  return <div className={`deck-card ${glow ? "deck-card-glow" : ""} ${className}`}>{children}</div>;
}

/** A tile's header: an icon in its identity hue, the title, and anything that sits at the right. */
export function TileHead({ icon, hue, title, children }: { icon: string; hue: string; title: string; children?: React.ReactNode }) {
  return (
    <div className="flex min-w-0 items-center gap-2.5">
      <span className={`icon-tile icon-tile-sm hue-${hue}`}><Icon name={icon} size={14} /></span>
      <span className="section-title truncate text-[15.5px]">{title}</span>
      {children && <span className="ml-auto flex shrink-0 items-center gap-2">{children}</span>}
    </div>
  );
}
