import { post } from "../api";
import Icon from "./Icon";

export type Pkg = { id: string; label: string; sender: string; status: string; when: string; tone: string;
  expected?: string | null; expected_end?: string | null };

const TONE: Record<string, string> = { glow: "text-glow", warn: "text-warm", done: "text-faint" };

/** What's on its way, read from shipping emails. Only shows while something is; a misread one can be hidden. */
export default function ArrivingCard({ packages, onChange }: { packages?: Pkg[]; onChange: () => void }) {
  if (!packages?.length) return null;
  const moving = packages.filter((p) => p.status !== "delivered").length;
  return (
    <div className="deck-card p-4 xl:col-span-2">
      <div className="flex items-baseline gap-2">
        <span className="deck-eyebrow flex items-center gap-1.5"><Icon name="package" size={12} /> Arriving</span>
        <span className="ml-auto text-[12px] text-faint">{moving ? `${moving} on the way` : "all delivered"}</span>
      </div>
      <ul className="mt-3 grid gap-2 sm:grid-cols-2">
        {packages.map((p) => (
          <li key={p.id} className="group flex items-start gap-2.5 rounded-xl border border-edge bg-white/[0.02] px-3 py-2.5">
            <div className="min-w-0 flex-1">
              <div className={`truncate text-[13.5px] ${p.status === "delivered" ? "text-dim" : ""}`}>
                {p.status === "delivered" ? "✓ " : ""}{p.label}
              </div>
              <div className="mt-0.5 text-[12px]">
                <span className="text-faint">{p.sender} · </span>
                <span className={TONE[p.tone] ?? "text-dim"}>{p.when}</span>
              </div>
            </div>
            <button aria-label={`Hide ${p.label}`} title="Not yours, or misread? Hide it"
              className="mt-0.5 text-faint opacity-60 transition-opacity hover:text-text group-hover:opacity-100"
              onClick={() => void post(`/api/packages/${p.id}/dismiss`).then(onChange)}>
              <Icon name="close" size={12} />
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}
