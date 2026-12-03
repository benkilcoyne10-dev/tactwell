import { NAME } from "./brand.ts";
// What happens when the first mind can't answer, said as the code really behaves (basil/brain/engine.py):
// a turn routed to the local mind never pays Claude unless the user allowed it; a Claude turn may fall to local.
// The choice is per kind of turn: `mode` is the conversation, `background` is scheduled and background work.
export type BrainNoteInput = { mode: string; background?: string; claude_fallback?: boolean };

export const localOnly = (d: BrainNoteInput): boolean =>
  (d.mode === "local" || d.background === "local") && !d.claude_fallback;

export function brainFallbackNote(d: BrainNoteInput): string {
  const chatLocal = d.mode === "local";
  const backgroundLocal = d.background === "local";
  if (!chatLocal && !backgroundLocal) return "If Claude can't answer, the local model does, then the small backup brain.";
  // which turns are local-routed: all of them, or only the background ones (chat that selects Claude still uses Claude)
  const scope = chatLocal && backgroundLocal ? "" : chatLocal ? " for chat" : " for background and scheduled work";
  if (!d.claude_fallback) {
    const own = `if the local model can't answer, ${NAME} says so (or the small backup brain answers) and never pays Claude on its own`;
    return chatLocal
      ? `Claude fallback is off: ${own}.`
      : `Claude fallback is off${scope}: ${own}. This applies to Local-routed turns only; chat that you send to Claude still uses Claude.`;
  }
  return `Claude fallback is on${scope}: if the local model can't answer, a paid Claude call does, then the small backup brain.`;
}

/** Whether a stored eval result is about the model in use now (Ollama's ":latest" is the same model). */
export function evalIsFor(graded: string, current: string | undefined): boolean {
  const base = (m: string) => m.replace(/:latest$/, "");
  return !!current && base(graded) === base(current);
}
