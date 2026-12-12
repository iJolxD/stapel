{
const {esc, api, toast, ago, VIS, miniHTML, logo, sitesBase} = Stapel;
const $ = s => document.querySelector(s);
$('#brand').insertAdjacentHTML('afterbegin', logo);
let me = null, sitesPort = 8001, list = [], filter = 'all', menuFor = null, tplSel = 'blank', upFile = null;

async function load() {
  const m = await api('/api/me'); me = m.user; sitesPort = m.sites_port;
  $('#adminBtns').style.display = me ? 'contents' : 'none'; $('#loginBtn').hidden = !!me; $('#filter').hidden = !me;
  if (me) $('#meBtn').textContent = me.name;
  $('#sub').textContent = me ? 'Deine Stacks und Websites – und alles, was ihr gemeinsam habt.' : 'Öffentliche Stacks zum Durchklicken.';
  list = await api('/api/stacks');
  render();
}
function render() {
  const q = $('#q').value.trim().toLowerCase();
  const items = list.filter(s => {
    if (filter === 'archived' ? !s.archived : s.archived) return false;
    if (filter === 'mine' && !s.mine) return false;
    if (filter === 'shared' && s.visibility !== 'shared') return false;
    if (filter === 'public' && !['public', 'unlisted'].includes(s.visibility)) return false;
    return !q || (s.name + ' ' + s.description).toLowerCase().includes(q);
  });
  $('#grid').innerHTML = items.length ? items.map(s => `
    <a class="tile" href="${s.kind === 'site' ? `${sitesBase(sitesPort)}/w/${esc(s.slug)}/` : `/s/${esc(s.slug)}`}">
      ${s.kind === 'site' ? `<div class="card mini sitethumb"><iframe src="${sitesBase(sitesPort)}/w/${esc(s.slug)}/" loading="lazy" sandbox="allow-same-origin" tabindex="-1" scrolling="no" title=""></iframe></div>` : miniHTML(s.first)}
      ${me ? `<button class="more" data-menu="${esc(s.slug)}" aria-label="Aktionen für ${esc(s.name)}">⋯</button>` : ''}
      <h2>${esc(s.name)}</h2>
      <div class="mt">${s.kind === 'site' ? `Website · ${s.count} ${s.count === 1 ? 'Datei' : 'Dateien'}` : `${s.count} ${s.count === 1 ? 'Karte' : 'Karten'}`} · ${ago(s.updated)}${s.updated_by_name && me && s.updated_by !== me.id ? ` von ${esc(s.updated_by_name)}` : ''}${me ? ` <span class="badge ${esc(s.visibility)}">${VIS[s.visibility] || ''}</span>` : ''}</div>
      ${me && !s.mine && s.owner_name ? `<div class="mt">gehört ${esc(s.owner_name)}</div>` : ''}
      ${s.description ? `<p class="desc">${esc(s.description)}</p>` : ''}
    </a>`).join('') : `<p class="emptyl">${q ? 'Nichts gefunden.' : me ? 'Hier ist noch nichts – leg einen Stack an oder lade HTML-Seiten hoch.' : 'Noch keine öffentlichen Stacks.'}</p>`;
  document.querySelectorAll('.sitethumb').forEach(n => thumbRO.observe(n));
}
const thumbRO = new ResizeObserver(es => es.forEach(e => e.target.style.setProperty('--s', e.contentRect.width / 1280)));
$('#q').addEventListener('input', render);
$('#filter').addEventListener('click', e => { const b = e.target.closest('[data-f]'); if (!b) return; filter = b.dataset.f;
  document.querySelectorAll('#filter button').forEach(x => x.classList.toggle('on', x === b)); render(); });

// Kontextmenü
const menu = $('#menu');
$('#grid').addEventListener('click', e => {
  const b = e.target.closest('[data-menu]'); if (!b) return;
  e.preventDefault(); menuFor = list.find(s => s.slug === b.dataset.menu);
  const r = b.getBoundingClientRect();
  const site = menuFor.kind === 'site';
  const ed = menuFor.can_edit, mg = menuFor.can_manage;
  menu.innerHTML = (site ? (ed ? `<a href="/site/${esc(menuFor.slug)}">Dateien verwalten</a>` : '') + `<a href="${sitesBase(sitesPort)}/w/${esc(menuFor.slug)}/" target="_blank" rel="noopener">Website öffnen ↗</a>`
      : ed ? `<a href="/s/${esc(menuFor.slug)}?edit=1">Bearbeiten</a>` : '') + `<button data-a="dup">Duplizieren</button>`
    + (ed ? `<a href="/api/stacks/${esc(menuFor.slug)}/export">Exportieren (.zip)</a>` : '')
    + (mg ? `<button data-a="arch">${menuFor.archived ? 'Aus Archiv holen' : 'Archivieren'}</button><button data-a="del" class="danger">Löschen …</button>` : '');
  menu.classList.add('on');
  menu.style.top = Math.min(r.bottom + 6, innerHeight - menu.offsetHeight - 10) + 'px';
  menu.style.left = Math.max(10, Math.min(r.right - menu.offsetWidth, innerWidth - menu.offsetWidth - 10)) + 'px';
});
document.addEventListener('click', e => { if (!e.target.closest('#menu,[data-menu]')) menu.classList.remove('on'); });
menu.addEventListener('click', async e => {
  const a = e.target.closest('[data-a]')?.dataset.a; if (!a) return; menu.classList.remove('on');
  try {
    if (a === 'dup') { await api(`/api/stacks/${menuFor.slug}/duplicate`, {method: 'POST'}); toast('Dupliziert'); }
    if (a === 'arch') { await api(`/api/stacks/${menuFor.slug}`, {method: 'PUT', json: {archived: !menuFor.archived}}); toast(menuFor.archived ? 'Wiederhergestellt' : 'Archiviert'); }
    if (a === 'del') { $('#delName').textContent = menuFor.name; open('#delOv'); return; }
    load();
  } catch (err) { toast(err.message); }
});
$('#delGo').onclick = async () => { try { await api(`/api/stacks/${menuFor.slug}`, {method: 'DELETE'}); closeAll(); toast('Gelöscht'); load(); } catch (e) { toast(e.message); } };

// Dialoge
const open = s => { closeAll(); $(s).classList.add('on'); };
function closeAll() { document.querySelectorAll('.ov.on').forEach(o => o.classList.remove('on')); }
document.querySelectorAll('.ov').forEach(o => o.addEventListener('click', e => { if (e.target === o || e.target.closest('[data-close]')) closeAll(); }));
document.addEventListener('keydown', e => { if (e.key === 'Escape') { closeAll(); menu.classList.remove('on'); } });

$('#newBtn').onclick = () => { open('#newOv'); $('#newName').value = ''; $('#newName').focus(); };
$('#tpl').addEventListener('click', e => { const b = e.target.closest('[data-t]'); if (!b) return; tplSel = b.dataset.t;
  document.querySelectorAll('#tpl button').forEach(x => x.classList.toggle('on', x === b)); });
$('#newForm').addEventListener('submit', async e => { e.preventDefault();
  try { const s = await api('/api/stacks', {method: 'POST', json: {name: $('#newName').value, template: tplSel}}); location.href = s.kind === 'site' ? `/site/${s.slug}` : `/s/${s.slug}?edit=1`; }
  catch (err) { toast(err.message); } });

$('#upBtn').onclick = () => { upFile = null; $('#drop').firstChild.textContent = 'Datei hierher ziehen oder '; $('#upMsg').textContent = ''; $('#upCode').value = ''; open('#upOv'); };
const setFile = f => { upFile = f; $('#drop').firstChild.textContent = f ? `${f.name} (${Math.round(f.size / 1024)} KB) – ` : 'Datei hierher ziehen oder '; };
$('#upFile').addEventListener('change', e => setFile(e.target.files[0]));
const drop = $('#drop');
['dragenter', 'dragover'].forEach(t => drop.addEventListener(t, e => { e.preventDefault(); drop.classList.add('over'); }));
['dragleave', 'drop'].forEach(t => drop.addEventListener(t, e => { e.preventDefault(); drop.classList.remove('over'); }));
drop.addEventListener('drop', e => setFile(e.dataTransfer.files[0]));
$('#upGo').onclick = async () => {
  const fd = new FormData();
  if ($('#upCode').value.trim()) fd.append('code', $('#upCode').value.trim());
  else if (upFile) fd.append('file', upFile);
  else { $('#upMsg').textContent = 'Bitte Datei wählen oder Code einfügen.'; return; }
  fd.append('name', $('#upName').value.trim());
  fd.append('mode', document.querySelector('input[name=upMode]:checked').value);
  $('#upMsg').textContent = 'Wird importiert …'; $('#upGo').disabled = true;
  try { const s = await api('/api/import', {method: 'POST', body: fd}); location.href = s.kind === 'site' ? `/site/${s.slug}` : `/s/${s.slug}`; }
  catch (e) { $('#upMsg').textContent = e.message; }
  finally { $('#upGo').disabled = false; }
};

load().catch(e => toast(e.message));
}
