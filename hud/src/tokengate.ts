// A phone or tablet reaching Basil over the network needs its sign-in token; the PC itself does not. Without one,
// every request is refused and ten refusals in a minute lock the device out for 15 minutes, so the page asks for the
// link first and sends nothing until it has one.

/** This page is served from the PC itself (nothing to sign in to). */
export function isLocalHost(hostname: string): boolean {
  const h = hostname.toLowerCase().replace(/^\[|\]$/g, "");
  return h === "localhost" || h === "127.0.0.1" || h === "::1" || h.endsWith(".localhost");
}

/** True when this page must ask for the token before it talks to Basil. */
export function needsToken(hostname: string, token: string): boolean {
  return !token && !isLocalHost(hostname);
}

/** The token from what the user pasted: the whole link (?token=…) or just the token. "" if nothing usable. */
export function tokenFrom(pasted: string): string {
  const text = pasted.trim();
  if (!text) return "";
  const inLink = /[?&#]token=([^&#\s]+)/.exec(text);
  if (inLink) {
    try { return decodeURIComponent(inLink[1]); } catch { return inLink[1]; }
  }
  return /^[A-Za-z0-9_\-.~]{8,}$/.test(text) ? text : "";
}
