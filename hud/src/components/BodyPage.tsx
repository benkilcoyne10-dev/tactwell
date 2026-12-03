import { lazy } from "react";
import type { Basil } from "../useBasil";
import { useFlags } from "./FlagSwitch";
import Health from "./Health";
import Sections from "./Sections";

const Gym = lazy(() => import("./Gym"));
const LaunchList = lazy(() => import("./LaunchList"));
const Trials = lazy(() => import("./Trials"));
const OfferCard = lazy(() => import("./OfferCard"));

/** Your body (sleep, recovery, food, workouts) and the garage gym's coaching sessions. */
export default function BodyPage({ basil }: { basil: Basil }) {
  const flags = useFlags(basil.version);
  return (
    <Sections id="Health" items={[
        { key: "health", label: "Recovery", render: () => <Health basil={basil} /> },
        ...(flags.owner ? [
          { key: "gym", label: "Gym sessions", render: () => <Gym basil={basil} /> },
          { key: "launch", label: "Launch list", render: () => <LaunchList basil={basil} /> },
          { key: "trials", label: "Trials", render: () => <Trials basil={basil} /> },
        ] : []),
        ...(flags.on("23-offer-builder") ? [{ key: "offer", label: "Coaching offer", render: () => <OfferCard basil={basil} /> }] : []),
      ]} />
  );
}
