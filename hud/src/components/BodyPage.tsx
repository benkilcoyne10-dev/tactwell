import { lazy } from "react";
import type { PacksState } from "../packs";
import type { Basil } from "../useBasil";
import { useFlags } from "./FlagSwitch";
import Health from "./Health";
import Sections from "./Sections";
import { useData } from "./useData";

const Gym = lazy(() => import("./Gym"));
const LaunchList = lazy(() => import("./LaunchList"));
const Trials = lazy(() => import("./Trials"));
const OfferCard = lazy(() => import("./OfferCard"));
const WorkoutLog = lazy(() => import("./WorkoutLog"));

/** Your body (sleep, recovery, food, workouts) and the garage gym's coaching sessions. */
export default function BodyPage({ basil }: { basil: Basil }) {
  const flags = useFlags(basil.version);
  // the fitness pack's workout log: inside Gym sessions on the first owner's install, its own section elsewhere
  const fitness = !!useData<PacksState>("/api/packs", basil.version, 5 * 60000).data?.packs.find((p) => p.id === "fitness")?.on;
  return (
    <Sections id="Health" items={[
        { key: "health", label: "Recovery", render: () => <Health basil={basil} /> },
        ...(fitness && !flags.owner ? [{ key: "workouts", label: "Workouts", render: () => <WorkoutLog version={basil.version} /> }] : []),
        ...(flags.owner ? [
          { key: "gym", label: "Gym sessions", render: () => <Gym basil={basil} /> },
          { key: "launch", label: "Launch list", render: () => <LaunchList basil={basil} /> },
          { key: "trials", label: "Trials", render: () => <Trials basil={basil} /> },
        ] : []),
        ...(flags.on("23-offer-builder") ? [{ key: "offer", label: "Coaching offer", render: () => <OfferCard basil={basil} /> }] : []),
      ]} />
  );
}
