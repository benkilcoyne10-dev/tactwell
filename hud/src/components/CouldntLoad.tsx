/** A card whose read failed says so, with a way to try again, instead of looking empty or loading for ever. */
export default function CouldntLoad({ what, retry, className = "panel" }: { what: string; retry: () => void; className?: string }) {
  return (
    <div className={`${className} flex items-center gap-3 text-[13px] text-dim`} role="alert">
      <span className="min-w-0 flex-1">Couldn't load {what}.</span>
      <button type="button" className="btn px-2.5 py-1 text-xs" onClick={retry}>Try again</button>
    </div>
  );
}
