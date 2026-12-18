// Which pages show for the packs the owner picked (basil/packs.py). Apart from packs.ts so the entry page
// loads only this, and the first-run card's words load with the card.

/** The pages to show: everything, minus the pages of packs that weren't picked. */
export function visibleTabs<T extends { key: string }>(tabs: readonly T[], hidden?: readonly string[] | null): T[] {
  return hidden?.length ? tabs.filter((t) => !hidden.includes(t.key)) : [...tabs];
}

/** A saved page that a skipped pack hides opens on Today instead. */
export function landingTab(tab: string, hidden?: readonly string[] | null): string {
  return hidden?.includes(tab) ? "Today" : tab;
}
