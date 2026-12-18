const CSRF = document.querySelector('meta[name=csrf]').content;
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const money = v => 'R ' + Number(v || 0).toLocaleString('en-US', {minimumFractionDigits: 2, maximumFractionDigits: 2});
const num = v => Number(v || 0).toFixed(2);
const $ = id => document.getElementById(id);
async function api(url, body) {
  const opt = body === undefined ? {} : {method: 'POST', headers: {'Content-Type': 'application/json', 'X-CSRF': CSRF}, body: JSON.stringify(body)};
  let res, data = {};
  try { res = await fetch(url, opt); } catch (e) { return {ok: false, data: {error: 'Cannot reach the app. Is the black window on the shop PC still open?'}}; }
  try { data = await res.json(); } catch (e) { data = {error: 'Something went wrong (' + res.status + ').'}; }
  if (res.status === 401) { location.href = '/login'; }
  return {ok: res.ok, status: res.status, data};
}
function statusPill(p) {
  const cls = {'OK': 'good', 'Low': 'warn', 'Out of stock': 'bad', 'Count needed': 'warn', 'Not counted': 'none'}[p.status] || 'none';
  return `<span class="pill ${cls}">${esc(p.status)}</span>`;
}
const stockText = p => p.tracked ? p.stock : '?';
const ic = name => `<svg class="ic" aria-hidden="true"><use href="/static/icons.svg#${name}"></use></svg>`;
const ART = [[/OIL\s*FILTER/, 'oil-filter'], [/(AIR|CABIN|POLLEN)\s*FILTER/, 'air-filter'], [/FUEL\s*FILTER|FILTER/, 'fuel-filter'], [/DIS[CK]|ROTOR|DRUM/, 'brake-disc'],
  [/BRAKE|PAD|SHOE/, 'brake-pad'], [/SPARK|PLUG/, 'spark-plug'], [/PUMP|THERMOSTAT|RADIATOR/, 'water-pump'], [/BELT|TENSIONER|PULLEY/, 'belt'],
  [/SHOCK|ABSORBER|STRUT|SPRING/, 'shock'], [/BATTERY|ALTERNATOR|STARTER/, 'battery'], [/WIPER/, 'wiper'], [/COIL|IGNITION/, 'coil'], [/LINK|BALL\s*JOINT|TIE\s*ROD|ARM|BUSH/, 'link']];
const CAT_ART = {FILTERS: 'oil-filter', BRAKES: 'brake-disc', ENGINE: 'gear', COOLING: 'water-pump', SUSPENSION: 'shock', ELECTRICAL: 'battery', BODY: 'wiper', SERVICE: 'oil-filter'};
function artFor(text, category) {
  const t = String(text || '').toUpperCase();
  for (const [re, name] of ART) if (re.test(t)) return name;
  return CAT_ART[String(category || '').toUpperCase()] || null;
}
function setBanner(sub, art) {
  if (sub !== null && $('pagesub')) $('pagesub').textContent = sub;
  const svg = $('art'); if (!svg || !art) return;
  const use = svg.querySelector('use'), href = '/static/parts.svg#' + art;
  if (use.getAttribute('href') === href) return;
  svg.classList.add('swap');
  setTimeout(() => { use.setAttribute('href', href); svg.classList.remove('swap'); }, 220);
}

// A list of things worth a second look. Resolves true when the person says it is right.
function askConfirm(title, items, yes) {
  return new Promise(resolve => {
    let d = document.getElementById('confirmbox');
    if (!d) { d = document.createElement('dialog'); d.id = 'confirmbox'; document.body.appendChild(d); }
    d.innerHTML = `<h3>${esc(title)}</h3><ul style="margin:0 0 14px 18px;padding:0;line-height:1.5">${items.map(i => `<li>${esc(i)}</li>`).join('')}</ul>
      <div class="row" style="justify-content:flex-end"><button class="btn" data-a="no">Go back and fix it</button><button class="btn pri" data-a="yes">${esc(yes || 'It is right, carry on')}</button></div>`;
    const done = v => { d.close(); resolve(v); };
    d.querySelector('[data-a=no]').onclick = () => done(false);
    d.querySelector('[data-a=yes]').onclick = () => done(true);
    d.oncancel = () => resolve(false);
    d.showModal(); d.querySelector('[data-a=no]').focus();
  });
}
