/** One highlight as a story slide: the number huge, its unit as the label, the comparison as the footnote.
 *  "7.2 hours of sleep, 0.4 above your usual" and "HRV 52 ms" come from /api/rewind/highlights. */
export function reelSlide(text: string): { big: string; label: string; foot: string } {
  const [head, ...rest] = text.split(", "); // "1,240 steps" has no space after its comma
  const n = /^([\d.,]+) (.+)$/.exec(head);
  return { big: n ? n[1] : head, label: n ? n[2] : "", foot: rest.join(", ") };
}
