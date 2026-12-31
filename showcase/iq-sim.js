/* IntentQoS Live: the in-browser stand-in for the router, the controller and the kit programs.

   Every UI in this showcase is the real page from the repository. This script is loaded before the page's
   own code and answers the page's API calls in place of the servers:

   - the router engine: a real 150-second recording of IntentQoS on the namespace testbed
     (results/replay.json), played on the wall clock so every open page shows the same second;
     boosts, pauses, schedules and plain-language requests are applied on top, in this browser only;
   - the day behind it (why it was slow, health, Wi-Fi): an example day, computed by the real engine from
     pretended traffic (scripts/ui_preview.py), because 150 seconds hold no day to look back on;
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
  const script = (name) => new Promise((ok, no) => { const s = document.createElement("script"); s.src = BASE + name; s.onload = ok; s.onerror = () => no(new Error(name)); document.head.appendChild(s); });
  // frames after the first hold only what changed since the one before
  function unpack(R) { if (R.packed) { for (let i = 1; i < R.frames.length; i++) R.frames[i] = {...R.frames[i - 1], ...R.frames[i]}; R.packed = 0; } return R; }
  const ENG = once(async () => { if (!window.IQ_REC) await script("data/engine.js"); return unpack(window.IQ_REC); });
  const ME = "192.168.50.10";                                      // the page runs on the laptop of this home
  const frameIndex = (n) => Math.floor(now()) % n;
  const isPaused = (ip) => { const p = sget("paused", {})[ip]; return !!p && (!p.until || p.until > now()); };
  const covers = (target, d) => target === d.ip || target === "person:" + d.person;
  const mine = () => sget("leases", []).filter((x) => x.expires > now());
  const sum = (a) => a.reduce((x, y) => x + y, 0);
  /* what was done in this browser (boosts, pauses, names, schedules), on top of a recorded second whose times read as now */
  function overlay(f) {
    const t = now(), ended = sget("ended", []), names = sget("names", {});
    f.intents = (f.intents || []).filter((x) => !ended.includes(x.id)).concat(mine().map((x) => ({...x, remaining_s: x.expires - t})));
    for (const d of f.devices || []) {
      for (const k of ["name", "type", "person"]) if (names[d.ip] && names[d.ip][k] != null) d[k] = names[d.ip][k];
      const l = f.intents.find((x) => x.status === "active" && covers(x.target, d));
      d.intent = l ? l.id : null;
      if (isPaused(d.ip)) Object.assign(d, {paused: true, paused_until: sget("paused", {})[d.ip].until || null, kbps_dn: 0, kbps_up: 0, activity: "Paused"});
    }
    if (f.experience) f.experience = {...f.experience, apps: (f.experience.apps || []).filter((a) => !isPaused(a.ip))};
    f.flows = (f.flows || []).filter((x) => !isPaused(x.device_key || x.lan_ip));
    f.schedules = (f.schedules || []).concat(sget("schedules", []));
    f.paused = sget("hold", f.paused);
    f.offers = (f.offers || []).filter((o) => !sget("offers_closed", []).includes(o.id) && !(f.devices || []).some((d) => d.ip === o.ip && d.intent));
    if (f.budget) {
      const used = {...(f.budget.used_min || {})};
      for (const x of sget("leases", [])) if (x.created > t - 86400 && !x.target.startsWith("all:")) used[x.requester] = (used[x.requester] || 0) + x.duration_s / 60;
      f.budget = {...f.budget, used_min: used};
    }
    return f;
  }
  async function engState() {
    const R = await ENG(), i = frameIndex(R.frames.length), f0 = R.frames[i], d = now() - f0.t, f = shift(f0, d);
    f.replay = {index: i, of: R.frames.length, mark: markAt(R, i)};
    return {R, i, d, f: overlay(f)};
  }
  function markAt(R, i) { let m = ""; for (const x of R.marks || []) if (x.i <= i) m = x.what; return m; }
  function usage(devs) {                                            // a made-up month in the proportions of such a home
    const out = {days: {}, devices: {}, total: {up_bytes: 0, down_bytes: 0}}, t = new Date();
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
  const owners = (f) => { const o = {}; for (const d of f.devices || []) if (d.person) (o[d.person] = o[d.person] || []).push(d); return o; };
  const devNames = (f) => { const m = {}; for (const d of f.devices || []) m[d.ip] = d.name || d.ip; return m; };
  function admit(f, body, dry) {
    const t = now(), raw = String(body.target || ""), all = raw.startsWith("all:"), who = raw.startsWith("person:") ? raw.slice(7) : null;
    const dev = (f.devices || []).find((d) => d.ip === raw || (d.name || "").toLowerCase() === raw.toLowerCase()), target = dev ? dev.ip : raw;
    if (!dev && !all && !(who && owners(f)[who])) return [409, {ok: false, reason: "target (device IP) is required"}];
    const goal = body.goal || "low_latency";
    if (!["low_latency", "throughput"].includes(goal)) return [409, {ok: false, reason: "goal must be one of ('low_latency', 'throughput')"}];
    const midnight = new Date(); midnight.setHours(24, 0, 0, 0);
    const dur = body.until === "tonight" ? midnight.getTime() / 1000 - t : +body.duration_s || 3600;
    if (dur > 28800 && body.until !== "tonight") return [409, {ok: false, reason: `duration ${Math.round(dur)}s exceeds the maximum lease of 28800s`}];
    const requester = body.requester || "household", used = ((f.budget || {}).used_min || {})[requester] || 0, daily = (f.budget && f.budget.daily_min) || 480;
    if (!all && used + dur / 60 > daily) return [409, {ok: false, reason: `daily boost budget exceeded for '${requester}' (${Math.round(used)} of ${daily} min used today)`}];
    const capD = f.estimator.down.rate_kbit, capU = f.estimator.up.rate_kbit, n = who ? owners(f)[who].length : 1;
    const wantD = +body.demand_down_kbit || (goal === "throughput" ? 16000 : 3000) * n, wantU = +body.demand_up_kbit || (goal === "throughput" ? 4000 : 2000) * n;
    const held = (f.intents || []).filter((x) => x.status === "active" && !(all && x.target.startsWith("all:")));
    const room = [0.6 * capD - sum(held.map((x) => x.granted_down_kbit || 0)), 0.6 * capU - sum(held.map((x) => x.granted_up_kbit || 0))];
    if (room[0] < 500 || room[1] < 200) return [409, {ok: false, reason: `not enough boost capacity in this window: leases may use at most 60 % of the line (${Math.round(capD / 1000)}/${Math.round(capU / 1000)} Mbit/s now)`}];
    const cand = {id: Math.random().toString(16).slice(2, 12), requester, target, goal, priority: +body.priority || 2,
      latency_ms: goal === "low_latency" ? 100 : null, demand_down_kbit: wantD, demand_up_kbit: wantU, start: t, expires: t + dur, created: t,
      status: "active", label: String(body.label || (goal === "low_latency" ? "Boost" : "Faster download")).slice(0, 80),
      granted_down_kbit: Math.min(wantD, room[0]), granted_up_kbit: Math.min(wantU, room[1]), assurance: "satisfied",
      assurance_detail: "applied in this browser on top of the recording", history: [[t, "satisfied"]], duration_s: dur, remaining_s: dur};
    const impact = (f.devices || []).filter((d) => !covers(target, d) && !all && d.kbps_dn > 1000).map((d) => ({device: d.name || d.ip, ip: d.ip, kbps_dn: d.kbps_dn, class: Object.keys(d.labels || {})[0] || ""}));
    if (dry || body.dry_run) return [200, {ok: true, dry_run: true, preview: {candidate: cand}, impact}];
    sset("leases", mine().filter((x) => !(all && x.target.startsWith("all:"))).concat([cand]));
    return [200, {ok: true, intent: cand, preview: {candidate: cand}, impact}];
  }

  /* ---- the question box: intentqos/questions.py and nlintent.py, with their own word lists (data/engine.js: words) */
  const RX = {};
  const rx = (R, k) => RX[k] || (RX[k] = new RegExp(R.words[k]));
  const esc1 = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  function flat(text) {
    let t = String(text).toLowerCase().replace(/[\u0966-\u096f]/g, (c) => String(c.charCodeAt(0) - 0x966)).replace(/['’‘`´]/g, "");
    t = t.replace(/[^\p{L}\p{N}\u0900-\u0963\u0970-\u097F:.]+/gu, " ").replace(/(?<!\d)[:.]|[:.](?!\d)/g, " ");
    return t.replace(/\s+/g, " ").trim();
  }
  function normalise(R, text) {
    let t = ` ${flat(text)} `;
    for (const [w, n] of Object.entries(R.words.NUMBERS)) t = t.replace(new RegExp(`(?<=\\s)${w}(?=\\s*(घंट|मिनट|ghant|hour|hr|min))`, "g"), n);
    for (const [hi, en] of Object.entries(R.words.HINDI_SCRIPT)) t = t.split(hi).join(` ${en} `);
    for (const [hi, en] of Object.entries(R.words.HINDI)) t = t.replace(new RegExp(`\\b${hi}\\b`, "g"), en);
    return t.replace(/\s+/g, " ").trim();
  }
  function long(s) { const m = Math.round(s / 60), h = Math.floor(m / 60); return [[h, "hour"], [m % 60, "minute"]].filter((x) => x[0]).map(([n, w]) => `${n} ${w}${n === 1 ? "" : "s"}`).join(" ") || "0 minutes"; }
  function duration(t) {
    let s = 0, m = t.match(/(\d+(?:\.\d+)?)\s*(h|hr|hrs|hour|hours)\b( and a half)?/);
    if (m) s = (parseFloat(m[1]) + (m[3] ? 0.5 : 0)) * 3600;
    m = t.match(/(\d+)\s*(m|min|mins|minute|minutes)\b/);
    if (m) s += parseFloat(m[1]) * 60;
    if (s) return [s, "for " + long(s)];
    if (/\bhalf (an )?hour\b/.test(t)) return [1800, "for 30 minutes"];
    if (/\bhour and a half\b/.test(t)) return [5400, "for " + long(5400)];
    if (/\bhour\b/.test(t)) return [3600, "for 1 hour"];
    m = t.match(/\b(?:until|till|upto|up to|by)\s+(\d{1,2})(?::(\d{2}))?\s*(am|pm)?\b/) || t.match(/\b(\d{1,2})(?::(\d{2}))?\s*(am|pm)?\s+until\b/);
    const at = (h, mi) => { const d = new Date(); d.setHours(h, mi, 0, 0); return d.getTime() / 1000; }, two = (n) => String(n).padStart(2, "0");
    if (m) {
      let h = +m[1]; const mi = +(m[2] || 0), ap = m[3];
      if (ap === "pm" && h < 12) h += 12;
      if (ap === "am" && h === 12) h = 0;
      if (!ap && h < 8) h += 12;
      let end = at(h, mi); if (end <= now()) end += 86400;
      return [end - now(), `until ${two(h)}:${two(mi)}`];
    }
    if (t.includes("tonight")) return [at(23, 0) > now() ? at(23, 0) - now() : 3600, "until 23:00"];
    return [null, ""];
  }
  function whose(R, text, t, f, me) {
    const devs = f.devices || [], own = owners(f), ft = ` ${flat(text)} `, both = `${ft} ${normalise(R, text)} `;
    for (const d of [...devs].sort((a, b) => (b.name || "").length - (a.name || "").length)) { const n = flat(d.name || ""); if (n && both.includes(` ${n} `)) return [d.ip, d.name]; }
    const who = Object.keys(own).find((p) => new RegExp(`\\s${esc1(flat(p))}s?\\s`).test(ft));
    for (const w of Object.values(R.words.WORDS)) {
      if (!new RegExp(`\\b(${w})\\b`).test(both)) continue;
      const hit = devs.filter((d) => new RegExp(`\\b(${w})\\b`).test(flat(d.name || "")));
      const his = who ? hit.filter((d) => d.person === who) : hit;
      if (his.length === 1) return [his[0].ip, his[0].name];
      if (hit.length > 1 && !who) return [null, "", w, hit.map((d) => d.name).sort()];
      break;
    }
    if (who) return ["person:" + who, `${who}'s devices`];
    if (me && new RegExp(me).test(t)) return [ME, devNames(f)[ME] || "this device"];
    return [null, ""];
  }
  function nlParse(R, text, f) {
    if (!text || text.length > 300) return {ok: false, reason: "say what to boost, e.g. 'keep my call smooth for 45 minutes'"};
    const t = normalise(R, text), W = R.words, whole = W.WHOLE.find(([, p]) => new RegExp(p).test(t));
    const goal = !whole && new RegExp(W.THROUGHPUT_WORDS).test(t) ? "throughput" : "low_latency";
    let target, what, extra = {};
    if (whole) { target = whole[0]; what = `${W.WHOLE_NAME[whole[0]]} first in the whole home`; }
    else {
      if (goal === "low_latency" && !new RegExp(W.REALTIME_WORDS + W.WISH).test(t)) return {ok: false, reason: "I could not tell what to boost; try 'boost my video call for an hour'"};
      const [ip, name] = whose(R, text, t, f, "\\b(my|this|me)\\b");
      if (!ip) return {ok: false, reason: "which device? name it, e.g. 'on the work laptop'"};
      const kind = new RegExp(W.FILM_WORDS).test(t) ? "film" : /upload|backup/.test(t) ? "upload" : null;
      if (goal === "throughput" && kind) extra = {demand_down_kbit: W.DEMAND[kind][0], demand_up_kbit: W.DEMAND[kind][1]};
      target = ip; what = goal === "low_latency" ? `Boost ${name}` : `More speed for ${name}`;
    }
    let [dur, dtxt] = duration(t);
    if (dur === null) { dur = 3600; dtxt = "for 1 hour"; }
    const req = {target, goal, ...extra, duration_s: Math.round(Math.min(dur, 8 * 3600)), priority: 2, label: text.trim().slice(0, 80), requester: "household"};
    if (/\btonight\b|\btoday\b/.test(t)) { req.until = "tonight"; dtxt = "until midnight"; }
    if (dur < 60) return {ok: false, reason: "duration must be between 1 minute and 8 hours"};
    return {ok: true, request: req, understood: `${what} ${dtxt}`};
  }
  // clock times in an answer that was computed on another day, moved so that they lie as long ago as they did then
  function reclock(R, text) {
    const then = R.example_clock, n = new Date(), nowMin = n.getHours() * 60 + n.getMinutes();
    const move = (hm) => { const [h, m] = hm.split(":").map(Number), ago = (then - h * 60 - m + 2880) % 1440, x = nowMin - ago; return [`${String(Math.floor(((x + 1440) % 1440) / 60)).padStart(2, "0")}:${String((x + 1440) % 60).padStart(2, "0")}`, x < 0]; };
    return String(text).replace(/between (\d\d:\d\d) and (\d\d:\d\d)( yesterday)?/g, (_m, a, b) => `between ${move(a)[0]} and ${move(b)[0]}${move(a)[1] ? " yesterday" : ""}`)
      .replace(/(कल )?(\d\d:\d\d) से (\d\d:\d\d)/g, (_m, _k, a, b) => `${move(a)[1] ? "कल " : ""}${move(a)[0]} से ${move(b)[0]}`)
      .replace(/^At (\d\d:\d\d)/, (_m, a) => "At " + move(a)[0]).replace(/^(\d\d:\d\d) बजे/, (_m, a) => move(a)[0] + " बजे");
  }
  const DOES = {bulk: ["download", "डाउनलोड"], streaming: ["film", "फ़िल्म"], video: ["video call", "वीडियो कॉल"], voip: ["call", "कॉल"], gaming: ["game", "गेम"]};
  function ask(R, i, f, text) {
    const t = ` ${flat(text)} `, hi = rx(R, "HI").test(t), L = hi ? 1 : 0, W = R.words, dev = (x) => devNames(f)[x] || x;
    const out = {lang: hi ? "hi" : "en", kind: "unknown", text: "", facts: [], action: null};
    const canned = (...qs) => { const x = (R.asked || []).find((y) => qs.includes(y.q)); return x ? {...out, ...x.a, lang: out.lang, text: reclock(R, x.a.text), facts: (x.a.facts || []).map((y) => reclock(R, y))} : out; };
    const why = rx(R, "WHY").test(t), asks = why && /\bwhy\b|kyu|kyo|क्यों|^\s*(is|are|was|did|does|what)\b/.test(t);
    const hiLong = (s, tonight) => tonight ? "आज रात तक" : s % 1800 === 0 && s >= 3600 ? `${s / 3600} घंटे के लिए` : `${Math.round(s / 60)} मिनट के लिए`;
    const off = rx(R, "PAUSE").test(t), on = rx(R, "RESUME").test(t);
    if (!asks && (off || on)) {
      const nt = normalise(R, text), [target, name] = whose(R, text, nt, f, "\\bthis (device|phone|laptop|tv|tablet|computer)\\b");
      if (target) {
        const act = on ? "resume" : "pause", path = target.startsWith("person:") ? `/api/people/${encodeURIComponent(target.slice(7))}/${act}` : `/api/devices/${target}/${act}`;
        const [s, words] = on ? [0, ""] : duration(nt), minutes = on ? null : Math.round((s || 3600) / 60);
        return {...out, kind: act, action: {do: act, target, minutes, path, body: on ? {} : {minutes}},
          text: on ? [`Turn the internet back on for ${name}?`, `${name} का इंटरनेट फिर चालू करें?`][L] : [`Pause ${name} ${words || "for 1 hour"}?`, `${name} का इंटरनेट ${hiLong(minutes * 60)} रोकें?`][L]};
      }
    }
    const what = (W.WHAT.find(([, p]) => new RegExp(p).test(t)) || [])[0];
    if (rx(R, "WILL").test(t) && what && !why) {
      const ip = whose(R, text, normalise(R, text), f, "\\b(my|this)\\b")[0], ans = ready(R, i, /^\d/.test(ip || "") ? ip : null).answers.find((a) => a.key === what);
      const head = {yes: ["Yes, that will work.", "हाँ, चलेगा।"], boost: ["Yes, with a boost.", "हाँ, बूस्ट के साथ।"], reduced: ["Yes, in a lower quality.", "हाँ, पर क्वालिटी थोड़ी कम रहेगी।"], no: ["Not right now.", "अभी नहीं।"]}[ans.answer][L];
      const because = L ? ans.why_hi || "" : ans.why;
      return {...out, kind: "ready", ready: ans, facts: L ? ans.fix_hi || [] : ans.fix, text: head + (because ? ` ${because[0].toUpperCase()}${because.slice(1)}${L ? "।" : "."}` : "")};
    }
    if (why) {
      const label = (W.LABEL.find(([, p]) => new RegExp(p).test(t)) || [])[0];
      if (!label && rx(R, "DOWN").test(t)) return canned(["why did the internet go down?", "इंटरनेट क्यों बंद हुआ था?"][L]);
      return label === "video" ? canned(["Why was my call bad?", "मेरी कॉल खराब क्यों थी?"][L]) : canned(["Why was it slow?", "नेट धीमा क्यों था?"][L]);
    }
    if (rx(R, "OKAY").test(t)) return canned(["Is my router all right?", "क्या मेरा राउटर ठीक है?"][L]);
    if (rx(R, "WHO").test(t)) {
      if (rx(R, "DATA").test(t) && !/right now|\bnow\b|अभी|abhi/.test(t)) {
        const us = [...f.devices].sort((a, b) => b.today_bytes - a.today_bytes).filter((d) => d.today_bytes > 2e6), gb = (b) => b >= 1e8 ? `${(b / 1e9).toFixed(1)} GB` : `${(b / 1e6).toFixed(0)} MB`;
        return {...out, kind: "who", text: [`Today so far: ${gb(sum(us.map((d) => d.today_bytes)))}. `, `आज अब तक: ${gb(sum(us.map((d) => d.today_bytes)))}। `][L] + us.slice(0, 4).map((d) => `${d.name} (${gb(d.today_bytes)})`).join(", ") + "."};
      }
      const only = rx(R, "LOADS").test(t), us = f.devices.map((d) => ({d, k: (d.kbps_dn || 0) + (d.kbps_up || 0), lb: ["video", "voip", "gaming", "streaming", "bulk", "web"].find((x) => (d.labels || {})[x])}))
        .filter((x) => x.k > 300 && (!only || (x.d.labels || {}).bulk)).sort((a, b) => b.k - a.k).slice(0, 4);
      if (!us.length) return {...out, kind: "who", text: only ? ["Nobody is downloading right now.", "अभी कोई डाउनलोड नहीं कर रहा।"][L] : ["Nobody is using much right now.", "अभी कोई ज़्यादा इस्तेमाल नहीं कर रहा।"][L]};
      return {...out, kind: "who", text: (only ? ["Downloading right now: ", "अभी डाउनलोड कर रहे हैं: "] : ["Using the line right now: ", "अभी लाइन इस्तेमाल कर रहे हैं: "])[L]
        + us.map((x) => `${x.d.name} (${Math.round(x.k / 1000)} Mbit/s${DOES[x.lb] && !only ? ", " + DOES[x.lb][L] : ""})`).join(", ") + "."};
    }
    if (rx(R, "FAST").test(t)) {
      const e = f.estimator, line = e.down.line_kbit, d = Math.round((line || e.down.rate_kbit) / 1000), u = Math.round((e.up.line_kbit || e.up.rate_kbit) / 1000);
      return {...out, kind: "speed", text: [`Your line carries ${line ? "about" : "at least"} ${d} Mbit/s down and ${u} up; the plan is 100 and 20.`, `आपकी लाइन ${line ? "लगभग" : "कम से कम"} ${d} Mbit/s डाउनलोड और ${u} Mbit/s अपलोड देती है; प्लान 100 और 20 का है।`][L]};
    }
    const r = nlParse(R, text, f);
    if (r.ok) {
      const q = r.request, to = W.KIND_HI[q.target] || (q.target.startsWith("person:") ? `${q.target.slice(7)} के सभी डिवाइस` : dev(q.target));
      return {...out, kind: "boost", action: {do: "boost", request: q, path: "/api/intents", body: q}, text: L ? `${to} को ${hiLong(q.duration_s, !!q.until)} प्राथमिकता दें?` : r.understood + "?"};
    }
    const some = (f.devices || []).filter((d) => d.ip !== ME && d.name).map((d) => [/\b(tvs?|console)\b/.test(flat(d.name)) ? 0 : 1, d.name]).sort((a, b) => a[0] - b[0] || (a[1] < b[1] ? -1 : 1)).slice(0, 3).map((x) => x[1]);
    if (off || on || /boost|priorit|smooth/.test(t)) {
      const [, , word, which] = whose(R, text, normalise(R, text), f, "");
      if (which) return {...out, text: ["Which one: ", "कौन सा: "][L] + which.join(", ") + "?", examples: which.slice(0, 4).map((n) => text.replace(new RegExp(`\\b(the |my )?(${word})\\b`, "i"), n))};
      const q = off || on ? ["Pause {} for an hour", "{} को 1 घंटे के लिए बंद करो"][L] : ["Boost {} for an hour", "{} को 1 घंटे के लिए बूस्ट करो"][L];
      return {...out, text: ["Which device, or whose? Say its name, for example:", "कौन सा डिवाइस, या किसका? उसका नाम लिखें, जैसे:"][L], examples: some.map((n) => q.replace("{}", n))};
    }
    return {...out, text: ["I did not understand that. You can ask, for example:", "मैं यह नहीं समझा। आप पूछ सकते हैं:"][L], examples: W.EXAMPLES[out.lang].map((x) => x.replace("{dev}", some[0] || "the TV"))};
  }
  function ready(R, i, ip) {
    const rec = (R.extra || {})[ip ? `/api/ready?device=${ip}` : "/api/ready"] || [], x = rec.filter((y) => y.i <= i).pop() || rec[0];
    return x ? {...x.data, me: ME} : {me: ME, answers: []};
  }

  /* ---- the router's API */
  const example = (R, path) => { const x = (R.extra || {})[path]; return x ? shift(x, now() - R.example_t) : null; };
  function change(who, minutes) { const p = sget("paused", {}); for (const ip of who) { if (minutes === undefined) delete p[ip]; else p[ip] = {until: minutes ? now() + minutes * 60 : null}; } sset("paused", p); }
  function engineAt(R, i, f, method, path, query, body) {
    const q = new URLSearchParams(query), b = body || {};
    let m;
    if (method === "GET") {
      if (path === "/api/state") return [200, f];
      if (path === "/api/history") {
        const ft = R.frames[i].t, d = now() - ft, since = +(q.get("since") || 0);
        return [200, R.history.filter((h) => h.t <= ft && h.t > ft - 600).map((h) => shift(h, d)).filter((h) => h.t > since)];
      }
      if (path === "/api/modes") return [200, R.modes];
      if (path === "/api/schedules") return [200, f.schedules];
      if (path === "/api/usage") return [200, usage(f.devices || [])];
      if (path === "/api/system") return [200, {...R.system, proc: f.proc}];
      if (path === "/api/model") return [200, R.model];
      if (path === "/api/inspect") return [200, R.inspect];
      if (path === "/api/setup-check") return [200, R.setup];
      if (path === "/api/devices") return [200, {types: ["laptop", "phone", "tv", "console", "desktop", "tablet", "speaker", "camera", "nas", "other"], devices: {}}];
      if (path === "/api/offers") return [200, f.offers || []];
      if (path === "/api/ready") return [200, ready(R, i, q.get("device"))];
      if (path === "/api/insights") return [200, example(R, `/api/insights?hours=24${q.get("device") ? "&device=" + q.get("device") : ""}`)];
      if (path === "/api/health") return [200, example(R, path)];
      if (path === "/api/guard") { const g = example(R, path), on = sget("guard", g.enabled); return [200, {...g, enabled: on, networks: on ? 1702 : 0, updated: on ? now() - 7200 : 0}]; }
      if (path === "/api/wifi") {
        const w = example(R, path), trial = sget("wifi_trial", null), name = trial ? trial.ssid : sget("wifi_name", null);
        if (name) { for (const n of w.networks) n.ssid = name; for (const r of w.radios) r.ssid = name; }
        return [200, {...w, control: sget("wifi_control", w.control), turns: sget("wifi_turns", w.turns), waiting_for_confirmation: !!trial}];
      }
      if (path === "/api/people") return [200, {away: false, people: Object.entries(owners(f)).sort((x, y) => (x[0] < y[0] ? -1 : 1)).map(([name, ds]) => ({name,
        devices: ds.map(({ip, name: n, type}) => ({ip, name: n, type})), paused: ds.every((d) => d.paused), today_bytes: sum(ds.map((d) => d.today_bytes || 0)),
        boost: (f.intents.find((x) => x.target === "person:" + name) || {}).id || null}))}];
      return null;
    }
    if (method === "POST" && path === "/api/intents") return admit(f, b, /dry_run=(1|true)/.test(query));
    if (method === "POST" && path === "/api/ask") return [200, ask(R, i, f, String(b.text || "").slice(0, 300))];
    if (method === "POST" && path === "/api/intents/parse") {
      const r = nlParse(R, String(b.text || ""), f);
      if (!r.ok) return [400, r];
      if (!b.confirm) { const [, p] = admit(f, r.request, true); r.preview = p.preview || p; return [200, r]; }
      const [st, res] = admit(f, {...r.request, requester: b.requester || "household"}, false);
      return [st, {...res, understood: r.understood}];
    }
    if (method === "DELETE" && (m = path.match(/^\/api\/intents\/([\w-]+)$/))) {
      sset("leases", mine().filter((x) => x.id !== m[1])); sset("ended", sget("ended", []).concat([m[1]]).slice(-50));
      return [200, {ok: true}];
    }
    if (method === "POST" && (m = path.match(/^\/api\/intents\/([\w-]+)\/extend$/))) {
      const x = f.intents.find((y) => y.id === m[1]); if (!x) return [409, {ok: false, reason: "this boost has ended"}];
      const more = (+b.minutes || 30) * 60, longer = {...x, id: x.id + (x.id.endsWith("x") ? "" : "x"), expires: x.expires + more, duration_s: (x.duration_s || 3600) + more, created: x.created || now()};
      sset("ended", sget("ended", []).concat([x.id === longer.id ? "" : x.id]).slice(-50)); sset("leases", mine().filter((y) => y.id !== x.id && y.id !== longer.id).concat([longer]));
      return [200, {ok: true, intent: longer}];
    }
    if ((m = path.match(/^\/api\/people\/([^/]+)\/(pause|resume)$/))) {
      const who = decodeURIComponent(m[1]), ips = (owners(f)[who] || []).map((d) => d.ip);
      if (!ips.length) return [404, {error: `no device belongs to ${who} yet`}];
      if (m[2] === "pause") change(ips, +b.minutes || 0); else change(ips);
      return [200, {ok: true, person: who, devices: ips}];
    }
    if ((m = path.match(/^\/api\/devices\/([\d.:a-f]+)\/(pause|resume)$/))) {
      if (m[2] === "pause") change([m[1]], +b.minutes || (b.duration_s ? b.duration_s / 60 : 0)); else change([m[1]]);
      return [200, {ok: true, ip: m[1]}];
    }
    if ((m = path.match(/^\/api\/devices\/([\d.:a-f]+)$/))) { const n = sget("names", {}); n[m[1]] = {...(n[m[1]] || {}), ...b}; sset("names", n); return [200, n[m[1]]]; }
    if ((m = path.match(/^\/api\/modes\/([\w-]+)\/activate$/))) {
      const mode = R.modes.find((x) => x.id === m[1]);
      if (!mode) return [404, {error: "no such mode"}];
      return admit(f, {target: mode.target || b.target, goal: mode.goal, duration_s: b.duration_s || mode.duration_s, priority: mode.priority, until: b.until,
        demand_down_kbit: mode.demand_down_kbit, demand_up_kbit: mode.demand_up_kbit, label: mode.name, requester: "household"}, !!b.dry_run);
    }
    if (path === "/api/schedules" && method === "POST") { const s = {id: Math.random().toString(16).slice(2, 10), enabled: true, ...b}; sset("schedules", sget("schedules", []).concat([s])); return [200, s]; }
    if ((m = path.match(/^\/api\/schedules\/([\w-]+)$/)) && method === "DELETE") { sset("schedules", sget("schedules", []).filter((s) => s.id !== m[1])); return [200, {ok: true}]; }
    if ((m = path.match(/^\/api\/offers\/([\w-]+)\/(accept|dismiss)$/))) {
      const o = (f.offers || []).find((x) => x.id === m[1]);
      sset("offers_closed", sget("offers_closed", []).concat([m[1]]).slice(-50));
      return m[2] === "accept" && o ? admit(f, {...o.suggest, target: o.ip, duration_s: b.minutes ? b.minutes * 60 : (o.suggest || {}).duration_s}, false) : [200, {ok: true}];
    }
    if (path === "/api/guard") { sset("guard", !!b.enabled); return engineAt(R, i, f, "GET", path, "", null); }
    if (path === "/api/wifi") { for (const k of ["control", "turns"]) if (k in b) sset("wifi_" + k, !!b[k]); return [200, {ok: true}]; }
    if (path === "/api/wifi/settings") {
      if (!b.ssid && !b.password) return [400, {error: "nothing to change"}];
      if (b.password && b.password.length < 8) return [400, {error: "a Wi-Fi password has 8 to 63 plain characters"}];
      sset("wifi_trial", {ssid: b.ssid || sget("wifi_name", null)}); return [200, {ok: true, confirm_within_s: 180}];      // (the password is not kept anywhere)
    }
    if (path === "/api/wifi/confirm" || path === "/api/wifi/undo") {
      const w = sget("wifi_trial", null); if (w && path.endsWith("confirm")) sset("wifi_name", w.ssid);
      sset("wifi_trial", null); return [200, {ok: !!w}];
    }
    if (path === "/api/automation") { sset("hold", !!b.paused); return [200, {paused: !!b.paused}]; }
    if (["/api/safe", "/api/rollback", "/api/classifier/mode", "/api/flows/label"].includes(path)) return [200, {ok: true, mode: b.mode, note: "applied in this browser only: the recording itself does not change"}];
    return null;
  }
  async function engine(method, path, query, body) { const {R, i, f} = await engState(); return engineAt(R, i, f, method, path, query, body); }
  /* for the router's own page, which plays the recording itself (with its scrubber): the same answers and the same changes, in the
     recording's own time */
  function recorded(R, i) { unpack(R); const d = now() - R.frames[i].t; return shift(overlay(shift(R.frames[i], d)), -d); }
  function answer(R, i, method, path, body) {
    unpack(R);
    const [p, query] = path.split("?"), d = now() - R.frames[i].t, r = engineAt(R, i, overlay(shift(R.frames[i], d)), method, p, query || "", body);
    return r && {status: r[0], data: ["/api/schedules", "/api/state"].includes(p) ? shift(r[1], -d) : r[1]};
  }

  /* ------------------------------------------------------------------ controller (recording) */
  const CTL = once(() => loadJSON("data/controller.json").then((rec) => {
    const d = now() - rec.recorded_at;
    const resp = {};
    for (const [k, v] of Object.entries(rec.responses)) resp[k] = {...v, body: v.body === undefined ? undefined : shift(v.body, d)};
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
      const p = map[path] || path.replace(/^\/v1\/app\/live(\/api)?/, "/api");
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
    if (path === "/v1/rollouts" && method === "POST") {
      const r = {id: Date.now() % 1e6 + 100, kind: body.kind, target: body.target, name: body.name, stages: body.stages, stage: 0, status: "running", guardrails: clone(findResp(c, "GET", path, "").body[0].guardrails),
        created_by: "you", created: now(), stage_started: now(), decisions: [], previous: null, members: [], eval: null};
      S.started = [r].concat(S.started || []); saveCtl(c); return [200, {ok: true, id: r.id}];
    }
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
      const list = clone(S.started || []).concat(clone(findResp(c, "GET", path, query).body));
      for (const r of list) if (S.rollouts[r.id]) Object.assign(r, S.rollouts[r.id]);
      return [200, list];
    }
    if (path === "/v1/tickets") { const r = findResp(c, "GET", path, query); return [200, (r ? r.body : []).concat(S.tickets)]; }
    if (path === "/v1/kit/status" || path === "/v1/kit/phone" || path.startsWith("/v1/kit/results/")) return kitConsole(path);
    if ((m = path.match(/^\/v1\/rollouts\/(\d+)\/impact$/)) && !c.resp[`GET ${path}`]) return [200, {verdict: "too early", why: "This was started a moment ago: a week before and after it are needed to compare.", measures: {}, homes: 0}];
    const r = findResp(c, method, path, query);
    if (r) return [r.status, r.body === undefined ? r.text : r.body];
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
    h.events = [...(f.events || [])].reverse().slice(0, 30).map(({t, kind, level, msg}) => ({t, kind, level, msg}));
    h.latest = {...h.latest, grade: g.overall && g.overall.grade, p95_add_d: g.down && g.down.p95_added_ms, p95_add_u: g.up && g.up.p95_added_ms,
      rate_d: f.estimator.down.rate_kbit, rate_u: f.estimator.up.rate_kbit, flows: (f.flows || []).length, leases: (f.intents || []).length,
      ach_d: sum((f.devices || []).map((d) => d.kbps_dn || 0)), ach_u: sum((f.devices || []).map((d) => d.kbps_up || 0)), devices: (f.devices || []).filter((d) => d.flows).length,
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
      routers: [{name: "Home router", serial: "LAB-GW-0001", online: true, enrolled: true, last_seen: now() - 3, info: {firmware: "OpenWrt 25.12.6", down_mbit: 100, up_mbit: 20, version: K.version},
        engine_version: K.version, console: "router-console.html", gateway_id: 1}],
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
      if (path === "/api/connect") { await sleep(1500); return [200, {facts: K.router.facts, payload_version: K.version, ready: false, preflight: ""}]; }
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
  window.IQ_LIVE = {recorded, answer, reset() { try { Object.keys(localStorage).filter((k) => k.startsWith(KEY)).forEach((k) => localStorage.removeItem(k)); } catch (e) {} location.reload(); }, engState};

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
