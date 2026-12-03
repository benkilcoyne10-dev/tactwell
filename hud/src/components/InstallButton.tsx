import { NAME } from "../brand";
import { useEffect, useState } from "react";
import { INSTALL_EVENT, canInstall, install, isInstalled } from "../install";
import Icon from "./Icon";
import { toast } from "./Toasts";

/** "Install Basil": shown only where the browser offers it and Basil isn't installed yet. Installed, Basil opens in
 *  its own window on the laptop (no address bar, no tabs, the header doubles as the title bar) and full screen from
 *  a home-screen icon on the phone. */
export function useInstallable(): boolean {
  const [ok, setOk] = useState(canInstall());
  useEffect(() => {
    const changed = () => setOk(canInstall());
    window.addEventListener(INSTALL_EVENT, changed);
    return () => window.removeEventListener(INSTALL_EVENT, changed);
  }, []);
  return ok;
}

export default function InstallButton({ variant = "chip" }: { variant?: "chip" | "row" }) {
  const ok = useInstallable();
  if (!ok) {
    if (variant === "row" && isInstalled()) return <span className="text-[12px] text-glow">Installed on this device</span>;
    return null;
  }
  const go = async () => {
    const outcome = await install();
    if (outcome === "accepted") toast(`${NAME} is installed: open it from your Start menu or home screen`, { icon: "spark", tone: "done" });
  };
  return variant === "chip" ? (
    <button className="chip chip-glow hover:brightness-125" onClick={() => void go()}
      title={`Install ${NAME} as an app: its own window, no browser bars`}>
      <Icon name="expand" size={13} /> Install
    </button>
  ) : (
    <button className="btn-primary px-3 py-1.5 text-[12.5px]" onClick={() => void go()}>Install {NAME} as an app</button>
  );
}
