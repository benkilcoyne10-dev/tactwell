// Where the day ring's insides sit, in its own viewBox units (232 across, the event track at radius 92, lanes 11
// apart). The quarter labels (12a, 6a, 12p, 6p) hug the innermost lane in use, and the centre's text is only as
// wide as the space between 6a and 6p, so the two never share pixels. Pure, no imports.

/** Overlaps stack this many lanes inward; anything deeper shares the last, so the centre keeps its room. */
export const DEEPEST = 2;

/** `deepest` is the highest lane any event sits in (0 when nothing overlaps). `textShare` is the centre text's
 *  width as a share of the ring's. */
export function ringLayout(deepest: number) {
  const labelR = 74.5 - 11 * Math.min(deepest, DEEPEST);
  return { labelR, textShare: (labelR - 9) / 116 };
}
