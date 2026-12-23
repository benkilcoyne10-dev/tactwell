import { CHAT_LABEL } from "../brand";
import { GO_KEYS } from "../lib";
import Sheet from "./Sheet";

const Key = ({ k }: { k: string }) => (
  <kbd className="inline-flex min-w-[1.6rem] items-center justify-center rounded-md border border-edge bg-raised px-1.5 py-0.5 font-mono text-[11.5px] text-text">{k}</kbd>
);

/** The "?" cheat sheet: every keyboard shortcut in the HUD on one sheet. */
export default function KeyboardHelp({ open, onClose, core }: { open: boolean; onClose: () => void; core: string[] }) {
  const pages = Object.entries(GO_KEYS);
  return (
    <Sheet open={open} onClose={onClose} eyebrow="Keyboard" title="Shortcuts">
      <div className="grid gap-5 text-[13px] sm:grid-cols-2">
        <section>
          <div className="deck-eyebrow mb-2">Anywhere</div>
          <ul className="space-y-1.5">
            {core.map((t, i) => <li key={t} className="flex items-center gap-2"><Key k={String(i + 1)} /><span className="text-dim">{t === "Fresh start" ? "Plan" : t === "Mind map" ? "Map" : t}</span></li>)}
            <li className="flex items-center gap-2"><Key k="/" /><span className="text-dim">Command palette</span></li>
            <li className="flex items-center gap-2"><Key k="?" /><span className="text-dim">This sheet</span></li>
            <li className="flex items-center gap-2"><Key k="Space" /><span className="text-dim">Hold to talk (in chat)</span></li>
            <li className="flex items-center gap-2"><Key k="Esc" /><span className="text-dim">Close a sheet or the wall display</span></li>
          </ul>
        </section>
        <section>
          <div className="deck-eyebrow mb-2">Go to: <Key k="g" /> then</div>
          <ul className="grid grid-cols-2 gap-x-3 gap-y-1.5">
            {pages.map(([k, [, label]]) => <li key={k} className="flex items-center gap-2"><Key k={k} /><span className="text-dim">{label === "Basil" ? CHAT_LABEL : label}</span></li>)}
          </ul>
        </section>
      </div>
      <p className="mt-4 text-[11.5px] text-faint">Shortcuts never fire while you're typing in a field.</p>
    </Sheet>
  );
}
