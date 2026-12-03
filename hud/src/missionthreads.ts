// "Inbox into missions" (BACKLOG §23): the Threads strip on each mission card, apart from the component so tests run it.

export type MThread = { thread: string; subject: string; from: string; waiting: boolean; messages: number; link: string };
export type MThreadRow = { id: string; name: string; threads: MThread[]; thread_count: number; waiting: number };
export type MThreadBoard = { missions: MThreadRow[]; calendar: boolean; unfiled: number };

/** The strip's label: "3 threads · 1 waiting on you", or null when no mail is filed to the mission. */
export function threadsHead(r?: MThreadRow): string | null {
  if (!r?.thread_count) return null;
  const n = r.thread_count;
  return `${n} thread${n == 1 ? "" : "s"}${r.waiting ? ` · ${r.waiting} waiting on you` : ""}`;
}

/** The threads worth a glance: waiting ones first, then newest (the server sends newest first), three at most. */
export function topThreads(r?: MThreadRow, n = 3): MThread[] {
  return [...(r?.threads ?? [])].sort((a, b) => +b.waiting - +a.waiting).slice(0, n);
}
