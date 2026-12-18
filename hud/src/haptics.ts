/** A short buzz on the key taps: the tab bar, switches and confirming an action. Android browsers only; a no-op
 *  wherever vibrate doesn't exist. */
const KEY_TAPS = 'nav button, [role="switch"]';

export function isKeyTap(target: unknown): boolean {
  const el = (target as Element | null)?.closest?.(KEY_TAPS);
  return !!el && !(el as HTMLButtonElement).disabled;
}

export function installHaptics(): void {
  // capture: a handler that stops the click from bubbling still gets its buzz
  window.addEventListener("click", (e) => { if (isKeyTap(e.target)) navigator.vibrate?.(8); }, true);
}
