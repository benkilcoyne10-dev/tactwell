import { useState } from "react";
import { post } from "../api";
import { PUBLIC_NAME } from "../brand";
import Icon from "./Icon";
import { toast } from "./Toasts";
import { useData } from "./useData";

export type UpdateStatus = {
  current: string; one_click: boolean; available: string | null; ready: string | null; needs_manual: string | null;
  page: string | null; error: string | null; settings: { check: boolean; auto_install: boolean };
};

/** A slim line when a downloaded update is waiting, or when this version is too old to update itself. */
export default function UpdateBanner({ version }: { version: number }) {
  const { data } = useData<UpdateStatus>("/api/updates", version);
  const [busy, setBusy] = useState(false);
  if (!data?.one_click || (!data.ready && !data.needs_manual)) return null;
  const restart = async () => {
    setBusy(true);
    try {
      await post("/api/updates", { action: "restart" });
      toast(`${PUBLIC_NAME} is restarting to install the update.`, { tone: "done" });
    } catch (e) {
      toast(e instanceof Error ? e.message : "Couldn't restart", { tone: "warn" });
      setBusy(false);
    }
  };
  const auto = data.settings.auto_install;
  return (
    <div role="status" className="flex flex-wrap items-center gap-2 rounded-xl border border-glow/30 bg-glow/[0.06] px-3 py-2 text-[12.5px] text-text animate-rise">
      <Icon name="spark" size={14} />
      {data.ready ? (
        <>
          <span className="min-w-0 flex-1">
            {auto ? `${PUBLIC_NAME} ${data.ready} is ready. It installs the next time ${PUBLIC_NAME} starts.`
              : `${PUBLIC_NAME} ${data.ready} is ready to install.`}
          </span>
          <button className="chip py-0.5 text-[11px]" disabled={busy} onClick={() => void restart()}>
            {auto ? "Restart now" : "Install now"}
          </button>
        </>
      ) : (
        <span className="min-w-0 flex-1">
          {`${PUBLIC_NAME} ${data.needs_manual} is out. This version can't update itself: download it once by hand.`}
          {data.page && <> <a className="underline" href={data.page} target="_blank" rel="noreferrer">Download page</a></>}
        </span>
      )}
    </div>
  );
}
