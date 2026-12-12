{
const {esc, api, toast, ago, VIS, paint, miniHTML, logo, okImg, sitesBase} = Stapel;
const $ = s => document.querySelector(s);
const uid = () => Math.random().toString(36).slice(2, 12);
const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
const snapv = v => Math.round(v * 2) / 2;
const reduce = matchMedia('(prefers-reduced-motion: reduce)').matches;
const SW = ['#ffffff', '#f3f1ec', '#e6edf5', '#fff6c2', '#e5efe4', '#f6e3df', '#1b1b1a', '#1f2d44'];
const DEF = {text: {w: 40, h: 14, text: 'Neuer Text', size: 'm'}, button: {w: 20, h: 10, label: 'Button', variant: 'solid', action: {k: 'next'}},
  link: {w: 38, h: 24, url: 'https://', title: 'Linktitel', desc: 'Kurzbeschreibung'}, image: {w: 30, h: 40, fit: 'cover'}};

const parts = location.pathname.split('/').filter(Boolean);
const embed = parts[0] === 'embed';
let slug = decodeURIComponent(parts[1] || '');
let st = null, D = null, cur = Math.max(0, (parseInt(parts[2]) || 1) - 1);
let admin = false, mode = 'browse', sel = null, hist = [], U = [], saveT = null, palSel = 0, palList = [], pick = 'insert';

$('#brand').insertAdjacentHTML('afterbegin', logo);
if (embed) { document.body.classList.add('embed'); const h = $('#home'); h.hidden = false; h.innerHTML = logo; h.target = '_blank'; }

const cards = () => D.cards;
const crd = () => { cur = clamp(cur, 0, cards().length - 1); return cards()[cur]; };
const selEl = () => sel && crd().els.find(e => e.id === sel);
const base = () => `${embed ? '/embed' : '/s'}/${encodeURIComponent(st.slug)}`;

/* ---------- Laden & Speichern ---------- */
async function load() {
  try { st = await api(`/api/stacks/${encodeURIComponent(slug)}`); }
  catch (e) {
    document.body.innerHTML = `<div class="msg"><div><h1>Nicht gefunden</h1><p>Diesen Stack gibt es nicht, oder er ist privat.</p><p><a class="ui" href="/login?next=${encodeURIComponent(location.pathname)}">Anmelden</a> <a class="ui" href="/">Zur Bibliothek</a></p></div></div>`;
    return;
  }
  if (st.kind === 'site') { location.replace(`${sitesBase(st.sites_port)}/w/${encodeURIComponent(st.slug)}/`); return; }
  D = st.data; admin = st.can_edit && !embed;
  $('#modes').hidden = !admin;
  if (admin && new URLSearchParams(location.search).get('edit')) mode = 'edit';
  history.replaceState({c: cur}, '', `${base()}/${cur + 1}`);
  render();
}
function status(t) { $('#status').textContent = t; }
function queueSave() {
  if (!admin) return;
  status('Ungespeichert …'); clearTimeout(saveT);
  saveT = setTimeout(async () => {
    try { await api(`/api/stacks/${encodeURIComponent(st.slug)}`, {method: 'PUT', json: {data: D}}); status('Gespeichert'); }
    catch (e) { status('Fehler beim Speichern'); toast(e.message); }
  }, 700);
}
async function saveMeta(o) {
  try {
    const m = await api(`/api/stacks/${encodeURIComponent(st.slug)}`, {method: 'PUT', json: o});
    Object.assign(st, {name: m.name, slug: m.slug, description: m.description, visibility: m.visibility});
    history.replaceState({c: cur}, '', `${base()}/${cur + 1}`); renderTop(); status('Gespeichert');
  } catch (e) { toast(e.message); }
}
addEventListener('beforeunload', e => { if (saveT && $('#status').textContent.startsWith('Unges')) e.preventDefault(); });
function snap() { U.push(JSON.stringify(D)); if (U.length > 80) U.shift(); }
function undo() { const u = U.pop(); if (!u) { toast('Nichts rückgängig zu machen'); return; } D = JSON.parse(u); st.data = D; sel = null; queueSave(); render(); }

/* ---------- Navigation ---------- */
function go(c, o = {}) {
  const n = cards().length; c = ((c % n) + n) % n;
  if (c === cur && !o.force) return;
  const dir = o.dir || (c > cur ? 1 : -1);
  if (o.push !== false) hist.push(cur);
  cur = c; sel = null;
  if (o.url !== false) history.pushState({c}, '', `${base()}/${c + 1}`);
  render(); animate(dir);
}
addEventListener('popstate', e => { if (e.state && typeof e.state.c === 'number') go(e.state.c, {push: false, url: false}); });
function animate(dir) {
  const t = crd().trans || 'fade'; if (reduce || t === 'none') return;
  const kf = {fade: [{opacity: 0}, {opacity: 1}], slide: [{opacity: 0, transform: `translateX(${dir * 5}%)`}, {opacity: 1, transform: 'none'}],
    zoom: [{opacity: 0, transform: 'scale(.95)'}, {opacity: 1, transform: 'none'}]}[t];
  if (kf) $('#card').animate(kf, {duration: 280, easing: 'cubic-bezier(.2,.7,.2,1)'});
}
function doAction(a) {
  a = a || {};
  if (a.k === 'next') go(cur + 1, {dir: 1});
  else if (a.k === 'prev') go(cur - 1, {dir: -1});
  else if (a.k === 'back') { const h = hist.pop(); if (h !== undefined) go(h, {push: false, dir: -1}); else toast('Kein Verlauf'); }
  else if (a.k === 'card') { const i = cards().findIndex(k => k.id === a.t); if (i >= 0) go(i); else toast('Zielkarte gibt es nicht mehr'); }
  else if (a.k === 'toc') openToc();
  else if (a.k === 'stack' && a.t) location.href = `/s/${encodeURIComponent(a.t)}`;
}

/* ---------- Darstellung ---------- */
function renderCanvas() {
  const k = crd();
  paint($('#card'), k, {mode, sel, extra: mode === 'edit' && !k.els.length ? '<p class="empty">Leere Karte – füge oben Text, Buttons, Links oder Bilder hinzu.</p>' : ''});
}
function groups() {
  const g = [];
  cards().forEach((k, i) => { const c = k.chapter || ''; let last = g[g.length - 1]; if (!last || last.c !== c) g.push(last = {c, items: []}); last.items.push([k, i]); });
  return g;
}
function renderSide() {
  if (mode !== 'edit') return;
  $('#cards').innerHTML = groups().map(g => (g.c ? `<div class="chap">${esc(g.c)}</div>` : '') +
    g.items.map(([k, i]) => `<button class="it${i === cur ? ' on' : ''}" data-card="${i}"><span class="no">${i + 1}</span><span class="nm">${esc(k.name || 'Ohne Titel')}</span></button>`).join('')).join('');
}
function renderTop() {
  const k = crd();
  document.title = `${st.name} – Stapel`;
  $('#crumb').innerHTML = `${esc(st.name)} / <b>${esc(k.name || 'Ohne Titel')}</b>`;
  $('#ctr').textContent = `${cur + 1} / ${cards().length}`;
  document.querySelectorAll('#modes button').forEach(b => b.classList.toggle('on', b.dataset.mode === mode));
  $('#app').classList.toggle('editing', mode === 'edit');
}
const seg = (k, opts, v, attr = 'data-set') => `<div class="seg">${opts.map(([o, l]) => `<button type="button" ${attr}="${k}:${o}" class="${String(v) === o ? 'on' : ''}">${l}</button>`).join('')}</div>`;
function renderInsp() {
  if (mode !== 'edit') { $('#insp').innerHTML = ''; return; }
  const e = selEl(), k = crd(); let h = '';
  if (e) {
    h = `<div class="ih"><h3>${{text: 'Text', button: 'Button', link: 'Link', image: 'Bild'}[e.type]}</h3><button class="x" data-do="desel" aria-label="Auswahl aufheben">×</button></div>`;
    if (e.type === 'text') h += `<label>Inhalt<textarea class="f" data-k="text" rows="6">${esc(e.text)}</textarea></label>
      <div class="row"><span>Größe</span>${seg('size', [['s', 'S'], ['m', 'M'], ['l', 'L'], ['xl', 'XL']], e.size || 'm')}</div>
      <div class="row"><span>Ausrichtung</span>${seg('align', [['left', 'Links'], ['center', 'Mitte'], ['right', 'Rechts']], e.align || 'left')}</div>
      <div class="row"><span>Schnitt</span>${seg('weight', [['400', 'Normal'], ['700', 'Fett']], e.weight || 400)}</div>
      <label class="ck"><input type="checkbox" data-k="editable" ${e.editable ? 'checked' : ''}> Notizfeld: im Ansehen-Modus beschreibbar</label>`;
    if (e.type === 'button') {
      const a = e.action || {};
      h += `<label>Beschriftung<input class="f" data-k="label" value="${esc(e.label)}"></label>
      <div class="row"><span>Stil</span>${seg('variant', [['solid', 'Voll'], ['outline', 'Kontur'], ['ghost', 'Text']], e.variant || 'solid')}</div>
      <label>Beim Klicken<select class="f" data-k="action.k">${[['next', 'Nächste Karte'], ['prev', 'Vorige Karte'], ['back', 'Zurück im Verlauf'], ['card', 'Gehe zu Karte …'], ['toc', 'Inhaltsverzeichnis'], ['stack', 'Anderen Stack öffnen …'], ['url', 'Webseite öffnen']]
        .map(([v, l]) => `<option value="${v}"${a.k === v ? ' selected' : ''}>${l}</option>`).join('')}</select></label>`;
      if (a.k === 'card') h += `<label>Zielkarte<select class="f" data-k="action.t">${cards().map((c, i) => `<option value="${esc(c.id)}"${a.t === c.id ? ' selected' : ''}>${i + 1}. ${esc(c.name || 'Ohne Titel')}</option>`).join('')}</select></label>`;
      if (a.k === 'stack') h += `<label>Adresse des Stacks (Kurzname)<input class="f" data-k="action.t" value="${esc(a.t)}" placeholder="z. B. leseliste"></label>`;
      if (a.k === 'url') h += `<label>Adresse<input class="f" data-k="action.t" value="${esc(a.t)}" placeholder="https://…" inputmode="url"></label>`;
    }
    if (e.type === 'link') h += `<label>Adresse<input class="f" data-k="url" value="${esc(e.url)}" inputmode="url"></label>
      <label>Titel<input class="f" data-k="title" value="${esc(e.title)}"></label><label>Beschreibung<textarea class="f" data-k="desc" rows="2">${esc(e.desc)}</textarea></label>`;
    if (e.type === 'image') h += `<div class="acts"><button data-do="imgReplace">Bild ersetzen …</button></div>
      <div class="row"><span>Einpassen</span>${seg('fit', [['cover', 'Füllen'], ['contain', 'Ganz zeigen']], e.fit || 'cover')}</div>
      <label>Alternativtext<input class="f" data-k="alt" value="${esc(e.alt)}"></label>`;
    h += `<div class="acts"><button data-do="dup">Duplizieren</button><button data-do="front">Nach vorn</button><button data-do="back">Nach hinten</button><button data-do="del" class="danger">Löschen</button></div>`;
  } else {
    const chapters = [...new Set(cards().map(c => c.chapter).filter(Boolean))];
    h = `<div class="ih"><h3>Karte ${cur + 1}</h3></div>
    <label>Name<input class="f" data-c="name" value="${esc(k.name)}"></label>
    <label>Kapitel<input class="f" data-c="chapter" value="${esc(k.chapter)}" list="chaps" placeholder="ordnet das Inhaltsverzeichnis"></label>
    <datalist id="chaps">${chapters.map(c => `<option value="${esc(c)}">`).join('')}</datalist>
    <div class="lbl">Hintergrund</div>
    <div class="sw">${SW.map(b => `<button data-bg="${b}" style="background:${b}" class="${k.bg === b ? 'on' : ''}" aria-label="Farbe ${b}"></button>`).join('')}<input type="color" data-c="bg" value="${esc(/^#[0-9a-f]{6}$/i.test(k.bg) ? k.bg : '#ffffff')}" aria-label="Eigene Farbe"></div>
    <div class="bgthumb">${okImg(k.bgImage) ? `<img src="${esc(k.bgImage)}" alt="">` : ''}<div class="acts" style="margin:0"><button data-do="bgImg">Hintergrundbild …</button>${k.bgImage ? '<button data-do="bgNone">Entfernen</button>' : ''}</div></div>
    <div class="row"><span>Übergang</span>${seg('trans', [['none', 'Keiner'], ['fade', 'Blende'], ['slide', 'Schieben'], ['zoom', 'Zoom']], k.trans || 'fade', 'data-cset')}</div>
    <div class="acts"><button data-do="newcard">Neue Karte</button><button data-do="dupcard">Duplizieren</button><button data-do="mvl">← Früher</button><button data-do="mvr">Später →</button><button data-do="delcard" class="danger">Löschen</button></div>
    <hr><div class="ih"><h3>Stack</h3></div>
    <label>Name<input class="f" data-st="name" value="${esc(st.name)}"></label>
    <label>Beschreibung<textarea class="f" data-st="description" rows="2">${esc(st.description)}</textarea></label>
    ${st.can_manage ? `<label>Adresse<input class="f" data-st="slug" value="${esc(st.slug)}"></label>
    <div class="lbl">Sichtbarkeit</div><div style="margin-top:6px">${seg('visibility', [['private', 'Privat'], ['shared', 'Gemeinsam'], ['unlisted', 'Nur mit Link'], ['public', 'Öffentlich']], st.visibility, 'data-vis')}</div>` : `<p class="hint">Gehört ${esc(st.owner_name)} · ${VIS[st.visibility]}</p>`}
    <div class="acts"><button data-do="media">Mediathek</button><button data-do="versions">Versionen</button><a href="/api/stacks/${esc(st.slug)}/export">Exportieren</a></div>
    <p class="hint">Element anklicken zum Einstellen, ziehen zum Verschieben, gelbe Ecke zum Skalieren. Pfeiltasten schieben fein (mit Shift grob), Entf löscht, ⌘Z / Strg+Z macht rückgängig.</p>`;
  }
  $('#insp').innerHTML = h;
}
function render() { renderTop(); renderSide(); renderCanvas(); renderInsp(); }
function setMode(m) { if (!admin) return; mode = m; sel = null; render(); }

/* ---------- Bearbeiten ---------- */
function add(type, extra = {}) { snap(); const e = {id: uid(), type, x: 30, y: 30, ...structuredClone(DEF[type]), ...extra}; crd().els.push(e); sel = e.id; queueSave(); render(); }
const blank = () => ({id: uid(), name: 'Neue Karte', chapter: crd().chapter || '', bg: '#ffffff', bgImage: '', trans: 'slide', els: []});
function cmd(d) {
  const e = selEl(), k = crd();
  if (d === 'desel') { sel = null; render(); return; }
  if (d === 'imgReplace') return openMedia('replace');
  if (d === 'bgImg') return openMedia('bg');
  if (d === 'media') return openMedia('insert');
  if (d === 'versions') return openVersions();
  snap();
  if (d === 'dup' && e) { const c = {...structuredClone(e), id: uid(), x: clamp(e.x + 3, 0, 100 - e.w), y: clamp(e.y + 3, 0, 100 - e.h)}; k.els.push(c); sel = c.id; }
  else if (d === 'front' && e) { k.els = k.els.filter(x => x !== e); k.els.push(e); }
  else if (d === 'back' && e) { k.els = k.els.filter(x => x !== e); k.els.unshift(e); }
  else if (d === 'del' && e) { k.els = k.els.filter(x => x !== e); sel = null; }
  else if (d === 'bgNone') k.bgImage = '';
  else if (d === 'newcard') { cards().splice(cur + 1, 0, blank()); queueSave(); go(cur + 1, {force: true}); return; }
  else if (d === 'dupcard') { const c = structuredClone(k); c.id = uid(); c.name = (k.name || 'Karte') + ' (Kopie)'; c.els.forEach(x => x.id = uid()); cards().splice(cur + 1, 0, c); queueSave(); go(cur + 1, {force: true}); return; }
  else if (d === 'mvl' || d === 'mvr') { const j = cur + (d === 'mvl' ? -1 : 1); if (j < 0 || j >= cards().length) { U.pop(); return; } [cards()[cur], cards()[j]] = [cards()[j], cards()[cur]]; cur = j; history.replaceState({c: cur}, '', `${base()}/${cur + 1}`); }
  else if (d === 'delcard') { if (cards().length < 2) { U.pop(); toast('Ein Stack braucht mindestens eine Karte'); return; } cards().splice(cur, 1); cur = Math.min(cur, cards().length - 1); sel = null; history.replaceState({c: cur}, '', `${base()}/${cur + 1}`); toast('Karte gelöscht – ⌘Z holt sie zurück'); }
  queueSave(); render();
}

$('#modes').addEventListener('click', ev => { const b = ev.target.closest('[data-mode]'); if (b) setMode(b.dataset.mode); });
$('#pv').onclick = () => doAction({k: 'prev'}); $('#nx').onclick = () => doAction({k: 'next'}); $('#bk').onclick = () => doAction({k: 'back'});
$('#addCard').onclick = () => cmd('newcard'); $('#undo').onclick = undo;
$('#cards').addEventListener('click', ev => { const c = ev.target.closest('[data-card]'); if (c) go(+c.dataset.card); });
document.querySelector('.tools').addEventListener('click', ev => { const b = ev.target.closest('[data-add]'); if (!b) return; if (b.dataset.add === 'image') { sel = null; openMedia('insert'); } else add(b.dataset.add); });

const cv = $('#card');
cv.addEventListener('click', ev => { if (mode !== 'browse') return; const b = ev.target.closest('button.bt'); if (!b) return; const e = crd().els.find(x => x.id === b.closest('.el').dataset.id); if (e) doAction(e.action); });
cv.addEventListener('input', ev => { const n = ev.target.closest('.el'); if (!n) return; const e = crd().els.find(x => x.id === n.dataset.id); if (e) { e.text = ev.target.innerText; queueSave(); } });
cv.addEventListener('pointerdown', ev => {
  if (mode !== 'edit') return;
  const node = ev.target.closest('.el');
  if (!node) { if (sel) { sel = null; renderCanvas(); renderInsp(); } return; }
  const e = crd().els.find(x => x.id === node.dataset.id); if (!e) return;
  ev.preventDefault(); snap();
  if (sel !== e.id) { sel = e.id; cv.querySelectorAll('.el.sel').forEach(n => n.classList.remove('sel')); node.classList.add('sel'); renderInsp(); }
  const r = cv.getBoundingClientRect(), rs = ev.target.classList.contains('h'), sx = ev.clientX, sy = ev.clientY, o = {x: e.x, y: e.y, w: e.w, h: e.h};
  let moved = false;
  node.setPointerCapture(ev.pointerId);
  const mv = m => {
    const dx = (m.clientX - sx) / r.width * 100, dy = (m.clientY - sy) / r.height * 100; moved = true;
    if (rs) { e.w = clamp(snapv(o.w + dx), 3, 100 - e.x); e.h = clamp(snapv(o.h + dy), 3, 100 - e.y); }
    else { e.x = clamp(snapv(o.x + dx), 0, 100 - e.w); e.y = clamp(snapv(o.y + dy), 0, 100 - e.h); }
    Object.assign(node.style, {left: e.x + '%', top: e.y + '%', width: e.w + '%', height: e.h + '%'});
  };
  const up = () => { ['pointermove', 'pointerup', 'pointercancel'].forEach((t, i) => node.removeEventListener(t, i ? up : mv)); if (moved) queueSave(); else U.pop(); };
  node.addEventListener('pointermove', mv); node.addEventListener('pointerup', up); node.addEventListener('pointercancel', up);
});

const ins = $('#insp');
ins.addEventListener('focusin', ev => { if (ev.target.matches('input,textarea')) snap(); });
ins.addEventListener('input', ev => {
  const t = ev.target, e = selEl(), k = crd();
  if (t.dataset.k && e) {
    const v = t.type === 'checkbox' ? t.checked : t.value, p = t.dataset.k.split('.');
    if (p.length === 2) { e[p[0]] = e[p[0]] || {}; e[p[0]][p[1]] = v; } else e[p[0]] = v;
    if (t.tagName !== 'SELECT') { renderCanvas(); queueSave(); }
  }
  if (t.dataset.c) { k[t.dataset.c] = t.value; if (t.dataset.c === 'bg') renderCanvas(); renderSide(); renderTop(); queueSave(); }
});
ins.addEventListener('change', ev => {
  const t = ev.target, e = selEl();
  if (t.dataset.st) { const o = {}; o[t.dataset.st] = t.value; saveMeta(o); return; }
  if (t.tagName !== 'SELECT' || !e) return;
  snap();
  if (t.dataset.k === 'action.k') { const k = t.value; e.action = {k, t: k === 'card' ? (cards()[0] || {}).id : k === 'url' ? 'https://' : ''}; }
  else if (t.dataset.k === 'action.t') { e.action.t = t.value; }
  queueSave(); renderCanvas(); renderInsp();
});
ins.addEventListener('click', ev => {
  const b = ev.target.closest('button'); if (!b) return; const e = selEl(), k = crd();
  if (b.dataset.set && e) { snap(); const [key, v] = b.dataset.set.split(':'); e[key] = v; queueSave(); renderCanvas(); renderInsp(); }
  else if (b.dataset.cset) { snap(); const [key, v] = b.dataset.cset.split(':'); k[key] = v; queueSave(); renderInsp(); if (key === 'trans') animate(1); }
  else if (b.dataset.bg) { snap(); k.bg = b.dataset.bg; queueSave(); renderCanvas(); renderInsp(); }
  else if (b.dataset.vis) { const v = b.dataset.vis.split(':')[1]; saveMeta({visibility: v}).then(renderInsp); }
  else if (b.dataset.do) cmd(b.dataset.do);
});

/* ---------- Overlays ---------- */
const openOv = s => { closeOv(); $(s).classList.add('on'); };
function closeOv() { document.querySelectorAll('.ov.on').forEach(o => o.classList.remove('on')); }
document.querySelectorAll('.ov').forEach(o => o.addEventListener('click', ev => { if (ev.target === o || ev.target.closest('[data-close]')) closeOv(); }));

function openToc() {
  $('#tocTitle').textContent = st.name;
  const g = groups(), named = g.some(x => x.c);
  $('#tocBody').innerHTML = (st.description ? `<p>${esc(st.description)}</p>` : '') + g.map(x => (named ? `<h4>${esc(x.c || 'Ohne Kapitel')}</h4>` : '') +
    `<div class="tocg">${x.items.map(([k, i]) => `<button class="toci${i === cur ? ' on' : ''}" data-go="${i}">${miniHTML(k)}<span><small>${i + 1}</small>${esc(k.name || 'Ohne Titel')}</span></button>`).join('')}</div>`).join('');
  openOv('#tocOv');
}
$('#tocBtn').onclick = openToc;
$('#tocBody').addEventListener('click', ev => { const b = ev.target.closest('[data-go]'); if (b) { closeOv(); go(+b.dataset.go); } });

function palItems(q) {
  q = q.trim().toLowerCase(); const out = [];
  cards().forEach((k, i) => { const hay = (k.name + ' ' + k.chapter + ' ' + k.els.map(e => [e.text, e.label, e.title, e.desc, e.url].join(' ')).join(' ')).toLowerCase();
    if (!q || hay.includes(q)) out.push({l: k.name || 'Ohne Titel', sub: (k.chapter ? k.chapter + ' · ' : '') + 'Karte ' + (i + 1), f: () => go(i)}); });
  const cmds = [['Inhaltsverzeichnis', openToc], ['Zur Bibliothek', () => location.href = '/'], ['Teilen', openShare]];
  if (admin) cmds.push(['Neue Karte', () => cmd('newcard')], [mode === 'edit' ? 'Bearbeiten beenden' : 'Bearbeiten', () => setMode(mode === 'edit' ? 'browse' : 'edit')], ['Mediathek', () => openMedia('insert')], ['Versionen', openVersions]);
  cmds.forEach(([l, f]) => { if (!q || l.toLowerCase().includes(q)) out.push({l, sub: 'Befehl', f}); });
  return out.slice(0, 50);
}
function renderPal() { palList = palItems($('#palq').value); palSel = clamp(palSel, 0, Math.max(0, palList.length - 1));
  $('#pall').innerHTML = palList.length ? palList.map((p, i) => `<button class="pi${i === palSel ? ' on' : ''}" data-i="${i}"><span>${esc(p.l)}</span><small>${esc(p.sub)}</small></button>`).join('') : '<p style="padding:12px;margin:0">Nichts gefunden.</p>';
  $('#pall .pi.on')?.scrollIntoView({block: 'nearest'}); }
function openPal() { openOv('#palOv'); $('#palq').value = ''; palSel = 0; renderPal(); $('#palq').focus(); }
function runPal(i) { const p = palList[i]; closeOv(); if (p) p.f(); }
$('#findBtn').onclick = openPal;
$('#palq').addEventListener('input', () => { palSel = 0; renderPal(); });
$('#palq').addEventListener('keydown', ev => { if (ev.key === 'ArrowDown') { palSel++; renderPal(); ev.preventDefault(); } else if (ev.key === 'ArrowUp') { palSel--; renderPal(); ev.preventDefault(); } else if (ev.key === 'Enter') runPal(palSel); });
$('#pall').addEventListener('click', ev => { const b = ev.target.closest('[data-i]'); if (b) runPal(+b.dataset.i); });

function openShare() {
  const o = location.origin, s = encodeURIComponent(st.slug);
  const VTXT = {private: 'Privat: Nur du siehst diesen Stack.', shared: 'Gemeinsam: Alle mit Konto sehen und bearbeiten ihn.', unlisted: 'Jeder mit dem Link kann ihn ansehen; Angemeldete können ihn bearbeiten.', public: 'Öffentlich: steht für alle in der Bibliothek; Angemeldete können ihn bearbeiten.'};
  $('#shVis').innerHTML = st.can_manage && !embed ? `<div class="row" style="margin-top:0"><span>Sichtbarkeit</span>${seg('visibility', [['private', 'Privat'], ['shared', 'Gemeinsam'], ['unlisted', 'Nur mit Link'], ['public', 'Öffentlich']], st.visibility, 'data-vis')}</div>
    <p style="margin-top:8px">${VTXT[st.visibility] || ''}</p>` : '';
  $('#shUrl').value = `${o}/s/${s}`; $('#shCard').value = `${o}/s/${s}/${cur + 1}`;
  $('#shEmb').value = `<iframe src="${o}/embed/${s}" width="800" height="560" style="border:0;border-radius:12px" loading="lazy"></iframe>`;
  openOv('#shareOv');
}
$('#shareBtn').onclick = openShare;
$('#shareOv').addEventListener('click', async ev => {
  const v = ev.target.closest('[data-vis]'); if (v) { await saveMeta({visibility: v.dataset.vis.split(':')[1]}); openShare(); renderInsp(); return; }
  const c = ev.target.closest('[data-copy]'); if (!c) return; const inp = $('#' + c.dataset.copy);
  try { await navigator.clipboard.writeText(inp.value); toast('Kopiert'); } catch (e) { inp.select(); toast('Markiert – jetzt ⌘C / Strg+C'); }
});

async function openMedia(p) {
  pick = p;
  $('#mediaTitle').textContent = {insert: 'Mediathek', replace: 'Bild ersetzen', bg: 'Hintergrundbild wählen'}[p];
  $('#mediaHint').textContent = p === 'bg' ? 'Bild anklicken, um es als Hintergrund dieser Karte zu setzen.' : 'Bild anklicken, um es einzufügen. Neue Bilder werden automatisch verkleinert.';
  $('#mediaMsg').textContent = ''; openOv('#mediaOv'); await loadMedia();
}
async function loadMedia() {
  try { const m = await api(`/api/stacks/${encodeURIComponent(st.slug)}/media`);
    $('#mediaGrid').innerHTML = m.length ? m.map(x => `<div class="mi" role="button" tabindex="0" data-url="${esc(x.url)}" data-w="${x.w}" data-h="${x.h}" title="${x.w}×${x.h}"><img src="${esc(x.url)}" alt="" loading="lazy"><button class="del" data-del="${esc(x.name)}" aria-label="Bild löschen">✕</button></div>`).join('')
      : '<p style="grid-column:1/-1">Noch keine Bilder in diesem Stack.</p>'; }
  catch (e) { toast(e.message); }
}
$('#mediaFile').addEventListener('change', async ev => {
  const fs = [...ev.target.files]; ev.target.value = ''; if (!fs.length) return;
  const fd = new FormData(); fs.forEach(f => fd.append('files', f));
  $('#mediaMsg').textContent = `Lade ${fs.length} Bild${fs.length > 1 ? 'er' : ''} hoch …`;
  try { await api(`/api/stacks/${encodeURIComponent(st.slug)}/media`, {method: 'POST', body: fd}); $('#mediaMsg').textContent = 'Fertig'; loadMedia(); }
  catch (e) { $('#mediaMsg').textContent = e.message; }
});
function usePick(t) {
  const url = t.dataset.url, w = +t.dataset.w || 4, h = +t.dataset.h || 3; closeOv();
  if (pick === 'bg') { snap(); crd().bgImage = url; queueSave(); render(); return; }
  const e = selEl();
  if (pick === 'replace' && e && e.type === 'image') { snap(); e.src = url; queueSave(); render(); return; }
  add('image', {src: url, w: 30, h: clamp(Math.round(30 * 1.6 * h / w), 5, 90)});
}
$('#mediaGrid').addEventListener('click', async ev => {
  const d = ev.target.closest('[data-del]');
  if (d) { ev.stopPropagation(); try { await api(`/api/stacks/${encodeURIComponent(st.slug)}/media/${encodeURIComponent(d.dataset.del)}`, {method: 'DELETE'}); loadMedia(); } catch (e) { toast(e.message); } return; }
  const t = ev.target.closest('[data-url]'); if (t) usePick(t);
});
$('#mediaGrid').addEventListener('keydown', ev => { const t = ev.target.closest('[data-url]'); if (t && ev.key === 'Enter') usePick(t); });

async function openVersions() {
  openOv('#verOv');
  try { const v = await api(`/api/stacks/${encodeURIComponent(st.slug)}/versions`);
    $('#verList').innerHTML = v.length ? v.map(x => `<li><span>${new Date(x.created * 1000).toLocaleString('de-DE', {dateStyle: 'medium', timeStyle: 'short'})} <small>· ${x.count} Karten${x.note ? ' · ' + esc(x.note) : ''}</small></span><button class="ui" data-restore="${x.id}">Wiederherstellen</button></li>`).join('') : '<li>Noch keine Versionen.</li>'; }
  catch (e) { toast(e.message); }
}
$('#verSave').onclick = async () => { clearTimeout(saveT);
  try { await api(`/api/stacks/${encodeURIComponent(st.slug)}`, {method: 'PUT', json: {data: D}}); await api(`/api/stacks/${encodeURIComponent(st.slug)}/versions`, {method: 'POST', json: {note: $('#verNote').value}}); $('#verNote').value = ''; status('Gespeichert'); toast('Version gesichert'); openVersions(); }
  catch (e) { toast(e.message); } };
$('#verList').addEventListener('click', async ev => {
  const b = ev.target.closest('[data-restore]'); if (!b) return;
  try { clearTimeout(saveT); await api(`/api/stacks/${encodeURIComponent(st.slug)}/versions/${b.dataset.restore}/restore`, {method: 'POST'});
    st = await api(`/api/stacks/${encodeURIComponent(st.slug)}`); D = st.data; U = []; sel = null; cur = clamp(cur, 0, D.cards.length - 1); closeOv(); render(); toast('Version wiederhergestellt'); }
  catch (e) { toast(e.message); }
});

/* ---------- Tastatur ---------- */
document.addEventListener('keydown', ev => {
  if (!D) return;
  const typing = ev.target.closest && ev.target.closest('input,textarea,select,[contenteditable]');
  const mod = ev.metaKey || ev.ctrlKey;
  if (mod && ev.key.toLowerCase() === 'k') { ev.preventDefault(); openPal(); return; }
  if (ev.key === 'Escape') { if (document.querySelector('.ov.on')) closeOv(); else if (sel) { sel = null; renderCanvas(); renderInsp(); } else if (typing) ev.target.blur(); return; }
  if (typing || document.querySelector('.ov.on')) return;
  if (mod && ev.key.toLowerCase() === 'z' && mode === 'edit') { ev.preventDefault(); undo(); return; }
  if (mod || ev.altKey) return;
  const e = selEl();
  if (mode === 'edit' && e && ev.key.startsWith('Arrow')) {
    ev.preventDefault(); snap(); const s = ev.shiftKey ? 5 : .5;
    if (ev.key === 'ArrowLeft') e.x = clamp(e.x - s, 0, 100 - e.w); if (ev.key === 'ArrowRight') e.x = clamp(e.x + s, 0, 100 - e.w);
    if (ev.key === 'ArrowUp') e.y = clamp(e.y - s, 0, 100 - e.h); if (ev.key === 'ArrowDown') e.y = clamp(e.y + s, 0, 100 - e.h);
    queueSave(); renderCanvas(); return;
  }
  if (mode === 'edit' && e && (ev.key === 'Delete' || ev.key === 'Backspace')) { ev.preventDefault(); cmd('del'); return; }
  if (ev.key === 'ArrowRight') doAction({k: 'next'});
  else if (ev.key === 'ArrowLeft') doAction({k: 'prev'});
  else if (ev.key === 't' || ev.key === 'T') openToc();
  else if ((ev.key === 'e' || ev.key === 'E') && admin) setMode(mode === 'edit' ? 'browse' : 'edit');
});

load();
}
