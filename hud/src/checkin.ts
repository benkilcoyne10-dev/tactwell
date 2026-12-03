import { post } from "./api";
import { toast } from "./components/Toasts";

type CheckinResult = { items?: { kind: string; text: string }[]; summary?: string };

/** Run a check-in now and always say what came of it. An all-clear used to finish silently, so the
 * button looked broken; now the answer (or the error) shows as a toast wherever it was pressed. */
export async function runCheckin(): Promise<void> {
  try {
    const r = await post<CheckinResult>("/api/checkin?force=1");
    const found = r.items?.length ?? 0;
    const fallback = found ? `${found === 1 ? "One thing needs" : `${found} things need`} you.` : "All clear: nothing needs you right now.";
    toast(r.summary || fallback, { icon: "tasks", tone: found ? "info" : "done" });
  } catch (e) {
    toast(`The check-in didn't run: ${e instanceof Error ? e.message : String(e)}`, { icon: "activity", tone: "warn" });
  }
}
