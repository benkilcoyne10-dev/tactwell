import { lazy, Suspense } from "react";
import { AVATAR } from "../brand";
import TactwellMark from "./TactwellMark";

const AvatarArt = lazy(() => import("./avatarArt"));

/** The built-in looks, all shipped with the app: no uploads and no outside images. The ids match AVATARS in
 *  basil/assistant_choice.py, which only ever hands on one of them; "mark" is the product's own. */
export default function Avatar({ id = AVATAR, size = 32, className = "", label = "" }: { id?: string; size?: number; className?: string; label?: string }) {
  const mark = <TactwellMark size={size} className={className} label={label} />;
  if (id === "mark") return mark;
  return <Suspense fallback={mark}><AvatarArt id={id} size={size} className={className} label={label} /></Suspense>;
}
