let lines = [], found = [];
async function find() {
  const q = $('q').value.trim();
  const r = await api('/api/parts?per=8&mode=all&q=' + encodeURIComponent(q));
  if (!r.ok) return;
  found = r.data.rows;
  $('found').innerHTML = found.length ? found.map((p, i) => `<tr data-i="${i}"><td>${esc(p.part_number)}</td><td>${esc(p.name)}</td>
    <td>${esc(p.brand)}</td><td class="c">${stockText(p)}</td><td class="n">${num(p.cost)}</td><td class="c"><span class="btn sm">${i === 0 && q ? 'Add (Enter)' : 'Add'}</span></td></tr>`).join('')
    : `<tr><td colspan="6" class="empty">No part found. Use "Add a new part" below.</td></tr>`;
  $('more').textContent = r.data.total > 8 ? `Showing 8 of ${r.data.total}. Type more to narrow it down.` : '';
  if (!found.length && q && /\d{4}/.test(q) && !$('np_part_number').value) $('np_part_number').value = q.toUpperCase();
}
function addLine(p, qty, cost, focus) {
  let i = lines.findIndex(l => l.part.id === p.id);
  if (i >= 0) lines[i].qty += (qty || 1); else { lines.push({part: p, qty: qty || 1, unit_cost: cost === undefined || cost === null ? p.cost : cost}); i = lines.length - 1; }
  render();
  if (focus) { const el = $('lines').querySelector(`input[data-i="${i}"][data-k="qty"]`); if (el) { el.focus(); el.select(); } }
}
function render() {
  let tot = 0, units = 0;
  $('lines').innerHTML = lines.length ? lines.map((l, i) => { tot += l.qty * l.unit_cost; units += l.qty; return `<tr><td>${esc(l.part.part_number)}</td><td>${esc(l.part.name)}</td><td>${esc(l.part.brand)}</td>
    <td class="c"><input type="number" min="1" value="${l.qty}" data-i="${i}" data-k="qty" style="width:80px" aria-label="Quantity"></td>
    <td class="c"><input type="number" min="0" step="0.01" value="${num(l.unit_cost)}" data-i="${i}" data-k="unit_cost" style="width:110px" aria-label="Cost each"></td>
    <td class="n">${num(l.qty * l.unit_cost)}</td><td class="c"><button class="btn sm danger icononly" data-rm="${i}" aria-label="Remove">${ic('x')}</button></td></tr>`; }).join('')
    : `<tr><td colspan="7" class="empty">Nothing added yet. Search above and press Enter.</td></tr>`;
  $('tot').textContent = money(tot) + (units ? `  (${units} items)` : '');
}
function msg(t, cls) { const a = $('alert'); a.hidden = !t; a.className = 'flash ' + (cls || 'bad'); a.textContent = t; if (t) a.scrollIntoView({block: 'nearest'}); }
document.addEventListener('DOMContentLoaded', () => {
  const NOW = $('save').dataset.now === '1';
  $('q').addEventListener('input', () => { clearTimeout(window._t); window._t = setTimeout(find, 200); });
  $('q').addEventListener('keydown', async e => {
    if (e.key !== 'Enter') return;
    e.preventDefault(); clearTimeout(window._t); await find();
    if (found.length) { addLine(found[0], 1, undefined, true); $('q').value = ''; }
    else if ($('q').value.trim()) { $('newpart').open = true; $('np_name').focus(); }
  });
  $('found').onclick = e => { const tr = e.target.closest('tr[data-i]'); if (tr) addLine(found[Number(tr.dataset.i)], 1, undefined, true); };
  $('lines').addEventListener('change', e => { const i = e.target.dataset.i; if (i !== undefined) { const v = Math.max(0, parseFloat(e.target.value) || 0); lines[i][e.target.dataset.k] = e.target.dataset.k === 'qty' ? Math.round(v) : v; render(); } });
  $('lines').addEventListener('keydown', e => { if (e.key === 'Enter' && e.target.dataset.i !== undefined) { e.preventDefault(); e.target.dispatchEvent(new Event('change', {bubbles: true})); $('q').focus(); } });
  $('lines').onclick = e => { const b = e.target.closest('button[data-rm]'); if (b) { lines.splice(Number(b.dataset.rm), 1); render(); } };
  $('supplier').onchange = () => { const o = $('supplier').selectedOptions[0]; if (!NOW && o && o.dataset.lead) { const d = new Date(); d.setDate(d.getDate() + Number(o.dataset.lead)); $('expected').value = d.toISOString().slice(0, 10); } };
  $('np_save').onclick = async () => {
    const F = ['part_number', 'name', 'brand', 'factory_number', 'category', 'cost', 'price', 'alt_numbers'];
    const body = {}; F.forEach(k => body[k] = $('np_' + k).value);
    body.supplier_id = $('supplier').value;
    let r = await api('/api/part_quick', body);
    if (!r.ok && r.data.need === 'confirm') {
      if (!(await askConfirm('Check the prices', r.data.warnings || []))) return;
      r = await api('/api/part_quick', Object.assign({confirmed: true}, body));
    }
    if (!r.ok) { $('np_err').textContent = r.data.error; return; }
    $('np_err').textContent = ''; F.forEach(k => $('np_' + k).value = '');
    $('newpart').open = false; $('q').value = ''; addLine(r.data.part, 1, undefined, true);
  };
  $('ns_save').onclick = async () => {
    const body = {}; ['name', 'vat_number', 'phone', 'address'].forEach(k => body[k] = $('ns_' + k).value);
    const r = await api('/api/supplier_quick', body);
    if (!r.ok) { $('ns_err').textContent = r.data.error; return; }
    $('ns_err').textContent = ''; ['name', 'vat_number', 'phone', 'address'].forEach(k => $('ns_' + k).value = '');
    let o = [...$('supplier').options].find(x => x.value === String(r.data.id));
    if (!o) { o = new Option(r.data.name, r.data.id); o.dataset.lead = r.data.lead_days; $('supplier').add(o); }
    $('supplier').value = String(r.data.id); $('newsup').open = false; $('q').focus();
  };
  $('paste_go').onclick = async () => {
    const r = await api('/api/match_lines', {text: $('paste').value});
    if (!r.ok) { $('paste_out').innerHTML = `<div class="flash bad">${esc(r.data.error)}</div>`; return; }
    r.data.matched.forEach(m => addLine(m.part, m.qty, m.unit_cost, false));
    let html = `<div class="flash ${r.data.matched.length ? 'good' : 'warn'}">${r.data.matched.length} line(s) added. Check the quantities and costs below.</div>`;
    if (r.data.unmatched.length) html += `<div class="flash warn"><b>${r.data.unmatched.length} line(s) not added:</b><br>` + r.data.unmatched.map(u => `${esc(u.line)}: ${esc(u.why)}`).join('<br>') + '</div>';
    $('paste_out').innerHTML = html; $('paste').value = '';
  };
  $('save').onclick = async () => {
    $('save').disabled = true;
    const body = {supplier_id: $('supplier').value, order_date: $('order_date').value, expected_date: $('expected').value, notes: $('notes').value,
      receive_now: NOW, invoice_no: $('invoice_no') ? $('invoice_no').value : '', invoice_total: $('invoice_total') ? $('invoice_total').value : '',
      lines: lines.map(l => ({part_id: l.part.id, qty: l.qty, unit_cost: l.unit_cost}))};
    let r = await api('/api/order', body);
    if (!r.ok && r.data.need === 'confirm') {
      if (await askConfirm('Check before saving', r.data.warnings || [], NOW ? 'It is right, add to stock' : 'It is right, save the order')) r = await api('/api/order', Object.assign({confirmed: true}, body));
      else { $('save').disabled = false; return; }
    }
    if (r.ok) location.href = '/orders/' + r.data.order_id; else { $('save').disabled = false; msg(r.data.error); }
  };
  find(); render(); if ($('supplier').options.length === 2) $('supplier').selectedIndex = 1;
  $('q').focus();
});
