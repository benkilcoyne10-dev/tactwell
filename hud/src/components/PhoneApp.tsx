import { NAME } from "../brand";
import { phoneAppPairLink } from "../api";
import { isIosDevice, onHomeScreen } from "../ios";
import { isAndroidDevice } from "../lib";
import { inPhoneApp } from "../station";

/** On an Android phone or tablet: get the Basil app ("Hey Basil" with the screen locked) and connect it with one tap. */
export default function PhoneApp() {
  if (typeof navigator === "undefined") return null;
  const platform = (navigator as Navigator & { userAgentData?: { platform?: string } }).userAgentData?.platform ?? "";
  // Apple offers no install button to a page: the user does it from the Share menu
  if (isIosDevice(navigator.userAgent, navigator.maxTouchPoints ?? 0))
    return onHomeScreen() ? null : <p className="mt-2 text-[12px] text-dim">To install on this iPhone or iPad: tap Share, then Add to Home Screen.</p>;
  if (!isAndroidDevice(navigator.userAgent, navigator.maxTouchPoints ?? 0, platform)) return null;
  if (inPhoneApp(navigator.userAgent))
    return (
      <div className="mt-3 rounded-xl border border-white/[0.08] p-3 text-[12.5px]">
        <p className="font-medium text-text">"Hey {NAME}" with your phone locked</p>
        <p className="mt-1 text-[12px] leading-snug text-dim">The phone listens by itself. Nothing is sent until it hears the name.</p>
        <a className="chip chip-glow mt-2 inline-block py-1 text-[12px]" href="tactwell://listen">Listening settings</a>
      </div>
    );
  const pair = phoneAppPairLink();
  // "Connect it" came back here: the app isn't installed yet (downloading it doesn't install it)
  const missing = typeof location !== "undefined" && new URLSearchParams(location.search).get("basil_app") === "missing";
  if (!__PRIVATE__) // the public app isn't in a store yet: only connect the one somebody built and installed
    return pair ? (
      <div className="mt-3 rounded-xl border border-white/[0.08] p-3 text-[12.5px]">
        <p className="text-[12px] leading-snug text-dim">
          {missing ? `The ${NAME} app isn't installed on this phone.` : `Installed the ${NAME} app on this phone? Connect it to this PC with one tap.`}
        </p>
        <a className="chip chip-glow mt-2 inline-block py-1 text-[12px]" href={pair}>Connect it</a>
      </div>
    ) : null;
  return (
    <div className={`mt-3 rounded-xl border p-3 text-[12.5px] ${missing ? "border-warn/50 bg-warn/[0.06]" : "border-white/[0.08]"}`}>
      <p className="font-medium text-text">"Hey {NAME}" with your phone locked</p>
      {missing && (
        <p className="mt-1 text-[12px] leading-snug text-warn">
          The {NAME} app isn't installed yet. Downloading it doesn't install it: do steps 2 and 3, then tap Connect again.
        </p>
      )}
      <ol className="mt-1.5 list-decimal space-y-0.5 pl-4 text-[11.5px] leading-snug text-faint">
        <li>Get the app (54 MB, from {NAME} over Tailscale).</li>
        <li>Open it from Files → Downloads → basil-android.apk. If Android says Chrome can't install apps, tap Settings, allow it, go back.</li>
        <li>Install (if Play Protect warns about an unknown developer, choose Install anyway), then open {NAME} once and allow the mic and notifications.</li>
        <li>Tap Connect it, then confirm in the app and tap Start listening.</li>
      </ol>
      <p className="mt-1.5 text-[11.5px] leading-snug text-faint">
        On the tablet: after step 4, tap <span className="text-dim">Make this tablet a {NAME} station</span> and pick {NAME}
        as the home screen. It runs Ambient full screen, always listens, and comes back by itself after a restart.
      </p>
      <div className="mt-2 flex flex-wrap gap-2">
        <a className="chip py-1 text-[12px]" href="/download/basil-android.apk" download>Get the app</a>
        {pair && <a className="chip chip-glow py-1 text-[12px]" href={pair}>Connect it</a>}
      </div>
    </div>
  );
}
