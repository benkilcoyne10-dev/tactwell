/** Home → Facts (HUD 2.0): filled facts become tiles, empty ones a row of "+ add" chips. */
export type Fact = { key: string; label: string; hint: string; value: string; at: string | null };

export function splitFacts(facts: Fact[]): { filled: Fact[]; empty: Fact[] } {
  const filled = facts.filter((f) => f.value.trim());
  return { filled, empty: facts.filter((f) => !f.value.trim()) };
}
