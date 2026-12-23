import { useState } from "react";
import { signInLink } from "../api";
import { NAME } from "../brand";
import Icon from "./Icon";

const LATER = "tactwell.iphone.later";

/** iPhone and iPad, in a Safari tab: how to get the full-screen app. The Home Screen app starts with a sign-in of its
 *  own (Apple keeps the two apart), so the link is copied here first and pasted there with one tap. */
export default function IphoneHome() {
  const [hide, setHide] = useState(() => { try { return localStorage.getItem(LATER) === "1"; } catch { return false; } });
  const [copied, setCopied] = useState<"" | "yes" | "no">("");
  const link = signInLink();
  if (hide || !link) return null;
  const copy = () => navigator.clipboard.writeText(link).then(() => setCopied("yes"), () => setCopied("no"));
  const later = () => { try { localStorage.setItem(LATER, "1"); } catch { /* private mode: asks again */ } setHide(true); };
  return (
    <section className="deck-card animate-rise p-4" aria-label="Add to Home Screen">
      <div className="flex items-center gap-3">
        <span className="icon-tile hue-sky"><Icon name="phone" size={17} /></span>
        <h2 className="min-w-0 flex-1 text-[16px] font-semibold tracking-[-0.02em]">Make {NAME} an app on this iPhone</h2>
      </div>
      <ol className="mt-3 space-y-2.5 text-[14.5px] leading-snug text-dim">
        <li className="flex items-center gap-3"><span className="min-w-0 flex-1">1. Copy your sign-in.</span>
          <button className="btn h-11 px-4" onClick={() => void copy()}>{copied === "yes" ? "Copied" : "Copy"}</button></li>
        <li>2. Tap Safari's Share button, then <b className="font-medium text-text">Add to Home Screen</b>.</li>
        <li>3. Open {NAME} from the Home Screen and tap <b className="font-medium text-text">Paste and sign in</b>. Then turn on notifications there.</li>
      </ol>
      {copied === "no" && <p role="alert" className="mt-2 text-[13px] text-warn">Safari didn't allow the copy. Scan the PC's code again and copy the link it shows.</p>}
      <div className="mt-2 flex items-center"><span className="flex-1 text-[12.5px] text-faint">Don't share the link: it opens your {NAME}.</span>
        <button className="btn-ghost -mr-2 h-11 px-3 text-[14px]" onClick={later}>Not now</button></div>
    </section>
  );
}
