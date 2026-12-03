/** Where a named link really goes, to show beside its label: an outsider's words can end up in a reply, and
 *  "[open your bank](https://evil.example/?q=...)" mustn't hide the address. Empty when the label already is it. */
export function linkHost(label: string, href: string): string {
  let host: string;
  try {
    host = new URL(href).host.replace(/^www\./, "");
  } catch {
    return href;
  }
  const said = label.trim().toLowerCase().replace(/^https?:\/\//, "").replace(/^www\./, "");
  return said === host || said.startsWith(`${host}/`) ? "" : host;
}
