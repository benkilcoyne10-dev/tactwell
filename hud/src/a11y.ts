/** Static accessibility checks the HUD's tests run over every component's source (hud/tests/a11y.test.ts).
 *  Pure string work, no React: a control a screen reader can't name is a bug, so it fails the build's tests. */

export type Finding = { file: string; line: number; tag: string; why: string; snippet: string };

const NAMED = /\baria-label(ledby)?\s*=|\btitle\s*=/;

/** End index of a JSX opening tag that starts at `start` (skips `>` inside {…} and quotes). */
function tagEnd(src: string, start: number): number {
  let depth = 0;
  let quote = "";
  for (let i = start; i < src.length; i++) {
    const c = src[i];
    if (quote) { if (c === quote) quote = ""; continue; }
    if (c === '"' || c === "'" || c === "`") { if (depth === 0 || c === "`") quote = c; continue; }
    if (c === "{") depth++;
    else if (c === "}") depth--;
    else if (c === ">" && depth === 0) return i;
  }
  return -1;
}

const lineOf = (src: string, i: number) => src.slice(0, i).split("\n").length;

/** Is the position inside an open <label>…</label> (so the label names the control)? */
function insideLabel(src: string, i: number): boolean {
  const before = src.slice(Math.max(0, i - 1500), i);
  return before.lastIndexOf("<label") > before.lastIndexOf("</label>");
}

/** Visible text inside a button: anything that isn't a tag. A {expression} counts as text (it usually is). */
function hasText(inner: string): boolean {
  const stripped = inner.replace(/<[^>]*\/>/gs, "").replace(/<\/?[A-Za-z][^>]*>/gs, "").replace(/\{\/\*.*?\*\/\}/gs, "");
  return stripped.trim().length > 0;
}

/** A switch or a chosen option that only looks on: a screen reader hears no state. */
function stateUnsaid(open: string): string {
  if (/className=["'`{][^>]*?(?<![\w-])switch(?![\w-])/.test(open)) {
    return /role="switch"/.test(open) && /\baria-checked=/.test(open) ? "" : "switch that doesn't say on or off";
  }
  if (!/\bdata-active=|\?\s*["'`][^"'`]*chip-glow|:\s*["'`][^"'`]*chip-glow/.test(open)) return "";
  // aria-haspopup: the glow marks something new behind the button, not a choice.
  return /\baria-(pressed|checked|selected|current|expanded|haspopup)\b/.test(open) ? "" : "picker that doesn't say which is chosen";
}

export function scan(file: string, src: string): Finding[] {
  const out: Finding[] = [];
  const code = src.replace(/^[ \t]*\/\/.*$/gm, (m) => " ".repeat(m.length));  // same length, same lines
  for (const tag of ["button", "input", "select", "textarea"]) {
    const re = new RegExp(`<${tag}(?=[\\s>/])`, "g");
    let m: RegExpExecArray | null;
    while ((m = re.exec(code))) {
      const end = tagEnd(code, m.index);
      if (end < 0) continue;
      const open = code.slice(m.index, end + 1);
      const unsaid = tag === "button" ? stateUnsaid(open) : "";
      if (unsaid) out.push({ file, line: lineOf(code, m.index), tag, why: unsaid, snippet: open.replace(/\s+/g, " ").slice(0, 90) });
      if (NAMED.test(open)) continue;
      const selfClosing = open.endsWith("/>");
      const snippet = open.replace(/\s+/g, " ").slice(0, 90);
      if (tag === "button") {
        if (selfClosing) { out.push({ file, line: lineOf(code, m.index), tag, why: "empty button with no aria-label", snippet }); continue; }
        const close = code.indexOf("</button>", end);
        if (close > 0 && !hasText(code.slice(end + 1, close))) {
          out.push({ file, line: lineOf(code, m.index), tag, why: "icon-only button with no aria-label", snippet });
        }
        continue;
      }
      if (/type=["'](hidden|submit)["']/.test(open)) continue;
      if (/type=["']file["']/.test(open) && /className=["'][^"']*hidden/.test(open)) continue;  // behind a labelled button
      if (/\bid\s*=/.test(open) || insideLabel(code, m.index)) continue;
      out.push({ file, line: lineOf(code, m.index), tag, why: `${tag} with no label`, snippet });
    }
  }
  return out;
}

/** Scroll behavior that honours reduced motion: an instant jump instead of a glide. */
export function smooth(): "smooth" | "auto" {
  try {
    return globalThis.matchMedia?.("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth";
  } catch {
    return "smooth";
  }
}

/** WCAG relative luminance and contrast ratio for #rrggbb colors. */
export function luminance(hex: string): number {
  const ch = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255)
    .map((c) => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4));
  return 0.2126 * ch[0] + 0.7152 * ch[1] + 0.0722 * ch[2];
}

export function contrast(a: string, b: string): number {
  const [x, y] = [luminance(a), luminance(b)].sort((p, q) => q - p);
  return (x + 0.05) / (y + 0.05);
}
