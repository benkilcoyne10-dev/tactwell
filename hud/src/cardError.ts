/** What a card that crashed reports to the server: which card, and one clean line about why (no stack, no data).
 *  Pure, so the node tests load it as is. */
export function errorReport(card: string, err: unknown): { card: string; message: string } {
  const name = String(card ?? "").replace(/[^A-Za-z0-9 _-]/g, "").slice(0, 40) || "card";
  const raw = err instanceof Error ? `${err.name}: ${err.message}` : String(err ?? "unknown error");
  const message = raw.split("\n")[0].replace(/\s+/g, " ").trim().slice(0, 300) || "unknown error";
  return { card: name, message };
}
