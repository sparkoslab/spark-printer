/* Stands in for server.py, so the same page runs with no server. build.py puts the data above this file and the app's own script below it.
   It is the demo printer, the fire watch and the AMS guard from spark_printer/, second for second. Everything lives in memory: nothing is
   stored, nothing is sent, and a refresh starts the print over. tests/test_web_demo.py plays whole prints against the real server and compares. */
const DEMO = (() => {
  const D = DEMO_DATA, clock = () => Date.now() / 1000;
  const even = x => { const n = Math.floor(x), d = x - n; return d < .5 ? n : d > .5 ? n + 1 : n + n % 2; };                                        // Python's round(x)
  const tenth = x => Number.isInteger(x * 4) && !Number.isInteger(x * 2) ? even(x * 10) / 10 : +x.toFixed(1);                                     // Python's round(x, 1)
  const fail = (code, text) => { throw Object.assign(new Error(text), { code }); }, F = c => even(c * 9 / 5 + 32);

  /* ---- spark_printer/demo.py: the pretend printer ---- */
  let p, on, error, stuck, done, then, wait, hot;
  function begin(now) { p = { ...D.printer, fans: { ...D.printer.fans } }; on = true; error = ''; stuck = false; done = D.done; then = now; wait = 0; tick(now); }
  function tick(now) {
    if (!on) return;
    const gone = Math.max(0, now - then); then = now;
    if (p.state === 'RUNNING') {
      done += gone * D.FAST / 60 / D.MINUTES * D.PACE[p.speed];
      if (done >= 1) { done = 1; p.state = 'FINISH'; p.nozzleGoal = p.bedGoal = 0; wait = now + 25; }
    } else if (p.state === 'FINISH' && now > wait) { done = 0; Object.assign(p, { state: 'PREPARE', stage: 2, nozzleGoal: D.printer.nozzleGoal, bedGoal: D.printer.bedGoal }); wait = now + 15; }
    else if (p.state === 'PREPARE' && now > wait) { p.state = 'RUNNING'; p.stage = 0; }
    for (const [k, off] of [['nozzle', 0], ['bed', 2]]) {
      const goal = p[k + 'Goal'] || 30, have = p[k] + (goal - p[k]) * Math.min(1, gone / 6);
      p[k] = tenth(have + (Math.abs(goal - have) < 2 ? .4 * Math.sin(now / 3 + off) : 0));
    }
    if (stuck) p.nozzle = tenth(Math.min(hot + gone * 14, 380));
    hot = p.nozzle;
    Object.assign(p, { percent: Math.floor(done * 100), minutes: Math.ceil((1 - done) * D.MINUTES / D.PACE[p.speed]), layer: Math.min(D.LAYERS, Math.floor(done * D.LAYERS)) });
  }
  function powerOff(now) { tick(now); on = false; error = 'the printer has no power'; stuck = false; }
  function jam() { if (p.state === 'RUNNING') Object.assign(p, { state: 'PAUSE', stage: 0, jammed: true }); }
  const whole = (v, max) => Number.isInteger(v) && v >= 0 && v <= max;
  function command(name, value, now) {
    tick(now);
    if (!(['pause', 'resume'].includes(name) || name === 'speed' && whole(value, 4) && value || ['backup', 'light'].includes(name) && typeof value === 'boolean' || typeof name === 'string' && Object.hasOwn(p.fans, name) && whole(value, 100))) fail(400, 'unknown command');
    if (name === 'pause') { if (p.state === 'RUNNING') { p.state = 'PAUSE'; p.stage = 16; } }
    else if (name === 'resume') { if (p.state === 'PAUSE') Object.assign(p, { state: 'RUNNING', stage: 0, jammed: false }); }
    else if (name === 'backup' || name === 'speed' || name === 'light') p[name] = value;
    else p.fans[name] = even(even(value * 15 / 100) / 15 * 100);                                                                                   // the printer counts in 15 steps
  }
  const STATE = { RUNNING: 'printing', PAUSE: 'paused', PREPARE: 'preparing', FINISH: 'finished' };
  function view() {
    const state = STATE[p.state], busy = state !== 'finished';
    return { ...D.view, state, stage: busy ? D.STAGES[p.stage] || '' : '', percent: p.percent, minutes: busy ? p.minutes : null, layer: p.layer,
      temps: { nozzle: [even(p.nozzle), p.nozzleGoal], bed: [even(p.bed), p.bedGoal], chamber: D.view.temps.chamber }, speed: p.speed, light: p.light, fans: { ...p.fans }, backup_on: p.backup, problem: p.jammed ? D.JAM : '' };
  }

  /* ---- spark_printer/fire_safety.py: the fire watch ---- */
  const C = D.FIRE, loaded = D.view.ams.flatMap(u => u.slots).find(x => x.active);
  let alarm = null, events = [], plug = { error: 'not asked yet' }, history = [], heard = 0, recent = {};
  const note = (words, tone = '', now) => { events = [{ at: even(now), words, tone }, ...events.slice(0, 19)]; };
  const refresh = () => { plug = { on, watts: on ? 118 : 0 }; };
  function cut(now) {
    const was = 'on' in plug ? plug.on : true;
    powerOff(now); plug = { on: false, watts: 0 };
    if (alarm) Object.assign(alarm, { power: 'off', error: '' });
    if (was) note('Power cut. The plug says it is off.', 'ok', now);
  }
  function trip(why, now, kind = why) {
    const fresh = !alarm || now - (recent[kind] || 0) >= C.SAME_ALARM_S;
    alarm ||= { why, at: even(now), power: 'on', error: '' };
    if (fresh) { recent[kind] = now; note(why, 'bad', now); }
    history = []; cut(now);
  }
  function clear(now) { if (alarm) { alarm = null; note('All clear, said by you', '', now); } }
  function check(v, now) {
    if (then === heard) return;
    heard = then;
    const t = v.temps;
    history = [...history.filter(h => now - h[0] < 180), [now, t.nozzle[0], t.bed[0], t.chamber[0], t.nozzle[1] || 0, t.bed[1] || 0]];
    const why = tooHot(v, t.nozzle[0], t.bed[0], t.chamber[0]);
    if (why) trip(why, now, why.replace(/\d+/g, ''));
  }
  const newest = () => history[history.length - 1][0];
  const told = i => { const last = newest(); return Math.max(...history.filter(h => last - h[0] < 90).map(h => h[i])); };
  function held(test, i, window) {
    const last = newest(), r = history.filter(h => last - h[0] <= window);
    return r.length >= 3 && r[r.length - 1][0] - r[0][0] >= window * .75 && r.every(h => test(h, Math.max(...history.filter(x => h[0] - 90 <= x[0] && x[0] <= h[0]).map(x => x[i]))));
  }
  function climbing(i, window) { const last = newest(), t = history.filter(h => last - h[0] < window).map(h => h[i]); return t.length >= 3 && t[t.length - 1] - t[0] >= 3; }
  function tooHot(v, n, b, c) {
    for (const [name, i, temp, limit] of [['The nozzle', 1, n, Math.max(C.NOZZLE_MAX, told(4) + 20)], ['The bed', 2, b, Math.max(C.BED_MAX, told(5) + 10)], ['The chamber', 3, c, C.CHAMBER_MAX]])
      if (temp > limit && held(h => h[i] > limit, 0, C.MAX_HOLD_S)) return `${name} is at ${F(temp)}°F (${temp}°C), past its safe limit`;
    if (n > loaded.max_temp + 20 && climbing(1, C.SUSTAIN_S) && held((h, top) => h[1] > top + C.OVER_TARGET, 4, C.SUSTAIN_S)) return `The nozzle is ${even((n - told(4)) * 9 / 5)}°F hotter than it was told, and climbing`;
    if (v.state === 'finished') for (const [name, i, temp] of [['The nozzle', 1, n], ['The bed', 2, b]])
      if (temp > C.HOT_WHEN_OFF && climbing(i, 60) && held((h, top) => top === 0, i + 3, 60)) return `${name} heats by itself: ${F(temp)}°F (${temp}°C) with the heater off`;
    return '';
  }

  /* ---- spark_printer/ams_guard.py: resume after a false jam, backup spool ---- */
  const G = D.GUARD, READY = D.ready.join(' and ');
  let job = null, armed = null, phase = 'idle', tries = 0, at = 0, ran = false;
  const rest = (to = 'idle') => { phase = to; tries = at = 0; ran = false; };
  const leave = now => { if (phase === 'waiting') { rest('gave_up'); note('Left paused, as you asked', '', now); } };
  function guard(v, now) {
    const j = v.state === 'finished' ? null : v.job_key, out = [];
    if (j !== job) { job = j; armed = null; rest(); }
    if (!j) return out;
    if (v.state === 'printing' && !v.backup_on && armed !== j && READY) { armed = j; note(`Filament Backup was off. ${READY} can take over, so it is on now.`, 'ok', now); out.push(['backup', true]); }
    const running = p.state === 'RUNNING', paused = p.state === 'PAUSE';
    const giveUp = why => { const tried = tries ? `Resume was tapped ${tries === 1 ? 'once' : 'twice'} and it failed again` : 'Not resumed: ' + why; rest('gave_up'); note(`The AMS couldn't pull back ${p.jammed ? D.slot : 'the filament'}. ${tried}. Check that the spool turns freely and its tube isn't kinked, then tap Resume.`, 'bad', now); };
    if (phase === 'gave_up') { if (running && !p.jammed) rest(); }
    else if (phase === 'waiting') {
      if (!paused) rest();
      else if (now - at >= G.wait) {
        const why = !p.jammed ? 'the print is paused for another reason now' : p.bed < p.bedGoal - G.BED_DROP ? 'the bed has cooled, so the part may have come loose' : '';
        if (why) { giveUp(why); return out; }
        phase = 'resumed'; at = now; ran = false; tries++;
        note(`The AMS couldn't pull back ${D.slot} at layer ${v.layer}. Tapped Resume${tries > 1 ? ' again' : ''}.`, 'warn', now); out.push(['resume']);
      }
    } else if (phase === 'resumed') {
      ran = ran || running;
      if (running && now - at >= G.settle) { note('That worked: printing again', 'ok', now); rest(); }
      else if (paused && (ran || now - at >= G.TAKE_S)) { if (!p.jammed) rest(); else if (tries >= G.TRIES) giveUp(''); else { phase = 'waiting'; at = now; } }
    } else if (paused && p.jammed) { phase = 'waiting'; at = now; }
    return out;
  }

  /* ---- server.py: the watch, once a second, and the answers the page asks for ---- */
  let due, ask10, beat = 0;
  function watch(now) {
    if (on) { tick(now); const v = view(); check(v, now); if (!alarm) for (const [name, value] of guard(v, now)) command(name, value, now); }
    beat = now;
  }
  function catchUp(now) {                                                                    // a browser lets a hidden page sleep; the seconds it missed are played here
    if (now - due > 3600) { then += now - due; wait += now - due; at += now - due; ask10 += now - due; due = now; }      // the computer slept: the pretend print did too
    for (; due <= now; due++) { watch(due); if (due >= ask10) { refresh(); ask10 += 10; } }
  }
  function safety(now) {
    tick(now);
    return { watching: now - beat < 10, online: on, alarm: alarm && { ...alarm }, events: events.slice(), plug: { ...plug, auto: true }, ear: null, detector: false, tested: 0,
      ams: { auto_resume: true, backup: true, phase, resumes_in: phase === 'waiting' ? Math.max(0, even(G.wait - (now - at))) : null, backup_on: p.backup, ready: D.ready } };
  }
  const status = now => { tick(now); return { demo: true, online: on, error, camera: true, fast: D.FAST, alarm: alarm && { ...alarm }, ...view() }; };
  const ACT = { clear, leave, cut, smoke: now => trip('Smoke alarm heard by the microphone', now), overheat: () => { stuck = true; }, jam, begin: now => { begin(now); alarm = null; refresh(); } };
  function answer(path, body, now) {
    if (path === 'api/status') return status(now);
    if (path === 'api/privacy') return { demo: true, host: D.HOST, camera_port: 322 };
    if (path === 'api/safety') { if (body) { if (!Object.hasOwn(ACT, body.do)) fail(400, 'unknown command'); ACT[body.do](now); } return safety(now); }
    if (path === 'api/command') { if (body.do === 'resume' && alarm) fail(409, 'The fire alarm is on. Press All clear on the Safety page first.'); command(body.do, body.value, now); return status(now); }
    fail(404, 'not found');
  }
  async function ask(path, o = {}) {
    const now = clock(); let code = 200, out; catchUp(now);
    try { out = answer(path, o.body && JSON.parse(o.body), now); } catch (e) { if (!e.code) throw e; code = e.code; out = { error: e.message }; }
    return { ok: code === 200, status: code, json: async () => JSON.parse(JSON.stringify(out)) };
  }

  /* ---- the camera: renders of a pretend chamber, each fetched once, when the print gets there ---- */
  const HEIGHTS = Object.keys(D.pictures).map(Number), ready = new Map(); let show = null, timer = 0, step = 0, shown = false;
  const poses = () => { const at = done * 39, h = HEIGHTS.reduce((a, b) => Math.abs(b - at) < Math.abs(a - at) ? b : a); return D.pictures[h].map(k => `chamber/${h * 4 + k}.webp`); };
  function get(f) {
    if (ready.has(f)) return;
    const i = new Image(); ready.set(f, null);
    i.onload = () => { ready.set(f, i); if (show && !shown) look(); };
    i.onerror = () => { setTimeout(() => ready.delete(f), 4000); if (show && !shown) show.lost(); };
    i.src = f;
  }
  function look() {
    const set = poses(), f = set[set.length === 4 ? [0, 1, 2, 3, 2, 1][step % 6] : 0]; if (p.state === 'RUNNING') step++;
    get(f); if (shown) set.forEach(get);                                                      // the first picture first, its neighbors after
    if (ready.get(f)) { shown = true; show.img.src = f; }
  }
  function camera(img, lost) { clearInterval(timer); show = null; shown = false; if (!img) return; show = { img, lost }; look(); timer = setInterval(look, 600); }

  const t0 = clock(); due = ask10 = t0; begin(t0); catchUp(t0);
  if (typeof document !== 'undefined') setInterval(() => catchUp(clock()), 1000);
  return { ask, camera };
})();
