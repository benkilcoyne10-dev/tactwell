import { Card, TileHead } from "./Tile";
import { useData } from "./useData";

type Item = { domain: string; text: string };
type Judgment = { card: { day: string; items: Item[]; said: boolean } | null };

/** The morning judgment: at most three things worth knowing today, the most pressing first. Asking for it is
 * the "first HUD open" that makes it; a morning with nothing worth saying shows no card. */
export default function MorningCard({ version }: { version: number }) {
  const { data } = useData<Judgment>("/api/judgment", version);
  const items = data?.card?.items ?? [];
  if (!items.length) return null;
  return (
    <Card className="p-4">
      <TileHead icon="spark" hue="basil" title="This morning" />
      <ol className="mt-2 space-y-1.5 text-sm">
        {items.map((i) => (
          <li key={i.text} className="flex items-start gap-2">
            <span className="chip capitalize">{i.domain}</span>
            <span className="flex-1">{i.text}</span>
          </li>
        ))}
      </ol>
    </Card>
  );
}
