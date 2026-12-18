/** What a screen reader hears about countdowns: one line when each starts and one when it finishes. The ticking
 * digits stay outside any live region, or they'd be read every second. Keep it mounted with no timers, so the
 * first one is heard. */
export default function TimerNews({ timers }: { timers: { id: string | number; label: string; left: number }[] }) {
  return (
    <div className="sr-only" aria-live="polite">
      {timers.map((t) => <p key={t.id}>{`${t.label}: ${t.left <= 0 ? "timer finished" : "timer started"}`}</p>)}
    </div>
  );
}
