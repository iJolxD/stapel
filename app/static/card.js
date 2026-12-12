// Gemeinsame Helfer: Karten rendern, escapen, API-Aufrufe.
window.Stapel = (() => {
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const safeUrl = u => { u = String(u || '').trim(); if (!u) return '#'; if (/^https?:\/\//i.test(u)) return u; if (/^[a-z][a-z0-9+.-]*:/i.test(u)) return '#'; return 'https://' + u; };
  const host = u => { try { return new URL(safeUrl(u)).hostname.replace(/^www\./, ''); } catch (e) { return u; } };
  const okImg = s => /^\/media\/[\w.-]+\/[\w.-]+$/.test(s || '') || /^data:image\//.test(s || '');
  const isDark = bg => { const m = /^#([0-9a-f]{3}|[0-9a-f]{6})/i.exec(bg || ''); if (!m) return false;
    let h = m[1]; if (h.length === 3) h = [...h].map(c => c + c).join('');
    const [r, g, b] = [0, 2, 4].map(i => parseInt(h.slice(i, i + 2), 16) / 255);
    return 0.2126 * r + 0.7152 * g + 0.0722 * b < 0.45; };

  function elHTML(e, o = {}) {
    const pos = `left:${+e.x}%;top:${+e.y}%;width:${+e.w}%;height:${+e.h}%`;
    let inner = '';
    if (e.type === 'text') {
      const ce = o.mode === 'browse' && e.editable && !o.mini ? ' contenteditable="plaintext-only" spellcheck="false"' : '';
      inner = `<div class="tx s-${esc(e.size || 'm')} a-${esc(e.align || 'left')}${Number(e.weight) >= 600 ? ' b' : ''}"${ce}>${esc(e.text)}</div>`;
    } else if (e.type === 'button') {
      const a = e.action || {}, v = esc(e.variant || 'solid');
      inner = a.k === 'url' && !o.mini
        ? `<a class="bt v-${v}" href="${esc(safeUrl(a.t))}" target="_blank" rel="noopener">${esc(e.label)}</a>`
        : o.mini ? `<span class="bt v-${v}">${esc(e.label)}</span>` : `<button class="bt v-${v}">${esc(e.label)}</button>`;
    } else if (e.type === 'link') {
      const tag = o.mini ? 'span' : 'a', attrs = o.mini ? '' : ` href="${esc(safeUrl(e.url))}" target="_blank" rel="noopener"`;
      inner = `<${tag} class="lk"${attrs}><span class="dom">${esc(host(e.url))}</span><b>${esc(e.title || host(e.url))}</b><span>${esc(e.desc)}</span><em>↗</em></${tag}>`;
    } else if (e.type === 'image' && okImg(e.src)) {
      inner = `<img src="${esc(e.src)}" alt="${esc(e.alt)}" loading="lazy" style="object-fit:${e.fit === 'contain' ? 'contain' : 'cover'}">`;
    }
    return `<div class="el t-${esc(e.type)}${o.sel === e.id ? ' sel' : ''}" data-id="${esc(e.id)}" style="${pos}">${inner}${o.mode === 'edit' ? '<i class="h"></i>' : ''}</div>`;
  }

  // Rendert eine Karte in den Container node. o: {mode, sel, mini, extra}
  function paint(node, k, o = {}) {
    node.classList.toggle('dk', isDark(k.bg));
    node.classList.toggle('ed', o.mode === 'edit');
    node.style.backgroundColor = k.bg || '#ffffff';
    node.style.backgroundImage = okImg(k.bgImage) ? `url("${k.bgImage}")` : '';
    node.style.setProperty('--cbg', k.bg || '#ffffff');
    node.innerHTML = (k.els || []).map(e => elHTML(e, o)).join('') + (o.extra || '');
  }
  const miniHTML = k => { const d = document.createElement('div'); d.className = 'card mini'; paint(d, k || {els: []}, {mini: true}); return d.outerHTML; };

  async function api(path, opt = {}) {
    const init = {credentials: 'same-origin', ...opt};
    if (opt.json !== undefined) { init.body = JSON.stringify(opt.json); init.headers = {'Content-Type': 'application/json'}; }
    const r = await fetch(path, init);
    let d = null; try { d = await r.json(); } catch (e) {}
    if (!r.ok) throw new Error((d && d.detail) || `Fehler ${r.status}`);
    return d;
  }
  let tt;
  function toast(t) { const n = document.getElementById('toast'); if (!n) return; n.textContent = t; n.classList.add('on'); clearTimeout(tt); tt = setTimeout(() => n.classList.remove('on'), 2800); }
  const ago = ts => { const s = Date.now() / 1000 - ts; if (s < 60) return 'gerade eben'; if (s < 3600) return `vor ${Math.round(s / 60)} Min.`; if (s < 86400) return `vor ${Math.round(s / 3600)} Std.`;
    return new Date(ts * 1000).toLocaleDateString('de-DE', {day: 'numeric', month: 'short', year: 'numeric'}); };
  const VIS = {private: 'Privat', shared: 'Gemeinsam', unlisted: 'Nur mit Link', public: 'Öffentlich'};
  const sitesBase = port => `${location.protocol}//${location.hostname}:${port || 8001}`;
  const logo = `<svg width="26" height="26" viewBox="0 0 26 26" aria-hidden="true"><rect x="7" y="2" width="16" height="12" rx="3" fill="none" stroke="currentColor" stroke-width="1.6" opacity=".35"/><rect x="5" y="6" width="16" height="12" rx="3" fill="var(--bg)" stroke="currentColor" stroke-width="1.6" opacity=".7"/><rect x="3" y="10" width="16" height="12" rx="3" fill="#ffe600" stroke="#141414" stroke-width="1.6"/></svg>`;
  return {esc, safeUrl, host, okImg, isDark, elHTML, paint, miniHTML, api, toast, ago, VIS, logo, sitesBase};
})();
