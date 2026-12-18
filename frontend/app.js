// Snowbound dashboard. Plain JS, no build step. Data goes in with textContent only (no innerHTML).
// Layout and states: docs/DESIGN.md. API shapes: contracts/*.example.json.
"use strict";

const FIXTURE = window.SNOWBOUND_FIXTURE || null; // set by fixture.js when the URL has ?fixture=1
const API = (window.SNOWBOUND_CONFIG || {}).apiUrl;
const $ = (id) => document.getElementById(id);
const ENGINE_NAMES = { A: "Snowbound", B: "Nearest-first", C: "Biggest village first" };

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

// Plan item 15: on HTTP 429 from API Gateway throttling show "Busy, retrying" and back off
// 1 s, 2 s, 4 s. A 429 from our own API (voice-note limits) carries "error" and is shown at once.
const flags = { busyRetry: false, error: null };
async function api(method, path, body) {
  const headers = { "x-session-id": SID, "x-demo-timeout": $("demo-timeout").checked ? "30" : "900" };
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

map.createPane("roads").style.zIndex = 410;
map.createPane("links").style.zIndex = 420;
const edgeLayers = {};   // id -> { casing, line, dash }
const nodeMarkers = {};  // id -> marker
const machineLayer = L.layerGroup().addTo(map);
const linkLayer = L.layerGroup().addTo(map);
let lastCut = null;

function nodeKind(n) {
  if (n.isHospital) return "hosp";
  if (n.isDepot) return "depot";
  if (n.population > 0) return "village";
  return n.id.startsWith("N_J_") ? "junction" : "place";
}

function villageIcon(n, cut, flip) {
  const size = Math.round(11 + Math.sqrt(n.population) / 7);
  const root = el("div", undefined, `mk mk-village ${cut ? "cut" : "ok"}${flip ? " flip" : ""}`);
  const shape = el("div", undefined, "mk-shape");
  shape.style.width = shape.style.height = `${size}px`;
  const label = el("div", undefined, "mk-label");
  label.style.transform = `translate(${size / 2 + 5}px, -50%)`;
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
  const shape = el("div", kind === "hosp" ? "+" : undefined, "mk-shape");
  root.append(shape);
  if (kind !== "junction") {
    // Villages and hospitals label to the right, towns to the left, the depot below,
    // and machine tags stack to the left, so the labels rarely collide.
    const label = el("div", n.name, `mk-label${kind === "place" ? " minor" : ""}`);
    if (kind === "hosp") label.style.transform = "translate(13px, -50%)";
    if (kind === "depot") { label.classList.add("minor"); label.style.transform = "translate(-50%, 9px)"; }
    if (kind === "place") label.style.transform = "translate(calc(-100% - 8px), -50%)";
    label.dataset.prio = LABEL_PRIO[kind];
    root.append(label);
  }
  return L.divIcon({ html: root, className: "", iconSize: [0, 0] });
}

const edgeMid = (e) => {
  const a = graph.nodeById[e.u], b = graph.nodeById[e.v];
  return [(a.lat + b.lat) / 2, (a.lon + b.lon) / 2];
};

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
    const w = e.isSpine ? 6 : 4;
    const casing = L.polyline(ll, { pane: "roads", weight: w + 4, opacity: 0.95, className: "rd-casing", interactive: false }).addTo(map);
    const line = L.polyline(ll, { pane: "roads", weight: w, className: "rd-line", lineCap: "round" }).addTo(map);
    const dash = L.polyline(ll, { pane: "roads", weight: Math.max(2, w - 3), className: "rd-dash", dashArray: "7 7", interactive: false });
    line.bindTooltip(`${e.name} - ${e.lengthKm} km`, { sticky: true });
    edgeLayers[e.id] = { casing, line, dash, w };
  }
  for (const n of graph.nodes) {
    const icon = nodeKind(n) === "village" ? villageIcon(n, false) : placeIcon(n);
    nodeMarkers[n.id] = L.marker([n.lat, n.lon], { icon, keyboard: false, title: n.name, zIndexOffset: n.isHospital ? 200 : 0 }).addTo(map);
  }
  fitValley();
  $("map-loading").hidden = true;
}

// Priority culling: every label (cut-off ones too) is placed in priority order and dropped if
// it would overlap one already placed or a machine tag. A dropped marker keeps its dot
// (red stays red) and its name as a hover title. Zoomed out, labels lose the population line.
const LABEL_PRIO = { cutVillage: 4, hosp: 3, village: 2, depot: 1, place: 0 };
const ZOOMED_OUT_BELOW = 11;
function declutter() {
  map.getContainer().classList.toggle("map-zoomed-out", map.getZoom() < ZOOMED_OUT_BELOW);
  const pad = 2;
  const box = (e) => { const r = e.getBoundingClientRect(); return { left: r.left - pad, right: r.right + pad, top: r.top - pad, bottom: r.bottom + pad }; };
  const taken = [...document.querySelectorAll(".mk-machine")].map(box);
  const labels = [...document.querySelectorAll(".mk-label")];
  labels.forEach((e) => e.classList.remove("culled"));
  const items = labels.map((e) => ({ e, p: Number(e.dataset.prio || 0), r: box(e) })).sort((a, b) => b.p - a.p);
  const hit = (a, b) => a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom;
  for (const l of items) {
    if (taken.some((r) => hit(r, l.r))) l.e.classList.add("culled");
    else taken.push(l.r);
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
  const side = Math.min(narrow ? 24 : 60, w * 0.1);
  const top = Math.min(narrow ? 48 : 60, h * 0.15);
  const bottom = Math.min(150, h * 0.3);
  map.setMaxBounds(bounds.pad(1.5));
  map.fitBounds(bounds, { paddingTopLeft: [side, top], paddingBottomRight: [side, bottom], maxZoom: 13 });
}
for (const ev of ["mousedown", "touchstart", "wheel", "keydown"]) map.getContainer().addEventListener(ev, () => { userMoved = true; }, { passive: true });

const machineMarkers = {};
function paint(blocked, cutOff, assignedEdges, machines, { animate = false } = {}) {
  const b = new Set(blocked), a = new Set(assignedEdges), c = new Set(cutOff);
  for (const [id, L_] of Object.entries(edgeLayers)) {
    const isBlocked = b.has(id) || a.has(id);
    L_.line.setStyle({ weight: isBlocked ? L_.w + 2 : L_.w });
    L_.line.getElement()?.classList.toggle("blocked", isBlocked);
    if (a.has(id)) L_.dash.addTo(map); else L_.dash.remove();
  }
  for (const n of graph.nodes) {
    if (nodeKind(n) !== "village") continue;
    const wasCut = lastCut ? lastCut.has(n.id) : c.has(n.id);
    const flip = wasCut && !c.has(n.id);
    nodeMarkers[n.id].setIcon(villageIcon(n, c.has(n.id), flip));
    nodeMarkers[n.id].setZIndexOffset(c.has(n.id) ? 300 : 100);
  }
  lastCut = c;

  // Machines: an ID tag left of the node; several at one node line up leftwards.
  linkLayer.clearLayers();
  const perNode = {};
  const seen = new Set();
  for (const [mid, info] of Object.entries(machines)) {
    const n = graph.nodeById[info.atNode];
    if (!n) continue;
    seen.add(mid);
    const slot = (perNode[n.id] = (perNode[n.id] || 0) + 1) - 1;
    const tag = el("span", mid, `mk-machine ${info.status || (info.edgeId ? "ASSIGNED" : "FREE")}`);
    const icon = L.divIcon({ html: tag, className: "machine-icon", iconSize: [0, 0], iconAnchor: [52 + slot * 74, 0] });
    const pos = [n.lat, n.lon];
    if (machineMarkers[mid]) {
      machineMarkers[mid].setIcon(icon);
      machineMarkers[mid].setLatLng(pos);
    } else {
      machineMarkers[mid] = L.marker(pos, { icon, zIndexOffset: 500, keyboard: false }).addTo(machineLayer);
    }
    const e = info.edgeId && graph.edgeById[info.edgeId];
    machineMarkers[mid].unbindTooltip().bindTooltip(e ? `${mid} assigned to ${e.name}` : mid);
    // Leader line to the assigned road. Not animated: live ETAs are estimates, not tracking.
    if (e && !animate) L.polyline([pos, edgeMid(e)], { pane: "links", className: "rd-link", weight: 1.5, dashArray: "2 5", interactive: false }).addTo(linkLayer);
  }
  for (const mid of Object.keys(machineMarkers)) {
    if (!seen.has(mid)) { machineLayer.removeLayer(machineMarkers[mid]); delete machineMarkers[mid]; }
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
  const seen = new Set(graph.nodes.filter((n) => n.isHospital).map((n) => n.id));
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

function planPeople(p) {
  return (p?.assignments || []).reduce((t, a) => t + (a.marginalPopulation || 0), 0);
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
};
const STATUS_NOTE = {
  SUPERSEDED: "A newer plan replaced this one.",
  ESCALATED: "Nobody decided in time. Escalated to the senior engineer.",
  REJECTED: "Rejected. Machines keep their current work.",
  NOTHING_TO_DO: "No blocked road reconnects a village right now.",
};

function renderPlan(p) {
  const box = $("plan");
  box.replaceChildren();
  box.className = p?.status === "SUPERSEDED" ? "superseded" : "";
  const btn = $("make-plan");
  if (!btn.classList.contains("is-busy")) btn.textContent = p ? "Re-plan now" : "Plan now";
  btn.disabled = !!current?.replanPending && !current?.replanStale;

  const stamp = $("plan-stamp");
  stamp.hidden = !p;
  if (p) { stamp.textContent = STAMP_TEXT[p.status] || p.status; stamp.className = `stamp ${p.status}`; }

  const meta = $("plan-meta");
  meta.replaceChildren();
  if (!p) {
    meta.append(document.createTextNode("No plan yet. Plan now picks which blocked road each machine clears first."));
  } else {
    const why = p.trigger === "EVENT" ? "after a crew voice note" : p.trigger === "TIMER" ? "on the timer" : "on request";
    meta.append(document.createTextNode(`Planned ${p.plannedAt ? clock(p.plannedAt) : ""} ${why}. `));
    if (STATUS_NOTE[p.status]) meta.append(document.createTextNode(STATUS_NOTE[p.status]));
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
  [["Machine"], ["Road and reconnects"], ["Start", "num"], ["Clear by", "num"], ["People", "num"]].forEach(([h, c]) => hr.append(el("th", h, c)));
  t.append(cg, el("thead"), el("tbody"));
  t.tHead.append(hr);
  for (const a of p.assignments) {
    const road = graph.edgeById[a.edgeId]?.name || a.edgeId;
    const tr = el("tr");
    tr.append(el("td", a.machineId, "mid"));
    const rt = el("td");
    rt.append(el("span", road, "road"));
    const vill = (a.reconnects || []).map((v) => graph.nodeById[v]?.name || v).join(", ");
    rt.append(el("span", vill ? `Reconnects ${vill}` : "Opens the way to a cut-off village", "vill"));
    tr.append(rt);
    for (const m of [a.etaStartMin, a.etaClearedMin]) {
      const td = el("td", undefined, "num");
      td.append(document.createTextNode(fmtMin(m)), el("br"), el("span", "est.", "est"));
      tr.append(td);
    }
    tr.append(el("td", fmt(a.marginalPopulation), "num"));
    t.tBodies[0].append(tr);
  }
  box.append(t);
  if (p.idleMachines?.length) box.append(el("p", `Idle: ${p.idleMachines.join(", ")} (nothing more to reconnect).`, "idle"));
  if (p.metrics) {
    const tot = el("div", undefined, "totals");
    const cell = (v, k) => { const d = el("div"); d.append(el("div", v, "v"), el("div", k, "k")); return d; };
    tot.append(
      cell(fmt(p.metrics.personHoursCutOff), "person-hours cut off (est.)"),
      cell(fmtH(p.metrics.hoursToAccessRestored), "until all access restored (est.)"),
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
  const total = (current.approvalTimeoutSeconds || ($("demo-timeout").checked ? 30 : 900)) * 1000;
  const left = Math.max(0, Date.parse(p.approvalDeadline) - Date.now());
  const frac = Math.min(1, left / total);
  $("cd-fill").style.width = `${(frac * 100).toFixed(1)}%`;
  cd.classList.toggle("late", frac < 0.2);
  const s = Math.ceil(left / 1000);
  $("cd-text").textContent = left > 0 ? `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")} to approve` : "Timed out, escalating";
  if (left <= 0) { $("approve").disabled = true; $("reject").disabled = true; }
}
setInterval(tickCountdown, 1000);

const NOTE_LABEL = { UNCLEAR: "UNCLEAR", NO_CHANGE: "NO CHANGE", FAILED: "FAILED", ESCALATED: "ESCALATED", EXPIRED: "SESSION", ERROR: "ERROR" };
const NEEDS_CALL = new Set(["UNCLEAR", "FAILED", "ESCALATED", "ERROR"]);
function renderNotes(notes, events) {
  const ul = $("notes");
  ul.replaceChildren();
  const roadName = (id) => graph.edgeById[id]?.name || id;
  const items = [
    ...(events || []).map((e) => ({
      t: Date.parse(e.ts), kind: "CREW", tx: e.transcriptHi || "",
      text: [e.status && e.status.toLowerCase().replace("_", " "), e.roadId && roadName(e.roadId), e.machineId].filter(Boolean).join(", "),
    })),
    ...(notes || []).map((n) => ({ t: Date.parse(n.ts), kind: n.kind, text: n.message, tx: n.transcriptHi })),
    ...localNotes,
  ].filter((i) => !Number.isNaN(i.t)).sort((a, b) => b.t - a.t);
  if (!items.length) { ul.append(el("li", "Nothing yet.", "muted")); return; }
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
    for (const base of ["B", "C"]) {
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
  box.append(el("p", `Means over ${n} test storms. k = ${b.k}, commit ${b.commit}.${stalled}`, "bench-meta"));
}

// ------------------------------------------------------------------ voice note and the AWS pipeline strip
// Each step lights from a real signal in GET /state (docs/DESIGN.md section 3), never from a timer.
let voice = null; // { eventId, startedAt, label, phase, error }
const STEPS = ["s3", "transcribe", "extract", "sfn", "plan"];

function setPipeline(states, text) {
  for (const li of $("pipeline").children) li.className = states[li.dataset.step] || "";
  const st = $("pl-status");
  st.replaceChildren();
  for (const part of [].concat(text)) st.append(typeof part === "string" ? document.createTextNode(part) : part);
}

function renderVoice(s) {
  if (!voice) return;
  const secs = Math.round((Date.now() - voice.startedAt) / 1000);
  const elapsed = el("span", `${secs} s`, "mono");
  if (voice.phase === "recording") return setPipeline({}, "Recording... press Stop & send when done (20 s max).");
  if (voice.phase === "uploading") return setPipeline({ s3: "active" }, `Uploading ${voice.label} to S3...`);
  if (voice.phase === "error") return setPipeline({ s3: "stop" }, voice.error);

  const pending = (s.pendingVoiceJobs || []).includes(voice.eventId);
  const event = (s.events || []).find((e) => e.eventId === voice.eventId);
  const since = voice.startedAt - 5000;
  const note = !event && (s.notes || []).find((n) => Date.parse(n.ts) >= since && ["UNCLEAR", "NO_CHANGE", "FAILED"].includes(n.kind));
  if (pending || (!event && !note)) {
    voice.phase = "transcribing";
    return setPipeline({ s3: "done", transcribe: "active" }, ["Transcribing Hindi audio and matching road names, ", elapsed, " (usually 20-30 s)"]);
  }
  voice.phase = "done";
  showVoiceResult(event, note);
  if (note) {
    const failedAt = note.kind === "FAILED" && /Transcription/i.test(note.message) ? "transcribe" : "extract";
    const st = { s3: "done", transcribe: failedAt === "transcribe" ? "stop" : "done" };
    if (failedAt === "extract") st.extract = "stop";
    return setPipeline(st, note.message);
  }
  const p = s.currentPlan && s.currentPlan.triggerEventId === voice.eventId ? s.currentPlan : null;
  const st = { s3: "done", transcribe: "done", extract: "done" };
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

function startVoice(label) {
  voice = { eventId: null, startedAt: Date.now(), label, phase: "uploading" };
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
  voice.phase = "error";
  voice.error = err.status === 409 && /reset/.test(err.message)
    ? "Session was reset while uploading. The note was dropped; please send it again."
    : `Could not send the voice note: ${err.message}`;
  localNotes.push({ t: Date.now(), kind: "ERROR", text: voice.error });
  renderVoice(current || {});
}
setInterval(() => voice && voice.phase === "transcribing" && renderVoice(current || {}), 1000);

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
$("approve").onclick = (e) => act(() => api("POST", `/plans/${current.currentPlan.planId}/decision`, { decision: "APPROVE" }), e.currentTarget, "Approving...");
$("reject").onclick = (e) => act(() => api("POST", `/plans/${current.currentPlan.planId}/decision`, { decision: "REJECT" }), e.currentTarget, "Rejecting...");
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
  setPipeline({}, "No voice note yet.");
}, e.currentTarget, "Resetting...");
document.querySelectorAll(".sample").forEach((b) => {
  b.onclick = () => act(async () => {
    startVoice(`sample clip "${b.textContent.toLowerCase()}"`);
    $("voice-block").scrollIntoView({ behavior: "smooth", block: "start" });
    try { voiceAccepted(await api("POST", "/voice-update", { source: "sample", sample: b.dataset.sample })); }
    catch (err) { voiceFailed(err); } // shown in the voice panel and the log, no banner
  }, b, "Sending...");
});

// Recording: MediaRecorder -> presigned POST to S3 -> /voice-update
let recorder = null, chunks = [], recTimer = null;
$("record").onclick = async () => {
  if (recorder && recorder.state === "recording") { recorder.stop(); return; }
  try {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    const type = ["audio/webm", "audio/mp4", "audio/ogg"].find((t) => MediaRecorder.isTypeSupported(t)) || "";
    recorder = new MediaRecorder(stream, type ? { mimeType: type } : undefined);
    chunks = [];
    recorder.ondataavailable = (e) => chunks.push(e.data);
    recorder.onstop = () => {
      stream.getTracks().forEach((t) => t.stop());
      clearInterval(recTimer);
      $("record").classList.remove("recording");
      $("record-label").textContent = "Record";
      const contentType = (recorder.mimeType || "audio/webm").split(";")[0];
      sendAudio(new Blob(chunks, { type: contentType }), contentType, "your recording");
    };
    recorder.start();
    voice = { phase: "recording", startedAt: Date.now() };
    renderVoice(current || {});
    const t0 = Date.now();
    $("record").classList.add("recording");
    recTimer = setInterval(() => {
      const s = Math.floor((Date.now() - t0) / 1000);
      $("record-label").textContent = `Stop & send · 0:${String(s).padStart(2, "0")}`;
      if (s >= 20 && recorder.state === "recording") recorder.stop();
    }, 250);
    $("record-label").textContent = "Stop & send · 0:00";
  } catch (err) {
    flags.error = `Microphone not available: ${err.message}`;
    renderBanners();
  }
};

$("upload").onchange = (e) => {
  const file = e.target.files[0];
  e.target.value = "";
  if (file) sendAudio(file, (file.type || "audio/mpeg").split(";")[0], `"${file.name}"`);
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
  paint(f.blocked, f.cutOff, f.assignedEdges, f.machines, { animate: true });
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
