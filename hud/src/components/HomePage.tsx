import { lazy } from "react";
import { useFlags } from "./FlagSwitch";
import type { Basil } from "../useBasil";
import CardBoundary from "./CardBoundary";
import Floorplan from "./Floorplan";
import DemoFloorPlan from "./DemoFloorPlan";
import Sections from "./Sections";
import HouseFacts from "./HouseFacts";

const Vision = lazy(() => import("./Vision"));
const Upkeep = lazy(() => import("./Upkeep"));
const HouseManual = lazy(() => import("./HouseManual"));
const Walkthrough = lazy(() => import("./Walkthrough"));
const DocumentVault = lazy(() => import("./DocumentVault"));

/** The house, and the cameras that watch it. Each section in its own boundary: one that crashes shows a quiet
 *  note instead of blanking Home. */
export default function HomePage({ basil }: { basil: Basil }) {
  const flags = useFlags(basil.version);
  return (
    <Sections id="Home" items={[
        { key: "house", label: "Home", render: () => (
          <div className="space-y-4">
            <CardBoundary name="Floorplan"><Floorplan basil={basil} /></CardBoundary>
            {/* the synthetic demo only: no house connected (hardware "off"), so a made-up plan, never the real one */}
            {basil.state?.hardware === "off" && <CardBoundary name="DemoFloorPlan"><DemoFloorPlan /></CardBoundary>}
          </div>
        ) },
        { key: "cameras", label: "Cameras", render: () => <CardBoundary name="Cameras"><Vision basil={basil} /></CardBoundary> },
        ...(flags.owner ? [{ key: "movein", label: "Move-in", render: () => <CardBoundary name="Walkthrough"><Walkthrough basil={basil} /></CardBoundary> }] : []),
        { key: "manual", label: "Manual", render:() => <CardBoundary name="HouseManual"><HouseManual basil={basil} /></CardBoundary> },
        { key: "facts", label: "Facts", render: () => <CardBoundary name="HouseFacts"><HouseFacts basil={basil} /></CardBoundary> },
        { key: "upkeep", label: "Upkeep", render: () => <CardBoundary name="Upkeep"><Upkeep basil={basil} /></CardBoundary> },
        { key: "documents", label: "Documents", render: () => <CardBoundary name="DocumentVault"><DocumentVault basil={basil} /></CardBoundary> },
      ]} />
  );
}
