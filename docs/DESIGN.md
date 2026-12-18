# Snowbound dashboard design brief

The dashboard is one screen with no login. A snow-clearing engineer looks at a map, gets a clearing plan, approves it, and updates it with a crew voice note. A judge should understand it in 20 seconds.

This brief turns the team's design spec (18 Dec) into rules the frontend follows. [CLAUDE.md](../CLAUDE.md) and [PLAN.md](PLAN.md) win if anything here disagrees with them.

## 1. Direction: a survey-office field map

The screen should look like the map an engineer pins on the office wall, with a ledger beside it.

- **Map first.** The map fills the screen. Panels sit at the edges and never cover the valley.
- **Paper and slate.** Paper-grey background, slate ink, muted map tiles (OpenFreeMap Positron, desaturated a little more in CSS).
- **One loud colour.** Safety orange marks blocked roads and things that need action now (cut-off villages, a plan waiting for approval, a failed re-plan). Nothing else is orange.
- **Type.** Source Serif 4 for headings, IBM Plex Mono for every number (ETAs, counts, km, people, hours), IBM Plex Sans for body text.
- **No** Inter, gradients, drop-shadow card grids or purple. Sections are separated by hairline rules, like a ledger.

### Tokens

| Token | Value | Use |
|---|---|---|
| `--paper` | `#ebe7dc` | page and map background |
| `--sheet` | `#f6f3ea` | panel |
| `--ink` | `#1f2a30` | text, primary buttons, open-road casing |
| `--muted` | `#5d676b` | secondary text |
| `--rule` | `#c9c1ae` | hairlines |
| `--orange` | `#e2560f` | blocked roads, cut-off villages, action needed |
| `--green` | `#2d6a4f` | connected villages, approved |
| `--road` | `#8f969a` | open roads |
| `--hosp` | `#1d4e89` | hospitals only |

Orange on paper and green on paper both pass WCAG AA for large text and graphics (3:1). Body text is always `--ink` or `--muted`.

## 2. Layout

```
+--------------------------------------------------------------------------+
| SNOWBOUND  Kullu valley snow-clearing dispatch [SIMULATED STORM] [Reset] |
+----------------------------------------------------+---------------------+
| Simulated storm closures                           | 2,600 people        |
| OpenStreetMap road segments                        | cut off (headline)  |
|                                                    |---------------------|
|              MAP (Leaflet + OpenFreeMap)           | Plan  [Plan now]    |
|                                                    | rows, totals,       |
|                                                    | Approve / Reject    |
|                                                    |---------------------|
| [legend]             [Replay: A | B | C  > 2.5 h]  | Crew voice note     |
|                                                    | pipeline strip      |
|                                                    | Notes, Machines     |
|                                                    | Benchmark (details) |
+----------------------------------------------------+---------------------+
| Credits: OSM (ODbL), OpenFreeMap, Census 2011, Open-Meteo, AI tools      |
+--------------------------------------------------------------------------+
```

- Desktop: map left, panel 420 px on the right, scrolls on its own.
- Phone (under 760 px): the map takes the top 46% of the screen, and the panel becomes a bottom sheet with a handle. The headline number and the plan come first, so the crew side looks right in the video.

## 3. Components, in the order a judge sees them

### Map
- Roads: open roads grey; **blocked roads thick solid orange**; a road a machine is assigned to is orange with an ink dash over it ("work assigned"). The spine highway is drawn thicker.
- Villages, colour-blind safe: **cut off = hollow orange ring + "CUT OFF" tag**, connected = filled green dot. Shape and label carry the meaning, so red/green colour blindness (about 1 in 12 men) does not hide it. Size grows with population; the population is shown in mono under the name.
- Hospitals: navy square with a cross. Depots: ink triangle. Machines: a mono ID tag (`JCB-03`) with a status style.
- When a village flips from cut off to connected, it pulses once in green.
- A machine assigned to a road gets a dashed leader line to that road. It does **not** animate along the road in the live demo, because ETAs are plan estimates, not tracked progress (honesty rule 8). In Replay, machines move between simulated frames.
- Loading state: a quiet "Loading road graph" label on the paper background. If the tiles fail, the roads still draw on paper.

### Headline number
The top of the panel: people cut off from a hospital now (big mono number), with the plan's estimate under it ("Plan reconnects 4,210 people, all access back in about 6.5 h, estimated"). A comparison against a baseline is shown only when a Replay or benchmark result supports it.

### Plan card
- Button: **Plan now** when there is no plan, **Re-plan now** after. States: idle, planning (disabled, "Planning..."), and "Re-plan failed, press again" (orange banner) when `replanStale` is true.
- Status stamp, like a rubber stamp: PENDING (orange, needs action), APPROVING, APPROVED (green), REJECTED, SUPERSEDED ("a newer plan replaced it"), ESCALATED ("timed out, escalated"), NOTHING TO DO.
- One row per machine: machine ID, road name, estimated start and clear time (every ETA says "est."), villages reconnected, people helped. Then totals: person-hours cut off and hours until access is restored, both labelled estimated.
- Approve / Reject with a countdown bar to `approvalDeadline` (15 min, or 30 s in demo mode). The bar turns orange in the last 20%. At zero it shows "Timed out, escalating".
- Demo timeout toggle sits under the buttons: "Demo: 30 s approval window".

### Crew voice note (the demo moment)
- Three ways in: **Record** (20 s max), **Upload** an audio file, and **Simulate crew voice note** with the 3 sample clips (road cleared, machine broken, unclear).
- States: recording (orange dot and timer), uploading, transcribing (20 to 30 s, with an elapsed-time counter), result.
- **AWS pipeline strip** under the buttons, so judges see AWS in the video without slides: `S3 upload → Transcribe (hi-IN) → Bedrock extraction → Step Functions approval → Plan updated`. Each step lights from real signals in `GET /state`: the upload returns, the job is in `pendingVoiceJobs`, a crew event or note appears, a plan with this `triggerEventId` is PENDING, then APPROVED. Nothing is animated on a timer.
- Result: the Hindi transcript (Devanagari, when the API returns it) and the extracted road, machine and status as three mono fields.

### Notes feed
Newest first, each with a mono time and a kind tag: UNCLEAR, NO CHANGE, FAILED, ESCALATED, session expired. These are plain ink text; only "needs a call" items get an orange tag.

### Machines
A short list: ID, type, status. FREE = outline tag, ASSIGNED = ink tag with the road, BROKEN = struck-through orange tag.

### Replay (kept minimal)
A small control on the map: engine toggle (Snowbound, Nearest-first, Biggest-village-first), play/pause and a simulated clock ("t = 2.5 h, simulated"). After a run it shows each engine's person-hours. Split-screen comparison is cut.

### Benchmark card
Collapsed by default (`<details>`). Expanded: per metric and per baseline, wins, ties and losses, mean for each engine, our worst storm and our largest loss. A row where we lose more than we win is marked "baseline better here", never hidden. The caption always reads **"100 simulated storms on this graph with these closure rules"**, plus the commit and `k`.

### Status banners
Small inline banners at the top of the panel: "Busy, retrying" on HTTP 429 (back-off 1 s, 2 s, 4 s), "Re-plan pending", "Re-plan failed, press again".

## 4. Text that must be on screen (honesty rules)
- "Simulated storm closures" on the map.
- "OpenStreetMap road segments" on the map, plus map attribution: OpenFreeMap, OpenMapTiles, OpenStreetMap contributors (ODbL).
- "est." or "estimated" next to every ETA and every plan total.
- "100 simulated storms on this graph with these closure rules" on the benchmark card.
- Footer: OpenStreetMap (ODbL), Census 2011 (approximate populations), Open-Meteo, the AI tools in [AI_TOOLS.md](../AI_TOOLS.md), and "Not an official tool. A human approves every plan."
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
5. Phone bottom sheet.
6. Replay (bare minimum).
