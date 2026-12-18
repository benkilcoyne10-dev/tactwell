// The words the GitHub idea buttons send as the user's own (Tasks page).
//
// Basil reads the scout's list before he plans (other people's words), and after that a write goes ahead only when
// The user's own words asked for it. "Try this" used to say "plan it and draft anything", which never asked for the save,
// so every plan was held and seven of nine were never saved (Dec 14). It now asks for the one thing it does: the
// plan, written to a note. Only the task's number and the idea's number go in: an idea's name comes from GitHub, and
// words from GitHub must never ride inside a message that counts as the user's.

/** Plan one idea and save the plan as a note. Installs nothing. */
export function tryIdea(taskId: number, n: number): string {
  return `On task ${taskId}, the GitHub scout list: try idea ${n}. Write the plan to a note under projects/ and put where it is on this task. Install nothing and change nothing else.`;
}

/** Hand one idea to Claude Code. Basil reads the request back, and nothing is queued before the user's yes. */
export function buildIdea(taskId: number, n: number): string {
  return `On task ${taskId}, the GitHub scout list: ask Claude Code to make idea ${n}, from its plan note if there is one. Read the request back to me first.`;
}
