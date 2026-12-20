// Fixture mode for design work and rehearsal: open index.html?fixture=1.
// Serves the API from frontend/fixtures/demo.json (made by scripts/make_fixture.py from
// snowbound_core), so no AWS is needed. The page shows a "Fixture data, no API" tag.
// Never use this for the live AWS segment of the video.
"use strict";

(function () {
  if (!new URLSearchParams(location.search).has("fixture")) return;

  let data = null;
  const load = async () => (data ||= await (await fetch("fixtures/demo.json")).json());
  const clone = (x) => JSON.parse(JSON.stringify(x));
  const iso = (ms) => new Date(ms).toISOString();
  const VOICE_MS = 7000; // the real Transcribe + extract path takes 20-30 s
  let s = null;

  function reset() {
    s = {
      base: clone(data.initial), plan: null, plans: 0, notes: [], events: [],
      jobs: {}, replanAt: null, timeoutS: 900, branch: null,
    };
  }

  function makePlan(p, trigger, triggerEventId) {
    if (s.plan && ["PENDING", "APPROVING"].includes(s.plan.status)) s.plan.status = "SUPERSEDED";
    s.plans += 1;
    s.plan = {
      planId: `p-${Date.now()}-fixture${s.plans}`, trigger, engine: "A",
      status: p.assignments.length ? "PENDING" : "NOTHING_TO_DO",
      assignments: clone(p.assignments), idleMachines: clone(p.idleMachines), metrics: clone(p.metrics),
      plannedAtMs: Date.now(), timeoutS: s.timeoutS,
    };
    if (triggerEventId) s.plan.triggerEventId = triggerEventId;
  }

  function advance() {
    const now = Date.now();
    for (const [id, job] of Object.entries(s.jobs)) {
      if (now < job.doneAt) continue;
      delete s.jobs[id];
      const sample = data.samples[job.sample];
      if (sample.note) {
        s.notes.unshift({ ts: iso(now), kind: "UNCLEAR", message: "Could not tell which road or machine the crew meant. Please call the crew.", transcriptHi: sample.note.transcriptHi });
        continue;
      }
      if (s.branch === job.sample) {
        s.notes.unshift({ ts: iso(now), kind: "NO_CHANGE", message: "Crew note understood, but it does not change the road state.", transcriptHi: sample.event.transcriptHi });
        continue;
      }
      s.branch = job.sample;
      s.events.unshift({ eventId: id, ts: iso(now), ...clone(sample.event) });
      s.base = clone(sample.state);
      s.replanAt = now + 2500;
      s.replanFor = id;
    }
    if (s.replanAt && now >= s.replanAt) {
      makePlan(data.samples[s.branch].plan, "EVENT", s.replanFor);
      s.replanAt = null;
    }
    const p = s.plan;
    if (p && p.status === "APPROVING" && now >= p.decidedAt) {
      p.status = "APPROVED";
      s.base = clone(s.branch && p.trigger === "EVENT" ? data.samples[s.branch].approvedState : data.approved1);
    }
    if (p && p.status === "REJECTING" && now >= p.decidedAt) p.status = "REJECTED";
    if (p && p.status === "PENDING" && now >= p.plannedAtMs + p.timeoutS * 1000) {
      p.status = "ESCALATED";
      s.notes.unshift({ ts: iso(now), kind: "ESCALATED", message: "Plan was not approved in time. Escalated to the senior engineer." });
    }
  }

  function state() {
    advance();
    const p = s.plan && { ...s.plan, plannedAt: iso(s.plan.plannedAtMs) };
    if (p && p.status === "PENDING") p.approvalDeadline = iso(s.plan.plannedAtMs + s.plan.timeoutS * 1000);
    if (p) { delete p.plannedAtMs; delete p.timeoutS; delete p.decidedAt; }
    return {
      sessionId: "fixture", stormSeed: data.stormSeed,
      blockedEdges: s.base.blockedEdges, machines: s.base.machines, cutOffVillages: null,
      pendingVoiceJobs: Object.keys(s.jobs), replanPending: !!s.replanAt, replanStale: false,
      approvalTimeoutSeconds: s.timeoutS, currentPlan: p,
      notes: s.notes.slice(0, 5), events: s.events.slice(0, 5), benchmark: data.benchmark,
    };
  }

  const reply = (status, body) => ({ status, ok: status < 400, json: async () => body });

  window.SNOWBOUND_FIXTURE = {
    async graph() { await load(); return clone(data.graph); },
    async upload() { await new Promise((ok) => setTimeout(ok, 600)); },
    async fetch(method, path, body, headers) {
      await load();
      if (!s) reset();
      await new Promise((ok) => setTimeout(ok, 250));
      s.timeoutS = Number(headers["x-demo-timeout"]) || 900;
      const route = `${method} ${path.replace(/\/plans\/[^/]+\/decision/, "/plans/{id}/decision")}`;
      switch (route) {
        case "GET /state": return reply(200, state());
        case "POST /session/reset": reset(); return reply(200, { ok: true, stormSeed: data.stormSeed });
        case "POST /replay/run": return reply(200, clone(data.replay));
        case "POST /plans": {
          advance();
          const src = s.branch ? data.samples[s.branch].plan : data.plan1;
          if (s.plan && s.plan.status === "APPROVED") return reply(201, { status: "NOTHING_TO_DO" });
          makePlan(src, "MANUAL");
          return reply(201, { planId: s.plan.planId });
        }
        case "POST /plans/{id}/decision": {
          advance();
          if (!s.plan || s.plan.status !== "PENDING") return reply(409, { error: "plan is not waiting for a decision" });
          s.plan.status = body.decision === "APPROVE" ? "APPROVING" : "REJECTING";
          s.plan.decidedAt = Date.now() + 1500;
          return reply(202, { planId: s.plan.planId, status: s.plan.status });
        }
        case "POST /crew-report": {
          // Opens the road and frees its machine, as the real API does. Fixture plans are
          // precomputed, so no re-plan follows here; the live API re-plans through Streams.
          advance();
          const m = s.base.machines.find((x) => x.status === "ASSIGNED" && x.edgeId === body.roadId);
          if (!m || !s.base.blockedEdges.includes(body.roadId)) return reply(409, { error: "no machine is clearing this road right now" });
          s.base = clone(s.base);
          s.base.blockedEdges = s.base.blockedEdges.filter((e) => e !== body.roadId);
          const mm = s.base.machines.find((x) => x.id === m.id);
          mm.status = "FREE"; mm.edgeId = null;
          const id = `${Date.now()}-fixtur`;
          s.events.unshift({ eventId: id, ts: iso(Date.now()), roadId: body.roadId, machineId: m.id, status: "CLEARED", transcriptHi: null, source: "dashboard" });
          return reply(202, { eventId: id, roadId: body.roadId, machineId: m.id });
        }
        case "POST /upload-url":
          return reply(200, { url: "fixture", fields: {}, eventId: `${Date.now()}-fixtur`, key: "fixture" });
        case "POST /voice-update": {
          advance();
          const sample = body.source === "sample" ? body.sample : "unclear"; // a recording plays the "unclear" path
          if (sample !== "unclear" && !(s.plan && s.plan.status === "APPROVED"))
            return reply(409, { error: "Fixture mode: approve the first plan before simulating this voice note" });
          const id = body.eventId || `${Date.now()}-fixtur`;
          s.jobs[id] = { sample, doneAt: Date.now() + VOICE_MS };
          return reply(202, { eventId: id, status: "TRANSCRIBING" });
        }
        case "POST /voice-text": {
          // Samples follow the same scripted path as the sample clips, only faster (no Transcribe).
          // Fixture mode has no matcher, so typed or spoken text is logged as unclear.
          advance();
          const id = `${Date.now()}-fixtur`;
          if (body.source !== "sample") {
            s.notes.unshift({ ts: iso(Date.now()), kind: "UNCLEAR", message: "Fixture mode cannot read typed or spoken notes. Use the sample buttons, or the live API.", transcriptHi: body.text });
            return reply(200, { eventId: id, result: "UNCLEAR" });
          }
          if (body.sample !== "unclear" && !(s.plan && s.plan.status === "APPROVED"))
            return reply(409, { error: "Fixture mode: approve the first plan before simulating this note" });
          s.jobs[id] = { sample: body.sample, doneAt: Date.now() + 1500 };
          return reply(202, { eventId: id, result: "EVENT" });
        }
        case "POST /hospital":
          return reply(409, { error: "Fixture mode: closing a hospital needs the live API" });
        default: return reply(404, { error: "not found" });
      }
    },
  };
})();
