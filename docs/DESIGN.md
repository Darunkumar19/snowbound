# Snowbound dashboard design brief

The dashboard is one screen with no login. A snow-clearing engineer looks at a map, gets a clearing plan, approves it, and updates it with a crew voice note. A judge should understand it in 20 seconds.

This brief turns the team's design spec (18 Dec) into rules the frontend follows. [CLAUDE.md](../CLAUDE.md) and [PLAN.md](PLAN.md) win if anything here disagrees with them.

## 1. Direction: Swiss Alpine Dispatch

An alpine emergency operations screen: the topographic map is the centrepiece, the chrome around it is crisp, flat and quiet, and colour appears only when it means something. It must read cleanly in a compressed 1080p YouTube video.

- **Map first.** The map fills the screen. Map controls sit in fixed grid cells (title, legend, replay) so they never overlap each other or the valley.
- **60-30-10 colour.** 60% cool neutral surfaces, 30% slate ink and 1 px borders, 10% status colour. Status colour is functional only.
- **Type.** IBM Plex Sans for UI and headings, IBM Plex Mono for every number, ID and time. Every number uses `tabular-nums` so counters do not jitter during the replay. Hindi transcripts use Noto Sans Devanagari.
- **No** gradients, neon, purple, cards inside cards, or alert() pop-ups. Sections are separated by 1 px dividers and whitespace on an 8 px grid. One shadow: `0 1px 2px rgba(15,23,42,0.06)`.

**Update, 20 Dec:** the visual pass moved the dashboard to the "survey-office field map" direction in CLAUDE.md. Surfaces are paper-toned, headings use Source Serif 4, numbers stay in IBM Plex Mono, buttons and panels are flat with 3 px corners, and blocked roads, cut-off villages and errors use safety orange. The token names below are unchanged (so the JS did not change), but their values now live in `frontend/style.css`: `--crimson` is safety orange, `--amber` is ochre, `--emerald` is a muted green and `--steel` is survey blue. The hex values in the table are the earlier ones.

### Tokens

| Token | Value | Use |
|---|---|---|
| `--canvas` | `#F8FAFC` | app background |
| `--panel` | `#FFFFFF` | panels, controls |
| `--inset` | `#F1F5F9` | table headers, inset boxes |
| `--ink` | `#0F172A` | text, primary structure |
| `--ink-2` | `#475569` | secondary labels |
| `--line` | `#CBD5E1` | 1 px borders |
| `--crimson` / `--crimson-tint` | `#DC2626` / `#FEF2F2` | blocked roads, cut-off villages, errors |
| `--amber` / `--amber-tint` | `#D97706` / `#FFFBEB` | plan awaiting approval, escalation, "simulated storm" |
| `--emerald` / `--emerald-tint` | `#059669` / `#ECFDF5` | connected, cleared, approved, best replay result |
| `--steel` / `--steel-tint` | `#1D4ED8` / `#EFF6FF` | machines, assigned work, primary buttons, active pipeline step |
| `--road` | `#94A3B8` | open roads |

Cut-off villages are a hollow crimson ring; connected villages are a filled emerald dot. Shape carries the meaning, so red/green colour blindness does not hide it. Body text is always `--ink` or `--ink-2`.

### Dark mode

Same slate family, inverted: canvas #020617, panel #0F172A, inset #1E293B, ink #F1F5F9.
Status colours step one shade brighter (crimson #F87171, amber #FBBF24, emerald #34D399,
steel #60A5FA) so they keep 4.5:1 on the panel, and text on them turns dark. The basemap
switches to OpenFreeMap `dark`. The page follows the system setting until someone presses
the sun/moon button; that choice is kept in localStorage. Road colours are CSS classes
(`rd-line`, `rd-casing`, ...) reading the tokens, so switching needs no repaint.

## 2. Layout

```
+--------------------------------------------------------------------------------+
| Snowbound   S3 > Transcribe > Extract > Step Functions > Plan            [Reset]|
+------------------------------------------------------+-------------------------+
| [map title]                                          | 26,714 people cut off   |
|                                                      | (replay: person-hours   |
|              MAP (Leaflet + OpenFreeMap)             |  so far, restored at)   |
|                                                      |-------------------------|
|                                                      | Clearing plan, Approve  |
|                                                      | Crew voice note         |
| [legend]        [Replay: A | B | C  > ====o==== t]   | Field log, Machines     |
|                                                      | Benchmark, credits      |
+------------------------------------------------------+-------------------------+
```

- Desktop: map left, panel 440 px on the right, scrolls on its own, collapsible with the tab on its left edge.
- The AWS pipeline strip lives in the top bar so it is always visible. Each step lights only from a real field in `GET /state`, never on a timer.
- Phone (under 860 px): the map takes the top of the screen, the legend starts folded, the replay bar sits under it, and the panel follows below. The headline number and the plan come first.
- Labels: placed in priority order (cut-off villages by population, hospitals, connected villages, depot, towns) and dropped if they would overlap a label already placed or a machine tag. A dropped marker keeps its dot and its name as a hover title. Below zoom 11 the population line is hidden.

## 3. Components, in the order a judge sees them

### Map
- Roads: open roads grey; **blocked roads thick solid crimson**; a road a machine is assigned to is crimson with a steel-blue dash over it ("work assigned"). The spine highway is drawn thicker.
- Villages, colour-blind safe: **cut off = hollow crimson ring + "CUT OFF" tag**, connected = filled emerald dot. Shape and label carry the meaning, so red/green colour blindness (about 1 in 12 men) does not hide it. Size grows with population; the population is shown in mono under the name.
- Hospitals: navy square with a cross. Depots: ink triangle. Machines: a mono ID tag (`JCB-03`) with a status style.
- When a village flips from cut off to connected, it pulses once in green.
- A machine assigned to a road gets a dashed leader line to that road. It does **not** animate along the road in the live demo, because ETAs are plan estimates, not tracked progress (honesty rule 8). In Replay, machines move between simulated frames.
- Loading state: a quiet "Loading road graph" label on the map background. If the tiles fail, the roads still draw on the plain background.

### Headline number
The top of the panel: people cut off from a hospital now (big mono number), with the plan's estimate under it ("Plan reconnects 4,210 people, all access back in about 6.5 h, estimated"). A comparison against a baseline is shown only when a Replay or benchmark result supports it.

### Plan card
- Button: **Plan now** when there is no plan, **Re-plan now** after. States: idle, planning (disabled, "Planning..."), and "Re-plan failed, press again" (crimson banner) when `replanStale` is true.
- Status stamp, like a rubber stamp: PENDING (amber, needs action), APPROVING, APPROVED (emerald), REJECTED, SUPERSEDED ("a newer plan replaced it"), ESCALATED ("timed out, escalated"), NOTHING TO DO.
- One row per machine: machine ID, road name, estimated start and clear time (every ETA says "est."), villages reconnected, people helped. Then totals: person-hours cut off and hours until access is restored, both labelled estimated.
- Approve / Reject with a countdown bar to `approvalDeadline` (15 min, or 30 s in demo mode). The bar is amber and turns crimson in the last 20%. At zero it shows "Timed out, escalating".
- Demo timeout toggle sits under the buttons: "Demo: 30 s approval window".

### Crew voice note (the demo moment)
- Three ways in: **Record** (20 s max), **Upload** an audio file, and **Simulate crew voice note** with the 3 sample clips (road cleared, machine broken, unclear).
- States: recording (crimson dot and timer), uploading, transcribing (20 to 30 s, with an elapsed-time counter), result.
- **AWS pipeline strip** under the buttons, so judges see AWS in the video without slides: `S3 upload → Transcribe (hi-IN) → Extract road + status → Step Functions approval → Plan updated`. Each step lights from real signals in `GET /state`: the upload returns, the job is in `pendingVoiceJobs`, a crew event or note appears, a plan with this `triggerEventId` is PENDING, then APPROVED. Nothing is animated on a timer.
- Result: the Hindi transcript (Devanagari, when the API returns it) and the extracted road, machine and status as three mono fields.

### Notes feed
Newest first, each with a mono time and a kind tag: UNCLEAR, NO CHANGE, FAILED, ESCALATED, session expired. These are plain ink text; only "needs a call" items get a crimson tag. Crew events show the Hindi transcript (`transcriptHi`) under the line, or "Transcript not available".

### Machines
A short list: ID, type, status. FREE = outline tag, ASSIGNED = steel-blue tag with the road, BROKEN = crimson tag.

### Replay (kept minimal)
A bar at the bottom of the map: planner toggle (Snowbound, Nearest first, Biggest village first), play/pause, a scrubber and a simulated clock. The map and the headline follow the current frame whether it is playing, paused or scrubbed: people cut off, person-hours so far (summed from the frames, ending on the server's `personHoursCutOff`), and when all access is restored. Switching planner keeps the same simulated time. It shows each planner's total person-hours, the lowest in emerald. "Back to live" returns to the live state. Split-screen comparison is cut.

### Benchmark card
Collapsed by default (`<details>`). Expanded: per metric and per baseline, wins, ties and losses, mean for each engine, our worst storm and our largest loss. A row where we lose more than we win is marked "baseline better here", never hidden. The caption always reads **"100 simulated storms on this graph with these closure rules"**, plus the commit and `k`.

### Status banners
Small inline banners at the top of the panel: "Busy, retrying" on HTTP 429 (back-off 1 s, 2 s, 4 s), "Re-plan pending", "Re-plan failed, press again".

## 4. Text that must be on screen (honesty rules)
- "Simulated storm closures" on the map.
- "OpenStreetMap road segments" on the map, plus map attribution: OpenFreeMap, OpenMapTiles, OpenStreetMap contributors (ODbL).
- "est." or "estimated" next to every ETA and every plan total.
- "100 simulated storms on this graph with these closure rules" on the benchmark card.
- Footer: OpenStreetMap (ODbL), Census 2011 (approximate populations), the AI tools in [AI_TOOLS.md](../AI_TOOLS.md), and "Not an official tool. A human approves every plan."
- While the graph is placeholder data, a "Placeholder graph" tag shows next to the storm badge.

## 5. Build notes
- Plain HTML, CSS and JS, no build step. Data goes in with `textContent`, never `innerHTML`.
- Libraries from unpkg with SRI hashes: Leaflet 1.9.4, MapLibre GL JS 5.24.2 and `@maplibre/maplibre-gl-leaflet` 0.1.4 (OpenFreeMap serves vector tiles, so Leaflet needs the MapLibre bridge).
- Fonts from Google Fonts (all under the SIL Open Font License).
- Fixture mode: open `index.html?fixture=1` to run the whole UI on local fixture data with no API (`frontend/fixture.js`). It shows a "Fixture data" tag and is for design work and rehearsal only, never for the video's live AWS segment.
- Nothing here changes the frozen contracts.

## 6. Priority if time runs short
1. Map with cut-off and connected villages.
2. Plan card with Approve and Reject.
3. Voice note flow and the AWS pipeline strip.
4. Benchmark card.
5. Phone layout.
6. Replay (bare minimum).
