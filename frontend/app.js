// Snowbound dashboard. Plain JS, no build step. Data goes in with textContent only (no innerHTML).
// Layout and states: docs/DESIGN.md. API shapes: contracts/*.example.json.
"use strict";

const FIXTURE = window.SNOWBOUND_FIXTURE || null; // set by fixture.js when the URL has ?fixture=1
const API = (window.SNOWBOUND_CONFIG || {}).apiUrl;
const $ = (id) => document.getElementById(id);
const ENGINE_NAMES = { A: "Snowbound", B: "Nearest-first", C: "Biggest village first", R: "Random valid choice" };

function el(tag, text, cls) {
  const e = document.createElement(tag);
  if (text !== undefined && text !== null) e.textContent = text;
  if (cls) e.className = cls;
  return e;
}
const fmt = (n) => (n == null ? "-" : Math.round(n).toLocaleString("en-IN"));
const fmtH = (h) => (h == null ? "-" : `${Number(h).toFixed(1)} h`);
const fmtMin = (m) => {
  if (m == null) return "-";
  const h = Math.floor(m / 60), mm = Math.round(m % 60);
  return h ? `${h} h ${String(mm).padStart(2, "0")}` : `${mm} min`;
};
const clock = (t) => new Date(t).toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit", hour12: false });

// ------------------------------------------------------------------ session and API
function sessionId() {
  let sid = localStorage.getItem("snowbound.sid");
  if (!sid || !/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/.test(sid)) {
    sid = crypto.randomUUID();
    localStorage.setItem("snowbound.sid", sid);
  }
  return sid;
}
const SID = sessionId();
// Approval window: 15 minutes unless "Fast demo" is ticked (30 s, for recording the video).
const fastDemo = () => $("demo-timeout").checked;
$("demo-timeout").checked = localStorage.getItem("snowbound.fastDemo") === "1";
$("demo-timeout").addEventListener("change", (e) => localStorage.setItem("snowbound.fastDemo", e.target.checked ? "1" : "0"));

// Plan item 15: on HTTP 429 from API Gateway throttling show "Busy, retrying" and back off
// 1 s, 2 s, 4 s. A 429 from our own API (voice-note limits) carries "error" and is shown at once.
const flags = { busyRetry: false, error: null };
async function api(method, path, body) {
  const headers = { "x-session-id": SID, "x-demo-timeout": fastDemo() ? "30" : "900" };
  if (body !== undefined) headers["content-type"] = "application/json";
  for (const wait of [1000, 2000, 4000, null]) {
    const res = FIXTURE
      ? await FIXTURE.fetch(method, path, body, headers)
      : await fetch(API + path, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) });
    const data = await res.json().catch(() => ({}));
    if (res.status === 429 && wait !== null && !data.error) {
      flags.busyRetry = true; renderBanners();
      await new Promise((ok) => setTimeout(ok, wait));
      continue;
    }
    flags.busyRetry = false;
    if (!res.ok) {
      const err = new Error(data.error || `HTTP ${res.status}`);
      err.status = res.status;
      err.data = data;
      throw err;
    }
    return data;
  }
  throw new Error("Busy. Please try again in a moment.");
}

// ------------------------------------------------------------------ map
let graph = null;
const map = L.map("map", { zoomControl: true, attributionControl: true, zoomSnap: 0.25, minZoom: 7, maxBoundsViscosity: 0.8 });
map.attributionControl.setPrefix('<a href="https://leafletjs.com">Leaflet</a>');
const TILE_ATTRIBUTION =
  '<a href="https://openfreemap.org" target="_blank">OpenFreeMap</a> ' +
  '<a href="https://www.openmaptiles.org/" target="_blank">&copy; OpenMapTiles</a> ' +
  'Data from <a href="https://www.openstreetmap.org/copyright" target="_blank">OpenStreetMap</a> (ODbL)';

let basemap = null;
let shownStyle = null;
const basemapStyle = () => `https://tiles.openfreemap.org/styles/${document.documentElement.dataset.theme === "dark" ? "dark" : "positron"}`;

// OpenFreeMap serves vector tiles, drawn by MapLibre GL through the Leaflet bridge.
// If WebGL or the bridge is missing, the roads still draw on the paper background.
try {
  if (L.maplibreGL && window.maplibregl && maplibregl.supported?.() !== false) {
    basemap = L.maplibreGL({
      style: (shownStyle = basemapStyle()),
      attributionControl: { customAttribution: TILE_ATTRIBUTION },
    }).addTo(map);
  } else {
    map.attributionControl.addAttribution(TILE_ATTRIBUTION);
  }
} catch (err) {
  console.warn("basemap unavailable", err);
  map.attributionControl.addAttribution(TILE_ATTRIBUTION);
}

// Terrain feel. OpenFreeMap serves flat vector tiles only: no hillshade or contour layer exists in its
// style, and the CSP allows no other tile host. So this tints the land layers the style already has (forest,
// park, glacier, water) and adds two fill layers from the SAME openmaptiles source (rock and grass), so
// forested slopes, bare rock and valley floor read apart. It is a colour treatment, not elevation data.
const TERRAIN = {
  light: { wood: "#B9CDB3", park: "#D6E3CE", glacier: "#EAF1F6", water: "#B4CCE0", rock: "#D4D0C6", grass: "#E1EAD6", ice: "#FBFDFF" },
  dark:  { wood: "#20402A", park: "#1D3025", glacier: "#2A3644", water: "#14283D", rock: "#36322D", grass: "#1F2B22", ice: "#2C3A4A" },
};
function tintTerrain(m) {
  try {
    const t = TERRAIN[document.documentElement.dataset.theme === "dark" ? "dark" : "light"];
    const set = (id, color) => { if (m.getLayer(id)) m.setPaintProperty(id, "fill-color", color); };
    set("landcover_wood", t.wood); set("park", t.park); set("landuse_park", t.park); set("landcover_glacier", t.glacier); set("water", t.water);
    if (m.getLayer("landcover_wood")) { // the stock style only shows forest from zoom 10; the valley view sits at 9 to 10
      m.setLayerZoomRange("landcover_wood", 7, 24);
      m.setPaintProperty("landcover_wood", "fill-opacity", 0.95);
    }
    if (m.getLayer("landcover_wood") && !m.getLayer("sb_rock")) {
      const base = { type: "fill", source: m.getLayer("landcover_wood").source, "source-layer": "landcover", minzoom: 7 };
      const fade = 0.9;
      m.addLayer({ ...base, id: "sb_rock", filter: ["match", ["get", "class"], ["rock", "sand"], true, false], paint: { "fill-color": t.rock, "fill-opacity": fade } }, "landcover_wood");
      m.addLayer({ ...base, id: "sb_ice", filter: ["match", ["get", "class"], ["ice"], true, false], paint: { "fill-color": t.ice, "fill-opacity": fade } }, "landcover_wood");
      m.addLayer({ ...base, id: "sb_grass", filter: ["match", ["get", "class"], ["grass", "farmland", "wetland"], true, false], paint: { "fill-color": t.grass, "fill-opacity": fade } }, "landcover_wood");
    } else { set("sb_rock", t.rock); set("sb_grass", t.grass); set("sb_ice", t.ice); }
  } catch (err) { console.warn("terrain tint skipped", err); }
}
// The GL map only exists once Leaflet has given the map a view, so hook it when the layer is added.
try {
  basemap?.on("add", () => {
    const gl = basemap.getMaplibreMap();
    if (!gl) return;
    gl.on("style.load", () => tintTerrain(gl));
    if (gl.isStyleLoaded()) tintTerrain(gl);
  });
  const gl0 = basemap?.getMaplibreMap?.();
  if (gl0) { gl0.on("style.load", () => tintTerrain(gl0)); if (gl0.isStyleLoaded()) tintTerrain(gl0); }
} catch (err) { console.warn("terrain tint unavailable", err); }

map.createPane("roads").style.zIndex = 410;
const edgeLayers = {};   // id -> { casing, line, dash, w }
const nodeMarkers = {};  // id -> marker
const calloutLayer = L.layerGroup().addTo(map);
let callouts = [];       // [{ el, latlng }] machine callouts, placed by declutter()
let lastCut = null;

function nodeKind(n) {
  if (n.isHospital) return "hosp";
  if (n.isDepot) return "depot";
  if (n.population > 0) return "village";
  return n.id.startsWith("N_J_") ? "junction" : "place";
}

// Grows with population but stays small, so a cluster of villages (Manali) stays readable.
const villageSize = (n) => Math.round(Math.min(22, 10 + Math.sqrt(n.population) / 12));

function villageIcon(n, cut, flip) {
  const size = villageSize(n);
  const root = el("div", undefined, `mk mk-village ${cut ? "cut" : "ok"}${flip ? " flip" : ""}`);
  const shape = el("div", undefined, "mk-shape");
  shape.style.width = shape.style.height = `${size}px`;
  const label = el("div", undefined, "mk-label");
  label.append(document.createTextNode(n.name));
  // "cut off" is written out as well as drawn (ring), so it never relies on colour alone
  label.append(el("span", cut ? `${fmt(n.population)} cut off` : `${fmt(n.population)} people`, cut ? "pop cut" : "pop"));
  // Bigger villages win ties inside a tier, so a cluster (Manali) shows its largest names.
  label.dataset.prio = (cut ? LABEL_PRIO.cutVillage : LABEL_PRIO.village) + n.population / 1e6;
  root.append(shape, label);
  return L.divIcon({ html: root, className: "", iconSize: [0, 0] });
}

function placeIcon(n) {
  const kind = nodeKind(n);
  const root = el("div", undefined, `mk mk-${kind === "place" ? "junction" : kind}`);
  root.append(el("div", kind === "hosp" ? "+" : undefined, "mk-shape"));
  if (kind !== "junction") {
    const label = el("div", n.name, `mk-label${kind === "hosp" ? "" : " minor"}`);
    label.dataset.prio = LABEL_PRIO[kind];
    root.append(label);
  }
  return L.divIcon({ html: root, className: "", iconSize: [0, 0] });
}

// Screen radius of each marker's shape: labels start just outside it and never cover it.
function shapeRadius(n) {
  const k = nodeKind(n);
  return k === "village" ? villageSize(n) / 2 : k === "hosp" ? 10 : k === "depot" ? 7 : 3;
}

function describeNode(n) {
  const k = nodeKind(n);
  if (k === "hosp") return `${n.name}, hospital`;
  if (k === "depot") return `${n.name}, machine depot`;
  if (k !== "village") return n.name;
  const cut = lastCut && lastCut.has(n.id);
  return `${n.name}, about ${fmt(n.population)} people, ${cut ? "cut off from every hospital" : "can reach a hospital"}`;
}

function setMarkerA11y(n) {
  const e = nodeMarkers[n.id]?.getElement();
  if (!e) return;
  e.setAttribute("role", "button");
  e.setAttribute("aria-label", describeNode(n));
}

async function loadGraph() {
  graph = FIXTURE ? await FIXTURE.graph() : await (await fetch("graph.json")).json();
  graph.nodeById = Object.fromEntries(graph.nodes.map((n) => [n.id, n]));
  graph.edgeById = Object.fromEntries(graph.edges.map((e) => [e.id, e]));
  graph.machineById = Object.fromEntries((graph.machines || []).map((m) => [m.id, m]));
  $("placeholder-tag").hidden = !graph.placeholder;
  // Real OSM road shapes (swap [lon,lat] to [lat,lon]); a straight line is the fallback.
  const shapes = {};
  try {
    const gj = await (await fetch("kullu_valley_roads.geojson")).json();
    for (const f of gj.features) shapes[f.properties.id] = f.geometry.coordinates.map(([lon, lat]) => [lat, lon]);
  } catch (err) { console.warn("road shapes not loaded, drawing straight lines", err); }
  for (const e of graph.edges) {
    const a = graph.nodeById[e.u], b = graph.nodeById[e.v];
    const ll = shapes[e.id] || [[a.lat, a.lon], [b.lat, b.lon]];
    const w = e.isSpine ? 5 : 3.5;
    const casing = L.polyline(ll, { pane: "roads", weight: w + 4, opacity: 0.95, className: "rd-casing", interactive: false }).addTo(map);
    // A wide invisible line on top makes thin roads easy to hover and click.
    const line = L.polyline(ll, { pane: "roads", weight: w, className: "rd-line", lineCap: "round", interactive: false }).addTo(map);
    const dash = L.polyline(ll, { pane: "roads", weight: Math.max(2, w - 1.5), className: "rd-dash", dashArray: "6 8", interactive: false });
    const hit = L.polyline(ll, { pane: "roads", weight: 16, opacity: 0, className: "rd-hit" }).addTo(map);
    hit.bindTooltip(() => roadTooltip(e), { sticky: true });
    hit.on("click", (ev) => hit.closeTooltip() && L.popup({ maxWidth: 280, className: "sb-popup" }).setLatLng(ev.latlng).setContent(roadPopup(e)).openOn(map));
    hit.on("mouseover", () => highlightRoad(e.id, true));
    hit.on("mouseout", () => highlightRoad(e.id, false));
    edgeLayers[e.id] = { casing, line, dash, hit, w };
  }
  for (const n of graph.nodes) {
    const kind = nodeKind(n);
    const icon = kind === "village" ? villageIcon(n, false) : placeIcon(n);
    const m = L.marker([n.lat, n.lon], {
      icon, keyboard: kind !== "junction", title: n.name, riseOnHover: true,
      zIndexOffset: n.isHospital ? 200 : 0, interactive: kind !== "junction",
    }).addTo(map);
    if (kind !== "junction") m.on("click", () => m.unbindPopup().bindPopup(nodePopup(n), { className: "sb-popup", maxWidth: 280, offset: [0, -6] }).openPopup());
    nodeMarkers[n.id] = m;
    setMarkerA11y(n);
  }
  fitValley();
  $("map-loading").hidden = true;
}

// ------------------------------------------------------------------ map popups
function assignmentFor(edgeId) {
  const p = current?.currentPlan;
  if (!p || replaying || ["REJECTED", "SUPERSEDED", "ESCALATED"].includes(p.status)) return null;
  return (p.assignments || []).find((a) => a.edgeId === edgeId) || null;
}
const machineOn = (edgeId) => (current?.machines || []).find((m) => m.status === "ASSIGNED" && m.edgeId === edgeId);
const isBlocked = (edgeId) => (replaying ? shownBlocked : new Set(current?.blockedEdges || [])).has(edgeId);

function roadTooltip(e) {
  const m = !replaying && machineOn(e.id);
  const status = isBlocked(e.id) ? (m ? `blocked, ${m.id} clearing` : "blocked") : "open";
  return `${e.name} · ${e.lengthKm} km · ${status}`;
}

function popupShell(title, sub) {
  const box = el("div", undefined, "pop");
  box.append(el("p", title, "pop-title"));
  if (sub) box.append(el("p", sub, "pop-sub"));
  return box;
}
const popRow = (k, v, cls) => { const r = el("div", undefined, "pop-row"); r.append(el("span", k, "k"), el("span", v, `v ${cls || ""}`)); return r; };

function roadPopup(e) {
  const box = popupShell(e.name, `${e.lengthKm} km${e.isSpine ? ", main valley road" : ""}`);
  const blocked = isBlocked(e.id);
  box.append(popRow("Status", blocked ? "Blocked (simulated storm)" : "Open", blocked ? "bad" : "good"));
  const m = !replaying && machineOn(e.id);
  const a = assignmentFor(e.id);
  if (m) box.append(popRow("Machine", `${m.id}, clearing now`, "num"));
  else if (a) box.append(popRow("Machine", `${a.machineId}, in the plan`, "num"));
  if (a) {
    box.append(popRow("Clear by", `${fmtMin(a.etaClearedMin)} (plan estimate)`, "num"));
    box.append(popRow("Reconnects", reconnectText(a), "num"));
  }
  if (blocked && m) box.append(crewButton(e.id, "btn btn-go btn-sm btn-wide"));
  return box;
}

const closedHospitals = () => new Set(replaying ? [] : current?.closedHospitals || []);

function hospitalPopup(n) {
  const box = popupShell(n.name, "Hospital");
  const closed = closedHospitals().has(n.id);
  box.append(popRow("Status", closed ? "Marked closed by the dispatcher" : "Open", closed ? "bad" : "good"));
  if (!replaying && current) {
    const b = el("button", closed ? "Reopen hospital" : "Mark hospital closed", "btn btn-quiet btn-sm btn-wide");
    b.type = "button";
    b.title = "Villages that can reach only closed hospitals count as cut off, and Snowbound re-plans.";
    b.onclick = (ev) => {
      ev.stopPropagation();
      map.closePopup();
      act(() => api("POST", "/hospital", { nodeId: n.id, closed: !closed }), b, "Saving...");
    };
    box.append(b);
  }
  return box;
}

function nodePopup(n) {
  const k = nodeKind(n);
  if (k === "hosp") return hospitalPopup(n);
  if (k !== "village") return popupShell(n.name, k === "depot" ? "Machine depot" : "Town or junction");
  const cut = lastCut && lastCut.has(n.id);
  const box = popupShell(n.name, `About ${fmt(n.population)} people (Census 2011, approximate)`);
  box.append(popRow("Status", cut ? "Cut off from every hospital" : "Can reach a hospital", cut ? "bad" : "good"));
  if (cut && !replaying) {
    const a = (current?.currentPlan?.assignments || []).find((x) => (x.reconnects || []).includes(n.id));
    const p = current?.currentPlan;
    if (a && p && !["REJECTED", "SUPERSEDED", "ESCALATED"].includes(p.status)) {
      const road = graph.edgeById[a.edgeId]?.name || a.edgeId;
      box.append(popRow("Plan", `${a.machineId} clears ${road}, by about ${fmtMin(a.etaClearedMin)} (estimate)`));
    } else {
      box.append(popRow("Plan", "Not reconnected by the current plan yet"));
    }
  }
  return box;
}

function reconnectText(a) {
  const now = reconnectsNow(a), behind = a.marginalPopulation || 0;
  if (behind > now) return `${fmt(now)} now, opens the way to ${fmt(behind)}`;
  return `${fmt(now)} people`;
}

function highlightRoad(id, on) {
  const L_ = edgeLayers[id];
  if (!L_) return;
  for (const layer of [L_.casing, L_.line]) layer.getElement()?.classList.toggle("hl", on);
}

// ------------------------------------------------------------------ label placement
// Every label and machine callout is placed in priority order at the first side (right,
// left, above, below) where it covers no marker and no label already placed. Callouts are
// always placed; a label with no free side is hidden (its dot stays, and so does its hover
// title). Zoomed out, labels lose the population line.
const LABEL_PRIO = { cutVillage: 4, hosp: 3, village: 2, depot: 1, place: 0 };
const ZOOMED_OUT_BELOW = 11;
const GAP = 5;
const SIDE = {
  right: (w, h, r) => [r + GAP, -h / 2],
  left: (w, h, r) => [-w - r - GAP, -h / 2],
  above: (w, h, r) => [-w / 2, -h - r - 2],
  below: (w, h, r) => [-w / 2, r + 2],
};
const SIDE_ORDER = {
  callout: ["left", "right", "above", "below"],
  place: ["left", "right", "above", "below"],
  depot: ["below", "left", "right", "above"],
  other: ["right", "left", "above", "below"],
};
function declutter() {
  if (!graph) return;
  map.getContainer().classList.toggle("map-zoomed-out", map.getZoom() < ZOOMED_OUT_BELOW);
  const taken = [];
  const hit = (a) => taken.some((b) => a.l < b.r && b.l < a.r && a.t < b.b && b.t < a.b);
  const items = [];
  for (const n of graph.nodes) {
    const k = nodeKind(n);
    const pt = map.latLngToContainerPoint([n.lat, n.lon]);
    const r = shapeRadius(n);
    if (k !== "junction") taken.push({ l: pt.x - r - 1, r: pt.x + r + 1, t: pt.y - r - 1, b: pt.y + r + 1 });
    const e = nodeMarkers[n.id]?.getElement()?.querySelector(".mk-label");
    if (e) items.push({ e, pt, r, prio: Number(e.dataset.prio || 0), order: SIDE_ORDER[k] || SIDE_ORDER.other });
  }
  for (const c of callouts) items.push({ e: c.el, pt: map.latLngToContainerPoint(c.latlng), r: 9, prio: 100, order: SIDE_ORDER.callout, always: true });
  items.sort((a, b) => b.prio - a.prio);
  const pad = 2;
  for (const it of items) {
    it.e.classList.remove("culled");
    const w = it.e.offsetWidth, h = it.e.offsetHeight;
    const at = (side) => {
      const [dx, dy] = SIDE[side](w, h, it.r);
      return { side, dx, dy, box: { l: it.pt.x + dx - pad, r: it.pt.x + dx + w + pad, t: it.pt.y + dy - pad, b: it.pt.y + dy + h + pad } };
    };
    let spot = it.order.map(at).find((c) => !hit(c.box));
    if (!spot && it.always) spot = at(it.order[0]);
    if (!spot) { it.e.classList.add("culled"); continue; }
    it.e.style.transform = `translate(${Math.round(spot.dx)}px, ${Math.round(spot.dy)}px)`;
    it.e.dataset.side = spot.side;
    taken.push(spot.box);
  }
}
map.on("zoomend moveend", () => requestAnimationFrame(declutter));

// Padding leaves room for the title and the replay bar, but never more than a share of the
// map: fixed padding taller than a short map made Leaflet zoom out to the world (or throw).
let userMoved = false;
function fitValley() {
  const bounds = L.latLngBounds(graph.nodes.map((n) => [n.lat, n.lon]));
  const { x: w, y: h } = map.getSize();
  if (w < 50 || h < 50) return; // hidden or collapsed; the resize handler fits again later
  const narrow = window.innerWidth <= 760;
  const side = Math.min(narrow ? 24 : 90, w * 0.12);
  const top = Math.min(narrow ? 48 : 56, h * 0.12);
  const bottom = Math.min(narrow ? 40 : 96, h * 0.2);
  map.setMaxBounds(bounds.pad(1.5));
  map.fitBounds(bounds, { paddingTopLeft: [side, top], paddingBottomRight: [side, bottom], maxZoom: 13 });
}
for (const ev of ["mousedown", "touchstart", "wheel", "keydown"]) map.getContainer().addEventListener(ev, () => { userMoved = true; }, { passive: true });

// Machines: one callout per place. A machine clearing a road sits on that road (the
// assignment, not a tracked position); a free or broken one sits at its node.
let shownBlocked = new Set();
function paint(blocked, cutOff, assignedEdges, machines) {
  const b = new Set(blocked), a = new Set(assignedEdges), c = new Set(cutOff);
  shownBlocked = b;
  for (const [id, L_] of Object.entries(edgeLayers)) {
    const isBlk = b.has(id) || a.has(id);
    L_.line.setStyle({ weight: isBlk ? L_.w + 1.5 : L_.w });
    L_.line.getElement()?.classList.toggle("blocked", isBlk);
    L_.casing.setStyle({ weight: (isBlk ? L_.w + 1.5 : L_.w) + 4 });
    if (a.has(id)) L_.dash.addTo(map); else L_.dash.remove();
  }
  for (const n of graph.nodes) {
    if (nodeKind(n) !== "village") continue;
    const wasCut = lastCut ? lastCut.has(n.id) : c.has(n.id);
    const flip = false; // no reconnect flash: the cut-off ring is the only map animation
    // Only rebuild the marker when its state changed, so the pulse ring is not restarted by every refresh.
    const mk = nodeMarkers[n.id];
    if (!mk._iconDone || mk._cutShown !== c.has(n.id)) { mk.setIcon(villageIcon(n, c.has(n.id), flip)); mk._iconDone = true; }
    mk._cutShown = c.has(n.id);
    nodeMarkers[n.id].setZIndexOffset(c.has(n.id) ? 300 : 100);
  }
  lastCut = c;
  for (const n of graph.nodes) if (nodeKind(n) === "village") setMarkerA11y(n);

  const groups = new Map(); // key -> { latlng, rows: [{ mid, status, title }] }
  for (const [mid, info] of Object.entries(machines)) {
    const e = info.edgeId && graph.edgeById[info.edgeId];
    const n = graph.nodeById[info.atNode];
    if (!e && !n) continue;
    const status = info.status || (info.edgeId ? "ASSIGNED" : "FREE");
    const key = e ? `E:${e.id}` : `N:${n.id}`;
    if (!groups.has(key)) {
      const latlng = e ? edgeLayers[e.id].line.getCenter() : L.latLng(n.lat, n.lon);
      groups.set(key, { latlng, rows: [] });
    }
    const title = e ? `${mid} assigned to ${e.name}` : status === "BROKEN" ? `${mid} broken down at ${n.name}` : `${mid} free at ${n.name}`;
    groups.get(key).rows.push({ mid, status, title });
  }
  calloutLayer.clearLayers();
  callouts = [];
  for (const g of groups.values()) {
    const box = el("div", undefined, "mk-callout");
    for (const r of g.rows.sort((x, y) => x.mid.localeCompare(y.mid))) {
      const row = el("span", r.mid, `mk-machine ${r.status}`);
      row.title = r.title;
      box.append(row);
    }
    box.setAttribute("aria-label", g.rows.map((r) => r.title).join("; "));
    const root = el("div", undefined, "mk");
    root.append(box);
    L.marker(g.latlng, { icon: L.divIcon({ html: root, className: "", iconSize: [0, 0] }), zIndexOffset: 600, keyboard: false, interactive: false }).addTo(calloutLayer);
    callouts.push({ el: box, latlng: g.latlng });
  }
  requestAnimationFrame(declutter);
}

function cutOffFromState(blocked) {
  // Same rule as the server: a village is cut off if no open path reaches a hospital.
  const b = new Set(blocked);
  const adj = {};
  for (const e of graph.edges) {
    if (!e.isSpine && b.has(e.id)) continue;
    (adj[e.u] ||= []).push(e.v);
    (adj[e.v] ||= []).push(e.u);
  }
  const closed = closedHospitals();
  const seen = new Set(graph.nodes.filter((n) => n.isHospital && !closed.has(n.id)).map((n) => n.id));
  const queue = [...seen];
  while (queue.length) for (const nb of adj[queue.shift()] || []) if (!seen.has(nb)) { seen.add(nb); queue.push(nb); }
  return graph.nodes.filter((n) => n.population > 0 && !n.isHospital && !seen.has(n.id)).map((n) => n.id);
}

// ------------------------------------------------------------------ render
let current = null;
let replaying = false;
const localNotes = []; // client-side notes (errors, dropped uploads); never sent anywhere

const popOf = (ids) => ids.reduce((t, id) => t + (graph.nodeById[id]?.population || 0), 0);
let shownPeople = null, tweenId = 0;
const reducedMotion = matchMedia("(prefers-reduced-motion: reduce)");
// Counts the headline from its last value to the new one; the first load counts up from zero.
function tweenPeople(to) {
  const node = $("hl-people");
  const from = shownPeople == null ? 0 : shownPeople;
  shownPeople = to;
  if (reducedMotion.matches || from === to) { node.textContent = fmt(to); return; }
  const id = ++tweenId, t0 = performance.now(), dur = from === 0 ? 900 : 450;
  const step = (now) => {
    if (id !== tweenId) return;
    const k = Math.min(1, (now - t0) / dur), e = 1 - Math.pow(1 - k, 3);
    node.textContent = fmt(from + (to - from) * e);
    if (k < 1) requestAnimationFrame(step);
  };
  requestAnimationFrame(step);
}

function setHeadline(people, villages, roads) {
  tweenPeople(people);
  const total = graph.nodes.reduce((t, n) => t + (n.isHospital ? 0 : n.population || 0), 0);
  $("hl-total").textContent = fmt(total);
  $("kpi-bar-cut").style.width = `${total ? (100 * people) / total : 0}%`;
  $("kpi-bar").setAttribute("aria-label", `${Math.round((100 * people) / (total || 1))}% of the valley's village population cut off`);
  document.querySelector(".kpi").classList.toggle("zero", people === 0);
  $("hl-villages").textContent = villages;
  $("hl-roads").textContent = roads;
}

function render(s) {
  current = s;
  const cut = s.cutOffVillages || cutOffFromState(s.blockedEdges);
  renderHeadlinePlan(s.currentPlan);

  if (!replaying) {
    setHeadline(popOf(cut), cut.length, s.blockedEdges.length);
    const machines = Object.fromEntries(s.machines.map((m) => [m.id, m]));
    paint(s.blockedEdges, cut, s.machines.filter((m) => m.edgeId).map((m) => m.edgeId), machines);
  }
  const closed = closedHospitals();
  for (const n of graph.nodes) {
    if (n.isHospital) nodeMarkers[n.id]?.getElement()?.querySelector(".mk-hosp")?.classList.toggle("closed", closed.has(n.id));
  }
  renderPlan(s.currentPlan);
  renderVoice(s);
  renderNotes(s.notes, s.events);
  renderMachines(s.machines);
  renderBench(s.benchmark);
  renderBanners();
}

function renderBanners() {
  const box = $("banners");
  box.replaceChildren();
  const s = current || {};
  const add = (text, cls) => box.append(el("p", text, `banner ${cls || ""}`));
  if (flags.busyRetry) add("Busy, retrying", "busy");
  if (s.replanStale) add("Re-plan failed, press Re-plan now again", "warn");
  else if (s.replanPending) add("Re-plan pending", "busy");
  if ((s.pendingVoiceJobs || []).length) add(`Transcribing ${s.pendingVoiceJobs.length} voice note${s.pendingVoiceJobs.length > 1 ? "s" : ""}`, "busy");
  if (flags.error) {
    add(flags.error, "warn");
    const close = el("button", "\u00d7");
    close.setAttribute("aria-label", "Dismiss");
    close.onclick = () => { flags.error = null; renderBanners(); };
    box.lastChild.append(close);
  }
}

// People a road reconnects on its own, now: the villages in its "reconnects" list.
// marginalPopulation is everyone behind the road, some of whom need further roads cleared
// too, so it is shown only as "opens the way to".
const reconnectsNow = (a) => popOf(a.reconnects || []);

// People back in reach of a hospital once every road in the plan is open: cut off now minus
// cut off afterwards. Summing marginalPopulation would count the same people several times.
function planPeople(p) {
  if (!current || !p?.assignments?.length) return 0;
  const blocked = current.blockedEdges || [];
  const planned = new Set(p.assignments.map((a) => a.edgeId));
  return popOf(cutOffFromState(blocked)) - popOf(cutOffFromState(blocked.filter((e) => !planned.has(e))));
}

function renderHeadlinePlan(p) {
  const box = $("hl-plan");
  box.replaceChildren();
  if (!p || !p.assignments?.length || ["REJECTED", "SUPERSEDED", "ESCALATED"].includes(p.status)) return;
  const verb = p.status === "APPROVED" ? "Approved plan reconnects" : "This plan reconnects";
  box.append(document.createTextNode(`${verb} `), el("span", fmt(planPeople(p)), "num"), document.createTextNode(" people"));
  if (p.metrics?.hoursToAccessRestored != null) {
    box.append(document.createTextNode(", all access back in about "), el("span", fmtH(p.metrics.hoursToAccessRestored), "num"));
  }
  box.append(document.createTextNode(" "), el("span", "(estimated)", "est"));
}

const STAMP_TEXT = {
  PENDING: "Awaiting approval", APPROVING: "Approving", REJECTING: "Rejecting", APPROVED: "Approved",
  REJECTED: "Rejected", SUPERSEDED: "Superseded", ESCALATED: "Timed out", NOTHING_TO_DO: "Nothing to do",
  ALL_BUSY: "All machines busy", COVERED: "Waiting",
};
const STATUS_NOTE = {
  SUPERSEDED: "A newer plan replaced this one.",
  ESCALATED: "Nobody decided in time. Escalated to the senior engineer.",
  REJECTED: "Rejected. Machines keep their current work.",
  NOTHING_TO_DO: "No blocked road reconnects a village right now.",
  ALL_BUSY: "All machines are assigned; waiting for crew reports.",
  COVERED: "Every cut-off village is behind a road a machine is already clearing, so the free machine waits for the next crew report.",
  ALL_OPEN: "All roads are open.",
};

// The server says NOTHING_TO_DO whenever Engine A assigns nothing. Say why, from the state:
// usually every working machine is already on a road, which is not the same as "done".
function planShownStatus(p) {
  if (p?.status !== "NOTHING_TO_DO" || !current) return p?.status;
  if (!(current.blockedEdges || []).length) return "ALL_OPEN";
  if (!(current.machines || []).some((m) => m.status === "FREE")) return "ALL_BUSY";
  if ((current.cutOffVillages || []).length) return "COVERED";
  return "NOTHING_TO_DO";
}

function crewButton(edgeId, cls) {
  const b = el("button", "Crew reports cleared", cls || "btn btn-quiet btn-sm crew-clear");
  b.type = "button";
  b.dataset.edge = edgeId;
  b.title = "The crew says this road is open again. Saved like a voice note, then Snowbound re-plans.";
  b.onclick = (ev) => { ev.stopPropagation(); map.closePopup(); crewReport(edgeId, b); };
  return b;
}
function crewReport(edgeId, button) {
  return act(() => api("POST", "/crew-report", { roadId: edgeId }), button, "Reporting...");
}

// ------------------------------------------------------------------ why this dispatch
// Plain text from the numbers Engine A already used (plan item 12). No model writes it.
function hospitalAfterOpening(edgeId) {
  const e = graph.edgeById[edgeId];
  if (!e) return null;
  const blocked = new Set((current?.blockedEdges || []).filter((id) => id !== edgeId));
  const adj = {};
  for (const x of graph.edges) {
    if (!x.isSpine && blocked.has(x.id)) continue;
    (adj[x.u] ||= []).push(x.v);
    (adj[x.v] ||= []).push(x.u);
  }
  const seen = new Set([e.u, e.v]);
  const queue = [e.u, e.v];
  while (queue.length) {
    const n = queue.shift();
    if (graph.nodeById[n]?.isHospital) return graph.nodeById[n];
    for (const nb of adj[n] || []) if (!seen.has(nb)) { seen.add(nb); queue.push(nb); }
  }
  return null;
}

function explainAssignment(a) {
  const lines = [];
  const now = reconnectsNow(a);
  const names = (a.reconnects || []).map((v) => graph.nodeById[v]?.name || v);
  const hosp = names.length ? hospitalAfterOpening(a.edgeId) : null;
  if (names.length) {
    lines.push(`Opening it reconnects ${names.join(", ")} (${fmt(now)} people)${hosp ? ` to the hospital at ${hosp.name}` : ""}.`);
  }
  const w = a.why;
  if (w) {
    if (w.critical) lines.push("A village behind it is flagged critical (approximate flag), so its people count 1.5 times.");
    if (w.competingRoads > 0) lines.push(`Chosen over ${w.competingRoads} other blocked road${w.competingRoads > 1 ? "s" : ""} by Engine A's score: people behind the road per hour of travel and clearing.`);
    if (w.runnerUpMachine == null) {
      lines.push(`${a.machineId} is the only free machine that can reach it.`);
    } else {
      const delay = (w.runnerUpStartMin || 0) - (a.etaStartMin || 0);
      if (delay > 0) {
        lines.push(`${a.machineId} can start in ${fmtMin(a.etaStartMin)}; the next free machine, ${w.runnerUpMachine}, would need ${fmtMin(w.runnerUpStartMin)}.`);
        if (now > 0) lines.push(`Waiting for ${w.runnerUpMachine} would keep ${fmt(now)} people cut off about ${fmtMin(delay)} longer, roughly ${fmt((now * delay) / 60)} person-hours (estimate).`);
      } else {
        lines.push(`${w.runnerUpMachine} could start as soon; ${a.machineId} was picked, and ${w.runnerUpMachine} stays free for another road.`);
      }
    }
    if (w.downstreamBlockedHours > 0) lines.push(`Beyond it, about ${w.downstreamBlockedHours.toFixed(1)} h of blocked road still needs clearing to reach everyone (estimate).`);
  }
  return lines;
}

function renderPlan(p) {
  const box = $("plan");
  box.replaceChildren();
  box.className = p?.status === "SUPERSEDED" ? "superseded" : "";
  const btn = $("make-plan");
  if (!btn.classList.contains("is-busy")) btn.textContent = p ? "Re-plan now" : "Plan now";
  btn.disabled = !!current?.replanPending && !current?.replanStale;

  const shown = planShownStatus(p);
  const stamp = $("plan-stamp");
  stamp.hidden = !p;
  if (p) { stamp.textContent = STAMP_TEXT[shown] || p.status; stamp.className = `stamp ${shown}`; }

  const meta = $("plan-meta");
  meta.replaceChildren();
  if (!p) {
    meta.append(document.createTextNode("No plan yet. Plan now picks which blocked road each machine clears first."));
  } else {
    const why = p.trigger === "EVENT" ? "after a crew report" : p.trigger === "TIMER" ? "on the timer" : "on request";
    meta.append(document.createTextNode(`Planned ${p.plannedAt ? clock(p.plannedAt) : ""} ${why}. `));
    if (STATUS_NOTE[shown]) meta.append(document.createTextNode(STATUS_NOTE[shown]));
  }

  const open = p && p.status === "PENDING";
  $("decision").hidden = !(p && ["PENDING", "APPROVING", "REJECTING"].includes(p.status));
  $("approve").disabled = !open;
  $("reject").disabled = !open;
  tickCountdown();
  if (!p || !p.assignments?.length) return;

  const t = el("table", undefined, "assign-table");
  const cg = el("colgroup");
  ["c-mid", "c-road", "c-time", "c-time", "c-people"].forEach((c) => cg.append(el("col", undefined, c)));
  const hr = el("tr");
  [["Machine"], ["Road and reconnects"], ["Start", "num"], ["Clear by", "num"], ["People", "num", "Reconnected by this road alone, now"]].forEach(([h, c, t]) => { const th = el("th", h, c); if (t) th.title = t; hr.append(th); });
  t.append(cg, el("thead"), el("tbody"));
  t.tHead.append(hr);
  for (const a of p.assignments) {
    const road = graph.edgeById[a.edgeId]?.name || a.edgeId;
    const tr = el("tr");
    tr.append(el("td", a.machineId, "mid"));
    const rt = el("td");
    rt.append(el("span", road, "road"));
    const vill = (a.reconnects || []).map((v) => graph.nodeById[v]?.name || v).join(", ");
    const behind = (a.marginalPopulation || 0) - reconnectsNow(a);
    rt.append(el("span", vill ? `Reconnects ${vill}` : "Reconnects no village on its own", "vill"));
    if (behind > 0) rt.append(el("span", `Opens the way to ${fmt(a.marginalPopulation)} people behind it`, "vill"));
    if (p.status === "APPROVED" && !replaying) {
      const m = machineOn(a.edgeId);
      if (m && m.id === a.machineId) rt.append(crewButton(a.edgeId));
      else if (!(current?.blockedEdges || []).includes(a.edgeId)) rt.append(el("span", "Cleared, crew reported", "done-tag"));
    }
    tr.append(rt);
    tr.addEventListener("mouseenter", () => highlightRoad(a.edgeId, true));
    tr.addEventListener("mouseleave", () => highlightRoad(a.edgeId, false));
    for (const m of [a.etaStartMin, a.etaClearedMin]) {
      const td = el("td", undefined, "num");
      td.append(document.createTextNode(fmtMin(m)), el("br"), el("span", "est.", "est"));
      tr.append(td);
    }
    tr.append(el("td", fmt(reconnectsNow(a)), "num"));
    t.tBodies[0].append(tr);
    const lines = explainAssignment(a);
    if (lines.length) {
      tr.classList.add("has-why");
      const wr = el("tr", undefined, "why-row");
      const td = el("td");
      td.colSpan = 5;
      const d = el("details", undefined, "why");
      d.append(el("summary", `Why ${a.machineId} goes here`));
      const ul = el("ul");
      lines.forEach((x) => ul.append(el("li", x)));
      d.append(ul);
      td.append(d);
      wr.append(td);
      wr.addEventListener("mouseenter", () => highlightRoad(a.edgeId, true));
      wr.addEventListener("mouseleave", () => highlightRoad(a.edgeId, false));
      t.tBodies[0].append(wr);
    }
  }
  box.append(t);
  box.append(el("p", "Reconnects now (the People column): villages this road joins to a hospital on its own, today. Opens the way to: everyone behind the road, including villages that also need other roads cleared. ETAs are plan estimates from the plan time, and machine positions are plan positions, not live tracking.", "idle plan-note"));
  if (p.idleMachines?.length) box.append(el("p", `Idle: ${p.idleMachines.join(", ")} (nothing more to reconnect).`, "idle"));
  if (p.metrics) {
    const tot = el("div", undefined, "totals");
    const cell = (v, k) => { const d = el("div"); d.append(el("div", v, "v"), el("div", k, "k")); return d; };
    tot.append(
      cell(fmt(p.metrics.personHoursCutOff), "person-hours cut off in this storm (plan estimate)"),
      cell(fmtH(p.metrics.hoursToAccessRestored), "until all access restored (plan estimate)"),
    );
    box.append(tot);
  }
}

function tickCountdown() {
  const p = current?.currentPlan;
  const cd = document.querySelector(".countdown");
  if (!p || !p.approvalDeadline || p.status !== "PENDING") {
    $("cd-text").textContent = p && ["APPROVING", "REJECTING"].includes(p.status) ? "Sending decision..." : "";
    $("cd-fill").style.width = "0%";
    cd.classList.remove("late");
    return;
  }
  const total = (current.approvalTimeoutSeconds || (fastDemo() ? 30 : 900)) * 1000;
  const left = Math.max(0, Date.parse(p.approvalDeadline) - Date.now());
  const frac = Math.min(1, left / total);
  $("cd-fill").style.width = `${(frac * 100).toFixed(1)}%`;
  cd.classList.toggle("late", frac < 0.2);
  const s = Math.ceil(left / 1000);
  $("cd-text").textContent = left > 0 ? `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")} to approve` : "Timed out, escalating";
  if (left <= 0) { $("approve").disabled = true; $("reject").disabled = true; }
}
setInterval(tickCountdown, 1000);

const VIA_TEXT = { browser: " (spoken, read by the browser)", typed: " (typed)", sample: " (sample text)" };
const NOTE_LABEL = { REPORT: "DISPATCHER", UNCLEAR: "UNCLEAR", NO_CHANGE: "NO CHANGE", FAILED: "FAILED", ESCALATED: "ESCALATED", EXPIRED: "SESSION", ERROR: "ERROR", INFO: "NOTE" };
const NEEDS_CALL = new Set(["UNCLEAR", "FAILED", "ESCALATED", "ERROR"]);
function renderNotes(notes, events) {
  const ul = $("notes");
  ul.replaceChildren();
  const roadName = (id) => graph.edgeById[id]?.name || id;
  const items = [
    ...(events || []).map((e) => ({
      // "dashboard": the dispatcher pressed "Crew reports cleared". Say so, so it never reads as a voice note.
      ...(e.source === "dashboard" && e.nodeId
        ? { t: Date.parse(e.ts), kind: "REPORT", tx: undefined,
            text: `Entered by the dispatcher: ${graph.nodeById[e.nodeId]?.name || e.nodeId} hospital ${e.status === "HOSPITAL_CLOSED" ? "marked closed. Villages that reach only closed hospitals count as cut off." : "open again."}` }
        : e.source === "dashboard"
        ? { t: Date.parse(e.ts), kind: "REPORT", tx: undefined,
            text: `Entered by the dispatcher: crew reported ${roadName(e.roadId)} cleared${e.machineId ? ` (${e.machineId})` : ""}. No voice note.` }
        : { t: Date.parse(e.ts), kind: "CREW", tx: e.transcriptHi || "",
            text: [e.status && e.status.toLowerCase().replace("_", " "), e.roadId && roadName(e.roadId), e.machineId].filter(Boolean).join(", ") + (VIA_TEXT[e.source] || "") }),
    })),
    ...(notes || []).map((n) => ({ t: Date.parse(n.ts), kind: n.kind, text: n.message, tx: n.transcriptHi })),
    ...localNotes,
  ].filter((i) => !Number.isNaN(i.t)).sort((a, b) => b.t - a.t);
  if (!items.length) { ul.append(el("li", "Crew notes and plan decisions show up here.", "muted")); return; }
  for (const i of items.slice(0, 12)) {
    const li = el("li");
    li.append(el("span", clock(i.t), "t"));
    const body = el("span");
    body.append(el("span", NOTE_LABEL[i.kind] || i.kind, `kind ${NEEDS_CALL.has(i.kind) ? "call" : i.kind === "CREW" ? "crew" : ""}`));
    body.append(document.createTextNode(i.text || ""));
    // tx undefined: not a voice item. "" : a voice item whose transcript did not come back.
    if (i.tx) { const q = el("span", i.tx, "tx"); q.lang = "hi"; body.append(q); }
    else if (i.tx === "") body.append(el("span", "Transcript not available", "tx none"));
    li.append(body);
    ul.append(li);
  }
}

function renderMachines(machines) {
  const ul = $("machines");
  ul.replaceChildren();
  for (const m of machines || []) {
    const li = el("li");
    li.append(el("span", m.id, "id"), el("span", m.status, `mstat ${m.status}`));
    const at = graph.nodeById[m.atNode]?.name || m.atNode;
    const where = m.status === "ASSIGNED" && m.edgeId ? `Clearing ${graph.edgeById[m.edgeId]?.name || m.edgeId}` : m.status === "BROKEN" ? `broken down at ${at}` : `at ${at}`;
    li.append(el("span", where, "where"));
    if (m.status === "ASSIGNED" && m.edgeId && !replaying) li.append(crewButton(m.edgeId, "btn btn-quiet btn-sm crew-clear"));
    else li.append(el("span"));
    if (m.edgeId) {
      li.addEventListener("mouseenter", () => highlightRoad(m.edgeId, true));
      li.addEventListener("mouseleave", () => highlightRoad(m.edgeId, false));
    }
    ul.append(li);
  }
}

// ------------------------------------------------------------------ benchmark
const METRICS = [
  ["personHoursCutOff", "Person-hours cut off", (v) => fmt(v)],
  ["hoursToAccessRestored", "Hours until access restored", (v) => (v == null ? "stalled" : Number(v).toFixed(1))],
];
function renderBench(b) {
  const box = $("bench");
  box.replaceChildren();
  if (!b) { box.append(el("p", "Not published yet. Run benchmark/run.py.", "muted small")); return; }
  const n = b.testSeeds || 100;
  $("bench-summary").textContent = `${n} simulated storms`;
  const t = el("table");
  const hr = el("tr");
  ["Against", "Win / tie / loss", "Ours", "Theirs", "Our worst"].forEach((h) => hr.append(el("th", h)));
  t.append(hr);
  for (const [metric, label, f] of METRICS) {
    const mt = el("tr", undefined, "metric");
    const mtd = el("td", label); mtd.colSpan = 5; mt.append(mtd); t.append(mt);
    for (const base of ["B", "C", "R"]) {
      const m = b[metric]?.[`vs${base}`];
      if (!m) continue;
      const loses = m.lossRate > m.winRate;
      const tr = el("tr", undefined, loses ? "loses" : "");
      const who = el("td", ENGINE_NAMES[base]);
      if (loses) who.append(el("span", "baseline better here", "flag"));
      const wtl = el("td");
      wtl.append(document.createTextNode(`${Math.round(m.winRate * n)} / ${Math.round(m.tieRate * n)} / ${Math.round(m.lossRate * n)}`));
      const bar = el("div", undefined, "wtl");
      [m.winRate, m.tieRate, m.lossRate].forEach((r) => { const s = el("span"); s.style.flex = String(r); bar.append(s); });
      wtl.append(bar);
      tr.append(who, wtl, el("td", f(m.meanA)), el("td", f(m.meanBaseline)), el("td", f(m.worstA)));
      t.append(tr);
    }
  }
  box.append(t);
  const stalled = b.stalledStorms ? ` Stalled storms: ${Object.entries(b.stalledStorms).map(([k, v]) => `${k} ${v}`).join(", ")}.` : "";
  const meta = el("p", `Means over ${n} simulated test storms, not the live demo storm, so they differ from the plan estimate above.${stalled}`, "bench-meta");
  meta.title = `Planner setting k = ${b.k}, benchmark commit ${b.commit}`;
  box.append(meta);
  const g = b.optimalityGap;
  if (g && g.A) {
    box.append(el("p", `Against the best possible dispatch (exhaustive search) on ${g.storms} small storms: Snowbound is ${g.A.meanGapPct}% above it on average and matches it in ${g.A.matchesBest}; nearest-first ${g.B.meanGapPct}%, random ${g.R.meanGapPct}%.`, "bench-meta"));
  }
}

// ------------------------------------------------------------------ voice note and the AWS pipeline strip
// Each step lights from a real signal in GET /state (docs/DESIGN.md section 3), never from a timer.
let voice = null; // { eventId, startedAt, label, phase, error, via: audio | browser | typed | sample, loaded, total }
// Step 2 of the strip says what turned the note into text: Transcribe for audio, else the browser or nobody.
const READER = { audio: ["Transcribe", "hi-IN"], browser: ["Whisper", "on device"], typed: ["Typed", "no audio"], sample: ["Sample", "text"] };
function setReader(via) {
  const [name, sub] = READER[via] || READER.audio;
  $("pl-reader").textContent = name;
  $("pl-reader-sub").textContent = sub;
}
const STEPS = ["s3", "transcribe", "extract", "sfn", "plan"];

function setPipeline(states, text) {
  for (const li of $("pipeline").children) li.className = states[li.dataset.step] || "";
  const st = $("pl-status");
  st.replaceChildren();
  for (const part of [].concat(text)) st.append(typeof part === "string" ? document.createTextNode(part) : part);
}

function renderVoice(s) {
  if (!voice) return;
  const audio = !voice.via || voice.via === "audio";
  setReader(voice.via);
  const secs = Math.round((Date.now() - voice.startedAt) / 1000);
  const elapsed = el("span", `${secs} s`, "mono");
  if (voice.phase === "recording") return setPipeline({}, "Recording... press Stop & send when done (20 s max).");
  if (voice.phase === "local") {
    if (voice.total) {
      const mb = (n) => Math.round(n / 1e6);
      return setPipeline({ s3: "skip", transcribe: "active" },
        `Downloading the Hindi speech model, ${mb(voice.loaded)} of ${mb(voice.total)} MB (first time only, then cached)...`);
    }
    return setPipeline({ s3: "skip", transcribe: "active" }, ["Turning speech into text on this device, ", elapsed, "..."]);
  }
  if (voice.phase === "uploading") {
    return audio
      ? setPipeline({ s3: "active" }, `Uploading ${voice.label} to S3...`)
      : setPipeline({ s3: "skip", transcribe: "done", extract: "active" }, `Reading ${voice.label}...`);
  }
  if (voice.phase === "error") return setPipeline(audio ? { s3: "stop" } : { s3: "skip", transcribe: "stop" }, voice.error);
  if (voice.phase === "unavailable") return setPipeline({}, voice.error); // not a failure of the app: plain text, no red step

  const pending = (s.pendingVoiceJobs || []).includes(voice.eventId);
  const event = (s.events || []).find((e) => e.eventId === voice.eventId);
  const since = voice.startedAt - 5000;
  const note = !event && (s.notes || []).find((n) => Date.parse(n.ts) >= since && ["UNCLEAR", "NO_CHANGE", "FAILED"].includes(n.kind));
  const front = audio ? { s3: "done", transcribe: "done" } : { s3: "skip", transcribe: "done" };
  if (pending || (!event && !note)) {
    voice.phase = "transcribing";
    if (!audio) return setPipeline({ ...front, extract: "active" }, "Saving the crew update...");
    return setPipeline({ s3: "done", transcribe: "active" }, ["Transcribing Hindi audio and matching road names, ", elapsed, " (usually 20-30 s)"]);
  }
  voice.phase = "done";
  showVoiceResult(event, note);
  if (note) {
    const st = audio && note.kind === "FAILED" && /Transcription/i.test(note.message)
      ? { s3: "done", transcribe: "stop" }
      : { ...front, extract: "stop" };
    return setPipeline(st, note.message);
  }
  const p = s.currentPlan && s.currentPlan.triggerEventId === voice.eventId ? s.currentPlan : null;
  const st = { ...front, extract: "done" };
  if (!p) {
    st.sfn = s.replanPending ? "active" : "";
    return setPipeline(st, s.replanPending ? "Crew update saved. Re-planning..." : "Crew update saved.");
  }
  if (p.status === "PENDING" || p.status === "APPROVING") {
    st.sfn = "active";
    return setPipeline(st, "New plan is waiting for your approval (Step Functions holds it).");
  }
  if (p.status === "APPROVED") {
    st.sfn = "done"; st.plan = "done";
    return setPipeline(st, "Approved. Machines have their new roads.");
  }
  st.sfn = "stop";
  return setPipeline(st, STATUS_NOTE[p.status] || `Plan ${p.status.toLowerCase()}.`);
}

function showVoiceResult(event, note) {
  $("voice-result").hidden = false;
  $("vr-transcript").textContent = (event && event.transcriptHi) || (note && note.transcriptHi) || "";
  $("vr-road").textContent = event?.roadId ? graph.edgeById[event.roadId]?.name || event.roadId : "not found";
  $("vr-machine").textContent = event?.machineId || "not found";
  $("vr-status").textContent = event?.status || (note ? note.kind.replace("_", " ") : "-");
}

function startVoice(label, via = "audio") {
  voice = { eventId: null, startedAt: Date.now(), label, phase: "uploading", via };
  $("voice-result").hidden = true;
  renderVoice(current || {});
}
function voiceAccepted(res) {
  voice.eventId = res.eventId;
  voice.phase = "transcribing";
  renderVoice(current || {});
}
function voiceFailed(err) {
  if (!voice) return;
  // 503 = the account cannot use Transcribe (Free plan) or the sample clip is not uploaded:
  // say so quietly instead of showing a red failure.
  if (err.status === 503) {
    voice.phase = "unavailable";
    voice.error = `${err.message} (Voice notes need Amazon Transcribe, which needs a paid AWS plan.)`;
    localNotes.push({ t: Date.now(), kind: "INFO", text: voice.error });
    renderVoice(current || {});
    return;
  }
  voice.phase = "error";
  voice.error = err.status === 409 && /reset/.test(err.message)
    ? "Session was reset while uploading. The note was dropped; please send it again."
    : `Could not send the voice note: ${err.message}`;
  localNotes.push({ t: Date.now(), kind: "ERROR", text: voice.error });
  renderVoice(current || {});
}
setInterval(() => voice && (voice.phase === "transcribing" || voice.phase === "local") && renderVoice(current || {}), 1000);

// ------------------------------------------------------------------ polling (plan item 18)
let timer = null;
async function poll() {
  clearTimeout(timer);
  try {
    render(await api("GET", "/state"));
    if (flags.error && /load|state/i.test(flags.error)) flags.error = null;
  } catch (err) {
    flags.error = `Could not load state: ${err.message}`;
    renderBanners();
  }
  // 3 s while a voice job or re-plan is pending, 10 s while a plan waits for a decision,
  // otherwise stop. Never poll from a hidden tab.
  const s = current || {};
  const busy = (s.pendingVoiceJobs || []).length || s.replanPending || (voice && voice.phase === "transcribing");
  const waiting = s.currentPlan && ["PENDING", "APPROVING", "REJECTING"].includes(s.currentPlan.status);
  const delay = busy ? 3000 : waiting ? 10000 : null;
  if (delay !== null && !document.hidden) timer = setTimeout(poll, delay);
}
document.addEventListener("visibilitychange", () => {
  if (document.hidden) clearTimeout(timer);
  else poll();
});

async function act(fn, button, busyText) {
  const label = button && button.textContent;
  if (button) { button.disabled = true; button.classList.add("is-busy"); button.textContent = busyText || "Working..."; }
  flags.error = null;
  try {
    await fn();
  } catch (err) {
    flags.error = err.message;
    localNotes.push({ t: Date.now(), kind: "ERROR", text: err.message });
  } finally {
    if (button) { button.classList.remove("is-busy"); button.disabled = false; button.textContent = label; }
    renderBanners();
  }
  await poll();
}

// ------------------------------------------------------------------ buttons
$("make-plan").onclick = (e) => act(() => api("POST", "/plans"), e.currentTarget, "Planning...");
// A plan shows as PENDING a moment before its approval workflow has stored the callback token;
// a decision in that gap gets 409 "not waiting for a decision" with status PENDING. Try once more.
async function decide(decision) {
  const path = `/plans/${current.currentPlan.planId}/decision`;
  try {
    return await api("POST", path, { decision });
  } catch (err) {
    if (err.status !== 409 || !/not waiting/.test(err.message) || err.data?.status !== "PENDING") throw err;
    await new Promise((ok) => setTimeout(ok, 2500));
    return api("POST", path, { decision });
  }
}
$("approve").onclick = (e) => act(() => decide("APPROVE"), e.currentTarget, "Approving...");
$("reject").onclick = (e) => act(() => decide("REJECT"), e.currentTarget, "Rejecting...");
// Theme: index.html sets it before paint; the button stores a choice, otherwise follow the system.
function applyTheme(theme) {
  document.documentElement.dataset.theme = theme;
  const dark = theme === "dark";
  const btn = $("theme");
  btn.setAttribute("aria-pressed", String(dark));
  btn.setAttribute("aria-label", dark ? "Light mode" : "Dark mode");
  btn.title = btn.getAttribute("aria-label");
  const style = basemapStyle();
  if (basemap && style !== shownStyle) { shownStyle = style; basemap.getMaplibreMap().setStyle(style); }
}
$("theme").onclick = () => {
  const next = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
  localStorage.setItem("snowbound.theme", next);
  applyTheme(next);
};
matchMedia("(prefers-color-scheme: dark)").addEventListener("change", (m) => {
  if (!localStorage.getItem("snowbound.theme")) applyTheme(m.matches ? "dark" : "light");
});
applyTheme(document.documentElement.dataset.theme);

$("reset").onclick = (e) => act(async () => {
  await api("POST", "/session/reset");
  voice = null; localNotes.length = 0;
  exitReplay();
  $("voice-result").hidden = true;
  setReader("audio");
  setPipeline({}, "No crew note yet. Speak, type one, or send a sample.");
}, e.currentTarget, "Resetting...");
// A note that is already text (spoken and read by the browser, typed, or a sample) goes to
// /voice-text: no upload, no Transcribe, same road matcher and the same re-plan.
function sendText(body, via, label, button) {
  return act(async () => {
    startVoice(label, via);
    try { voiceAccepted(await api("POST", "/voice-text", body)); }
    catch (err) { voiceFailed(err); } // shown in the voice panel and the log, no banner
  }, button, "Sending...");
}
document.querySelectorAll(".sample").forEach((b) => {
  b.onclick = () => {
    $("voice-block").scrollIntoView({ behavior: "smooth", block: "start" });
    sendText({ source: "sample", sample: b.dataset.sample }, "sample", `sample note "${b.textContent.toLowerCase()}"`, b);
  };
});
$("note-form").onsubmit = (e) => {
  e.preventDefault();
  const text = $("note-text").value.trim();
  if (!text) { $("note-text").focus(); return; }
  $("note-text").value = "";
  sendText({ source: "typed", text }, "typed", "your typed note", $("note-send"));
};

// Speak: record with the microphone, then turn the speech into text on this device with Whisper
// (speech-worker.js, a Hindi model run in WebAssembly). No cloud speech service is used: the
// browsers' own Web Speech services returned no text in testing, in Chrome and in Edge.
// Only the text is sent, to /voice-text, where the same road matcher reads it.
// Browsers that cannot run it fall back to uploading audio for Amazon Transcribe.
const LOCAL_STT = typeof Worker !== "undefined" && typeof WebAssembly !== "undefined" && !!window.MediaRecorder;
const MAX_SPEECH_S = 20;
let sttWorker = null, sttCalls = 0;
const sttPending = new Map();
function stt() {
  if (!sttWorker) {
    sttWorker = new Worker("speech-worker.js", { type: "module" });
    sttWorker.onmessage = ({ data }) => {
      if (data.type === "progress" && voice && voice.phase === "local") {
        voice.loaded = data.loaded; voice.total = data.total;
        renderVoice(current || {});
      } else if (data.type === "ready" && voice && voice.phase === "local") {
        voice.loaded = voice.total = null; voice.ready = true;
        renderVoice(current || {});
      } else if (data.type === "text" || data.type === "error") {
        const call = sttPending.get(data.id);
        sttPending.delete(data.id);
        if (call) data.type === "text" ? call.resolve(data.text) : call.reject(new Error(data.message));
      }
    };
    sttWorker.onerror = (e) => {
      for (const call of sttPending.values()) call.reject(new Error(e.message || "the speech model could not start"));
      sttPending.clear();
      sttWorker = null;
    };
  }
  return sttWorker;
}
function transcribeLocally(audio) {
  const id = ++sttCalls;
  return new Promise((resolve, reject) => {
    sttPending.set(id, { resolve, reject });
    stt().postMessage({ type: "transcribe", id, audio }, [audio.buffer]);
  });
}
// Any recording or audio file -> mono 16 kHz samples, the input Whisper expects.
async function toPcm16k(blob) {
  const ctx = new AudioContext({ sampleRate: 16000 });
  try {
    const buf = await ctx.decodeAudioData(await blob.arrayBuffer());
    const out = new Float32Array(buf.length);
    for (let c = 0; c < buf.numberOfChannels; c++) {
      const ch = buf.getChannelData(c);
      for (let i = 0; i < ch.length; i++) out[i] += ch[i] / buf.numberOfChannels;
    }
    return out;
  } finally { ctx.close(); }
}
async function speakLocally(blob, label) {
  voice = { phase: "local", startedAt: Date.now(), via: "browser", label };
  $("voice-result").hidden = true;
  renderVoice(current || {});
  try {
    const pcm = await toPcm16k(blob);
    if (pcm.length < 16000 * 0.5) throw Object.assign(new Error("too short"), { code: "no-speech" });
    const text = await transcribeLocally(pcm);
    if (!text) throw Object.assign(new Error("no words"), { code: "no-speech" });
    return sendText({ source: "browser", text }, "browser", label);
  } catch (err) {
    voice.phase = "error";
    voice.error = err.code === "no-speech"
      ? "Did not hear any words. Press Speak, say the note, then press Stop. Or type the note."
      : `Could not turn the recording into text on this device (${err.message}). Type the note instead.`;
    localNotes.push({ t: Date.now(), kind: "ERROR", text: voice.error });
    renderVoice(current || {});
  }
}
if (!LOCAL_STT) {
  $("record-label").textContent = "Record";
  $("voice-how").textContent = "This browser cannot run the speech model, so Record sends audio through Amazon Transcribe (needs a paid AWS plan). Type the crew's note instead, or open the page in a current Chrome, Edge or Firefox.";
  $("voice-how").closest("details").open = true;  // this one matters, so show it unfolded
}

// Recording: MediaRecorder, then speech to text on this device (or Transcribe as the fallback).
let recorder = null, chunks = [], recTimer = null;
$("record").onclick = async () => {
  if (recorder && recorder.state === "recording") { recorder.stop(); return; }
  if (voice && voice.phase === "local") return; // still reading the last note
  try {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    if (LOCAL_STT) stt().postMessage({ type: "load" }); // start the model download while the crew speaks
    const type = ["audio/webm", "audio/mp4", "audio/ogg"].find((t) => MediaRecorder.isTypeSupported(t)) || "";
    recorder = new MediaRecorder(stream, type ? { mimeType: type } : undefined);
    chunks = [];
    recorder.ondataavailable = (e) => chunks.push(e.data);
    recorder.onstop = () => {
      stream.getTracks().forEach((t) => t.stop());
      clearInterval(recTimer);
      $("record").classList.remove("recording");
      $("record-label").textContent = LOCAL_STT ? "Speak" : "Record";
      const contentType = (recorder.mimeType || "audio/webm").split(";")[0];
      const blob = new Blob(chunks, { type: contentType });
      if (LOCAL_STT) speakLocally(blob, "what you said");
      else sendAudio(blob, contentType, "your recording");
    };
    recorder.start();
    voice = { phase: "recording", startedAt: Date.now() };
    renderVoice(current || {});
    const t0 = Date.now();
    $("record").classList.add("recording");
    recTimer = setInterval(() => {
      const s = Math.floor((Date.now() - t0) / 1000);
      $("record-label").textContent = `Stop & send · 0:${String(s).padStart(2, "0")}`;
      if (s >= MAX_SPEECH_S && recorder.state === "recording") recorder.stop();
    }, 250);
    $("record-label").textContent = "Stop & send · 0:00";
  } catch (err) {
    voice = { phase: "error", startedAt: Date.now(), via: "browser",
      error: err.name === "NotAllowedError"
        ? "Microphone permission was refused. Allow the microphone for this site, or type the note."
        : `Microphone not available (${err.message}). Type the note instead.` };
    localNotes.push({ t: Date.now(), kind: "ERROR", text: voice.error });
    renderVoice(current || {});
  }
};

$("upload").onchange = (e) => {
  const file = e.target.files[0];
  e.target.value = "";
  if (!file) return;
  if (LOCAL_STT) speakLocally(file, `"${file.name}"`);
  else sendAudio(file, (file.type || "audio/mpeg").split(";")[0], `"${file.name}"`);
};

function sendAudio(blob, contentType, label) {
  return act(async () => {
    startVoice(label);
    try {
      const up = await api("POST", "/upload-url", { contentType });
      if (FIXTURE) {
        await FIXTURE.upload(up, blob);
      } else {
        const form = new FormData();
        Object.entries(up.fields).forEach(([k, v]) => form.append(k, v));
        form.append("file", blob);
        const res = await fetch(up.url, { method: "POST", body: form });
        if (!res.ok) throw new Error(`upload failed (${res.status})`);
      }
      voiceAccepted(await api("POST", "/voice-update", { eventId: up.eventId, key: up.key }));
    } catch (err) { voiceFailed(err); }
  });
}

// ------------------------------------------------------------------ replay (simulated clock)
// The map and the headline both follow the current frame: playing, paused or scrubbed.
let replayEngine = "A";
let replayRun = null; // { result, frame, playing, ph: {A: [...], ...}, restoredAt: {A: tH|null, ...} }
let replayTimer = null;
const FRAME_MS = 1100;
const frames = () => replayRun.result.engines[replayEngine].frames;

// Person-hours so far at each frame: population cut off, held until the next frame.
function prepareReplay(result) {
  const ph = {}, restoredAt = {};
  for (const [k, run] of Object.entries(result.engines)) {
    let acc = 0;
    ph[k] = run.frames.map((f, i) => {
      if (i > 0) acc += popOf(run.frames[i - 1].cutOff) * (f.tH - run.frames[i - 1].tH);
      return acc;
    });
    restoredAt[k] = run.frames.find((f) => f.cutOff.length === 0)?.tH ?? null;
    // Self-check against the server's total. Frame times are rounded to 0.001 h, so allow 0.1%;
    // then end on the server's figure so the counter and the summary line agree.
    if (run.personHoursCutOff != null) {
      if (Math.abs(acc - run.personHoursCutOff) > 0.001 * run.personHoursCutOff)
        console.warn(`replay ${k}: person-hours ${acc.toFixed(1)} vs server ${run.personHoursCutOff}`);
      ph[k][ph[k].length - 1] = run.personHoursCutOff;
    }
  }
  return { result, frame: 0, playing: false, ph, restoredAt };
}

function showFrame() {
  const fs = frames();
  replayRun.frame = Math.min(replayRun.frame, fs.length - 1);
  const f = fs[replayRun.frame];
  paint(f.blocked, f.cutOff, f.assignedEdges, f.machines);
  setHeadline(popOf(f.cutOff), f.cutOff.length, f.blocked.length);
  $("hl-ph").textContent = fmt(replayRun.ph[replayEngine][replayRun.frame]);
  const at = replayRun.restoredAt[replayEngine];
  const done = at != null && f.tH >= at;
  $("hl-restored").textContent = done ? `at ${fmtH(at)}` : "not yet";
  $("hl-restored").classList.toggle("restored", done);
  $("replay-clock").textContent = `t = ${f.tH.toFixed(1)} h`;
  const scrub = $("replay-scrub");
  scrub.max = String(fs.length - 1);
  scrub.value = String(replayRun.frame);
  scrub.disabled = false;
  scrub.setAttribute("aria-valuetext", `${f.tH.toFixed(1)} simulated hours, ${f.cutOff.length} villages cut off`);
}

function enterReplay() {
  replaying = true;
  $("kpi-replay").hidden = false;
  document.querySelector(".kpi").classList.add("replaying");
  $("kpi-mode").textContent = `Replay of storm ${replayRun.result.stormSeed} with ${ENGINE_NAMES[replayEngine]}, cut off now`;
  $("replay-exit").hidden = false;
  renderReplayResult();
}

function exitReplay() {
  clearTimeout(replayTimer);
  if (replayRun) { replayRun.playing = false; replayRun.frame = 0; }
  replaying = false;
  lastCut = null;
  $("kpi-replay").hidden = true;
  document.querySelector(".kpi").classList.remove("replaying");
  $("kpi-mode").textContent = "Live, cut off from a hospital now";
  $("replay-exit").hidden = true;
  setPlayLabel();
  if (current) render(current);
}

function setPlayLabel() {
  const b = $("replay-play");
  const atEnd = replayRun && replayRun.frame >= frames().length - 1;
  b.textContent = replayRun?.playing ? "Pause" : atEnd && replaying ? "Play again" : "Play replay";
  b.setAttribute("aria-label", b.textContent);
}

function tick() {
  if (!replayRun?.playing) return;
  if (replayRun.frame >= frames().length - 1) { replayRun.playing = false; setPlayLabel(); return; }
  replayRun.frame += 1;
  showFrame();
  replayTimer = setTimeout(tick, FRAME_MS);
}

function pause() {
  clearTimeout(replayTimer);
  if (replayRun) replayRun.playing = false;
  setPlayLabel();
}

function renderReplayResult() {
  const r = replayRun.result;
  const box = $("replay-result");
  box.replaceChildren(el("span", "Person-hours cut off over the whole storm, lower is better", "cmp-title"));
  const scored = ["A", "B", "C"].filter((k) => r.engines[k].personHoursCutOff != null);
  const best = scored.length ? scored.reduce((a, b) => (r.engines[a].personHoursCutOff <= r.engines[b].personHoursCutOff ? a : b)) : null;
  const max = Math.max(...scored.map((k) => r.engines[k].personHoursCutOff), 1);
  for (const k of ["A", "B", "C"]) {
    const v = r.engines[k].personHoursCutOff;
    const row = el("div", undefined, `cmp-row${k === best ? " win" : ""}${k === replayEngine ? " current" : ""}`);
    const track = el("div", undefined, "cmp-track");
    const bar = el("span");
    bar.style.width = `${v == null ? 100 : (100 * v) / max}%`;
    track.append(bar);
    row.append(el("span", ENGINE_NAMES[k], "name"), track, el("span", v == null ? "stalled" : fmt(v), "num"));
    box.append(row);
  }
  box.hidden = false;
}

document.querySelectorAll(".seg button").forEach((b) => {
  b.onclick = () => {
    const tNow = replayRun && replaying ? frames()[replayRun.frame].tH : 0;
    replayEngine = b.dataset.engine;
    document.querySelectorAll(".seg button").forEach((x) => x.setAttribute("aria-checked", String(x === b)));
    if (!replayRun || !replaying) return;
    // keep the same simulated time when switching planners, so the comparison is fair
    const fs = frames();
    let i = 0;
    while (i < fs.length - 1 && fs[i + 1].tH <= tNow) i += 1;
    replayRun.frame = i;
    lastCut = null;
    enterReplay();
    showFrame();
    setPlayLabel();
  };
});

$("replay-play").onclick = async () => {
  if (replayRun?.playing) { pause(); return; }
  if (!replayRun) {
    const btn = $("replay-play");
    btn.disabled = true; btn.textContent = "Loading...";
    try { replayRun = prepareReplay(await api("POST", "/replay/run")); }
    catch (err) { flags.error = `Could not load the replay: ${err.message}`; renderBanners(); setPlayLabel(); return; }
    finally { btn.disabled = false; }
  }
  if (!replaying || replayRun.frame >= frames().length - 1) { replayRun.frame = 0; lastCut = null; }
  enterReplay();
  replayRun.playing = true;
  setPlayLabel();
  showFrame();
  replayTimer = setTimeout(tick, FRAME_MS);
};

$("replay-scrub").oninput = (e) => {
  if (!replayRun) return;
  pause();
  if (!replaying) enterReplay();
  replayRun.frame = Number(e.target.value);
  showFrame();
  setPlayLabel();
};
$("replay-exit").onclick = exitReplay;

// ------------------------------------------------------------------ panel
$("panel-toggle").onclick = () => {
  const closed = $("layout").classList.toggle("panel-closed");
  const t = $("panel-toggle");
  t.setAttribute("aria-expanded", String(!closed));
  t.title = closed ? "Show panel" : "Hide panel";
  t.querySelector(".sr-only").textContent = t.title;
  map.invalidateSize();
  if (!userMoved) fitValley();
};

// ------------------------------------------------------------------ start
window.addEventListener("resize", () => {
  if (!graph) return;
  map.invalidateSize();
  if (!userMoved) fitValley(); // keep the valley framed until someone pans or zooms by hand
});
if (window.innerWidth <= 860) $("legend").open = false; // phones: legend starts folded so the map stays visible
$("fixture-tag").hidden = !FIXTURE;
if (!API && !FIXTURE) {
  $("map-loading").textContent = "Missing config.js (apiUrl). Run scripts/sync_frontend.sh, or open with ?fixture=1 for fixture data.";
} else {
  loadGraph().then(poll).catch((err) => { $("map-loading").textContent = "Could not load graph.json: " + err.message; });
}
