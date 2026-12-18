import { post } from "../api";
import { toast } from "./Toasts";

/** The shopping list (or one of the user's named lists): a tap takes an item off. Used by the kitchen screen and the Tasks page. */
export default function ShoppingCard({ items, reload, className = "", list }: { items: string[]; reload: () => unknown; className?: string; list?: string }) {
  const title = `${list ? list[0].toUpperCase() + list.slice(1) : "Shopping"} list`;
  return (
    <section className={`deck-card overflow-y-auto px-4 py-2 ${className}`} aria-label={title}>
      <div className="text-[12px] text-faint">{title} · {items.length ? "tap to take off" : "empty"}</div>
      <ul>
        {items.map((item) => (
          <li key={item}>
            <button className="min-h-[44px] w-full text-left text-[16px] active:bg-raised" onClick={() => {
              void post("/api/shopping/remove", { item, list }).then(() => void reload()) // the undo.recorded notice says what came off, with Undo
                .catch((e: Error) => toast(e.message));
            }}>{item}</button>
          </li>
        ))}
      </ul>
    </section>
  );
}
