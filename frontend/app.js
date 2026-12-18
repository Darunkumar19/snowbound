// Snowbound dashboard. Plain JS, no build step. Uses textContent only (no innerHTML with data).
"use strict";

const API = (window.SNOWBOUND_CONFIG || {}).apiUrl;
const $ = (id) => document.getElementById(id);

// ------------------------------------------------------------------ session
function sessionId() {
  let sid = localStorage.getItem("snowbound.sid");
  if (!sid || !/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/.test(sid)) {
    sid = crypto.randomUUID();
    localStorage.setItem("snowbound.sid", sid);
  }
  return sid;
}
const SID = sessionId();

let backoffUntil = 0;
async function api(method, path, body) {
  if (Date.now() < backoffUntil) throw new Error("slowing down, try again in a moment");
  const headers = {
    "x-session-id": SID,
    "x-demo-timeout": $("demo-timeout").checked ? "30" : "900",
  };
  if (body !== undefined) headers["content-type"] = "application/json";
  const res = await fetch(API + path, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) });
  if (res.status === 429) {
    backoffUntil = Date.now() + 5000;
    throw new Error("too many requests, waiting 5 s");
  }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
  return data;
}

function el(tag, text, cls) {
  const e = document.createElement(tag);
  if (text !== undefined) e.textContent = text;
  if (cls) e.className = cls;
  return e;
}

// ------------------------------------------------------------------ map
let graph = null;
const COLORS = { assigned: "#bf8700", blocked: "#d1242f", open: "#2f8f46" };
const map = L.map("map", { zoomControl: true });
L.tileLayer("https://{s}.basemaps.cartocdn.com/light_all/{z}/{x}/{y}{r}.png", {
  maxZoom: 18,
  attribution: '&copy; OpenStreetMap contributors &copy; CARTO',
}).addTo(map);
const edgeLayers = {};
const nodeLayers = {};
const machineLayer = L.layerGroup().addTo(map);

async function loadGraph() {
  graph = await (await fetch("graph.json")).json();
  graph.nodeById = Object.fromEntries(graph.nodes.map((n) => [n.id, n]));
  const bounds = [];
  for (const e of graph.edges) {
    const a = graph.nodeById[e.u], b = graph.nodeById[e.v];
    const line = L.polyline([[a.lat, a.lon], [b.lat, b.lon]], { weight: e.isSpine ? 6 : 4, color: "#9aa7b4" }).addTo(map);
    line.bindTooltip(e.name);
    edgeLayers[e.id] = line;
  }
  for (const n of graph.nodes) {
    bounds.push([n.lat, n.lon]);
    const m = L.circleMarker([n.lat, n.lon], { radius: n.population ? 6 + Math.sqrt(n.population) / 12 : 4, weight: 2 }).addTo(map);
    m.bindTooltip(`${n.name}${n.population ? ` (${n.population})` : ""}${n.isHospital ? " - hospital" : ""}`);
    nodeLayers[n.id] = m;
  }
  map.fitBounds(bounds, { padding: [30, 30] });
}

function paint(blocked, cutOff, assignedEdges, machines) {
  const b = new Set(blocked), a = new Set(assignedEdges), c = new Set(cutOff);
  for (const [id, line] of Object.entries(edgeLayers)) {
    const color = a.has(id) ? COLORS.assigned : b.has(id) ? COLORS.blocked : COLORS.open;
    line.setStyle({ color, dashArray: b.has(id) ? "6 6" : null });
  }
  for (const [id, m] of Object.entries(nodeLayers)) {
    const n = graph.nodeById[id];
    m.setStyle({ color: n.isHospital ? "#1f6feb" : c.has(id) ? "#d1242f" : "#2f8f46", fillOpacity: c.has(id) ? 0.8 : 0.4 });
  }
  machineLayer.clearLayers();
  for (const [mid, info] of Object.entries(machines)) {
    const n = graph.nodeById[info.atNode];
    if (!n) continue;
    L.marker([n.lat, n.lon], { title: mid }).bindTooltip(`${mid}${info.edgeId ? " -> " + info.edgeId : ""}`).addTo(machineLayer);
  }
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
function render(s) {
  current = s;
  const cut = s.cutOffVillages || cutOffFromState(s.blockedEdges);
  const people = cut.reduce((t, id) => t + graph.nodeById[id].population, 0);
  $("status").textContent = cut.length
    ? `${cut.length} villages cut off (${people.toLocaleString()} people). ${s.blockedEdges.length} roads blocked.`
    : "No village is cut off.";
  const pend = [];
  if (s.pendingVoiceJobs.length) pend.push(`Transcribing ${s.pendingVoiceJobs.length} voice note(s)...`);
  if (s.replanPending) pend.push("Re-planning...");
  if (s.replanStale) pend.push("Re-plan is taking too long. Use Make plan.");
  $("pending").textContent = pend.join(" ");

  const machines = Object.fromEntries(s.machines.map((m) => [m.id, m]));
  paint(s.blockedEdges, cut, s.machines.filter((m) => m.edgeId).map((m) => m.edgeId), machines);
  renderPlan(s.currentPlan);
  renderNotes(s.notes, s.events);
  renderBench(s.benchmark);
}

function renderPlan(p) {
  const box = $("plan");
  box.replaceChildren();
  const pending = p && p.status === "PENDING";
  $("approve").disabled = !pending;
  $("reject").disabled = !pending;
  if (!p) { box.append(el("p", "No plan yet.", "muted")); return; }
  const head = el("p");
  head.append(el("span", p.status, `badge ${p.status}`), document.createTextNode(` ${p.planId}`));
  if (pending && p.approvalDeadline) {
    const left = Math.max(0, Math.round((Date.parse(p.approvalDeadline) - Date.now()) / 1000));
    head.append(document.createTextNode(` - ${left}s to approve, then escalates`));
  }
  box.append(head);
  for (const a of p.assignments || []) {
    const road = (graph.edges.find((e) => e.id === a.edgeId) || {}).name || a.edgeId;
    const row = el("div", undefined, "assign");
    row.append(el("b", `${a.machineId}`), document.createTextNode(` -> ${road}. `));
    row.append(document.createTextNode(`Starts ~${a.etaStartMin} min, cleared ~${a.etaClearedMin} min (estimate). `));
    row.append(document.createTextNode(`Reconnects ${a.reconnects.map((v) => graph.nodeById[v]?.name || v).join(", ") || "-"} (${a.marginalPopulation} people).`));
    box.append(row);
  }
  if (p.idleMachines?.length) box.append(el("p", `Idle: ${p.idleMachines.join(", ")} (nothing new to reconnect).`, "muted"));
  if (p.metrics?.personHoursCutOff != null) {
    box.append(el("p", `Estimate: ${p.metrics.personHoursCutOff.toLocaleString()} person-hours cut off, all access back in ~${p.metrics.hoursToAccessRestored} h.`, "muted"));
  }
}

function renderNotes(notes, events) {
  const ul = $("notes");
  ul.replaceChildren();
  const items = [
    ...(events || []).map((e) => ({ t: Date.parse(e.ts), text: `Crew: ${e.status} ${e.roadId || e.machineId || ""}` })),
    ...(notes || []).map((n) => ({ t: Date.parse(n.ts), text: `${n.kind}: ${n.message}` })),
  ].sort((a, b) => b.t - a.t);
  for (const i of items) ul.append(el("li", `${new Date(i.t).toLocaleTimeString()} - ${i.text}`));
}

function renderBench(b) {
  const box = $("bench");
  box.replaceChildren();
  if (!b) { box.append(el("p", "Not published yet.", "muted")); return; }
  const t = el("table");
  const hr = el("tr");
  ["Metric", "A mean", "Base mean", "Win", "Tie", "Loss"].forEach((h) => hr.append(el("th", h)));
  t.append(hr);
  for (const [metric, label] of [["personHoursCutOff", "Person-hours"], ["hoursToAccessRestored", "Hours to access"]]) {
    for (const base of ["vsB", "vsC"]) {
      const m = b[metric][base];
      const tr = el("tr");
      [`${label} ${base}`, m.meanA ?? "stalled", m.meanBaseline ?? "stalled", pct(m.winRate), pct(m.tieRate), pct(m.lossRate)]
        .forEach((v) => tr.append(el("td", String(v))));
      t.append(tr);
    }
  }
  box.append(t, el("p", `${b.testSeeds} test storms, k=${b.k}, commit ${b.commit}. ${b.caveat}`, "muted"));
}
const pct = (x) => `${Math.round(x * 100)}%`;

// ------------------------------------------------------------------ polling
let timer = null;
async function poll() {
  clearTimeout(timer);
  try {
    render(await api("GET", "/state"));
  } catch (err) {
    $("pending").textContent = err.message;
  }
  // Plan item 18: 3 s while a voice job or re-plan is pending, 10 s while a plan
  // waits for a decision, otherwise stop. Never poll from a hidden tab.
  const s = current || {};
  const busy = (s.pendingVoiceJobs || []).length || s.replanPending;
  const waiting = s.currentPlan && ["PENDING", "APPROVING", "REJECTING"].includes(s.currentPlan.status);
  const delay = busy ? 3000 : waiting ? 10000 : null;
  if (delay !== null && !document.hidden) timer = setTimeout(poll, delay);
}
document.addEventListener("visibilitychange", () => {
  if (document.hidden) clearTimeout(timer);
  else poll();
});

async function act(fn) {
  try { await fn(); } catch (err) { alert(err.message); }
  poll();
}

// ------------------------------------------------------------------ buttons
$("make-plan").onclick = () => act(() => api("POST", "/plans"));
$("approve").onclick = () => act(() => api("POST", `/plans/${current.currentPlan.planId}/decision`, { decision: "APPROVE" }));
$("reject").onclick = () => act(() => api("POST", `/plans/${current.currentPlan.planId}/decision`, { decision: "REJECT" }));
$("reset").onclick = () => act(() => api("POST", "/session/reset"));
document.querySelectorAll(".sample").forEach((b) => {
  b.onclick = () => act(() => api("POST", "/voice-update", { source: "sample", sample: b.dataset.sample }));
});

// Recording: MediaRecorder -> presigned POST to S3 -> /voice-update
let recorder = null, chunks = [];
$("record").onclick = async () => {
  try {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    const type = ["audio/webm", "audio/mp4", "audio/ogg"].find((t) => MediaRecorder.isTypeSupported(t)) || "";
    recorder = new MediaRecorder(stream, type ? { mimeType: type } : undefined);
    chunks = [];
    recorder.ondataavailable = (e) => chunks.push(e.data);
    recorder.onstop = () => { stream.getTracks().forEach((t) => t.stop()); sendRecording(); };
    recorder.start();
    setTimeout(() => recorder && recorder.state === "recording" && recorder.stop(), 20000);
    $("record").disabled = true; $("stop").disabled = false;
  } catch (err) { alert("Microphone not available: " + err.message); }
};
$("stop").onclick = () => recorder && recorder.stop();

async function sendRecording() {
  $("record").disabled = false; $("stop").disabled = true;
  const contentType = (recorder.mimeType || "audio/webm").split(";")[0];
  const blob = new Blob(chunks, { type: contentType });
  await act(async () => {
    const up = await api("POST", "/upload-url", { contentType });
    const form = new FormData();
    Object.entries(up.fields).forEach(([k, v]) => form.append(k, v));
    form.append("file", blob);
    const res = await fetch(up.url, { method: "POST", body: form });
    if (!res.ok) throw new Error(`upload failed (${res.status})`);
    await api("POST", "/voice-update", { eventId: up.eventId, key: up.key });
  });
}

// Replay: frames on a simulated clock, ~1.5 s per frame
$("replay").onclick = () => act(async () => {
  const r = await api("POST", "/replay/run");
  const eng = $("replay-engine").value;
  const run = r.engines[eng];
  for (const f of run.frames) {
    paint(f.blocked, f.cutOff, f.assignedEdges, f.machines);
    $("replay-result").textContent = `Engine ${eng}, simulated t = ${f.tH.toFixed(1)} h, ${f.cutOff.length} villages cut off`;
    await new Promise((ok) => setTimeout(ok, 1500));
  }
  const line = Object.entries(r.engines).map(([k, v]) => `${k}: ${v.personHoursCutOff ?? "stalled"} person-hours`).join(" | ");
  $("replay-result").textContent = `Storm ${r.stormSeed} (simulated). ${line}`;
});

// ------------------------------------------------------------------ start
if (!API) {
  $("status").textContent = "Missing config.js (apiUrl). Run scripts/sync_frontend.sh.";
} else {
  loadGraph().then(poll).catch((err) => { $("status").textContent = "Could not load graph.json: " + err.message; });
}
