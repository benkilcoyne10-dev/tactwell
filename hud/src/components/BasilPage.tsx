import { lazy } from "react";
import type { Basil } from "../useBasil";
import { useFlags } from "./FlagSwitch";
import MindCard from "./MindCard";
import MyProtocols from "./MyProtocols";
import Sections from "./Sections";
import Systems from "./Systems";

const MemoryPanel = lazy(() => import("./Memory"));
const Manual = lazy(() => import("./Manual"));
const Links = lazy(() => import("./Links"));
const Notifications = lazy(() => import("./Notifications"));
const Skills = lazy(() => import("./Skills"));
const Rewind = lazy(() => import("./Rewind"));
const Us = lazy(() => import("./Us"));
const Roadmap = lazy(() => import("./Roadmap"));
const Team = lazy(() => import("./Team"));
const Scorecard = lazy(() => import("./Scorecard"));
const SettingsPanel = lazy(() => import("./SettingsPanel"));

/** Basil himself: how he's feeling and your history together, your days, what he's learning and knows,
 *  what he did, what he can do, and how he's running. */
export default function BasilPage({ basil }: { basil: Basil }) {
  const flags = useFlags(basil.version);
  return (
    <Sections id="Basil" items={[
        { key: "us", label: "Us", render: () => <Us basil={basil} /> },
        { key: "team", label: "Team", render: () => <Team basil={basil} /> },
        { key: "kpis", label: "KPIs", render: () => <Scorecard basil={basil} /> },
        { key: "rewind", label: "Rewind", render: () => <Rewind basil={basil} /> },
        { key: "learning", label: "Learning", render: () => <MindCard basil={basil} /> },
        { key: "memory", label: "Memory", render: () => <MemoryPanel basil={basil} /> },
        { key: "manual", label: "How I work", render: () => <Manual basil={basil} /> },
        { key: "links", label: "Links", render: () => <Links basil={basil} /> },
        { key: "activity", label: "Activity", render: () => <Notifications basil={basil} /> },
        { key: "skills", label: "Skills", render: () => <><MyProtocols version={basil.version} /><Skills basil={basil} /></> },
        ...(flags.on("21-one-settings-page") ? [{ key: "settings", label: "Settings", render: () => <SettingsPanel basil={basil} /> }] : []),
        { key: "systems", label: "Systems", render: () => <Systems basil={basil} /> },
        ...(flags.owner ? [{ key: "roadmap", label: "Roadmap", render: () => <Roadmap basil={basil} /> }] : []),
      ]} />
  );
}
