const $ = s => document.querySelector(s);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
const WORD = { printing: ['Printing', 'live'], paused: ['Paused', 'warn'], preparing: ['Getting ready', 'live'], finished: ['Finished', 'ok'], failed: ['Stopped', 'bad'], idle: ['Ready', 'ok'], unknown: ['Connecting', ''] };
const FAN = { part: 'Part', aux: 'Side', chamber: 'Chamber' };
const f = c => Math.round(c * 9 / 5 + 32);
const set = (el, t) => { if (el.textContent !== t) el.textContent = t; };
let s = {}, plateFor = null, dragging = null, watching = false;

async function ask(path, body) {
  const r = await fetch(path, body ? { method: 'POST', headers: { 'X-Spark': '1', 'Content-Type': 'application/json' }, body: JSON.stringify(body) } : {});
  const j = await r.json();
  if (!r.ok) throw new Error(j.error);
  return j;
}
let hush;
function toast(t) { $('#toast').textContent = t; $('#toast').classList.add('on'); clearTimeout(hush); hush = setTimeout(() => $('#toast').classList.remove('on'), 4000); }
async function tell(what, value) {
  try { s = await ask('api/command', { do: what, value }); draw(); } catch (e) { toast(e.message); }
}

const span = m => m >= 60 ? `${Math.floor(m / 60)} h ${m % 60} min` : `${m} min`;
function doneAt(minutes) {
  const d = new Date(Date.now() + minutes * 60000 / s.fast), days = Math.round((new Date(d).setHours(12, 0, 0, 0) - new Date().setHours(12, 0, 0, 0)) / 864e5);
  return d.toLocaleTimeString('en-US', { hour: 'numeric', minute: '2-digit' }) + (days === 1 ? ' tomorrow' : days > 1 ? d.toLocaleDateString('en-US', { weekday: 'long' }).replace(/^/, ' ') : '');
}

const POWER = { on: 'The power is still on', cutting: 'Cutting the power…', off: 'The printer\'s power is off', failed: 'The power is NOT cut. Pull the plug by hand' };
function alarm(a) {
  $('#alarm').hidden = !a; document.title = a ? 'FIRE ALARM · Spark Printer' : 'Spark Printer';
  if (!a) return;
  $('#alarm').classList.toggle('off', a.power === 'off');
  set($('#why'), a.why); set($('#power'), POWER[a.power] + (a.power !== 'off' && a.error ? ': ' + a.error : '') + '. Go and look, and call the fire department if there is a fire.');
}

function draw() {
  alarm(s.alarm);
  $('#demo').hidden = !s.demo; if (s.demo) set($('#demo'), `Demo printer, ${s.fast}× speed`);
  const known = 'state' in s, dead = !s.online;
  $('#trouble').hidden = s.alarm?.power === 'off' || !(dead && s.error || s.problem);
  $('#trouble').textContent = dead && s.error ? s.error[0].toUpperCase() + s.error.slice(1) + '. Trying again.' : s.problem ? `The printer reports a problem: ${s.problem}` : '';
  const [word, tone] = dead ? [s.error ? 'Offline' : 'Connecting', s.error ? 'bad' : ''] : WORD[s.state] || WORD.unknown;
  $('#state').className = 'pill ' + tone; set($('#state'), !dead && s.stage && s.state !== 'paused' ? s.stage : word);
  if (!known) return;
  const busy = ['printing', 'paused', 'preparing'].includes(s.state);
  $('#light').hidden = s.light === null; $('#light').setAttribute('aria-pressed', !!s.light);
  $('#temps').classList.toggle('stale', dead);
  if (dead) { $('#nopic').hidden = false; set($('#nopic'), 'No picture while the printer is offline'); }
  $('#cam').classList.toggle('dark', !!s.demo && !s.light);
  set($('#name'), s.job || 'No print'); set($('#layer'), s.layers ? `Layer ${s.layer} of ${s.layers}` : '');
  $('#pct').innerHTML = `${s.percent}<small>%</small>`; $('#bar i').style.width = s.percent + '%'; $('#bar').setAttribute('aria-valuenow', s.percent);
  set($('#left'), s.state === 'finished' ? 'Print finished' : s.state === 'failed' ? 'Print stopped' : busy && s.minutes ? span(s.minutes) + ' left' : busy ? 'Working out the time' : 'Ready for a print');
  set($('#done'), s.state === 'paused' ? s.stage || 'Paused' : busy && s.minutes ? 'Done at ' + doneAt(s.minutes) : '');
  $('#hold').hidden = !['printing', 'paused'].includes(s.state); $('#hold').disabled = dead; set($('#hold'), s.state === 'paused' ? 'Resume' : 'Pause');
  $('#temps').innerHTML = [['nozzle', 'Nozzle'], ['bed', 'Bed'], ['chamber', 'Chamber']].map(([k, w]) => { const [now, goal] = s.temps[k];
    return `<div><span>${w}</span><b class="num">${now === null ? '–' : f(now) + '°'}</b><small class="num">${now === null ? 'no sensor' : goal ? `of ${f(goal)}°F` : k === 'chamber' ? `${now}°C` : 'off'}</small></div>`; }).join('');
  for (const b of $('#speed').children) { b.setAttribute('aria-pressed', +b.dataset.v === s.speed); b.disabled = dead || !busy; }
  for (const k in FAN) {
    const row = $(`[data-fan=${k}]`); row.hidden = s.fans[k] === null;
    if (dragging !== k && !row.hidden) { const i = row.querySelector('input'); i.value = s.fans[k]; i.disabled = dead; fill(row); }
  }
  $('#fans').hidden = Object.values(s.fans).every(v => v === null);
  $('#ams').innerHTML = s.ams.map(u => `<div class="glass pad" style="margin-bottom:14px"><div class="row"><h3 class="grow">${u.name}</h3><span class="dim num" style="font-size:13.5px">${[u.drying ? 'Drying, ' + span(u.drying) + ' left' : '', u.humidity ? u.humidity + '% humidity' : u.air ? 'Air is ' + u.air : '', u.temp ? f(u.temp) + '°F' : ''].filter(Boolean).join(' · ')}</span></div>
    <div class="slots">${u.slots.map(t => `<div class="slot ${t.active ? 'on' : ''}"><div class="spool ${t.loaded ? '' : 'none'}" style="--c:${t.color || '#5b6b76'};--n:${t.left ?? 100}%"></div><b>${t.name}</b><small class="ell">${esc(t.label || (t.loaded ? 'Unknown' : 'Empty'))}</small><small class="num ${t.left !== null && t.left <= 15 ? 'low' : ''}">${t.left === null ? '&nbsp;' : t.left + '%'}</small></div>`).join('')}</div></div>`).join('');
  if (busy || s.state === 'finished') { if (plateFor !== s.job_key) { plateFor = s.job_key; $('#plate').hidden = true; $('#plate').src = 'api/plate.png?' + Date.now(); } } else { plateFor = null; $('#plate').hidden = true; }
}
const fill = row => { const i = row.querySelector('input'); i.style.setProperty('--v', i.value + '%'); row.querySelector('output').textContent = +i.value ? i.value + '%' : 'Off'; };
$('#fans').insertAdjacentHTML('beforeend', Object.entries(FAN).map(([k, w]) => `<label class="fan" data-fan="${k}"><span>${w}</span><input type="range" min="0" max="100" step="10"><output class="num"></output></label>`).join(''));
$('#fans').oninput = e => { dragging = e.target.closest('.fan').dataset.fan; fill(e.target.closest('.fan')); };
$('#fans').onchange = async e => { const k = e.target.closest('.fan').dataset.fan; await tell(k, +e.target.value); setTimeout(() => { if (dragging === k) dragging = null; }, s.demo ? 0 : 3000); };
$('#speed').onclick = e => { const b = e.target.closest('button'); if (b) tell('speed', +b.dataset.v); };
$('#hold').onclick = () => tell(s.state === 'paused' ? 'resume' : 'pause');
$('#light').onclick = () => tell('light', !s.light);
$('#plate').onload = () => { $('#plate').hidden = false; };

/* the camera: a stream of JPEGs in one <img>. It is let go when the page is hidden, so the printer can rest. */
const pic = $('#pic');
function watch() {
  const want = !document.hidden && s.camera && s.online && !$('#now').hidden;
  if (want === watching) return;
  watching = want;
  if (want) pic.src = 'api/camera?' + Date.now(); else pic.removeAttribute('src');
  pic.hidden = !want;
}
pic.onload = () => { $('#nopic').hidden = true; };
pic.onerror = async () => {
  if (!watching) return;
  pic.hidden = true; $('#nopic').hidden = false;
  try { const r = await fetch('api/camera.jpg'); if (!r.ok) $('#nopic').textContent = (await r.json()).error; } catch { /* the status line already says it */ }
  setTimeout(() => { watching = false; watch(); }, 4000);
};
document.addEventListener('visibilitychange', () => { watch(); if (!document.hidden) load(); });

async function guide() {
  const p = await ask('api/privacy'), ip = esc(p.host);
  $('#private').innerHTML = `
  <p class="lead">A Bambu Lab printer normally sends its status, its camera and your print files through Bambu's servers. These steps keep all of it in your house. This page works the same afterwards.</p>
  <section class="glass step"><i>1</i><div><h3>Turn on LAN Only on the printer's screen</h3>
    <ul><li><b>X1, P2S:</b> Settings, then LAN Only</li><li><b>P1P, P1S:</b> Settings, then WLAN, then LAN Only Mode</li><li><b>A1, A1 mini:</b> Settings, then LAN Only Mode</li></ul>
    <p>The same screen shows the access code this app needs. If the code reads all zeros, switch LAN Only off and on again.</p></div></section>
  <section class="glass step"><i>2</i><div><h3>Turn on Developer Mode</h3><p>It is on the same screen, below LAN Only. Without it, newer firmware shows its status but refuses the buttons here. It needs at least firmware 01.08.03 on X1, 01.08.02 on P1 and 01.05.00 on A1.</p>
    <p>Developer Mode means anyone on your home network who knows the access code can run the printer. Don't share the code, and don't open any ports to the internet.</p></div></section>
  <section class="glass step"><i>3</i><div><h3>Turn on the local camera</h3><p>If the printer has a switch called LAN Only Liveview, turn it on. This page then gets the picture straight from the printer.</p></div></section>
  <section class="glass step"><i>4</i><div><h3>Block the printer's way out</h3><p>LAN Only is a setting that Bambu's firmware promises to follow. A firewall rule makes sure. First give the printer a fixed address, then add a rule at your internet gateway: from the printer, to the internet, reject.</p>
    <pre># Linux gateway with nftables (wan0 = the port that goes to the internet)
nft insert rule inet filter forward ip saddr ${ip} oifname "wan0" counter reject</pre>
    <pre># OpenWrt
uci add firewall rule
uci set firewall.@rule[-1].name='Printer stays home'
uci set firewall.@rule[-1].src='lan'
uci set firewall.@rule[-1].src_ip='${ip}'
uci set firewall.@rule[-1].dest='wan'
uci set firewall.@rule[-1].proto='all'
uci set firewall.@rule[-1].target='REJECT'
uci commit firewall && service firewall reload</pre>
    <p>On other gateways look for "block internet access" or "parental controls" for one device. If your home uses IPv6, block the printer there too. Restart the printer afterwards, so connections it already had are closed.</p>
    <p>The printer sets its clock over the internet (NTP, UDP port 123). With everything blocked its clock can drift; if that bothers you, allow only that port.</p></div></section>
  <section class="glass step"><i>5</i><div><h3>Close the door on your computer too</h3><p>The rule above covers the printer, not your slicer. In Bambu Studio, sign out of your account and add the printer by its address and access code, so files go straight to it. The Bambu Handy app stops working: it only knows the cloud.</p></div></section>
  <section class="glass step"><i>6</i><div><h3>Check it</h3><ul><li>Bambu Handy says the printer is offline.</li><li>The rule's counter goes up now and then: that is the printer trying and failing.</li><li>This page still shows the printer.</li></ul></div></section>
  <section class="glass step"><i>?</i><div><h3>What this app talks to</h3><p>Only the printer${p.demo ? ' you name in config.json' : ` at ${ip}`}, and the smart plug and microphone if you add them there. The page itself is not allowed to load anything from anywhere else.</p>
    <table><tr><th>Port</th><th>What for</th></tr><tr><td class="num">8883</td><td>Status and buttons</td></tr><tr><td class="num">${p.demo ? '322 or 6000' : p.camera_port}</td><td>Camera</td></tr><tr><td class="num">990</td><td>The plate picture, read from the print file. The file's data comes over a second port the printer picks (50000 to 50100).</td></tr></table></div></section>`;
}
/* ---------------- safety ---------------- */
let z = null, sure = 0;
const ago = t => { const m = Math.round((Date.now() / 1000 - t) / 60), d = new Date(t * 1000); return m < 1 ? 'Now' : m < 60 ? m + ' min ago' : d.toLocaleString('en-US', { ...(m > 720 ? { month: 'short', day: 'numeric' } : {}), hour: 'numeric', minute: '2-digit' }); };
async function safety(body) {
  try { z = await ask('api/safety', body); } catch (e) { if (body) toast(e.message); return; }
  const p = z.plug, a = z.ams, cuts = p && p.auto && !p.error;
  $('#watching').className = 'pill ' + (z.alarm || !z.watching ? 'bad' : z.online && cuts ? 'ok' : 'warn'); set($('#watching'), z.alarm ? 'Alarm' : !z.watching ? 'Not running' : !z.online ? 'Printer offline' : cuts ? 'Watching' : "Can't cut the power");
  $('#limits').classList.toggle('stale', !z.online);
  $('#limits').innerHTML = s.temps ? [['Nozzle', s.temps.nozzle[0], 320], ['Bed', s.temps.bed[0], 120], ['Chamber', s.temps.chamber[0], 70]].filter(x => x[1] !== null).map(([w, now, max]) =>
    `<div class="gauge ${now > max ? 'hot' : ''}"><span>${w}</span><i style="--v:${Math.min(100, now / max * 100)}%"></i><b class="num">${f(now)}°F</b><small class="num">limit ${f(max)}°F</small></div>`).join('') : '';
  set($('#plug'), !p ? 'Not set up. Nothing can cut the power yet. The README shows how.' : p.error ? p.error[0].toUpperCase() + p.error.slice(1) : (p.on ? 'On' : 'Off. Switch it on at the plug itself when it is safe') + (p.on && p.watts !== null ? `, ${p.watts} W` : '') + (p.on ? p.auto ? '. Cuts by itself.' : '. Cuts only when you press the button.' : '.'));
  $('#plug').classList.toggle('low', !p || !!p.error);
  $('#cut').hidden = !p; if (Date.now() > sure) set($('#cut'), 'Cut the power');
  const e = z.ear;
  set($('#ear'), [e ? e.hearing ? 'The microphone is listening.' : 'The microphone hears nothing' + (e.error ? ': ' + e.error : '') + '.' : s.demo ? 'Listening on the demo\'s microphone.' : '', z.detector ? z.tested ? 'Last test call: ' + ago(z.tested).toLowerCase() + '.' : 'A detector can call in too. No test call yet.' : '', !e && !z.detector && !s.demo ? 'Not set up.' : ''].filter(Boolean).join(' '));
  $('#ear').classList.toggle('low', !!e && !e.hearing);
  $('#tries').hidden = !s.demo;
  $('#events').innerHTML = z.events.map(x => `<li class="${x.tone}"><span>${esc(x.words)}</span><small class="num">${ago(x.at)}</small></li>`).join('') || '<li><span class="dim">Nothing so far.</span></li>';
  set($('#resume'), !a ? '' : !a.auto_resume ? 'Off. Turn it on in config.json.' : a.phase === 'waiting' ? `The AMS couldn't pull the filament back. Resuming in ${a.resumes_in} s.` : a.phase === 'resumed' ? 'Resumed. Checking that it holds.' : a.phase === 'gave_up' ? 'This one needs you.' : 'On. If the AMS can\'t pull a filament back, it taps Resume for you, twice at most.');
  $('#leave').hidden = a?.phase !== 'waiting';
  set($('#spare'), !a ? '' : (a.ready.length ? `${a.ready.join(' and ')} can take over when this spool runs out` : 'No identical spool is loaded') + (a.ready.length ? a.backup_on ? '.' : a.backup_on === false ? ', but Filament Backup is off.' : '.' : '.'));
  s.alarm = z.alarm; alarm(z.alarm);
}
$('#clear').onclick = () => safety({ do: 'clear' }).then(load);
$('#leave').onclick = () => safety({ do: 'leave' });
$('#cut').onclick = () => { if (Date.now() < sure) { sure = 0; safety({ do: 'cut' }).then(load); } else { sure = Date.now() + 4000; $('#cut').textContent = 'Tap again to cut'; } };
$('#tries').onclick = e => { const b = e.target.closest('button'); if (b) safety({ do: b.dataset.do }).then(load); };
setInterval(() => { if (!document.hidden && !$('#safety').hidden) safety(); }, 1000);

const TABS = ['now', 'safety', 'private'];
function tab(t) {
  for (const x of $('#tabs').children) x.setAttribute('aria-selected', x.dataset.tab === t);
  for (const x of TABS) $('#' + x).hidden = x !== t;
  if (t === 'safety') safety(); if (t === 'private') guide().catch(x => toast(x.message)); watch(); scrollTo(0, 0);
}
const here = () => TABS.includes(location.hash.slice(1)) ? location.hash.slice(1) : 'now';      /* each tab has its own address, so Back and a refresh work */
$('#tabs').onclick = e => { const b = e.target.closest('button'); if (!b || b.dataset.tab === here()) return; history.pushState(null, '', '#' + b.dataset.tab); tab(b.dataset.tab); };
addEventListener('popstate', () => tab(here()));

async function load() {
  try { s = await ask('api/status'); } catch { s = { ...s, online: false, error: 'the Spark Printer server stopped' }; }
  draw(); watch();
}
load().then(() => tab(here())); setInterval(() => { if (!document.hidden) load(); }, 2000);
