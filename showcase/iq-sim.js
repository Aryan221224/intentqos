/* IntentQoS Live: the in-browser stand-in for the router, the controller and the kit programs.

   Every UI in this showcase is the real page from the repository. This script is loaded before the page's
   own code and answers the page's API calls in place of the servers:

   - the router engine: a real 150-second recording of IntentQoS on the namespace testbed
     (results/replay.json), played on the wall clock so every open page shows the same second;
     leases, pauses, schedules and plain-language requests are applied on top, in this browser only;
   - the controller: responses recorded from the real controller with its simulated fleet of 240 homes
     (scripts/record_showcase.py), with the operator's actions applied in this browser;
   - the home-kit programs (Router Setup, Test Kit, 4G Bridge, Operator Console): their pages driven by
     the output of the real full-system run on OpenWrt 25.12.6 (results-systemsim/evidence).

   Nothing here talks to a network. State lives in this browser's localStorage and can be reset. */
(function () {
  "use strict";
  const CFG = window.IQ_SHOW || {};
  const PAGE = CFG.page || "";
  const realFetch = window.fetch.bind(window);
  const BASE = (document.currentScript && document.currentScript.src || location.href).replace(/[^/]*$/, "");
  const now = () => Date.now() / 1000;
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const clone = (o) => JSON.parse(JSON.stringify(o));
  const KEY = "iqlive:";
  const store = {
    get(k, d) { try { const v = localStorage.getItem(KEY + k); return v == null ? d : JSON.parse(v); } catch (e) { return d; } },
    set(k, v) { try { localStorage.setItem(KEY + k, JSON.stringify(v)); } catch (e) { /* storage blocked: state lasts for this page only */ } },
  };
  const mem = {};
  const sget = (k, d) => (k in mem ? mem[k] : (mem[k] = store.get(k, d)));
  const sset = (k, v) => { mem[k] = v; store.set(k, v); };
  window.addEventListener("storage", (e) => { if (e.key && e.key.startsWith(KEY)) delete mem[e.key.slice(KEY.length)]; });
  const reply = (body, status = 200) => new Response(JSON.stringify(body), {status, headers: {"Content-Type": "application/json"}});
  // shift every epoch timestamp in a recorded document so it reads as "now"
  function shift(o, d) {
    if (Array.isArray(o)) return o.map((x) => shift(x, d));
    if (o && typeof o === "object") { const r = {}; for (const k in o) r[k] = shift(o[k], d); return r; }
    if (typeof o === "number" && o > 1.6e9 && o < 2.0e9) return o + d;
    return o;
  }
  const once = (f) => { let p = null; return () => (p = p || f()); };
  const loadJSON = (name) => realFetch(BASE + name).then((r) => { if (!r.ok) throw new Error(name + ": " + r.status); return r.json(); });

  /* ------------------------------------------------------------------ router engine (recording) */
  const ENG = once(() => loadJSON("data/engine.json"));
  const RNAMES = {"192.168.50.10": "Asha's laptop", "192.168.50.16": "Ravi's phone"};
  function frameIndex(n) { return Math.floor(now()) % n; }
  function activeLeases() {
    const t = now();
    const l = sget("leases", []).filter((x) => x.expires > t);
    return l;
  }
  function overlay(f) {
    const t = now();
    const ls = activeLeases().map((x) => ({...x, remaining_s: x.expires - t, status: "active"}));
    f.intents = (f.intents || []).filter((i) => !sget("ended", []).includes(i.id)).concat(ls);
    const paused = sget("paused", {}), names = sget("names", {});
    for (const d of f.devices || []) {
      const lease = ls.find((x) => x.target === d.ip);
      if (lease) d.intent = lease.id;
      const p = paused[d.ip];
      if (p && (!p.until || p.until > t)) { d.paused = true; d.paused_until = p.until || null; d.kbps_dn = 0; d.kbps_up = 0; d.activity = "Paused"; }
      if (names[d.ip]) { d.name = names[d.ip].name || d.name; d.type = names[d.ip].type || d.type; }
    }
    f.schedules = sget("schedules", []);
    if (f.budget) {
      const used = {...(f.budget.used_min || {})};
      for (const x of sget("leases", [])) if (x.created > t - 86400) used[x.requester] = (used[x.requester] || 0) + x.duration_s / 60;
      f.budget = {...f.budget, used_min: used};
    }
    // the engine's offer (intentqos/offers.py): a call during a download, offered as a one-tap lease
    const fi = f._i;
    const call = (f.devices || []).find((d) => d.ip === "192.168.50.10");
    const dismissed = sget("offers_closed", []);
    if (fi >= 14 && fi < 84 && call && !call.intent && !dismissed.includes("call-dl")) {
      f.offers = [{id: "call-dl", ip: call.ip, device: call.name, kind: "video call", state: "open",
        reason: `A video call started on ${call.name} and another device is downloading.`,
        suggest: {target: call.ip, goal: "low_latency", duration_s: 3600, priority: 2, label: "Offered boost: video call"},
        created: t - (fi - 14), expires: t + 300}];
    } else f.offers = [];
    return f;
  }
  async function engState() {
    const R = await ENG();
    const i = frameIndex(R.frames.length), f0 = R.frames[i], d = now() - f0.t;
    const f = shift(f0, d); f._i = i; f.replay = {index: i, of: R.frames.length, mark: markAt(R, i)};
    return {R, i, d, f: overlay(f)};
  }
  function markAt(R, i) { let m = ""; for (const x of R.marks || []) if (x.i <= i) m = x.what; return m; }
  function usage(devs) {
    const out = {days: {}, devices: {}, total: {up_bytes: 0, down_bytes: 0}};
    const t = new Date();
    let seed = 7;
    const rnd = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
    for (let k = 29; k >= 0; k--) {
      const day = new Date(t.getTime() - k * 86400e3).toISOString().slice(0, 10);
      out.days[day] = {};
      for (const d of devs) {
        const base = {tv: 6e9, desktop: 3e9, laptop: 2e9, console: 2.5e9, phone: 1.2e9, nas: 1.5e9}[d.type] || 1e9;
        const dn = Math.round(base * (0.4 + rnd())), up = Math.round(dn * (d.type === "nas" ? 0.9 : 0.08));
        out.days[day][d.ip] = [up, dn];
        const a = out.devices[d.ip] || (out.devices[d.ip] = {up_bytes: 0, down_bytes: 0});
        a.up_bytes += up; a.down_bytes += dn; out.total.up_bytes += up; out.total.down_bytes += dn;
      }
    }
    return out;
  }
  function devNames(f) { const m = {}; for (const d of f.devices || []) m[d.ip] = d.name; return m; }
  function admit(f, body, dry) {
    const tgt = String(body.target || "");
    const dev = (f.devices || []).find((d) => d.ip === tgt || d.name === tgt);
    if (!dev) return [409, {ok: false, reason: "target (device IP) is required"}];
    const goal = body.goal || "low_latency";
    if (!["low_latency", "throughput"].includes(goal)) return [409, {ok: false, reason: "goal must be one of ('low_latency', 'throughput')"}];
    const dur = +body.duration_s || 3600;
    if (dur > 28800) return [409, {ok: false, reason: "duration 28800s exceeds the maximum lease of 28800s"}];
    const requester = body.requester || "household";
    const used = (f.budget && f.budget.used_min && f.budget.used_min[requester]) || 0;
    const daily = (f.budget && f.budget.daily_min) || 480;
    if (used + dur / 60 > daily) return [409, {ok: false, reason: `daily boost budget exceeded for '${requester}' (${Math.round(used)} of ${daily} min used today)`}];
    const capD = f.estimator.down.rate_kbit, capU = f.estimator.up.rate_kbit;
    const wantD = +body.demand_down_kbit || (goal === "throughput" ? 16000 : 3000), wantU = +body.demand_up_kbit || (goal === "throughput" ? 4000 : 2000);
    const held = (f.intents || []).filter((i) => i.status === "active").reduce((a, i) => [a[0] + (i.granted_down_kbit || 0), a[1] + (i.granted_up_kbit || 0)], [0, 0]);
    const room = [0.6 * capD - held[0], 0.6 * capU - held[1]];
    if (room[0] < 500 || room[1] < 200) return [409, {ok: false, reason: `not enough boost capacity in this window: leases may use at most 60 % of the line (${Math.round(capD / 1000)}/${Math.round(capU / 1000)} Mbit/s now)`}];
    const t = now();
    const cand = {id: Math.random().toString(16).slice(2, 12), requester, target: dev.ip, goal, priority: +body.priority || 2,
      latency_ms: goal === "low_latency" ? 100 : null, demand_down_kbit: wantD, demand_up_kbit: wantU, start: t, expires: t + dur, created: t,
      status: "active", label: String(body.label || (goal === "low_latency" ? "Boost" : "Faster download")).slice(0, 80),
      granted_down_kbit: Math.min(wantD, room[0]), granted_up_kbit: Math.min(wantU, room[1]), assurance: "satisfied",
      assurance_detail: "applied in this browser on top of the recording", history: [[t, "satisfied"]], duration_s: dur, remaining_s: dur};
    const impact = (f.devices || []).filter((d) => d.ip !== dev.ip && d.kbps_dn > 1000).map((d) => ({device: d.name || d.ip, ip: d.ip, kbps_dn: d.kbps_dn, class: Object.keys(d.labels || {})[0] || ""}));
    if (dry) return [200, {ok: true, dry_run: true, preview: {candidate: cand}, impact}];
    sset("leases", sget("leases", []).concat([cand]));
    return [200, {ok: true, intent: cand, preview: {candidate: cand}, impact}];
  }
  /* plain-language requests: a line-for-line port of intentqos/nlintent.py (the router's rule parser) */
  const HINDI = {ghanta: "hour", ghante: "hours", ghanton: "hours", minat: "minutes", mint: "minutes", baje: "", tak: "until", raat: "tonight", "aaj raat": "tonight", meri: "my", mera: "my"};
  const REALTIME = "call|meeting|interview|class|lecture|zoom|teams|meet|webex|video ?call|voice|game|gaming|match|stream(ing)? live";
  const THROUGHPUT = "download|upload|backup|update|install|throughput|speed up|faster download";
  const reEsc = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  function normalise(text) {
    let t = " " + text.toLowerCase().trim() + " ";
    for (const [hi, en] of Object.entries(HINDI)) t = t.replace(new RegExp(`\\b${hi}\\b`, "g"), en);
    return t.replace(/\s+/g, " ").trim();
  }
  function duration(t) {
    let m = t.match(/(\d+(?:\.\d+)?)\s*(h|hr|hrs|hour|hours)\b/);
    if (m) return [parseFloat(m[1]) * 3600, `${m[1]} hour(s)`];
    m = t.match(/(\d+)\s*(m|min|mins|minute|minutes)\b/);
    if (m) return [parseFloat(m[1]) * 60, `${m[1]} minutes`];
    if (/\b(an|one|1) hour\b|\bhour\b/.test(t)) return [3600, "1 hour"];
    if (/\bhalf (an )?hour\b/.test(t)) return [1800, "30 minutes"];
    m = t.match(/\b(?:until|till|upto|up to|by)\s+(\d{1,2})(?::(\d{2}))?\s*(am|pm)?/) || t.match(/\b(\d{1,2})(?::(\d{2}))?\s*(am|pm)?\s+until\b/);
    if (m) {
      let h = +m[1]; const mi = +(m[2] || 0), ap = m[3];
      if (ap === "pm" && h < 12) h += 12;
      if (ap === "am" && h === 12) h = 0;
      if (!ap && h < 8) h += 12;
      const d = new Date(); d.setHours(h, mi, 0, 0);
      let end = d.getTime() / 1000; if (end <= now()) end += 86400;
      return [end - now(), `until ${String(h).padStart(2, "0")}:${String(mi).padStart(2, "0")}`];
    }
    if (t.includes("tonight")) { const d = new Date(); d.setHours(23, 0, 0, 0); const end = d.getTime() / 1000; return [end > now() ? end - now() : 3600, "until 23:00"]; }
    return [null, ""];
  }
  function nlParse(text, devices, requesterIp) {
    if (!text || text.length > 300) return {ok: false, reason: "say what to boost, e.g. 'keep my call smooth for 45 minutes'"};
    const t = normalise(text);
    const goal = new RegExp(THROUGHPUT).test(t) ? "throughput" : "low_latency";
    if (goal === "low_latency" && !new RegExp(REALTIME + "|smooth|priorit|boost|lag|fast").test(t)) return {ok: false, reason: "I could not tell what to boost; try 'boost my video call for an hour'"};
    let target = null, tname = null;
    for (const [ip, name] of Object.entries(devices).sort((a, b) => (b[1] || "").length - (a[1] || "").length)) {
      const n = (name || "").toLowerCase().trim();
      if (n && new RegExp(`\\b${reEsc(n)}\\b`).test(t)) { target = ip; tname = name; break; }
    }
    if (target === null) {
      for (const word of ["laptop", "tv", "console", "phone", "desktop", "tablet", "pc"]) {
        if (new RegExp(`\\b${word}\\b`).test(t)) {
          const hit = Object.entries(devices).filter(([, n]) => (n || "").toLowerCase().includes(word));
          if (hit.length === 1) { target = hit[0][0]; tname = hit[0][1]; }
          break;
        }
      }
    }
    if (target === null && requesterIp && /\b(my|this|me)\b/.test(t)) { target = requesterIp; tname = devices[requesterIp] || "this device"; }
    if (target === null) return {ok: false, reason: "which device? name it, e.g. 'on the work laptop'"};
    let [dur, dtxt] = duration(t);
    if (dur === null) { dur = 3600; dtxt = "1 hour (default)"; }
    if (dur < 60) return {ok: false, reason: "duration must be between 1 minute and 8 hours"};
    const req = {target, goal, duration_s: Math.round(Math.min(dur, 8 * 3600)), priority: 2, label: text.trim().slice(0, 80), requester: "household"};
    return {ok: true, request: req, understood: `${goal === "low_latency" ? "Low-latency boost" : "Throughput boost"} for ${tname} for ${dtxt}`};
  }
  async function engine(method, path, query, body) {
    const {R, f} = await engState();
    if (method === "GET") {
      if (path === "/api/state") return [200, f];
      if (path === "/api/history") {
        const since = +(new URLSearchParams(query).get("since") || 0);
        const ft = R.frames[f._i].t, d = now() - ft;
        return [200, R.history.filter((h) => h.t <= ft && h.t > ft - 600).map((h) => shift(h, d)).filter((h) => h.t > since)];
      }
      if (path === "/api/modes") return [200, R.modes];
      if (path === "/api/schedules") return [200, sget("schedules", [])];
      if (path === "/api/usage") return [200, usage(f.devices || [])];
      if (path === "/api/system") return [200, {...R.system, proc: f.proc}];
      if (path === "/api/model") return [200, R.model];
      if (path === "/api/inspect") return [200, R.inspect];
      if (path === "/api/setup-check") return [200, R.setup];
      if (path === "/api/devices") return [200, {types: ["laptop", "phone", "tv", "console", "desktop", "tablet", "speaker", "camera", "nas", "other"], devices: {}}];
      if (path === "/api/offers") return [200, f.offers || []];
    }
    if (method === "POST" && path === "/api/intents") return admit(f, body || {}, /dry_run=(1|true)/.test(query));
    if (method === "POST" && path === "/api/intents/parse") {
      const r = nlParse(String((body || {}).text || ""), devNames(f), (body || {}).from_ip || "192.168.50.10");
      if (!r.ok) return [400, r];
      if (!body.confirm) { const [, p] = admit(f, r.request, true); r.preview = p.preview || p; return [200, r]; }
      const [st, res] = admit(f, {...r.request, requester: body.requester || "household"}, false);
      return [st, {...res, understood: r.understood}];
    }
    let m;
    if (method === "DELETE" && (m = path.match(/^\/api\/intents\/([\w-]+)$/))) {
      sset("leases", sget("leases", []).filter((x) => x.id !== m[1]));
      sset("ended", sget("ended", []).concat([m[1]]));
      return [200, {ok: true}];
    }
    if ((m = path.match(/^\/api\/devices\/([\d.:a-f]+)\/(pause|resume)$/))) {
      const p = sget("paused", {});
      if (m[2] === "pause") p[m[1]] = {until: body && body.minutes ? now() + body.minutes * 60 : (body && body.duration_s ? now() + body.duration_s : null)};
      else delete p[m[1]];
      sset("paused", p); return [200, {ok: true}];
    }
    if ((m = path.match(/^\/api\/devices\/([\d.:a-f]+)$/)) && method !== "GET") {
      const n = sget("names", {}); n[m[1]] = {...(n[m[1]] || {}), ...(body || {})}; sset("names", n); return [200, {ok: true}];
    }
    if ((m = path.match(/^\/api\/modes\/([\w-]+)\/activate$/))) {
      const mode = R.modes.find((x) => x.id === m[1]);
      if (!mode) return [404, {error: "no such mode"}];
      return admit(f, {target: (body || {}).target, goal: mode.goal, duration_s: mode.duration_s, priority: mode.priority,
        demand_down_kbit: mode.demand_down_kbit, demand_up_kbit: mode.demand_up_kbit, label: mode.name, requester: "household"}, false);
    }
    if (path === "/api/schedules" && method === "POST") {
      const s = {id: Math.random().toString(16).slice(2, 10), ...(body || {})};
      sset("schedules", sget("schedules", []).concat([s])); return [200, {ok: true, schedule: s}];
    }
    if ((m = path.match(/^\/api\/schedules\/([\w-]+)$/)) && method === "DELETE") { sset("schedules", sget("schedules", []).filter((s) => s.id !== m[1])); return [200, {ok: true}]; }
    if ((m = path.match(/^\/api\/offers\/([\w-]+)\/(accept|dismiss)$/))) {
      sset("offers_closed", sget("offers_closed", []).concat([m[1]]));
      if (m[2] === "accept") { const o = (f.offers || []).find((x) => x.id === m[1]); if (o) return admit(f, o.suggest, false); }
      return [200, {ok: true}];
    }
    if (["/api/safe", "/api/classifier/mode", "/api/flows/label"].includes(path)) return [200, {ok: true, note: "applied in this browser only: the recording itself does not change"}];
    return null;
  }

  /* ------------------------------------------------------------------ controller (recording) */
  const CTL = once(() => loadJSON("data/controller.json").then((rec) => {
    const d = now() - rec.recorded_at;
    const resp = {};
    for (const [k, v] of Object.entries(rec.responses)) resp[k] = {status: v.status, body: shift(v.body, d)};
    const saved = store.get("ctl", null);   // the operator's own changes in this browser
    return {resp, saved: saved || {alerts: {}, incidents: {}, rollouts: {}, notes: {}, tickets: [], commands: {}}};
  }));
  const saveCtl = (c) => store.set("ctl", c.saved);
  function homesAll(c) {
    const r = c.resp["GET /v1/homes?limit=1000"] || c.resp["GET /v1/homes?limit=500"];
    return r ? r.body : [];
  }
  function findResp(c, method, path, query) {
    const k = `${method} ${path}` + (query ? `?${query}` : "");
    if (c.resp[k]) return c.resp[k];
    const same = Object.keys(c.resp).filter((x) => x.split("?")[0] === `${method} ${path}`);
    if (same.length) {
      const want = new URLSearchParams(query);
      let best = same[0], score = -1;
      for (const x of same) {
        const p = new URLSearchParams(x.split("?")[1] || ""); let s = 0;
        for (const [a, b] of want) if (p.get(a) === b) s += 2; else if (p.has(a)) s += 1;
        if (s > score) { score = s; best = x; }
      }
      return c.resp[best];
    }
    return null;
  }
  function filterHomes(list, q) {
    const p = new URLSearchParams(q);
    const term = (p.get("q") || "").toLowerCase().trim(), f = p.get("f") || p.get("filter") || "";
    let out = list;
    if (term) out = out.filter((h) => [h.account, h.name, h.phone, h.serial, h.olt, h.area, h.region].some((v) => String(v || "").toLowerCase().includes(term)));
    if (f === "issues") out = out.filter((h) => !h.online || (h.alerts && h.alerts.length) || ["C", "D", "F"].includes(h.grade));
    return out;
  }
  async function controller(method, path, query, body) {
    const c = await CTL();
    const S = c.saved;
    let m;
    // staff sign-in
    if (path === "/v1/auth/me") {
      if (store.get("ops_out", false)) return [401, {error: "sign in"}];
      const me = clone(findResp(c, "GET", path, "").body); const role = store.get("ops_role", null);
      if (role) { const u = (c.resp["GET /v1/auth/quick-roles"].body.users || []).find((x) => x.username === role); if (u) Object.assign(me, {username: u.username, name: u.name, role: u.role}); }
      return [200, me];
    }
    if (path === "/v1/auth/quick" || path === "/v1/auth/login") { store.set("ops_out", false); store.set("ops_role", (body && body.username) || "admin"); return [200, {ok: true}]; }
    if (path === "/v1/auth/logout") { store.set("ops_out", true); return [200, {ok: true}]; }
    // household app sign-in
    if (path === "/v1/app/otp") return [200, {ok: true, demo_code: "246810"}];
    if (path === "/v1/app/login" || path === "/v1/app/quick") { store.set("app_out", false); return [200, {ok: true}]; }
    if (path === "/v1/app/logout") { store.set("app_out", true); return [200, {ok: true}]; }
    if (path.startsWith("/v1/app/") && store.get("app_out", false) && !/^\/v1\/app\/(brand|plans)$/.test(path)) return [401, {error: "sign in"}];
    if (path.startsWith("/v1/app/live")) {
      const map = {"/v1/app/live/state": "/api/state", "/v1/app/live/usage": "/api/usage", "/v1/app/live/modes": "/api/modes", "/v1/app/live/schedules": "/api/schedules"};
      const p = map[path] || path.replace(/^\/v1\/app\/live/, "");
      return engine(method, p, query, body);
    }
    if (path === "/v1/app/speedtest") {
      await sleep(4500);
      const {f} = await engState();
      return [200, {ok: true, line_mbps: Math.round(f.estimator.down.rate_kbit / 100) / 10 / 0.9, mbps: f.estimator.down.rate_kbit / 1000,
        loaded_added_ms_p95: (f.grade && f.grade.down && f.grade.down.p95_added_ms) || 6, plan_down_mbit: 100, plan_up_mbit: 20, household_mbps: 0}];
    }
    if (path === "/v1/app/home" && method === "GET") {
      const h = clone(findResp(c, "GET", path, "").body); const {f} = await engState();
      h.gateway = {...h.gateway, online: true, last_seen: now() - 4};
      h.status = {grade: f.grade && f.grade.overall && f.grade.overall.grade, devices: (f.devices || []).length};
      return [200, h];
    }
    if (path === "/v1/app/tickets" && method === "POST") return [200, {ok: true, id: 101, note: "kept in this browser"}];
    if (path.startsWith("/v1/app/") && method !== "GET") return [200, {ok: true}];
    // operator actions, kept in this browser
    if ((m = path.match(/^\/v1\/alerts\/(\d+)\/ack$/))) { S.alerts[m[1]] = {status: "acked", ack_by: "you"}; saveCtl(c); return [200, {ok: true}]; }
    if ((m = path.match(/^\/v1\/incidents\/(\d+)\/(status|note|notify)$/))) {
      const x = S.incidents[m[1]] = S.incidents[m[1]] || {};
      if (m[2] === "status") x.status = body.status; else if (m[2] === "notify") x.notified = now();
      else (x.notes = x.notes || []).push({t: now(), by: "you", text: body.text || body.note || ""});
      saveCtl(c); return [200, {ok: true, notified: m[2] === "notify" ? 31 : undefined}];
    }
    if ((m = path.match(/^\/v1\/rollouts\/(\d+)\/(\w+)$/))) {
      const st = {pause: "paused", resume: "running", halt: "halted", abort: "halted", rollback: "rolled_back", promote: "running", advance: "running"}[m[2]] || "running";
      S.rollouts[m[1]] = {status: st}; saveCtl(c); return [200, {ok: true}];
    }
    if ((m = path.match(/^\/v1\/homes\/(\d+)\/(command|notes|ticket)$/))) {
      if (m[2] === "notes") { (S.notes[m[1]] = S.notes[m[1]] || []).push({t: now(), by: "you", text: (body && (body.text || body.note)) || ""}); }
      else if (m[2] === "ticket") S.tickets.push({id: 900 + S.tickets.length, gw: +m[1], summary: (body && body.summary) || "Ticket", status: "open", created: now()});
      else (S.commands[m[1]] = S.commands[m[1]] || []).push({id: Date.now() % 1e6, kind: (body && body.kind) || "snapshot", status: "done", requested_by: "you", created: now(), done: now() + 2, result: {ok: true, note: "simulated in this browser"}});
      saveCtl(c); return [200, {ok: true, id: Date.now() % 1e6}];
    }
    if (path === "/v1/lab/scenario") return [200, {ok: true, note: "The fleet in this showcase is a recording of the real controller; scenario control drives the live simulator in the lab."}];
    if (method !== "GET") return [200, {ok: true}];
    // reads
    if (path === "/v1/homes") {
      const {f} = await engState(), g = f.grade || {};
      const lab = {id: 1, serial: "LAB-GW-0001", online: 1, simulated: 0, last_seen: now() - 3, config_version: 1, desired_config_version: 1,
        model_version: "2026.10.01", level: "standard", sub_id: 1, account: "SN-100001", name: "Asha Verma", phone: "980•••0001",
        region: "Greater Noida", olt: "GN-OLT-01", area: "Knowledge Park II", plan: "HOME-100", down_mbit: 100,
        grade: g.overall && g.overall.grade, p95: g.down && g.down.p95_added_ms, rate_d: f.estimator.down.rate_kbit,
        ach_d: (f.devices || []).reduce((a, d) => a + (d.kbps_dn || 0), 0), devices: (f.devices || []).length, alerts: []};
      return [200, filterHomes([lab].concat(homesAll(c).filter((h) => h.id !== 1)), query)];
    }
    if ((m = path.match(/^\/v1\/homes\/(\d+)$/))) {
      let r = c.resp[`GET ${path}`];
      let h = r ? clone(r.body) : null;
      if (!h) {
        const e = homesAll(c).find((x) => x.id === +m[1]);
        if (!e) return [404, {error: "no such home"}];
        h = clone(c.resp["GET /v1/homes/2"].body);
        h.gateway = {...h.gateway, id: e.id, serial: e.serial, online: e.online, last_seen: e.last_seen};
        h.subscriber = {...h.subscriber, account: e.account, name: e.name, phone: e.phone, region: e.region, olt: e.olt, area: e.area, plan_code: e.plan, down_mbit: e.down_mbit};
        h.alerts = e.alerts || []; h.latest = {...h.latest, grade: e.grade, rate_d: e.rate_d, ach_d: e.ach_d, p95_add_d: e.p95};
      }
      if (+m[1] === 1) h = await labHome(h);
      h.notes = (h.notes || []).concat(S.notes[m[1]] || []);
      h.commands = (S.commands[m[1]] || []).concat(h.commands || []);
      return [200, h];
    }
    if (path === "/v1/homes/1/timeline") return [200, await labTimeline(+(new URLSearchParams(query).get("hours") || 2))];
    if ((m = path.match(/^\/v1\/homes\/(\d+)\/timeline$/))) {
      const r = findResp(c, "GET", path, query) || findResp(c, "GET", "/v1/homes/2/timeline", query);
      return [200, r ? r.body : []];
    }
    if (path === "/v1/alerts") {
      const r = findResp(c, "GET", path, query); const list = clone(r ? r.body : []);
      for (const a of list) if (S.alerts[a.id]) Object.assign(a, S.alerts[a.id]);
      return [200, list];
    }
    if (path === "/v1/incidents") {
      const list = clone(findResp(c, "GET", path, query).body);
      for (const i of list) { const s = S.incidents[i.id]; if (s) { if (s.status) i.status = s.status; if (s.notified) i.notified = s.notified;
        if (s.notes) i.notes = JSON.stringify(JSON.parse(i.notes || "[]").concat(s.notes)); } }
      return [200, list];
    }
    if (path === "/v1/rollouts") {
      const list = clone(findResp(c, "GET", path, query).body);
      for (const r of list) if (S.rollouts[r.id]) Object.assign(r, S.rollouts[r.id]);
      return [200, list];
    }
    if (path === "/v1/tickets") { const r = findResp(c, "GET", path, query); return [200, (r ? r.body : []).concat(S.tickets)]; }
    if (path === "/v1/kit/status" || path === "/v1/kit/phone" || path.startsWith("/v1/kit/results/")) return kitConsole(path);
    const r = findResp(c, method, path, query);
    if (r) return [r.status, r.body];
    return null;
  }
  // the lab home's telemetry: the looping recording itself, 180 points over the window the console asks for
  async function labTimeline(hours) {
    const R = await ENG(), n = R.frames.length, out = [], step = Math.max(5, Math.min(24, hours || 2) * 3600 / 180);
    for (let k = 180; k >= 0; k--) {
      const T = Math.floor(now() - step * k), f = R.frames[((T % n) + n) % n];
      const h = R.history.reduce((a, x) => Math.abs(x.t - f.t) < Math.abs(a.t - f.t) ? x : a, R.history[0]);
      const g = f.grade || {};
      out.push({t: T, grade: g.overall && g.overall.grade, add_d: h.dd, p95_add_d: g.down && g.down.p95_added_ms, add_d_max: g.down && g.down.p95_added_ms,
        add_u: h.du, rate_d: h.rd, ach_d: h.ad, ach_d_max: h.ad, plan_d: 100000, loss_d: h.ld, jit_d: h.jd, cpu: h.cpu, down: false, tin_d: h.tin_d});
    }
    return out;
  }
  // the one real home: the lab gateway whose router is the recording above
  async function labHome(h) {
    const {f} = await engState();
    h.gateway = {...h.gateway, device_id: "gw-lab-0001", hw_model: "Lab gateway (namespace testbed)", arch: "x86_64", agent_version: f.version || "1.0.0",
      engine_version: f.version || "1.0.0", model_version: "2026.10.01", config_version: 1, desired_config_version: 1, last_seen: now() - 3,
      enrolled: now() - 86400 * 3, online: 1, simulated: 0};
    const g = f.grade || {};
    h.latest = {grade: g.overall && g.overall.grade, p95_add_d: g.down && g.down.p95_added_ms, p95_add_u: g.up && g.up.p95_added_ms,
      rate_d: f.estimator.down.rate_kbit, rate_u: f.estimator.up.rate_kbit, flows: (f.flows || []).length, leases: (f.intents || []).length,
      plan: {d: 100000, u: 20000}, est: {d: f.estimator.down.state, u: f.estimator.up.state, enabled: true, blind: false},
      cpu: f.proc && f.proc.cpu_pct, dev: (f.devices || []).map((d) => ({act: d.activity, fl: d.flows, ip: d.ip, kd: d.kbps_dn, ku: d.kbps_up,
        lease: !!d.intent, name: d.name, paused: d.paused, today: d.today_bytes, type: d.type})), n: 30, level: "standard", t: now() - 3,
      versions: {agent: f.version || "1.0.0", config: 1, engine: f.version || "1.0.0", model: "2026.10.01"}};
    h.diagnosis = {verdict: g.overall && /[CDF]/.test(g.overall.grade) ? "Busy home: the line is full and IntentQoS is shaping it; no fault on the line." : "Healthy: delay under load is low.",
      where: "home", evidence: ["Live data from the lab gateway (recording)"], actions: [], localisation: null, t: now()};
    return h;
  }

  /* ------------------------------------------------------------------ home kit programs */
  const KIT = once(() => loadJSON("data/kit.json"));
  const kitT0 = {};
  async function kitConsole(path) {
    const K = await KIT();
    const results = K.reports.map((r, i) => ({id: r.id, title: r.title, by: "Test laptop", uploaded: now() - 3600 * (i + 1), summary: r.summary, verdict: r.verdict}));
    if (path === "/v1/kit/phone") return [200, {signed_in: true}];
    if (path.startsWith("/v1/kit/results/")) {
      const r = K.reports.find((x) => x.id === path.split("/").pop());
      return r ? [200, {title: r.title, uploaded_by: "Test laptop", uploaded: now() - 3600, router: r.router, scenarios: r.scenarios, note: r.note}] : [404, {error: "no such report"}];
    }
    const app = new URL("phone-app.html", BASE).href;
    return [200, {pin: "••• •••", addresses: ["192.168.8.214"], app_urls: [app], app_link_urls: [app], household: {name: "Asha Verma", phone: "9800000001"}, demo_otp: true,
      routers: [{name: "Home router", serial: "LAB-GW-0001", online: true, enrolled: true, last_seen: now() - 3, info: {firmware: "OpenWrt 25.12.6", down_mbit: 100, up_mbit: 20, version: "2.0.0"},
        engine_version: "2.0.0", console: "router-console.html", gateway_id: 1}],
      testkits: [{name: "Test laptop", last: now() - 40}], results}];
  }
  async function kit(method, path, body) {
    const K = await KIT();
    if (path === "/hb") return [200, {ok: true}];
    if (PAGE === "start" && path === "/status") {
      const t = now() - (kitT0.start || (kitT0.start = now()));
      const steps = K.console_steps.filter((s, i) => t > i * 1.1).map((s) => s);
      const ready = t > K.console_steps.length * 1.1 + 0.8;
      return [200, {steps, stage: ready ? "Ready" : K.console_steps[Math.min(steps.length, K.console_steps.length - 1)], ready, kit_url: ready ? "kit-console.html" : ""}];
    }
    if (PAGE === "router") {
      if (path === "/api/settings") return [200, {auto: true, plan_down: 100, plan_up: 20, team_pin: "", router_user: "root", router_address: ""}];
      if (path === "/api/find") { await sleep(1300); return [200, {routers: K.router.routers, consoles: K.router.consoles}]; }
      if (path === "/api/connect") { await sleep(1500); return [200, {facts: K.router.facts, payload_version: "2.0.0", ready: false, preflight: ""}]; }
      if (path === "/api/install" || path === "/api/pair") { kitT0.job = now(); return [200, {ok: true}]; }
      if (path === "/api/job") {
        const t = now() - (kitT0.job || now()), lines = K.router.job.filter((l) => l[0] <= t).map((l) => l[1]);
        const done = t >= K.router.job[K.router.job.length - 1][0] + 1;
        return [200, {lines, done, ok: done, result: done ? {...K.router.result, console: new URL("router-console.html", BASE).href} : null, paired: true, enrolled: true}];
      }
      if (path === "/api/uninstall") return [200, {ok: true, steps: ["engine stopped", "package removed", "flow offloading restored"]}];
    }
    if (PAGE === "testkit") return testkit(K, path, body);
    if (PAGE === "bridge") {
      const on = sget("bridge_on", false);
      if (path === "/api/settings") return [200, {auto: true}];
      if (path === "/api/share") { await sleep(900); sset("bridge_on", true); return [200, {ok: true}]; }
      if (path === "/api/unshare") { sset("bridge_on", false); return [200, {ok: true}]; }
      if (path === "/api/state") return [200, {internet: true, adapters: [
        {name: "usb0", desc: "phone, USB tethering (4G)", phone: true, up: true},
        {name: "eth0", desc: "USB Ethernet adapter, to the router's WAN port", wired: true, up: true, shared: on ? "private" : "", ips: on ? ["10.42.0.1"] : []}]}];
    }
    return null;
  }
  function testkit(K, path, body) {
    const R = K.run;
    if (path === "/api/settings") return [200, {auto: true, test_seconds: 30, scenario_ids: R.scenarios.map((s) => s.ID), failover: false, team_pin: ""}];
    if (path === "/api/profile") return [200, {scenarios: R.scenarios, routers: [{lan_ip: "192.168.8.1", key: "saved on this laptop", name: "Home router (OpenWrt 25.12.6)"}],
      gateways: ["192.168.8.1"], consoles: K.router.consoles, paired: true, console: {ip: "192.168.8.214"}}];
    if (path === "/api/check") return [200, {config: {nominal_down_mbit: 30, nominal_up_mbit: 30}, bypass: false}];
    if (path === "/api/pair") return [200, {console: {ip: "192.168.8.214"}, routers: [{lan_ip: "192.168.8.1", key: "saved on this laptop"}]}];
    if (path === "/api/run" || path === "/api/failover") { kitT0.run = now(); kitT0.kind = path === "/api/run" ? "run" : "failover"; kitT0.stopped = false; return [200, {ok: true}]; }
    if (path === "/api/stop") { kitT0.stopped = true; return [200, {ok: true}]; }
    if (path === "/api/moved") return [200, {ok: true}];
    if (path === "/api/open-report") {
      const rep = kitT0.kind === "failover" ? K.failover_report : K.run_report;
      if (navigator.userActivation && navigator.userActivation.isActive) window.open(rep, "_blank", "noopener");
      return [200, {ok: true}];
    }
    if (path === "/api/live") {
      if (!kitT0.run) return [200, {running: false, done: false, results: []}];
      const phases = kitT0.kind === "failover" ? K.failover.phases : R.phases;
      const t = now() - kitT0.run, total = phases[phases.length - 1].end;
      if (kitT0.stopped) return [200, {running: false, done: true, error: "stopped", results: []}];
      const ph = phases.find((p) => t < p.end) || phases[phases.length - 1];
      const done = t >= total;
      const recent = (ph.samples || []).filter((s) => s.t <= (t - ph.start) * ph.speed && s.t > (t - ph.start) * ph.speed - 12)
        .map((s) => ({t: now() - ((t - ph.start) * ph.speed - s.t) / ph.speed, rtt: s.rtt}));
      const rows = (kitT0.kind === "failover" ? [] : R.rows).filter((r, i) => done || phases.some((p) => p.row === i && p.end <= t && p.last));
      return [200, {running: !done, done, phase: done ? "Finished" : ph.name, progress: Math.min(1, t / total), down_mbps: done ? 0 : ph.down, up_mbps: done ? 0 : ph.up,
        recent, results: rows, waiting: !done && ph.waiting ? ph.waiting : "", report: done ? "IntentQoS report" : "", uploaded: done}];
    }
    return null;
  }

  /* ------------------------------------------------------------------ the fetch hook */
  async function route(method, url, body) {
    const u = new URL(url, location.href);
    if (u.origin !== location.origin && !/^127\.0\.0\.1$|^localhost$/.test(u.hostname)) return null;
    const path = u.pathname.replace(/^.*?(?=\/(api|v1|lab|hb|status)(\/|$))/, ""), query = u.search.slice(1);
    let r = null;
    if (/^\/(hb|status)$/.test(path) || (["router", "testkit", "bridge", "start"].includes(PAGE) && path.startsWith("/api/"))) r = await kit(method, path, body);
    else if (path.startsWith("/v1/")) r = await controller(method, path, query, body);
    else if (path.startsWith("/api/")) r = await engine(method, path, query, body);
    if (!r) { console.info("[IntentQoS Live] not in the showcase:", method, path); return reply({error: "not available in this showcase"}, 404); }
    if (r[0] >= 400 && r[1] && r[1].reason && !r[1].error) r[1] = {...r[1], error: r[1].reason};
    return reply(r[1], r[0]);
  }
  window.fetch = function (input, init) {
    const url = typeof input === "string" ? input : (input && input.url) || String(input);
    const method = ((init && init.method) || (input && input.method) || "GET").toUpperCase();
    if (/^(https?:)?\/\//.test(url) && !url.startsWith(location.origin) && !/\/\/(127\.0\.0\.1|localhost)[:/]/.test(url)) return realFetch(input, init);
    if (!/(^|\/)(api|v1|lab|hb|status)(\/|$|\?)/.test(url.replace(/^https?:\/\/[^/]+/, "")) || /\.(json|html|js|css|png|woff2?)(\?|$)/.test(url)) return realFetch(input, init);
    let body = null;
    try { body = init && init.body ? JSON.parse(init.body) : null; } catch (e) { body = null; }
    return route(method, url, body);
  };
  try { if (navigator.serviceWorker) Object.defineProperty(navigator.serviceWorker, "register", {value: () => Promise.resolve({}), configurable: true}); } catch (e) { /* no service workers */ }
  window.IQ_PARSE = nlParse;
  window.IQ_LIVE = {reset() { try { Object.keys(localStorage).filter((k) => k.startsWith(KEY)).forEach((k) => localStorage.removeItem(k)); } catch (e) {} location.reload(); }, engState};

  /* ------------------------------------------------------------------ the way back to the tour */
  if (!CFG.noChrome && window.top === window) {
    document.addEventListener("DOMContentLoaded", () => {
      const a = document.createElement("a");
      a.href = "index.html" + (CFG.tour ? "#" + CFG.tour : "");
      a.className = "iqlive-back";
      a.innerHTML = "<b>IntentQoS Live</b><span>simulated in your browser · back to the tour</span>";
      const st = document.createElement("style");
      st.textContent = ".iqlive-back{position:fixed;z-index:2147483000;left:max(10px,env(safe-area-inset-left));bottom:max(10px,env(safe-area-inset-bottom));display:flex;flex-direction:column;gap:1px;" +
        "padding:7px 12px;border-radius:10px;background:#1b2140;color:#fff;font:12px/1.25 system-ui,sans-serif;text-decoration:none;box-shadow:0 4px 18px rgba(0,0,0,.28);opacity:.92;max-width:210px}" +
        ".iqlive-back b{font-size:12.5px;color:#f6b73c}.iqlive-back span{opacity:.85}.iqlive-back:hover{opacity:1}@media print{.iqlive-back{display:none}}" +
        "@media (max-width:700px){.iqlive-back{bottom:calc(74px + env(safe-area-inset-bottom));padding:5px 10px;border-radius:8px}.iqlive-back span{display:none}}";
      document.head.appendChild(st); document.body.appendChild(a);
    });
  }
})();
