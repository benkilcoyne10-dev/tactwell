import { toast } from "./Toasts";

/** The GitHub link on a card and, for a stranger's issue, a reply made of README text. Basil posts nothing. */
export default function DraftReply({ url, text }: { url: string; text?: string }) {
  return (
    <>
      <a className="chip py-1 text-[12.5px] hover:brightness-125" href={url} target="_blank" rel="noreferrer">Open on GitHub</a>
      {text && (
        <>
          <pre className="max-h-48 w-full overflow-auto whitespace-pre-wrap rounded-2xl bg-white/[0.05] p-3 font-sans text-[12.5px]">{text}</pre>
          <button className="chip py-1 text-[12.5px] hover:brightness-125" onClick={async () => {
            try { await navigator.clipboard.writeText(text); toast("Reply copied", { tone: "done" }); }
            catch { toast("Couldn't copy it. Select the text instead.", { icon: "close" }); }
          }}>Copy reply</button>
        </>
      )}
    </>
  );
}
