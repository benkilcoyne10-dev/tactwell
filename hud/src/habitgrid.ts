/** The habit heatmap's shape: week columns (Monday first), newest week first, because the grid is laid out
 *  right to left so a narrow card drops the oldest whole weeks. */

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

export type Week = { month: string; days: (string | null)[] };

/** `start` is a Monday (YYYY-MM-DD); days after `today` are null; `month` names a month on the week it starts. */
export function weeksGrid(start: string, today: string): Week[] {
  const d = new Date(`${start}T00:00:00Z`); // UTC throughout, so a clock change never skips or repeats a day
  const weeks: Week[] = [];
  while (d.toISOString().slice(0, 10) <= today) {
    const days = Array.from({ length: 7 }, () => {
      const iso = d.toISOString().slice(0, 10);
      d.setUTCDate(d.getUTCDate() + 1);
      return iso <= today ? iso : null;
    });
    const first = days.find((x) => x?.endsWith("-01"));
    weeks.push({ month: first ? MONTHS[Number(first.slice(5, 7)) - 1] : "", days });
  }
  return weeks.reverse();
}
