/** Small stroke icon set drawn for Basil (24px grid, currentColor). */
const PATHS: Record<string, string> = {
  home: "M4 10.5 12 4l8 6.5V19a1 1 0 0 1-1 1h-4.5v-5.5h-5V20H5a1 1 0 0 1-1-1z",
  package: "M3.5 7.5 12 3l8.5 4.5v9L12 21l-8.5-4.5zM3.5 7.5 12 12l8.5-4.5M12 12v9M7.75 5.25l8.5 4.5",
  tasks: "M9 6h11M9 12h11M9 18h11M4 6l1 1 2-2M4 12l1 1 2-2M4 18l1 1 2-2",
  mindmap: "M12 9a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM5 21a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM19 21a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM10.5 8.6 6.5 15.4M13.5 8.6l4 6.8",
  vision: "M2.5 12S6 5.5 12 5.5 21.5 12 21.5 12 18 18.5 12 18.5 2.5 12 2.5 12zM12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6z",
  memory: "M6 4h12a1 1 0 0 1 1 1v15l-7-4-7 4V5a1 1 0 0 1 1-1z",
  skills: "M12 3l2.2 5.3L20 9l-4.4 3.8L17 18.5 12 15.6 7 18.5l1.4-5.7L4 9l5.8-.7z",
  gym: "M3 9v6M6 6v12M18 6v12M21 9v6M6 12h12",
  health: "M12 20s-7.5-4.6-7.5-10.2A4.3 4.3 0 0 1 12 7.2a4.3 4.3 0 0 1 7.5 2.6C19.5 15.4 12 20 12 20z",
  activity: "M3 12h4l2.5-6 5 12 2.5-6h4",
  plug: "M9 3v5M15 3v5M6 8h12v3a6 6 0 0 1-12 0zM12 17v4",
  mic: "M12 15a3 3 0 0 0 3-3V6a3 3 0 0 0-6 0v6a3 3 0 0 0 3 3zM6 11.5a6 6 0 0 0 12 0M12 17.5V21",
  send: "M4.5 12 20 4.5l-4 15.5-4.5-6.5zM11.5 13.5 20 4.5",
  lock: "M6.5 11h11a1 1 0 0 1 1 1v7a1 1 0 0 1-1 1h-11a1 1 0 0 1-1-1v-7a1 1 0 0 1 1-1zM8.5 11V8a3.5 3.5 0 0 1 7 0v3",
  unlock: "M6.5 11h11a1 1 0 0 1 1 1v7a1 1 0 0 1-1 1h-11a1 1 0 0 1-1-1v-7a1 1 0 0 1 1-1zM8.5 11V8a3.5 3.5 0 0 1 6.7-1.4",
  garage: "M3 20V9l9-5 9 5v11M7 20v-8h10v8M7 15h10M7 17.5h10",
  thermo: "M10 14.5V5a2 2 0 0 1 4 0v9.5a4 4 0 1 1-4 0zM12 9v8",
  bulb: "M9 18h6M10 21h4M12 3a6 6 0 0 0-3.5 10.9c.6.5 1 1.2 1 2V16h5v-.1c0-.8.4-1.5 1-2A6 6 0 0 0 12 3z",
  walk: "M13 5.5a1.5 1.5 0 1 0 0-3 1.5 1.5 0 0 0 0 3zM10 21l2-6 2.5 2.5V21M8 12l2-4 3 1 2 3h3M12 15l-1-6",
  chevron: "M9 6l6 6-6 6",
  cloud: "M7 18.5h10a4 4 0 0 0 .6-8 5.5 5.5 0 0 0-10.7-1.2A4.5 4.5 0 0 0 7 18.5z",
  cloudsun: "M8 3.5v1.5M3.5 8H5M4.8 4.8l1 1M12.2 5.8l-1 1M5.5 11A3 3 0 0 1 10.7 7M8.5 20h9a3.5 3.5 0 0 0 .5-7 5 5 0 0 0-9.6-1.1A4 4 0 0 0 8.5 20z",
  rain: "M7 15.5h10a4 4 0 0 0 .6-8 5.5 5.5 0 0 0-10.7-1.2A4.5 4.5 0 0 0 7 15.5zM8 18.5l-1 2M12 18.5l-1 2M16 18.5l-1 2",
  snow: "M7 14.5h10a4 4 0 0 0 .6-8 5.5 5.5 0 0 0-10.7-1.2A4.5 4.5 0 0 0 7 14.5zM8 18h.01M12 19.5h.01M16 18h.01M10 21.5h.01M14 21.5h.01",
  fog: "M4 9h16M6 13h12M4 17h16M8 21h8",
  storm: "M7 15h10a4 4 0 0 0 .6-8 5.5 5.5 0 0 0-10.7-1.2A4.5 4.5 0 0 0 7 15zM12.5 15l-2 3.5h3l-2 3.5",
  wind: "M3 9h11a2.5 2.5 0 1 0-2.5-2.5M3 13h15a3 3 0 1 1-3 3M3 17h7",
  calendar: "M5 6h14a1 1 0 0 1 1 1v12a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1zM4 10h16M8 4v4M16 4v4",
  pin: "M12 21s6.5-5.6 6.5-11a6.5 6.5 0 0 0-13 0c0 5.4 6.5 11 6.5 11zM12 12.5a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5z",
  expand: "M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5",
  close: "M6 6l12 12M18 6 6 18",
  spark: "M12 3v4M12 17v4M3 12h4M17 12h4M5.6 5.6l2.8 2.8M15.6 15.6l2.8 2.8M18.4 5.6l-2.8 2.8M8.4 15.6l-2.8 2.8",
  shield: "M12 3 5 6v5.5c0 4.3 3 7.7 7 9.5 4-1.8 7-5.2 7-9.5V6z",
  moon: "M20 14.5A8 8 0 1 1 9.5 4a6.5 6.5 0 0 0 10.5 10.5z",
  bell: "M6 16.5V11a6 6 0 1 1 12 0v5.5l1.5 2h-15zM10 20.5a2 2 0 0 0 4 0",
  target: "M12 3.5a8.5 8.5 0 1 0 8.5 8.5M12 7.5a4.5 4.5 0 1 0 4.5 4.5M12 12l7.5-7.5M16.5 4.5h3v3",
  focus: "M12 4.5a7.5 7.5 0 1 0 0 15 7.5 7.5 0 0 0 0-15zM12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6zM12 1.5v3M12 19.5v3M1.5 12h3M19.5 12h3",
  sun: "M12 16.5a4.5 4.5 0 1 0 0-9 4.5 4.5 0 0 0 0 9zM12 2v2M12 20v2M2 12h2M20 12h2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M19.1 4.9l-1.4 1.4M6.3 17.7l-1.4 1.4",
  away: "M14 4h5a1 1 0 0 1 1 1v14a1 1 0 0 1-1 1h-5M10 16l4-4-4-4M14 12H4",
  speaker: "M4 9.5h3.5L12 5.5v13l-4.5-4H4zM16 9a4 4 0 0 1 0 6M18.5 6.5a7.5 7.5 0 0 1 0 11",
  wave: "M3 12h2M7 8v8M11 5v14M15 8v8M19 10.5v3M21 12h0",
  bluetooth: "M7 7.5l10 9-5 4.5V3l5 4.5-10 9",
  battery: "M3.5 8.5h14a1 1 0 0 1 1 1v5a1 1 0 0 1-1 1h-14a1 1 0 0 1-1-1v-5a1 1 0 0 1 1-1zM20.5 11v2M5.5 10.5v3M8 10.5v3",
  phone: "M8 3h8a1 1 0 0 1 1 1v16a1 1 0 0 1-1 1H8a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1zM11 18h2",
  mouse: "M12 3a6 6 0 0 1 6 6v6a6 6 0 0 1-12 0V9a6 6 0 0 1 6-6zM12 7v3",
  music: "M9 18V5l11-2v13M9 18a3 3 0 1 1-6 0 3 3 0 0 1 6 0zM20 16a3 3 0 1 1-6 0 3 3 0 0 1 6 0z",
  car: "M4 16.5V12l2-5h12l2 5v4.5zM4 12h16M6.5 16.5v2M17.5 16.5v2M7.5 14h.01M16.5 14h.01",
  play: "M8 5.5v13l11-6.5z",
  pause: "M7.5 5.5h3v13h-3zM13.5 5.5h3v13h-3z",
  plane: "M12 2.5c.8 0 1.5.7 1.5 1.5v5.5l7 4v2l-7-2v4.5l2 1.5v1.5L12 20l-3.5 1v-1.5l2-1.5V13.5l-7 2v-2l7-4V4c0-.8.7-1.5 1.5-1.5z",
  flag: "M5.5 21V4M5.5 4h11l-2.2 4 2.2 4h-11",
};

export type IconName = keyof typeof PATHS;

export default function Icon({ name, size = 18, className = "", strokeWidth = 1.7 }: { name: IconName | string; size?: number; className?: string; strokeWidth?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={strokeWidth}
      strokeLinecap="round" strokeLinejoin="round" className={className} aria-hidden="true">
      <path d={PATHS[name] ?? PATHS.spark} />
    </svg>
  );
}
