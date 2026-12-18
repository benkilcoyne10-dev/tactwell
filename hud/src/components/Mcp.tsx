import { NAME } from "../brand";
import { useState } from "react";
import type { Basil } from "../useBasil";
import { categoryRows, serverLine, toolTiles } from "../connections";
import BluetoothCard from "./BluetoothCard";
import SpotifyCard from "./SpotifyCard";
import SurroundCard from "./SurroundCard";
import GoingLive from "./GoingLive";
import PhoneSetup from "./PhoneSetup";
import PushToggle from "./PushToggle";
import CountUp from "./CountUp";
import Sections from "./Sections";
import { useData } from "./useData";

type Server = { name: string; transport: string; connected: boolean; error: string | null; writes: string; read_tools: string[]; write_tools: string[]; skipped_writes: string[]; blocked_money?: string[] };
type Tool = { name: string; category: string; origin: string; description: string };

const TONE: Record<string, string> = { glow: "text-glow", warn: "text-warn", faint: "text-text" };

/** One MCP server: name, connected or not, and a count line; its tool chips one tap away. */
function ServerRow({ s }: { s: Server }) {
  const [open, setOpen] = useState(false);
  return (
    <li className="border-t border-white/[0.06] py-2 first:border-t-0">
      <button className="flex w-full items-center gap-2 text-left" aria-expanded={open} onClick={() => setOpen((o) => !o)}>
        <span className={`dot ${s.connected ? "bg-glow" : "bg-bad"}`} />
        <span className="min-w-0 flex-1">
          <span className="text-[13.5px] font-medium">{s.name}</span>
          <span className="ml-2 text-[11px] text-faint">{s.transport}</span>
          <span className={`block truncate text-[12px] ${s.error ? "text-bad" : "text-dim"}`} title={s.blocked_money?.join(", ")}>
            {s.error || (s.connected ? serverLine(s) : "not connected")}
          </span>
        </span>
        <span className="chip shrink-0 py-0 text-[10.5px]">writes: {s.writes}</span>
      </button>
      {open && (
        <div className="ml-4 mt-1.5 flex flex-wrap gap-1">
          {s.read_tools.map((t) => <span key={t} className="rounded-md bg-edge px-1.5 text-xs">{t}</span>)}
          {s.write_tools.map((t) => <span key={t} className="rounded-md border border-warn px-1.5 text-xs text-warn">{t} (asks first)</span>)}
          {(s.blocked_money?.length ?? 0) > 0 && <span className="text-xs text-dim">{NAME} never trades or moves money.</span>}
        </div>
      )}
    </li>
  );
}

/** One tool category as a row with its count; the tool names one tap away. */
function CategoryRow({ category, tools }: { category: string; tools: Tool[] }) {
  const [open, setOpen] = useState(false);
  return (
    <li className="border-t border-white/[0.06] py-1.5 first:border-t-0">
      <button className="flex w-full items-center gap-2 text-left text-[13px]" aria-expanded={open} onClick={() => setOpen((o) => !o)}>
        <span className="min-w-0 flex-1 truncate capitalize">{category}</span>
        <span className="num text-[13px] text-dim"><CountUp value={tools.length} /></span>
        <span className="text-[11px] text-faint">{open ? "hide" : "show"}</span>
      </button>
      {open && (
        <div className="mt-1.5 flex flex-wrap gap-1">
          {tools.map((t) => <span key={t.name} title={t.description} className="rounded-md bg-edge px-1.5 text-xs">{t.name}</span>)}
        </div>
      )}
    </li>
  );
}

/** MCP servers from config/mcp.json (read-only unless you allow writes) and every tool Basil can call. */
export default function Mcp({ basil }: { basil: Basil }) {
  const servers = useData<Server[]>("/api/mcp", basil.version);
  const tools = useData<Tool[]>("/api/tools", basil.version);
  const bt = useData<{ available: boolean }>("/api/bluetooth", basil.version);
  const [allCats, setAllCats] = useState(false);
  const cats = categoryRows(tools.data);
  const shownCats = allCats ? cats : cats.slice(0, 5);
  const toolsView = (
    <div className="space-y-3">
      <div className="deck-card p-4">
        <div className="deck-eyebrow">What {NAME} can reach</div>
        <div className="mt-3 grid grid-cols-3 gap-2">
          {toolTiles(servers.data, tools.data).map((t) => (
            <div key={t.word} className="rounded-xl bg-raised px-2.5 py-2">
              <div className={`num text-[22px] leading-none ${TONE[t.tone]}`}><CountUp value={t.n} /></div>
              <div className="mt-1 truncate text-[11px] text-faint">{t.word}</div>
            </div>
          ))}
        </div>
      </div>
      <div className="deck-card p-4">
        <div className="deck-eyebrow mb-1">MCP servers</div>
        {(servers.data ?? []).length === 0 ? (
          <p className="mt-2 text-sm text-dim">None configured. Copy config/mcp.example.json to config/mcp.json and add the servers you run or have tokens for.</p>
        ) : (
          <ul>{(servers.data ?? []).map((s) => <ServerRow key={s.name} s={s} />)}</ul>
        )}
      </div>
      {cats.length > 0 && (
        <div className="deck-card p-4">
          <div className="deck-eyebrow mb-1">Tools by kind</div>
          <ul>{shownCats.map((c) => <CategoryRow key={c.category} category={c.category} tools={c.tools} />)}</ul>
          {cats.length > 5 && (
            <button className="mt-1.5 text-[12px] text-faint hover:text-dim" aria-expanded={allCats} onClick={() => setAllCats((o) => !o)}>
              {allCats ? "Less" : `More (${cats.length - 5})`}
            </button>
          )}
        </div>
      )}
    </div>
  );
  return (
    <Sections id="Connections" items={[
      { key: "phone", label: "This phone", render: () => <div className="space-y-3"><PushToggle /><PhoneSetup basil={basil} /></div> },
      { key: "music", label: "Music", render: () => <div className="space-y-3"><SpotifyCard version={basil.version} /><SurroundCard version={basil.version} /></div> },
      // Bluetooth is read through Windows only: no tab on a Mac
      ...(bt.data?.available === false ? [] : [{ key: "bluetooth", label: "Bluetooth", render: () => <BluetoothCard version={basil.version} /> }]),
      { key: "live", label: "Going live", render: () => <GoingLive basil={basil} /> },
      { key: "tools", label: `Tools${tools.data ? ` · ${tools.data.length}` : ""}`, render: () => toolsView },
    ]} />
  );
}
