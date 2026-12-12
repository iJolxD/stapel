{
const {esc, api, toast, ago, logo, sitesBase, VIS} = Stapel;
const $ = s => document.querySelector(s);
$('#brand').insertAdjacentHTML('afterbegin', logo);

let slug = decodeURIComponent(location.pathname.split('/').filter(Boolean)[1] || '');
let st = null, files = [], entry = '', sel = null, open = new Set(['']), dirty = false, view = 'preview';
const enc = p => p.split('/').map(encodeURIComponent).join('/');
const A = p => `/api/stacks/${encodeURIComponent(slug)}${p}`;
const siteUrl = (p = '') => `${sitesBase(st && st.sites_port)}/w/${encodeURIComponent(slug)}/${enc(p)}`;
const ext = p => (p.split('.').pop() || '').toLowerCase();
const isText = p => ['html', 'htm', 'css', 'js', 'mjs', 'json', 'txt', 'md', 'xml', 'svg', 'csv', 'php', 'shtml', 'htaccess'].includes(ext(p));
const isImg = p => ['png', 'jpg', 'jpeg', 'gif', 'webp', 'svg', 'bmp', 'ico', 'avif'].includes(ext(p));
const isHtml = p => ['html', 'htm', 'shtml'].includes(ext(p));
const size = b => b < 1024 ? `${b} B` : b < 1048576 ? `${(b / 1024).toFixed(b < 10240 ? 1 : 0)} KB` : `${(b / 1048576).toFixed(1)} MB`;
const isDir = p => p === '' || files.some(f => f.path.startsWith(p + '/'));
const curDir = () => !sel ? '' : sel.dir ? sel.path : sel.path.split('/').slice(0, -1).join('/');

/* ---------- Laden ---------- */
async function load(keep) {
  try {
    if (!st) st = await api(A(''));
    const r = await api(A('/files'));
    files = r.files; entry = r.entry;
  } catch (e) {
    document.body.innerHTML = `<div class="msg"><div><h1>Nicht verfügbar</h1><p>${esc(e.message)}</p><p><a class="ui" href="/login?next=${encodeURIComponent(location.pathname)}">Anmelden</a> <a class="ui" href="/">Zur Bibliothek</a></p></div></div>`;
    return;
  }
  if (sel && !keep && !(sel.dir ? isDir(sel.path) : files.some(f => f.path === sel.path))) sel = null;
  renderTop(); renderTree(); if (!keep) renderPane();
}
function renderTop() {
  document.title = `${st.name} – Stapel`;
  $('#crumb').innerHTML = `<a href="/" style="text-decoration:none">Bibliothek</a> / <b>${esc(st.name)}</b>`;
  $('#openSite').href = siteUrl();
  const d = curDir();
  $('#target').innerHTML = `Ziel für Uploads: <b>/${esc(d)}</b>`;
  $('#foot').textContent = `${files.length} ${files.length === 1 ? 'Datei' : 'Dateien'} · ${size(files.reduce((a, f) => a + f.size, 0))} · geändert ${ago(st.updated || Date.now() / 1000)}`;
}

/* ---------- Dateibaum ---------- */
function tree() {
  const root = {dirs: {}, files: []};
  for (const f of files) {
    const parts = f.path.split('/'); let n = root;
    parts.slice(0, -1).forEach((p, i) => { n = n.dirs[p] ||= {dirs: {}, files: [], path: parts.slice(0, i + 1).join('/')}; });
    n.files.push(f);
  }
  return root;
}
function icon(p) {
  const e = ext(p);
  if (isHtml(p)) return '<span class="ico html">HTML</span>';
  if (isImg(p)) return '<span class="ico img">BILD</span>';
  if (e === 'css') return '<span class="ico css">CSS</span>';
  if (['js', 'mjs'].includes(e)) return '<span class="ico js">JS</span>';
  return `<span class="ico">${esc(e.slice(0, 4).toUpperCase() || 'DATEI')}</span>`;
}
function renderTree() {
  const rows = [];
  const walk = (n, depth) => {
    Object.keys(n.dirs).sort((a, b) => a.localeCompare(b, 'de')).forEach(k => {
      const d = n.dirs[k], o = open.has(d.path);
      rows.push(`<button class="row${sel && sel.dir && sel.path === d.path ? ' on' : ''}" data-dir="${esc(d.path)}" style="padding-left:${8 + depth * 16}px"><span class="ico dir">${o ? '▾' : '▸'}</span><span class="nm">${esc(k)}</span></button>`);
      if (o) walk(d, depth + 1);
    });
    n.files.sort((a, b) => a.path.localeCompare(b.path, 'de')).forEach(f => {
      const name = f.path.split('/').pop();
      rows.push(`<button class="row${sel && !sel.dir && sel.path === f.path ? ' on' : ''}" data-file="${esc(f.path)}" style="padding-left:${8 + depth * 16}px">${icon(f.path)}<span class="nm">${esc(name)}${f.path === entry ? ' <small style="opacity:.6">· Start</small>' : ''}</span><span class="sz">${size(f.size)}</span></button>`);
    });
  };
  walk(tree(), 0);
  $('#tree').innerHTML = rows.join('') || '<p class="info" style="padding:20px">Noch keine Dateien.</p>';
}
$('#tree').addEventListener('click', ev => {
  const d = ev.target.closest('[data-dir]'), f = ev.target.closest('[data-file]');
  if (!d && !f) return;
  if (!leaveOk()) return;
  if (d) { const p = d.dataset.dir; if (sel && sel.dir && sel.path === p) open.has(p) ? open.delete(p) : open.add(p); else open.add(p); sel = {dir: true, path: p}; }
  else { sel = {dir: false, path: f.dataset.file}; view = 'preview'; }
  renderTop(); renderTree(); renderPane();
});

/* ---------- Ansicht rechts ---------- */
function renderPane() {
  const ph = $('#phead'), pb = $('#pbody'); dirty = false; status('');
  if (!sel) {
    ph.innerHTML = `<h2>${esc(st.name)}</h2><span class="status">Vorschau der Startseite</span>`;
    pb.innerHTML = entry ? `<iframe src="${siteUrl(entry)}" title="Vorschau"></iframe>` : '<p class="info">Noch keine HTML-Seite. Lade eine <b>index.html</b> hoch oder leg eine neue Datei an.</p>';
    return;
  }
  if (sel.dir) {
    const n = files.filter(f => f.path.startsWith(sel.path + '/')).length;
    ph.innerHTML = `<h2>/${esc(sel.path)}/</h2><button class="ui" data-do="rename">Umbenennen / Verschieben</button><button class="ui danger" data-do="delete">Löschen</button>`;
    pb.innerHTML = `<p class="info">Ordner mit <b>${n}</b> ${n === 1 ? 'Datei' : 'Dateien'}.<br>Uploads landen jetzt in diesem Ordner.</p>`;
    return;
  }
  const p = sel.path, f = files.find(x => x.path === p) || {size: 0};
  const text = isText(p), html = isHtml(p);
  ph.innerHTML = `<h2>${esc(p)}</h2>
    ${html ? `<div class="seg"><button data-view="preview" class="${view === 'preview' ? 'on' : ''}">Vorschau</button><button data-view="code" class="${view === 'code' ? 'on' : ''}">Code</button></div>` : ''}
    ${text && (!html || view === 'code') ? '<button class="ui pri" data-do="save">Speichern</button>' : ''}
    <a class="ui" href="${siteUrl(p)}" target="_blank" rel="noopener">Öffnen ↗</a>
    <button class="ui" data-do="rename">Umbenennen</button><button class="ui danger" data-do="delete">Löschen</button>`;
  if (html && view === 'preview') pb.innerHTML = `<iframe src="${siteUrl(p)}" title="Vorschau"></iframe>`;
  else if (text) { pb.innerHTML = '<textarea id="code" spellcheck="false" aria-label="Quelltext">Lädt …</textarea>'; loadText(p); }
  else if (isImg(p)) { pb.innerHTML = `<div class="imgv"><img src="${siteUrl(p)}" alt=""></div>`; const im = pb.querySelector('img'); im.onload = () => status(`${im.naturalWidth} × ${im.naturalHeight} px · ${size(f.size)}`); }
  else pb.innerHTML = `<p class="info"><b>${esc(p.split('/').pop())}</b><br>${size(f.size)} – diese Datei lässt sich hier nicht anzeigen.</p>`;
}
async function loadText(p) {
  try {
    const r = await api(A(`/file?path=${encodeURIComponent(p)}`));
    const ta = $('#code'); if (!ta || sel?.path !== p) return;
    ta.value = r.content; dirty = false;
    ta.addEventListener('input', () => { dirty = true; status('Ungespeichert'); });
  } catch (e) { toast(e.message); }
}
function status(t) { $('#status').textContent = t; }
function leaveOk() { return !dirty || confirm('Ungespeicherte Änderungen verwerfen?'); }
addEventListener('beforeunload', e => { if (dirty) e.preventDefault(); });

$('#phead').addEventListener('click', ev => {
  const v = ev.target.closest('[data-view]');
  if (v) { if (v.dataset.view === view || !leaveOk()) return; view = v.dataset.view; renderPane(); return; }
  const d = ev.target.closest('[data-do]')?.dataset.do;
  if (d === 'save') save(); else if (d === 'rename') rename(); else if (d === 'delete') del();
});
async function save() {
  const ta = $('#code'); if (!ta || !sel) return;
  try { await api(A('/file'), {method: 'PUT', json: {path: sel.path, content: ta.value}}); dirty = false; status('Gespeichert'); await load(true); }
  catch (e) { toast(e.message); }
}
async function rename() {
  const to = prompt(`Neuer Pfad für „${sel.path}“ (Ordner mit / trennen):`, sel.path);
  if (!to || to === sel.path) return;
  try { await api(A('/move'), {method: 'POST', json: {from: sel.path, to}}); sel = {dir: sel.dir, path: to.replace(/^\/+|\/+$/g, '')}; toast('Verschoben'); load(); }
  catch (e) { toast(e.message); }
}
async function del() {
  const what = sel.dir ? `den Ordner „${sel.path}“ mit allem Inhalt` : `„${sel.path}“`;
  if (!confirm(`${what[0].toUpperCase() + what.slice(1)} löschen? Eine Sicherung von vorher findest du unter Einstellungen → Sicherungen.`)) return;
  try { await api(A(`/file?path=${encodeURIComponent(sel.path)}`), {method: 'DELETE'}); sel = null; toast('Gelöscht'); load(); }
  catch (e) { toast(e.message); }
}
document.addEventListener('keydown', ev => {
  if ((ev.metaKey || ev.ctrlKey) && ev.key.toLowerCase() === 's' && $('#code')) { ev.preventDefault(); save(); }
  if (ev.key === 'Tab' && ev.target.id === 'code') { ev.preventDefault(); ev.target.setRangeText('  ', ev.target.selectionStart, ev.target.selectionEnd, 'end'); ev.target.dispatchEvent(new Event('input')); }
  if (ev.key === 'Escape') closeOv();
});

/* ---------- Hochladen ---------- */
async function upload(list, {unzip = false} = {}) {
  if (!list.length) return;
  const fd = new FormData(), dir = curDir();
  list.forEach(([file, path]) => { fd.append('files', file); fd.append('paths', path || file.name); });
  fd.append('dir', dir); fd.append('unzip', unzip ? 'true' : 'false');
  status(`Lade ${list.length} ${list.length === 1 ? 'Datei' : 'Dateien'} hoch …`);
  try {
    const r = await api(A('/files'), {method: 'POST', body: fd});
    status(''); toast(`${r.count} ${r.count === 1 ? 'Datei' : 'Dateien'} hochgeladen nach /${dir}`);
    if (dir) open.add(dir);
    list.forEach(([, p]) => { const parts = (dir ? dir + '/' : '') + (p || ''); parts.split('/').slice(0, -1).reduce((a, s) => { const x = a ? a + '/' + s : s; open.add(x); return x; }, ''); });
    load(true).then(() => { if (!sel) renderPane(); });
  } catch (e) { status(''); toast(e.message); }
}
$('#upFiles').addEventListener('change', e => { upload([...e.target.files].map(f => [f, f.name])); e.target.value = ''; });
$('#upDir').addEventListener('change', e => { upload([...e.target.files].filter(f => !f.name.startsWith('.')).map(f => [f, f.webkitRelativePath || f.name])); e.target.value = ''; });
$('#upZip').addEventListener('change', e => { upload([...e.target.files].map(f => [f, f.name]), {unzip: true}); e.target.value = ''; });

// Ziehen & Ablegen, auch ganze Ordner aus dem Finder
const tr = $('#tree');
['dragenter', 'dragover'].forEach(t => tr.addEventListener(t, e => { e.preventDefault(); tr.classList.add('over'); }));
['dragleave', 'drop'].forEach(t => tr.addEventListener(t, e => { e.preventDefault(); if (t === 'drop' || !tr.contains(e.relatedTarget)) tr.classList.remove('over'); }));
tr.addEventListener('drop', async e => {
  const entries = [...e.dataTransfer.items].map(i => i.webkitGetAsEntry && i.webkitGetAsEntry()).filter(Boolean);
  const out = [];
  const readAll = r => new Promise(res => { const acc = []; const next = () => r.readEntries(b => { if (!b.length) res(acc); else { acc.push(...b); next(); } }); next(); });
  const walk = async (en, prefix) => {
    if (en.name.startsWith('.')) return;
    if (en.isFile) out.push([await new Promise(r => en.file(r)), prefix + en.name]);
    else for (const c of await readAll(en.createReader())) await walk(c, prefix + en.name + '/');
  };
  if (entries.length) { for (const en of entries) await walk(en, ''); }
  else out.push(...[...e.dataTransfer.files].map(f => [f, f.name]));
  upload(out);
});

$('#newFile').onclick = async () => {
  const d = curDir(), name = prompt(`Name der neuen Datei in /${d}:`, 'seite.html'); if (!name) return;
  const path = (d ? d + '/' : '') + name.replace(/^\/+/, '');
  if (files.some(f => f.path === path)) { toast('Die Datei gibt es schon'); return; }
  const content = isHtml(path) ? `<!DOCTYPE html>\n<html lang="de">\n<head>\n<meta charset="utf-8">\n<title>${name.replace(/\.[^.]+$/, '')}</title>\n</head>\n<body>\n\n</body>\n</html>\n` : '';
  try { await api(A('/file'), {method: 'PUT', json: {path, content}}); sel = {dir: false, path}; view = 'code'; load(); } catch (e) { toast(e.message); }
};
$('#newDir').onclick = async () => {
  const d = curDir(), name = prompt(`Name des neuen Ordners in /${d}:`); if (!name) return;
  const path = (d ? d + '/' : '') + name.replace(/^\/+|\/+$/g, '');
  // Leere Ordner zeigt der Baum nicht – deshalb gleich als Ziel auswählen
  try { await api(A('/folder'), {method: 'POST', json: {path}}); sel = {dir: true, path}; open.add(path); renderTop(); renderPane(); toast(`Ordner angelegt – Uploads landen jetzt in /${path}`); } catch (e) { toast(e.message); }
};

/* ---------- Einstellungen & Sicherungen ---------- */
const openOv = s => { closeOv(); $(s).classList.add('on'); };
function closeOv() { document.querySelectorAll('.ov.on').forEach(o => o.classList.remove('on')); }
document.querySelectorAll('.ov').forEach(o => o.addEventListener('click', e => { if (e.target === o || e.target.closest('[data-close]')) closeOv(); }));
function fillSettings() {
  $('#sName').value = st.name; $('#sDesc').value = st.description || ''; $('#sSlug').value = st.slug;
  $('#sSlug').disabled = !st.can_manage; $('#sVis').hidden = !st.can_manage;
  $('#sOwner').textContent = st.can_manage ? '' : `Gehört ${st.owner_name} · ${VIS[st.visibility]}`;
  document.querySelectorAll('#sVis button').forEach(b => b.classList.toggle('on', b.dataset.v === st.visibility));
  $('#sUrl').value = siteUrl(); $('#expBtn').href = A('/export');
}
$('#setBtn').onclick = () => { fillSettings(); openOv('#setOv'); };
async function saveMeta(o) {
  try {
    const m = await api(A(''), {method: 'PUT', json: o});
    const moved = m.slug !== st.slug; Object.assign(st, m); slug = m.slug;
    if (moved) history.replaceState(null, '', `/site/${encodeURIComponent(slug)}`);
    fillSettings(); renderTop(); if (moved) renderPane(); toast('Gespeichert');
  } catch (e) { toast(e.message); }
}
$('#sName').addEventListener('change', e => saveMeta({name: e.target.value}));
$('#sDesc').addEventListener('change', e => saveMeta({description: e.target.value}));
$('#sSlug').addEventListener('change', e => saveMeta({slug: e.target.value}));
$('#sVis').addEventListener('click', e => { const b = e.target.closest('[data-v]'); if (b) saveMeta({visibility: b.dataset.v}); });
$('#sCopy').onclick = async () => { try { await navigator.clipboard.writeText($('#sUrl').value); toast('Link kopiert'); } catch (e) { $('#sUrl').select(); } };
$('#replZip').addEventListener('change', async e => {
  const f = e.target.files[0]; e.target.value = ''; if (!f) return;
  if (!confirm(`Die ganze Website durch „${f.name}“ ersetzen? Die jetzige Fassung wird vorher gesichert.`)) return;
  const fd = new FormData(); fd.append('file', f);
  try { const r = await api(A('/replace'), {method: 'POST', body: fd}); closeOv(); sel = null; toast(`Ersetzt – ${r.count} Dateien`); load(); } catch (err) { toast(err.message); }
});
$('#toCards').onclick = async () => {
  try { const s = await api(A('/to-cards'), {method: 'POST'}); location.href = `/s/${encodeURIComponent(s.slug)}`; } catch (e) { toast(e.message); }
};
async function openBackups() {
  openOv('#bkOv');
  try {
    const b = await api(A('/backups'));
    $('#bkList').innerHTML = b.length ? b.map(x => `<li><span>${new Date(x.created * 1000).toLocaleString('de-DE', {dateStyle: 'medium', timeStyle: 'short'})} <small>· ${x.count} Dateien · ${size(x.size)}${x.note ? ' · ' + esc(x.note) : ''}</small></span><button class="ui" data-restore="${esc(x.id)}">Wiederherstellen</button></li>`).join('') : '<li>Noch keine Sicherungen.</li>';
  } catch (e) { toast(e.message); }
}
$('#bkBtn').onclick = openBackups;
$('#bkSave').onclick = async () => { try { await api(A('/backups'), {method: 'POST', json: {note: $('#bkNote').value}}); $('#bkNote').value = ''; toast('Gesichert'); openBackups(); } catch (e) { toast(e.message); } };
$('#bkList').addEventListener('click', async e => {
  const b = e.target.closest('[data-restore]'); if (!b) return;
  if (!confirm('Diese Sicherung wiederherstellen? Der jetzige Stand wird vorher selbst gesichert.')) return;
  try { await api(A(`/backups/${encodeURIComponent(b.dataset.restore)}/restore`), {method: 'POST'}); closeOv(); sel = null; toast('Wiederhergestellt'); load(); } catch (err) { toast(err.message); }
});

load();
}
