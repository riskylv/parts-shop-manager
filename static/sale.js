let page = 1, total = 0, selected = null, cart = [], lastQuery = '', saleToken = null, pendingExtra = {};
const DEFAULT_SUB = 'Search for a part, check the price, record the sale.';
const title = t => String(t || '').toLowerCase().replace(/(^|\s)\S/g, c => c.toUpperCase());
const newToken = () => (window.crypto && crypto.randomUUID) ? crypto.randomUUID() : String(Date.now()) + Math.random().toString(16).slice(2);
const CART_KEY = 'cart:' + (window.SHOP_USER || 0);   // each person has their own cart on a shared till
function saveCart() { try { sessionStorage.setItem(CART_KEY, JSON.stringify(cart)); } catch (e) {} }
function loadCart() { try { const c = JSON.parse(sessionStorage.getItem(CART_KEY) || '[]'); if (Array.isArray(c)) cart = c.filter(l => l && l.part && l.part.id && l.qty > 0); } catch (e) { cart = []; } }
const PER = 15;

function params() {
  const mode = document.querySelector('input[name=mode]:checked').value;
  return new URLSearchParams({q: $('q').value.trim(), mode, make: $('make').value, model: $('model').value, engine: $('engine').value,
    brand: $('brand').value, category: $('category').value, page});
}

async function loadOptions(level) {
  const r = await api(`/api/options?make=${encodeURIComponent($('make').value)}&model=${encodeURIComponent($('model').value)}`);
  if (!r.ok) return;
  const fill = (el, list, label) => { const cur = el.value; el.innerHTML = `<option value="">${label}</option>` + list.map(v => `<option>${esc(v)}</option>`).join(''); if (list.includes(cur)) el.value = cur; };
  if (level === 0) fill($('make'), r.data.makes, 'Select Make');
  if (level <= 1) fill($('model'), r.data.models, 'Select Model');
  fill($('engine'), r.data.engines, 'Select Engine');
}

async function search(resetPage) {
  if (resetPage) page = 1;
  const r = await api('/api/parts?' + params());
  if (!r.ok) { $('results').innerHTML = `<tr><td colspan="10" class="empty">${esc(r.data.error)}</td></tr>`; return; }
  total = r.data.total;
  const q = $('q').value.trim();
  if (!r.data.rows.length) {
    $('results').innerHTML = `<tr><td colspan="10" class="empty">No parts found. Check the spelling, or use "Part not in the list? Add it and sell it" below.</td></tr>`;
    if (q && !$('np_part_number').value && /\d{4}/.test(q)) $('np_part_number').value = q.toUpperCase();
    if (q.length >= 3 && q !== lastQuery) { lastQuery = q; api('/api/miss', {query: q}); }
  } else {
    $('results').innerHTML = r.data.rows.map(p => `<tr data-id="${p.id}" class="${selected && selected.id === p.id ? 'sel' : ''}">
      <td>${esc(p.part_number)}</td><td>${esc(p.name)}</td><td>${esc(p.brand)}</td><td>${esc(p.factory_number)}</td>
      <td class="c"><b>${stockText(p)}</b></td><td class="c">${p.on_order || ''}</td><td class="n">${num(p.cost)}</td>
      <td class="n"><b>${num(p.price)}</b></td><td class="n">${num(p.lowest)}</td><td class="c">${statusPill(p)}</td></tr>`).join('');
  }
  if (resetPage && q && r.data.rows.length === 1 && (!selected || selected.id !== r.data.rows[0].id)) selectPart(r.data.rows[0].id);
  const from = total ? (page - 1) * PER + 1 : 0, to = Math.min(page * PER, total);
  $('count').textContent = total ? `${from} - ${to} of ${total}` : '0 of 0';
  if (!selected || resetPage) {
    const first = r.data.rows[0], cat = $('category').value;
    const same = first && r.data.rows.every(x => x.name === first.name);
    const art = artFor(q, '') || (same ? artFor(first.name, first.category) : null) || artFor('', cat) || (q || cat ? null : 'gear');
    const what = q || cat || [$('make').value, $('model').value].filter(Boolean).join(' ');
    setBanner(what ? `${total} part${total === 1 ? '' : 's'} found for "${what}"` : DEFAULT_SUB, art);
  }
  $('prev').disabled = page <= 1; $('next').disabled = page * PER >= total;
}

async function selectPart(id) {
  const r = await api('/api/part/' + id);
  if (!r.ok) return;
  selected = r.data.part;
  const p = selected;
  document.querySelectorAll('#results tr').forEach(tr => tr.classList.toggle('sel', Number(tr.dataset.id) === p.id));
  $('i_pn').textContent = p.part_number; $('i_name').textContent = p.name; $('i_brand').textContent = p.brand; $('i_fn').textContent = p.factory_number;
  $('i_cost').textContent = money(p.cost); $('i_price').textContent = money(p.price); $('i_low').textContent = money(p.lowest);
  $('i_stock').innerHTML = `${stockText(p)} ${statusPill(p)}` + (p.shelf ? ` <span class="sub">shelf ${esc(p.shelf)}</span>` : '');
  $('compat').innerHTML = r.data.compatible.length ? r.data.compatible.map(c => `<tr data-id="${c.id}"><td>${esc(c.part_number)}</td><td>${esc(c.brand)}</td>
      <td>${esc(c.factory_number)}</td><td class="c">${c.tracked && c.stock > 0 ? `<span class="pill good">${c.stock} in stock</span>` : statusPill(c)}</td>
      <td class="n">${num(c.price)}</td></tr>`).join('') : `<tr><td colspan="5" class="empty">No alternatives captured for this part. Another brand of the same part number shows here by itself. Other part numbers that fit can be added on the part${p.alts ? '' : ' (copy them from the supplier\'s ordering site)'}.</td></tr>`;
  $('fits').innerHTML = r.data.fits.length ? r.data.fits.map(f => `<tr><td class="c">${esc(f.make)}</td><td class="c">${esc(f.model)}</td><td class="c">${esc(f.engine)}</td></tr>`).join('')
    : `<tr><td colspan="3" class="empty">No vehicles captured for this part number.</td></tr>`;
  setBanner(`${title(p.name)} (${p.brand || 'no brand'}): ${p.tracked ? Math.max(p.stock, 0) + ' in stock' : 'stock not counted yet'}, ${money(p.price)}`, artFor(p.name, p.category));
  $('qty').value = 1; $('price').value = num(p.price);
  $('miss').hidden = false; $('miss').disabled = false; $('miss').textContent = 'Customer wanted this but we had none';
  verdict();
}

function check(p, price, qty) {
  const floor = p.cost_floor === undefined ? p.cost : p.cost_floor;
  if (price < floor - 0.005) return {cls: 'bad', flag: 'BELOW COST', text: 'STOP: below cost price. The owner must approve this.'};
  if (price < p.lowest - 0.005) return {cls: 'warn', flag: 'BELOW TARGET', text: 'BELOW THE LOWEST ALLOWED PRICE: you will be asked for a reason or an approval.'};
  return {cls: 'good', flag: 'OK', text: price > p.price + 0.005 ? 'OK (above the normal selling price)' : 'OK to sell at this price'};
}

// The price ladder: one bar from cost to full price, with a marker for the price being charged.
function ladder() {
  const box = $('ladder'), p = selected;
  if (!box) return;
  const floor = p ? (p.cost_floor === undefined ? p.cost : p.cost_floor) : 0;
  if (!p || !(p.price > 0) || !(floor > 0) || p.lowest < floor) { box.hidden = true; return; }
  let charge = parseFloat($('price').value);
  if (!(charge >= 0)) charge = p.price;
  const top = Math.max(p.price, p.lowest), lo = Math.max(0, floor - (top - floor) * 0.35 - 0.01), hi = top + (top - lo) * 0.04;
  const pct = x => Math.min(100, Math.max(0, (x - lo) / (hi - lo) * 100));
  const a = pct(floor), b = pct(p.lowest), f = pct(p.price), c = pct(charge);
  $('lad_z1').style.width = a + '%'; $('lad_z2').style.width = (b - a) + '%'; $('lad_z3').style.width = (100 - b) + '%';
  const mark = (id, at, amount, label, row2) => { const m = $(id); m.style.left = at + '%'; m.innerHTML = `<b>${money(amount)}</b>${label}`;
    m.className = (row2 ? 'row2 ' : '') + (at < 16 ? 'flip' : ''); };
  mark('lad_m1', a, floor, 'Break-even (cost' + (p.vat ? ' + VAT' : '') + ')', true);
  mark('lad_m2', b, p.lowest, 'Lowest allowed', false);
  const m3 = $('lad_m3');
  if (f - b < 1) m3.hidden = true; else { m3.hidden = false; mark('lad_m3', f, p.price, 'Full price', f - b < 17); if (f - b < 17 && f - a < 34) m3.className = 'row2 flip'; }
  const pin = $('lad_pin'); pin.style.transform = `translateX(${c}%)`; pin.className = 'lad-pin' + (c > 88 ? ' edge-r' : c < 12 ? ' edge-l' : '');
  $('lad_tag').textContent = (charge > hi ? 'Above the bar: ' : charge < lo ? 'Below the bar: ' : 'Charging ') + money(charge);
  box.hidden = false;
}

function verdict() {
  ladder();
  const v = $('verdict');
  if (!selected) { v.className = 'verdict'; v.textContent = 'Click a part in the list to select it.'; return; }
  const price = parseFloat($('price').value), qty = parseInt($('qty').value, 10);
  if (!(price >= 0) || !(qty > 0)) { v.className = 'verdict'; v.textContent = 'Type the quantity and the price to charge.'; return; }
  const c = check(selected, price, qty), disc = selected.price - price;
  let extra = `Discount: ${money(disc * qty)}` + (selected.price > 0 ? ` (${(disc / selected.price * 100).toFixed(1)}%)` : '') + ` &nbsp;|&nbsp; Profit on this line: ${money((price / (1 + (selected.vat || 0)) - (selected.cost_net === undefined ? selected.cost : selected.cost_net)) * qty)}` + (selected.vat ? ` &nbsp;|&nbsp; VAT in price: ${money((price - price / (1 + selected.vat)) * qty)}` : '');
  if (selected.tracked && qty > selected.stock) extra += ` &nbsp;|&nbsp; <b>Only ${Math.max(selected.stock, 0)} in stock</b>`;
  v.className = 'verdict ' + c.cls; v.innerHTML = `${c.text}<small>${extra}</small>`;
}

function addToCart() {
  if (!selected) return alertBar('Click a part in the list first.');
  const price = parseFloat($('price').value), qty = parseInt($('qty').value, 10);
  if (!(qty > 0)) return alertBar('Type the quantity.');
  if (!(price >= 0)) return alertBar('Type the price to charge.');
  if (qty > 10000 || price > 1000000 || (selected.price > 0 && price > selected.price * 20)) return alertBar('That number looks like a typing mistake. Check the quantity and the price.');
  if (qty !== Math.floor(qty)) return alertBar('The quantity must be a whole number.');
  if (cart.length >= 100) return alertBar('The cart is full. Record this sale first.');
  cart.push({part: selected, qty, price}); saleToken = null;
  renderCart(); alertBar('');
  const rows = $('cart').rows; if (rows.length) rows[rows.length - 1].classList.add('just-added');
}

function renderCart() {
  let tot = 0, disc = 0;
  $('cart').innerHTML = cart.length ? cart.map((l, i) => {
    const c = check(l.part, l.price, l.qty); tot += l.qty * l.price; disc += l.qty * (l.part.price - l.price);
    const short = l.part.tracked && l.qty > l.part.stock;
    return `<tr><td>${esc(l.part.part_number)}</td><td>${esc(l.part.name)}</td><td>${esc(l.part.brand)}</td><td class="c">${l.qty}</td>
      <td class="n">${num(l.part.price)}</td><td class="n"><b>${num(l.price)}</b></td><td class="n">${num(l.qty * (l.part.price - l.price))}</td>
      <td class="n"><b>${num(l.qty * l.price)}</b></td>
      <td class="c"><span class="pill ${c.cls}">${c.flag === 'OK' ? 'OK' : c.flag}</span>${short ? ' <span class="pill warn">LOW STOCK</span>' : ''}</td>
      <td class="c"><button class="btn sm danger icononly" data-i="${i}" title="Remove" aria-label="Remove">${ic('x')}</button></td></tr>`; }).join('')
    : `<tr><td colspan="10" class="empty">The cart is empty. Select a part, then press Add to Cart.</td></tr>`;
  $('tot').textContent = money(tot); $('totdisc').textContent = money(disc);
  $('record').disabled = !cart.length;
  saveCart();
}

function alertBar(msg, cls) {
  const a = $('alert'); a.hidden = !msg; a.className = 'flash ' + (cls || 'bad'); a.innerHTML = msg;
  if (msg) a.scrollIntoView({block: 'nearest', behavior: 'smooth'});
}

async function record(extra) {
  if (!saleToken) saleToken = newToken();
  const body = Object.assign({token: saleToken, lines: cart.map(l => ({part_id: l.part.id, qty: l.qty, price: l.price})), payment: $('payment').value, customer: $('customer').value, vehicle: ($('vehicle') || {}).value || ''}, extra || {});
  $('record').disabled = true;
  const r = await api('/api/sale', body);
  $('record').disabled = !cart.length;
  if (r.ok) {
    saleToken = null; cart = []; renderCart(); $('customer').value = ''; if ($('vehicle')) $('vehicle').value = '';
    alertBar(`Sale recorded. Slip <b>${esc(r.data.slip)}</b>, total <b>${money(r.data.total)}</b>. <a href="/sales/${r.data.sale_id}" target="_blank">Print slip</a>`, 'good');
    if (selected) selectPart(selected.id);
    search(false);
    if (r.data.uncounted && r.data.uncounted.length) askShelf(r.data.uncounted);
    return true;
  }
  if (r.data.need === 'confirm') {
    if (await askConfirm('Check before recording', r.data.warnings || [], 'It is right, record the sale')) return record(Object.assign({}, extra || {}, {confirmed: true}));
    return false;
  }
  if (r.data.need) { pendingExtra = Object.assign({}, extra || {}); openApprove(r.data.need, extra && (extra.reason || extra.owner_password) ? r.data.error : ''); return false; }
  alertBar(esc(r.data.error || 'Could not record the sale.'));
  return false;
}

function askShelf(parts) {
  $('shelf_rows').innerHTML = parts.map(p => `<div class="row mid" style="margin-bottom:8px"><span class="grow"><b>${esc(p.name)}</b><br><span class="sub">${esc(p.part_number)} ${esc(p.brand)}</span></span>
    <input type="number" min="0" data-pid="${p.id}" style="width:110px" placeholder="left" aria-label="How many left"></div>`).join('');
  $('shelf_err').textContent = '';
  if ($('approve').open) $('approve').close();
  $('shelf').showModal();
  const first = $('shelf_rows').querySelector('input'); if (first) first.focus();
}
async function saveShelf() {
  const counts = [...$('shelf_rows').querySelectorAll('input')].filter(i => i.value !== '').map(i => ({part_id: Number(i.dataset.pid), left: Number(i.value)}));
  if (!counts.length) { $('shelf').close(); return; }
  if (counts.some(c => !(c.left >= 0) || c.left > 1000000 || c.left !== Math.floor(c.left))) { $('shelf_err').textContent = 'Type whole numbers, 0 or more.'; return; }
  const big = counts.filter(c => c.left > 300);
  if (big.length) $('shelf').close();
  if (big.length && !(await askConfirm('Check the count', big.map(c => `You typed ${c.left} left on the shelf.`)))) { $('shelf').showModal(); return; }
  const r = await api('/api/shelf_count', {counts});
  if (!r.ok) { $('shelf_err').textContent = r.data.error || 'Could not save the count.'; return; }
  $('shelf').close(); if (selected) selectPart(selected.id); search(false);
}
async function saveNewPart() {
  const body = {}; ['part_number', 'name', 'brand', 'category', 'cost', 'price', 'alt_numbers'].forEach(k => body[k] = $('np_' + k).value);
  if (!body.part_number.trim() || !body.name.trim()) { $('np_err').textContent = 'Type the part number and the part name.'; return; }
  if (!(parseFloat(body.cost) > 0) && !(parseFloat(body.price) > 0)) { $('np_err').textContent = 'Type the cost price (the selling price is then worked out for you).'; return; }
  let r = await api('/api/part_quick', body);
  if (!r.ok && r.data.need === 'confirm') {
    if (!(await askConfirm('Check the prices', r.data.warnings || []))) return;
    r = await api('/api/part_quick', Object.assign({confirmed: true}, body));
  }
  if (!r.ok) { $('np_err').textContent = r.data.error || 'Could not save the part.'; return; }
  $('np_err').textContent = ''; ['part_number', 'name', 'brand', 'category', 'cost', 'price', 'alt_numbers'].forEach(k => $('np_' + k).value = '');
  $('newpart').open = false;
  $('q').value = r.data.part.part_number; document.querySelector('input[name=mode][value=all]').checked = true;
  await search(true); await selectPart(r.data.part.id); $('qty').focus();
}
function openApprove(need, err) {
  $('ap_pw_box').hidden = need !== 'owner_password'; $('ap_reason_box').hidden = false;
  $('ap_title').textContent = need === 'owner_password' ? 'Approval needed' : 'Reason for the extra discount';
  $('ap_text').textContent = need === 'owner_password' ? (err || 'A price in this sale needs approval. The person approving types their password.') :
    'A price in this sale is below the lowest allowed price. Type why, so the owner can see it.';
  $('ap_err').textContent = err || ''; $('ap_pw').value = '';
  $('approve').dataset.need = need;
  if (!$('approve').open) $('approve').showModal();
  (need === 'owner_password' ? $('ap_pw') : $('ap_reason')).focus();
}

document.addEventListener('DOMContentLoaded', () => {
  loadOptions(0).then(() => search(true));
  $('searchbtn').onclick = () => search(true);
  $('q').addEventListener('keydown', e => { if (e.key === 'Enter') search(true); });
  document.querySelectorAll('input[name=mode]').forEach(r => r.onchange = () => { $('q').focus(); if ($('q').value) search(true); });
  $('make').onchange = () => { $('model').value = ''; $('engine').value = ''; loadOptions(1).then(() => search(true)); };
  $('model').onchange = () => { $('engine').value = ''; loadOptions(2).then(() => search(true)); };
  ['engine', 'brand', 'category'].forEach(id => $(id).onchange = () => search(true));
  $('clear').onclick = () => { selected = null; $('q').value = ''; ['make', 'model', 'engine', 'brand', 'category'].forEach(id => $(id).value = ''); loadOptions(1).then(() => search(true)); $('q').focus(); };
  $('prev').onclick = () => { if (page > 1) { page--; search(false); } };
  $('next').onclick = () => { if (page * PER < total) { page++; search(false); } };
  $('results').onclick = e => { const tr = e.target.closest('tr[data-id]'); if (tr) selectPart(Number(tr.dataset.id)); };
  $('compat').onclick = e => { const tr = e.target.closest('tr[data-id]'); if (tr) selectPart(Number(tr.dataset.id)); };
  $('qty').oninput = verdict; $('price').oninput = verdict;
  $('add').onclick = addToCart;
  $('price').addEventListener('keydown', e => { if (e.key === 'Enter') addToCart(); });
  $('clearcart').onclick = () => { cart = []; saleToken = null; renderCart(); };
  $('cart').onclick = e => { const b = e.target.closest('button[data-i]'); if (b) { cart.splice(Number(b.dataset.i), 1); saleToken = null; renderCart(); } };
  $('record').onclick = () => record();
  $('quote').onclick = () => { if (!cart.length) return alertBar('Add something to the cart first.'); $('quote_cart').value = JSON.stringify(cart.map(l => ({part_id: l.part.id, qty: l.qty, price: l.price}))); $('quote_customer').value = $('customer').value; $('quoteform').submit(); };
  $('miss').onclick = async () => { if (selected) { await api('/api/miss', {part_id: selected.id}); $('miss').disabled = true; $('miss').textContent = 'Noted for the owner'; } };
  $('shelf_skip').onclick = () => $('shelf').close();
  $('shelf_ok').onclick = saveShelf;
  $('shelf_rows').addEventListener('keydown', e => { if (e.key === 'Enter') { e.preventDefault(); saveShelf(); } });
  $('np_save').onclick = saveNewPart;
  $('ap_cancel').onclick = () => $('approve').close();
  $('ap_ok').onclick = async () => {
    const need = $('approve').dataset.need, reason = $('ap_reason').value.trim(), pw = $('ap_pw').value;
    if (need === 'reason' && !reason) { $('ap_err').textContent = 'Type the reason.'; return; }
    if (need === 'owner_password' && !pw) { $('ap_err').textContent = 'Type the password.'; return; }
    $('approve').close();
    if (await record(Object.assign({}, pendingExtra, {reason, owner_password: pw}))) { $('ap_reason').value = ''; }
  };
  loadCart(); renderCart(); verdict();
});
