import { Component, type ReactNode } from "react";
import { api } from "../api";
import { errorReport } from "../cardError";

const reported = new Set<string>(); // one report per card and error per page load, never a flood

/** Each card on Today, Plan and Home sits in one of these: a card that throws shows a quiet note instead of
 *  blanking the whole page, and the error goes to Basil's log (Basil → Systems → Recent errors). */
export default class CardBoundary extends Component<{ name: string; children?: ReactNode }, { failed: boolean }> {
  state = { failed: false };

  static getDerivedStateFromError(): { failed: boolean } {
    return { failed: true };
  }

  componentDidCatch(error: unknown): void {
    const report = errorReport(this.props.name, error);
    const key = `${report.card}:${report.message}`;
    if (reported.has(key)) return;
    reported.add(key);
    void api("/api/errors/client", { method: "POST", json: report }).catch(() => { /* offline: the note still shows */ });
  }

  render(): ReactNode {
    if (this.state.failed) {
      return (
        <div className="deck-card p-4 text-[12.5px] text-faint" role="status">
          This card hit a snag (details in Systems).
        </div>
      );
    }
    return this.props.children ?? null;
  }
}
