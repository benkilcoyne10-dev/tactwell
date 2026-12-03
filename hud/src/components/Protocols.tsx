import { NAME } from "../brand";
import { useState } from "react";
import { post } from "../api";
import type { Basil } from "../useBasil";
import Icon from "./Icon";
import { useData } from "./useData";

type P = { key: string; name: string; icon: string; summary: string };

/** One-tap protocols (also by voice: "Basil, goodnight protocol"). */
export default function Protocols({ basil }: { basil: Basil }) {
  const list = useData<P[]>("/api/protocols", 0);
  const [last, setLast] = useState<{ key: string; text: string } | null>(null);
  const [busy, setBusy] = useState("");
  return (
    <div className="panel">
      <div className="mb-3 flex items-center gap-2">
        <span className="label">Protocols</span>
        <span className="text-xs text-faint">or say “{NAME}, goodnight protocol”</span>
      </div>
      {/* Columns follow the card's own width, not the screen's: as many 8.5rem tiles as fit, five at most, so the
          narrow Home column on the wide layout and a portrait phone drop to fewer columns instead of squeezing a
          name like "Goodnight" until it breaks mid-word (the user, Dec 2) */}
      <div className="grid grid-cols-[repeat(auto-fill,minmax(max(8.5rem,calc((100%_-_2rem)/5)),1fr))] gap-2">
        {(list.data ?? []).map((p) => (
          <button key={p.key} title={p.summary} disabled={!!busy}
            onClick={async () => {
              setBusy(p.key);
              try {
                const r = await post<{ text: string }>(`/api/protocols/${p.key}`);
                setLast({ key: p.key, text: r.text });
                basil.refresh();
              } finally { setBusy(""); }
            }}
            className={`group relative flex min-w-0 flex-col items-start gap-2 overflow-hidden rounded-xl border p-3 text-left transition-all hover:border-glow/40 ${last?.key === p.key ? "border-glow/40 bg-glow/[0.05]" : "border-edge bg-raised"}`}>
            <span className={`flex h-8 w-8 items-center justify-center rounded-lg ${busy === p.key ? "animate-pulse bg-glow/20 text-glow" : "bg-ink text-dim group-hover:text-glow"}`}>
              <Icon name={p.icon} size={16} />
            </span>
            <span className="max-w-full text-sm font-medium [overflow-wrap:normal] [word-break:normal] [hyphens:manual]">{p.name}</span>
            <span className="line-clamp-2 text-[11px] leading-snug text-faint">{p.summary}</span>
          </button>
        ))}
      </div>
      {last && <p className="mt-3 text-xs text-glow animate-rise">{last.text}</p>}
    </div>
  );
}
