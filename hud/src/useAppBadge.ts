import { useEffect } from "react";
import { useData } from "./components/useData";

type Badge = { count: number; mail: number; tasks: number; confirm: number };
type BadgeNav = Navigator & { setAppBadge?: (n?: number) => Promise<void>; clearAppBadge?: () => Promise<void> };

/** The installed app's icon shows what needs the user (emails waiting, questions waiting, confirmations); cleared at
 *  zero. The service worker sets it with each push too, so it stays right while the app is closed. */
export function useAppBadge(version: number): void {
  const n = useData<Badge>("/api/badge", version, 5 * 60000).data?.count;
  useEffect(() => {
    const nav = navigator as BadgeNav;
    if (n === undefined || !nav.setAppBadge) return;
    void (n > 0 ? nav.setAppBadge(n) : (nav.clearAppBadge?.() ?? nav.setAppBadge(0))).catch(() => { /* not installed */ });
  }, [n]);
}
