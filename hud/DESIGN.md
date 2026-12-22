# Basil HUD design system: HUD 2.0

This file is the standard every screen is held to. Tokens live
in `src/index.css` (`@theme` and the primitives under `@layer components`); components use the token names, never
raw colors.

HUD 2.0 was designed from a study of real top-grossing apps on Appllama. The reference board
and the spec it produced are in `research/today/patterns.md`: Structured's daily timeline, Athlytic's metric tiles,
lean's week strip and floating tab bar, GYMAX's hero card, Lovi's and ChatGO's assistant homes, Arise's ring.
Study 10+ real screens on Appllama before redesigning any other screen type, and add what you learn to `research/`.
The Appllama MCP is connected (`get_credits` is free):
about 30 credits per screen type, and notes in `research/` are reused instead of bought twice.

## The feel

A top-tier native app with JARVIS at its center. The page opens on Basil (his face and a greeting), not on a
dashboard of sentences. Everything that can be a number, a ring, a time or an icon is one; words are what's left
over. Dark, calm canvas under a sky that follows the real sun; solid tiles with generous corners; one accent for
what's live or yours to act on; identity colors that tell you what kind of thing you're looking at.

## Principles

1. **Glance first, read second.** A countdown is "3 days" big in a tile, never "in 3 days" inside a sentence. A
   pace is a ring ("1/4"), the day is a timeline, a heads-up is a tile. `glanceOf()`, `ofCount()`, `eventIcon()`,
   `gapNote()` and `weekDays()` in `src/lib.ts` turn Basil's sentences into these, and `tests/today.test.ts` pins them.
2. **One hero per screen.** Today at rest has one hero: the clock. Behind "More" there is one card with the accent
   wash (`deck-card-glow`): the one thing. In overwhelm mode the overwhelm card replaces it; they never both show.
3. **One accent, locked.** Basil green (`--color-glow`) is for what's live (today in the week strip, the live event,
   a done habit), the primary action, and progress. It warms with the daylight (`useDaylight`).
4. **Identity hues name a kind of thing, only inside icon tiles and data marks**, never text or chrome: sky =
   the calendar and travel, violet = sleep, Basil's mind and ideas, amber = the house, mail and packages, rose = the
   body and training, gray = everything else. `hueFor(icon)` picks it. Status (warn, bad) stays status.
5. **Tiles, not boxes of text.** One solid surface, 22 px corners, a faint top highlight and a hairline ring, a soft
   shadow. No glass on cards, no borders, no corner ticks.
6. **Actions are pills.** Buttons, chips and segmented controls are fully rounded.
7. **Long text is clamped.** Anything that can run past three lines on a phone (a first action, a summary) clamps
   with a "More".
8. **Motion explains.** Things arrive (280 ms, strong ease-out), respond (150 ms) and leave faster (160 ms). Press
   feedback is a 0.97 scale on press-in (`.press`). Rings filling may take 700 ms: that's the data moving. Reduced
   motion turns it all off.

## Canvas: the sky

The page is near-black (`--color-ink`). One soft wash at the top takes the color of the real sky right now: dawn,
day, dusk or night (`--color-sky-*`), from today's sunrise and sunset (`skyPhase()` in `src/ambience.ts`, set as
`html[data-sky]` by `useDaylight`). It's the only color behind content, and it's a reading, the way a weather app's
background is. With the daylight switch off it's a neutral gray. No other blobs, mesh gradients or glows.

## Tokens

| Role | Token | Value |
|---|---|---|
| Page | `--color-ink` | `#060607` |
| Tile | `--color-panel` | `#111215` |
| Raised (tile on tile, inputs, the tab bar) | `--color-raised` | `#17181c` |
| Hairline | `--color-edge` | `#202227` |
| Strong hairline | `--color-edge-strong` | `#2c2f35` |
| Text | `--color-text` | `#eceef0` |
| Secondary text | `--color-dim` | `#9ba1a8` |
| Quiet text | `--color-faint` | `#80868d` |
| Accent (basil) | `--color-glow` | `#86d6b0` |
| Accent, deep | `--color-glow-deep` | `#2b6a4d` |
| Warn | `--color-warn` | `#e8bd6a` |
| Bad | `--color-bad` | `#ef7d70` |
| Lamplight; identity: house, mail, packages | `--color-warm` | `#f0d39a` |
| Data: rain, flights; identity: calendar, travel | `--color-sky` | `#96c8ff` |
| Data: sleep; identity: sleep, mind, ideas | `--color-sleep` | `#b9a6ff` |
| Identity: body, training (icons and marks only) | `--color-rose` | `#f59bb0` |
| The sky wash | `--color-sky-dawn` / `-day` / `-dusk` / `-night` | `#e9a47c` / `#6fa8e0` / `#b27ac0` / `#3a4aa0` |
| The wall after 11 PM | `--color-night` | `#ff6a4d` |
| Control under the pointer, a switch that's off | `--color-hover` | `#1b1e22` |
| Input well | `--color-well` | `#121417` |
| Chosen segment | `--color-selected` | `#23272c` |
| Text on a basil fill | `--color-on-accent` | `#04120b` |
| Lamplight switch, on | `--color-warm-deep` | `#6e5626` |

Outside `@theme` the stylesheet never spells a color: a tint of a token is
`color-mix(in srgb, var(--color-glow) 7%, transparent)`, not `rgba(134, 214, 176, 0.07)`.

Type: Geist (sans and display), Geist Mono only for ids and code. `.page-title` 28 px semibold (the greeting),
`.section-title` 15.5-17 px semibold (a tile's title, sentence case), `.num` for any number that is the point
(display face, tabular, tight: 26-30 px in tiles, up to 260 px for the clock at rest), body 14.5-15 px, small labels
12-12.5 px semibold in `text-dim` or `text-faint`, sentence case. No wide-tracked uppercase mono labels.

Code that needs a color as a value (an SVG stroke, a ring, a data series) imports it from `src/tokens.ts` (`T`,
`SERIES`, `scoreColor()`, `withAlpha()`) or uses `var(--color-…)`, never a hex.

## Radius

| Class | Value | For |
|---|---|---|
| `rounded-xs` | 4 px | tiny data cells (the streak heatmap) |
| `rounded-md` | 8 px | tags, marks, inline code |
| `rounded-lg` | 12 px | small icon tiles, menu rows, list rows |
| `rounded-xl` | 16 px | inputs, icon tiles, tiles inside a tile |
| `rounded-2xl` | 22 px | tiles (`deck-card`, `panel`), the week strip's days |
| `rounded-3xl` | 30 px | hero tiles, sheets |
| `rounded-full` | pill | buttons, chips, segments, the tab bar, the talk button, habit toggles |

No arbitrary `rounded-[Npx]`, no bare `rounded` (`tests/tokens.test.ts`).

## Primitives

- `deck-card` / `panel`: the tile. `deck-card-glow`: the one hero.
- `icon-tile` (36 px) / `icon-tile-sm` (28 px) with a `hue-*` class (`hue-basil`, `hue-sky`, `hue-violet`,
  `hue-amber`, `hue-rose`, `hue-warn`, `hue-bad`, `hue-gray`): an icon in a tinted squircle.
- `num`, `page-title`, `section-title`, `deck-eyebrow` / `label` (small semibold labels), `deck-display`.
- `btn` / `btn-primary` / `btn-ghost` / `btn-danger` (pills), `chip` / `chip-glow` / `chip-warn` / `chip-warm`
  (tinted pills), `seg` (a pill track), `switch`, `input`.
- `press` (press-in feedback on a tappable tile), `scroller` (a horizontal row that snaps).
- Components: `Tile.tsx` (`Card`, `TileHead`: an icon tile + title + right-hand bits), `Ring.tsx` (a progress ring
  with anything in its middle).

## The mark

`AppMark` (`src/components/Orb.tsx`) is the logo: the Tactwell mark (`TactwellMark`) on a deep tile lit from above
(`LEAF.tile` to ink), inside a thin ring whose bright arc covers 72% of it from the top, clockwise. `scripts/make_icons.py` draws
the same icon for the phone (`public/apple-touch-icon.png`, `icon-192/512.png`, the maskable one) and writes
`public/favicon.svg`; change the two together. Where the assistant itself is meant (chat header, chat buttons), the
picked face (`Avatar`) is shown; the leaf is only one of the faces to pick.
The start-up (`Boot.tsx`) is the mark on the page's sky: its ring fills as each real system checks in as a chip
(from `/api/systems`), lands on exactly the icon's 72% arc, holds the finished icon with "All systems online" for
about 0.4 s, then fades out faster than it arrived. Once an hour at most; a tap or reduced motion skips it.

## The shell

- Phones: the header is Basil's mark (`AppMark`) and the page's name, plus the bell. The model, spend and the wall button live on
  the Basil page and under More. The tab bar floats: a pill with Today, Plan, Map and More, and Basil's own round
  talk button beside it (lean / Lovi). More opens a sheet of color-coded icon tiles (ChatGO). The scroll area's
  bottom padding clears the bar (`pb-[calc(104px+…)]`); `tests/overflow.test.ts` keeps pages from growing wider
  than the phone.
- Desktop: the sidebar's pages each have an icon tile, the open page's in its identity hue.

## Today, top to bottom (phone)

0. The rest view (Dec 14, see "The look: Hybrid"): the date, the big clock, ONE line and a quiet "More". It fills the
   first screen on every size. Everything numbered below is the rest of the page: on a phone it sits under the first
   screen (a scroll, or "More" scrolls to it); from 1024 px up it isn't drawn until "More" is tapped.
1. A weather pill; Basil's orb beside "Good morning, <the owner's name>."; at most two facts from his read (`heroFacts`).
2. The week strip: today filled in basil, a sky dot per calendar event, an amber dot for a key date; tap a day.
3. Glance tiles, two up: each heads-up with its number big (`glanceOf`), "while you were away", flight legs.
4. The one thing: the hero card, its pace as a ring, a full-width Start.
5. Small action tiles: try saying, the best focus window, when to leave.
6. Right now, then Your day (Structured's timeline with gap notes), Next on your plan (ring), the Garmin vitals as
   three tiles, travel, deliveries, what's new overnight.
7. Below the fold, lazy (`TodayMore.tsx`, NearView): the weekend, the move, Needs you, key dates, habits
   as round toggles.

Wider screens put the body's rings around the orb (only once "More" is open) and the tiles in more columns.

## Plan, top to bottom (phone)

Reference board: `research/plan/patterns.md`.

1. The hero: the plan's ring with its number, the headline ("Move-in in 3 days"), the live phase as a chip, and the
   next step with its first action clamped and a full-width Done.
2. The phase rings; tapping one opens that phase below.
3. The plan (Gymverse's plan overview): a dot per phase on a line, the live phase open in a basil frame, the rest one
   line each; steps are single lines (round check, title, due and minutes as chips) that open for the first action,
   the why and the tools.
4. The burndown, the week's room, then "Plan my week" as an agenda (Calisteniapp): a date block per day, each hold one
   line with its kind's color bar, a tinted tick and a cross, the why on tap; "Yes to all" is the one filled button.
5. The week in review and the filing forms as numbered single lines with the why
   and the answer box on tap.

## Motion 3.0: movements that mean something (study: `research/hud-3/patterns.md`)

Nothing moves unless data changed, Basil is doing something, or a tap landed. Reduced motion turns all of it off.
Animate only `transform`, `opacity` and SVG stroke offsets. Nothing runs while the screen is hidden.

| Movement | Timing | Means | Used for |
|---|---|---|---|
| move | `--dur-move` 220 ms, ease-in-out | this is the same thing, in a new place | reorder, a tile changing size, the day line's dot |
| grow | `--dur-arrive` 280 ms in, `--dur-exit` 160 ms back, ease-out | you went into this tile | tile to page, sheets, drawer, folded lists |
| count up | 600 ms, ease-out, from the old value | this number just changed | tile numbers, ring centers |
| fill | 700 ms, ease-out, from the old value | progress moved | rings, bars, chart lines |
| settle | 280 ms, one 1.03 scale and back | new, or just done | a delivery, a finished habit, a fresh result |
| breathe | 4 s loop, only on Basil's leaf while idle and visible | he's here | the orb |
| listen / think / speak | follows the mic level / a slow turn / follows his voice level | what he's doing now | the orb |
| become | springs of 0.45 to 1.55 stiffness per point, about 1 s to settle; an interruption bends the path, never cuts it | the same matter, in a new state | the living core |

Basil is one leaf: a page change moves him from his place to his place on the next page (`transit(apply, true)`,
`move` timing), and he gives one small wobble when he goes quiet.
He leans right, toward the page on a wide screen, while tools run or he speaks.

Stagger at most four items, 40 ms apart. First paint shows final values: nothing counts up from zero on load.

## The look: Hybrid (Dec 13): calm at rest, JARVIS when spoken to

- **Rest layer** (`Rest` in `Today.tsx`; the owner, Dec 14: "Today does not look any different"): Today at rest is the
  date, the big clock (up to 260 px, sized to its column) and ONE line, centered on the dark surface, on the tablet,
  the desktop, the monitor and the phone's first screen. The line is the first of these that exists (`restLine()` in
  `src/spoken.ts`): an unlocked door or the open garage (the only warn color at rest), the one thing in overwhelm
  mode, the next calendar event with its time and countdown, the lead fact of Basil's read, else the greeting.
  No rings, no leaf, no cyan, no accent, no tiles, no weather.
- **More:** one quiet chip under the line. From 1024 px up it opens the rest of Today in place (the clock steps
  back to 96 px and the chip says "Less"); the cards behind it aren't mounted, and fetch nothing, until then. Under
  1024 px the rest of Today is always there below the first screen, and the chip scrolls to it. Every visit to Today
  starts at rest. This morning, the one thing, the week, the health numbers and the health rings all live behind it.
- **Spoken-to layer** (`SpokenLayer.tsx`, rules in `src/spoken.ts`): a solid surface in place of the screen
  (`bg-ink`, no glass, no blur), the living core (`MindCore.tsx`, `src/core/`) with his caption under it. While it's up the page under it isn't drawn (`html[data-spoken] main { visibility: hidden }`), so nothing of
  Today reads through and no tap can land on a button nobody can see. From 1024 px up it covers the whole screen; on
  a phone it stops above the tab bar and the talk button. On Today, the wall or monitor display and the station
  tablet.
- **The living core**: one draw call of points on the graphics chip, no library, in a file of its own that only loads
  when somebody is being answered. The resting clock's digits come loose, become the avatar the user picked, and settle
  back into the time afterwards. Every shape is a reading: listening is a globe that swells with the mic, thinking is
  its mind with the areas its running tools belong to lit, speaking is the avatar inside a ring that carries the voice,
  and a short answer that is a time or a number is spelled out. Shapes only change where the springs pull
  (`core/shapes.ts`); the page's own thread does nothing between state changes. It draws at most 60 pictures a second,
  with fewer points on a phone. Reduced motion, or a screen without WebGL2, gets `HudRings` and the drawn avatar in
  `--color-arc` instead.
- **When:** he's heard or speaking; a voice turn in that screen's room holds it until its speaker is done; thinking alone only keeps it up; it leaves 900 ms after he's done. Never for typed
  messages, over a waiting confirmation, or in quiet hours. It never takes a tap and stops above the phone's bottom controls.
- Never permanent, and the rest layer never goes pastel.

## Never (the cheap-AI tells)

- Colored blobs, mesh gradients or glows behind content (the sky wash is the one exception, and it's a reading);
  neon outlines; glow shadows on buttons.
- A second accent; identity hues on text or chrome; rainbow status chips.
- Emoji as icons or bullets; sparkle icons for "AI".
- A sentence where a number would do; a run-on hero; text past three lines without a "More".
- Card soup: a card inside a card inside a card, or every line in its own pill.
- Wide-tracked uppercase mono labels; corner ticks, scanlines and other sci-fi decoration on ordinary tiles.
- Filler copy ("Here's what's happening today!"), exclamation marks.
- Spinning, pulsing or scanning decoration while nothing is happening.
- Raw hex colors in components (use tokens).
- Street addresses on screen or in anything Basil says. Event titles go through `eventTitle()` and locations through
  `placeName()` on the HUD; the server's day read and suggestions go through `strip_street_address()`
  (`basil/redact.py`); the full address only ever goes into a Maps link.

`tests/glow.test.ts`, `tests/surfaces.test.ts`, `tests/tokens.test.ts`, `tests/motion.test.ts`, `tests/a11y.test.ts`,
`tests/addresses.test.ts`, `tests/overflow.test.ts`, `tests/today.test.ts` and `tests/spoken.test.ts` (the rest view, the
one line, the solid spoken-to layer) pin these. Before and after pictures of the rest view at tablet, desktop and
phone sizes: `research/hud-3/calm-2026-12-14/`.

## Pre-flight (Appllama's mechanical gate)

Load the Appllama design skill before a HUD slice. Its anti-slop pre-flight is mechanical:
`.venv\Scripts\python.exe scripts\slop_preflight.py`. Run it before and after each slice and put both counts in the
changelog. A failed count is a fix, not a judgment call. Targets: raw hex in components 0, radius classes off the
scale 0, emoji in chrome 0, every gradient and backdrop blur with its reason in `tests/surfaces.test.ts`.

## Review before shipping a screen

Render it at phone (375-390 px) and desktop (1440 px). Check: one hero; the accent only where something is live or
actionable; identity hues only in icon tiles and marks; every number that matters is big; nothing past three lines
without "More"; text contrast on every surface; the page no wider than the phone and the tab bar pinned; the screen
reads in three seconds. Compare it side by side with the best Appllama reference for that screen type.
