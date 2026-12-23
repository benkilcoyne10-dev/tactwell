// Its own file so it stays out of the entry bundle (only lazy screens use it).
/** iPhone or iPad. A recent iPad calls itself a Mac, but a Mac has no touch screen. */
export function isIosDevice(ua: string, touchPoints: number): boolean {
  return /iPhone|iPad|iPod/.test(ua) || (/Macintosh/.test(ua) && touchPoints > 1);
}

/** Opened from the home screen (Apple's own flag), or in the phone app from mobile/ios: not in a Safari tab. */
export function onHomeScreen(): boolean {
  return Boolean((navigator as Navigator & { standalone?: boolean }).standalone) || /\bTactwellApp\//.test(navigator.userAgent);
}
