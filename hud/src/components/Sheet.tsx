import { createPortal } from "react-dom";
import { transit } from "../motion";
import Icon from "./Icon";
import { useModalFocus } from "./useModalFocus";

/** Bubble Card-style pop-up: a bottom sheet on phones, a centered glass panel on desktop.
 * Esc, the backdrop or the close button dismiss it. Focus moves in on open, Tab stays inside, and closing puts
 * focus back where it was. */
export default function Sheet({ open, onClose, title, eyebrow, children }: {
  open: boolean; onClose: () => void; title: string; eyebrow?: string; children: React.ReactNode;
}) {
  const close = () => transit(onClose); // it sinks away instead of vanishing
  const box = useModalFocus(open, close);
  if (!open) return null;
  // Portal to <body>: glass cards use backdrop-filter, which would otherwise trap position:fixed inside them.
  return createPortal(
    <div ref={box} tabIndex={-1} className="fixed inset-0 z-40 outline-none flex items-end justify-center bg-black/55 backdrop-blur-[3px] sm:items-center sm:p-6"
      style={{ viewTransitionName: "overlay" }} onClick={close} role="dialog" aria-modal="true" aria-label={title}>
      <div onClick={(e) => e.stopPropagation()}
        className="deck-card deck-card-glow sheet-in max-h-[86dvh] w-full overflow-y-auto rounded-b-none p-5 pb-[calc(20px+env(safe-area-inset-bottom))] sm:max-w-lg sm:rounded-b-xl sm:pb-5">
        <div className="mx-auto mb-3 h-1 w-10 rounded-full bg-white/15 sm:hidden" />
        <div className="flex items-start gap-3">
          <div className="min-w-0 flex-1">
            {eyebrow && <div className="deck-eyebrow">{eyebrow}</div>}
            <h3 className="deck-display mt-1 text-[19px] leading-snug">{title}</h3>
          </div>
          <button className="btn-ghost -mr-2 -mt-1 p-2" onClick={close} aria-label="Close"><Icon name="close" size={16} /></button>
        </div>
        <div className="mt-3">{children}</div>
      </div>
    </div>,
    document.body,
  );
}
