import { NAME } from "../brand";
import type { Talk } from "../useTalk";
import Icon from "./Icon";

/** The mic in the middle of the tab bar: hold and let go, or tap and pause. */
export default function TalkButton({ talk }: { talk: Talk }) {
  const on = talk.phase === "listening";
  return (
    <button aria-label={on ? "Send what you said" : `Talk to ${NAME}`} {...talk.press}
      className={`absolute left-1/2 top-1/2 grid h-[72px] w-[72px] -translate-x-1/2 -translate-y-1/2 touch-none select-none place-items-center rounded-full shadow-[0_14px_32px_-12px_rgba(0,0,0,0.95)] ring-4 ring-ink transition-transform duration-150 active:scale-[0.97] motion-reduce:transition-none ${talk.cancel ? "bg-raised text-warn" : "bg-glow text-on-accent"}`}>
      <Icon name={talk.cancel ? "close" : on && !talk.held ? "send" : "mic"} size={28} />
    </button>
  );
}
