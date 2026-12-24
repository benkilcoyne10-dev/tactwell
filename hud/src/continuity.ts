/** Walk-In Continuity: labels and the pocket-mode lists the phone view puts first. */

export type ContinuityContext = {
  topic?: string;
  notes?: { kind?: string; title?: string; starts?: string; body?: string }[];
  tasks?: { id?: number; title?: string; state?: string; next_action?: string }[];
  loops?: { id?: number; what?: string; who?: string }[];
  pending?: { id?: string; kind?: string; description?: string }[];
  counts?: { tasks?: number; loops?: number; pending?: number; notes?: number };
};

export type ContinuityStatus = {
  enabled?: boolean;
  auto?: boolean;
  mode?: string;
  catch_up?: string;
  desk_scene?: string;
  context?: ContinuityContext | null;
};

export function continuityOn(status: ContinuityStatus | null | undefined): boolean {
  return Boolean(status?.enabled);
}

export function pocketMode(status: ContinuityStatus | null | undefined): boolean {
  return continuityOn(status) && status?.mode === "pocket";
}

export function deskMode(status: ContinuityStatus | null | undefined): boolean {
  return continuityOn(status) && status?.mode === "desk";
}

/** Phone pocket view: checklist, open loops and pending cards, in that order, capped so the top stays short. */
export function pocketCards(context: ContinuityContext | null | undefined): {
  tasks: NonNullable<ContinuityContext["tasks"]>;
  loops: NonNullable<ContinuityContext["loops"]>;
  pending: NonNullable<ContinuityContext["pending"]>;
} {
  return {
    tasks: (context?.tasks ?? []).slice(0, 5),
    loops: (context?.loops ?? []).slice(0, 5),
    pending: (context?.pending ?? []).slice(0, 5),
  };
}

export function handoffLabel(phone: boolean, mode: string | undefined): string {
  if (phone) return mode === "pocket" ? "Take to phone" : "Hand off to desk";
  return mode === "desk" ? "Take to phone" : "Hand off to desk";
}
