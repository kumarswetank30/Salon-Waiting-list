let deskKey = sessionStorage.getItem('deskKey');
if (deskKey === null) { deskKey = prompt('Desk key') || ''; sessionStorage.setItem('deskKey', deskKey); }
let d = null;

const showAlert = msg => { $('#alert').textContent = msg || ''; $('#alert').classList.toggle('on', !!msg); };
const at = (iso, o) => when(iso, d.tz, o);
const minsLeft = iso => Math.max(0, Math.ceil((new Date(iso) - Date.now()) / 60000));
const initials = name => esc(name.split(/\s+/).slice(0, 2).map(w => w[0] || '').join('').toUpperCase());
const labels = { open: 'Open', held: 'Offer out', booked: 'Booked' };

function slotCard(s) {
  const hold = d.holds.find(h => h.slot_id === s.id);
  let inner = '';
  if (s.status === 'open') {
    inner = s.matches.length
      ? `<ol class="line">${s.matches.map(g => `<li><span class="place">${g.place}</span>
          <div><span class="who">${esc(g.name)}</span> <span class="m">${esc(g.contact)}</span>
          <div class="m">${esc(g.service)} · ${esc(g.why.join(' · '))}</div>
          ${g.note ? `<div class="m">“${esc(g.note)}”</div>` : ''}</div>
          <button data-offer="${s.id}:${g.id}">Offer</button></li>`).join('')}</ol>`
      : '<p class="m" style="margin:.8rem 0 0">Nobody on the list fits this slot yet.</p>';
  }
  if (hold) {
    inner = `<div class="offerbox">${hold.status === 'held'
      ? `Offered to <b>${esc(hold.name)}</b> (${esc(hold.contact)}). ${minsLeft(hold.expires)} min left to answer.`
      : `<b>${esc(hold.name)}</b> said yes. Add the booking to your calendar, then confirm below.`}
      <div class="row" style="margin-top:.6rem">${hold.status === 'accepted' ? `<button data-confirm="${hold.id}">Booked in calendar</button>` : ''}
      <button class="quiet" data-release="${hold.id}">Release</button></div></div>`;
  }
  return `<div class="slot"><div class="when"><small>${esc(at(s.start, { weekday: 'short' }))}</small>
      <b>${esc(at(s.start, { day: 'numeric' }))}</b><small>${esc(at(s.start, { month: 'short' }))}</small>
      <small style="margin-top:.4rem">${esc(at(s.start, { hour: 'numeric', minute: '2-digit' }))}</small></div>
    <div class="body"><div class="top"><span><span class="who">${esc(s.stylist)}</span> <span class="m">${s.minutes} min</span></span>
      <span><span class="pill ${s.status}">${labels[s.status]}</span>
      ${s.status === 'booked' ? '' : `<button class="quiet" style="padding:.3rem .8rem;margin-left:.4rem" data-cancel="${s.id}">Cancel slot</button>`}</span></div>${inner}</div></div>`;
}

async function refresh() {
  try { d = await call('/api/desk', undefined, deskKey); showAlert(''); }
  catch (e) {
    if (e.status === 401) sessionStorage.removeItem('deskKey');
    showAlert(e.status === 401 ? 'That desk key was wrong. Reload the page to try again.' : e.message);
    $('#sub').textContent = 'Not connected';
    return;
  }
  document.title = d.salon + ' · desk';
  $('#title').textContent = d.salon;
  $('#sub').textContent = 'Live · times in ' + d.tz;
  $('#tz').textContent = '(' + d.tz + ')';
  $('#ranking').textContent = d.ranking;
  $('#link').textContent = (API || location.origin) + '/';

  const waitingNow = d.waiting.filter(g => g.status === 'waiting').length;
  const counts = [[waitingNow, 'Waiting'], [d.slots.filter(s => s.status === 'open').length, 'Open slots'],
                  [d.holds.filter(h => h.status === 'held').length, 'Offers out'],
                  [d.holds.filter(h => h.status === 'accepted').length, 'To confirm']];
  $('#stats').innerHTML = counts.map(([n, l]) => `<div class="stat"><b>${n}</b><span>${l}</span></div>`).join('');

  if (!$('#stylist').options.length)
    $('#stylist').innerHTML = d.stylists.map(s => `<option value="${s.id}">${esc(s.name)} (${esc(s.skills.join(', '))})</option>`).join('');

  $('#slotcount').textContent = d.slots.length ? d.slots.length + ' total' : '';
  $('#slots').innerHTML = d.slots.map(slotCard).join('') ||
    '<div class="empty">No slots yet. When someone cancels, open their time with the form on the right.</div>';

  $('#waitcount').textContent = d.waiting.length ? d.waiting.length + ' guests' : '';
  $('#waiting').innerHTML = d.waiting.length
    ? `<div class="table"><table><tr><th>#</th><th>Guest</th><th>Service</th><th>Stylist</th><th>Earliest arrival</th><th>Last invited</th></tr>
      ${d.waiting.map(g => `<tr><td>${g.id}</td><td><span class="av">${initials(g.name)}</span><b>${esc(g.name)}</b> <span class="m">${esc(g.contact)}</span></td>
        <td>${esc(g.service)} <span class="m">${g.minutes} min</span></td><td>${esc(g.stylist)}</td>
        <td>${esc(at(g.earliest, { weekday: 'short', day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit' }))}</td>
        <td>${g.last_invited ? esc(at(g.last_invited, { day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit' })) : '<span class="m">never</span>'}
        ${g.status === 'held' ? '<span class="pill held">offer out</span>' : ''}</td></tr>`).join('')}</table></div>`
    : '<div class="empty">Nobody is waiting. Share the guest link from the panel on the right.</div>';
}

async function act(path, body) {
  try { await call(path, body, deskKey); } catch (e) { showAlert(e.message); }
  refresh();
}

document.addEventListener('click', e => {
  const t = e.target, ds = t.dataset;
  if (ds.offer) { const [slot, entry] = ds.offer.split(':'); act('/api/desk/offer', { slot_id: +slot, entry_id: +entry }); }
  if (ds.confirm) act('/api/desk/confirm', { hold_id: +ds.confirm });
  if (ds.release) act('/api/desk/release', { hold_id: +ds.release });
  if (ds.cancel && confirm('Cancel this slot? Anyone holding it goes back on the list.')) act('/api/desk/cancel-slot', { slot_id: +ds.cancel });
  if (t.id === 'open') act('/api/desk/slot', { stylist_id: +$('#stylist').value, start_local: $('#start').value, minutes: +$('#minutes').value });
  if (t.id === 'advance') act('/api/desk/advance', {});
  if (t.id === 'copy') { navigator.clipboard?.writeText($('#link').textContent); t.textContent = 'Copied'; }
});

refresh();
setInterval(refresh, 15000);