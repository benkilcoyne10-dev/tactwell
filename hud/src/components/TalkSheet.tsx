import { useState } from "react";
import { NAME, PUBLIC_NAME } from "../brand";
import type { Basil } from "../useBasil";
import type { Talk } from "../useTalk";
import Icon from "./Icon";
import Orb from "./Orb";
import { toast } from "./Toasts";

/** Talking on the phone: the whole screen is the orb and the words. The mic button stays the tab bar's own, drawn
 *  above this, so the finger that started the talk is the one that ends it. */
export default function TalkSheet({ basil, talk, onChat }: { basil: Basil; talk: Talk; onChat: () => void }) {
  const [typed, setTyped] = useState("");
  const { phase, words, note } = talk;
  const last = basil.messages[basil.messages.length - 1];
  const answer = phase === "answer" ? note : phase === "sending" && last?.role === "basil" && last.streaming ? last.text : "";
  const orb = phase === "down" ? "offline" : phase === "listening" ? "listening" : basil.speaking ? "speaking" : phase === "sending" ? "thinking" : "idle";
  const title = phase === "listening" ? (talk.cancel ? "Let go to cancel" : talk.mute ? "Tap the button to start" : "Listening")
    : phase === "sending" ? (answer ? "" : "Thinking") : phase === "trouble" ? "That didn't work" : phase === "down" ? "Can't reach your PC" : "";
  const hint = phase === "listening" ? (talk.cancel ? "Nothing will be sent" : talk.held ? "Let go to send. Slide away to cancel." : "Pause when you're done, or tap to send.")
    : phase === "answer" ? "Hold or tap to answer back" : phase === "trouble" ? "Hold or tap the button to try again" : "";
  const keep = () => {
    const text = typed.trim();
    if (!text) return;
    basil.send(text);
    setTyped("");
    talk.close();
    toast("Kept on this phone. It goes when your PC is back.", { icon: "phone", tone: "done" });
  };
  return (
    <div role="dialog" aria-label={`Talk to ${NAME}`} className="boot-canvas sheet-in fixed inset-0 z-[25] flex flex-col px-6 pt-[calc(12px+env(safe-area-inset-top))] pb-[calc(116px+env(safe-area-inset-bottom))] lg:hidden">
      <div className="talk-x flex justify-end">
        <button className="btn-ghost -mr-3 grid h-11 w-11 place-items-center p-0" onClick={talk.close} aria-label="Close"><Icon name="close" size={18} /></button>
      </div>
      {/* a phone held sideways (.talk-* in index.css): half the size, so the words and the hint stay above the button */}
      <div className="talk-orb mt-[4vh] flex shrink-0 justify-center"><Orb state={orb} level={basil.micLevel} speech={basil.speechLevel} tools={basil.tools} size={176} /></div>
      <div className="talk-words mx-auto mt-6 flex min-h-0 w-full max-w-md flex-1 flex-col text-center" aria-live="polite">
        {title && <p className={`text-[15px] font-semibold ${talk.cancel || phase === "trouble" || phase === "down" ? "text-warn" : "text-dim"}`}>{title}</p>}
        <div className="min-h-0 flex-1 overflow-y-auto">
          {words && phase !== "down" && (
            <p className={answer ? "mt-1 text-[15px] leading-snug text-faint" : "mt-3 text-balance text-[26px] font-semibold leading-[1.22] tracking-[-0.025em] text-text"}>{words}</p>
          )}
          {answer && <p className="mt-4 text-balance whitespace-pre-line text-[21px] font-medium leading-[1.35] tracking-[-0.015em] text-text">{answer}</p>}
          {phase === "trouble" && note && <p className="mt-2 text-[15px] leading-relaxed text-dim">{note}</p>}
          {phase === "down" && (
            <>
              <p className="mt-2 text-[15px] leading-relaxed text-dim">{PUBLIC_NAME} lives on your PC, so talking needs it on. Type it instead: it waits here and goes when the PC is back.</p>
              <form className="mt-5 flex gap-2" onSubmit={(e) => { e.preventDefault(); keep(); }}>
                <input autoFocus aria-label="Message to send later" value={typed} onChange={(e) => setTyped(e.target.value)} placeholder="Type it for later" enterKeyHint="send"
                  className="h-12 min-w-0 flex-1 rounded-full border border-edge bg-raised px-4 text-[16px] outline-none focus:border-glow/40" />
                <button className="btn-primary h-12 px-5 text-[15px]" disabled={!typed.trim()}>Keep</button>
              </form>
            </>
          )}
        </div>
        {(phase === "answer" || phase === "trouble") && (
          <div className="flex justify-center pt-3"><button className="btn h-11 px-5" onClick={onChat}>Open the chat</button></div>
        )}
        <p className="min-h-5 pt-3 text-[13px] text-faint">{hint}</p>
      </div>
    </div>
  );
}
