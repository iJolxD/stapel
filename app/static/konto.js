{
const {esc, api, toast, ago, logo} = Stapel;
const $ = s => document.querySelector(s);
$('#brand').insertAdjacentHTML('afterbegin', logo);
let me = null;
const link = t => `${location.origin}/einladung/${t}`;

async function load() {
  me = (await api('/api/me')).user;
  if (!me) { location.href = '/login?next=/konto'; return; }
  $('#hello').textContent = `Hallo, ${me.name}`;
  $('#who').textContent = `Angemeldet als ${me.username}${me.role === 'admin' ? ' · Admin' : ''}`;
  $('#pName').value = me.name; $('#pUser').value = me.username;
  $('#adminArea').hidden = me.role !== 'admin';
  if (me.role === 'admin') { loadUsers(); loadInvites(); }
}
async function loadUsers() {
  const us = await api('/api/users');
  $('#users').innerHTML = us.map(u => `<tr>
    <td><b>${esc(u.name)}</b>${u.id === me.id ? ' <small>(du)</small>' : ''}<br class="hide-l"><small>seit ${ago(u.created)}</small></td>
    <td class="hide-s">${esc(u.username)}</td>
    <td>${u.role === 'admin' ? 'Admin' : 'Mitglied'}</td>
    <td class="hide-s">${u.stacks}</td>
    <td><div class="acts">${u.id === me.id ? '' : `<button data-role="${esc(u.id)}" data-to="${u.role === 'admin' ? 'member' : 'admin'}">${u.role === 'admin' ? 'Zum Mitglied' : 'Zum Admin'}</button>
      <button data-reset="${esc(u.id)}" data-name="${esc(u.name)}">Passwort-Link</button><button class="danger" data-del="${esc(u.id)}" data-name="${esc(u.name)}">Löschen</button>`}</div></td></tr>`).join('');
}
async function loadInvites() {
  const inv = (await api('/api/invites')).filter(i => i.kind === 'invite');
  $('#invites').innerHTML = inv.map(i => `<div class="inv"><span>${i.role === 'admin' ? 'Admin' : 'Mitglied'} · läuft ${new Date(i.expires * 1000).toLocaleDateString('de-DE', {day: 'numeric', month: 'short'})} ab</span>
    <code>${esc(link(i.token))}</code><div class="acts"><button data-copy="${esc(i.token)}">Kopieren</button><button class="danger" data-revoke="${esc(i.token)}">Zurückziehen</button></div></div>`).join('');
}
async function copy(t) { try { await navigator.clipboard.writeText(link(t)); toast('Link kopiert'); } catch (e) { prompt('Link kopieren:', link(t)); } }

$('#pSave').onclick = async () => { try { await api('/api/me', {method: 'PUT', json: {name: $('#pName').value, username: $('#pUser').value}}); toast('Gespeichert'); load(); } catch (e) { toast(e.message); } };
$('#pwSave').onclick = async () => {
  try { await api('/api/me', {method: 'PUT', json: {password_old: $('#pwOld').value, password_new: $('#pwNew').value}}); $('#pwOld').value = $('#pwNew').value = ''; toast('Passwort geändert'); }
  catch (e) { toast(e.message); }
};
$('#logout').onclick = async () => { await api('/api/logout', {method: 'POST'}); location.href = '/'; };

document.addEventListener('click', async e => {
  const b = e.target.closest('button'); if (!b) return;
  try {
    if (b.dataset.inv) { const r = await api('/api/invites', {method: 'POST', json: {role: b.dataset.inv}}); await loadInvites(); copy(r.token); }
    else if (b.dataset.copy) copy(b.dataset.copy);
    else if (b.dataset.revoke) { await api(`/api/invites/${encodeURIComponent(b.dataset.revoke)}`, {method: 'DELETE'}); loadInvites(); }
    else if (b.dataset.role) { await api(`/api/users/${b.dataset.role}`, {method: 'PUT', json: {role: b.dataset.to}}); loadUsers(); }
    else if (b.dataset.reset) {
      const r = await api(`/api/users/${b.dataset.reset}/reset`, {method: 'POST'});
      $('#resetBox').innerHTML = `<p style="margin-top:14px">Schick diesen Link an ${esc(b.dataset.name)} – damit lässt sich ein neues Passwort setzen (7 Tage gültig):</p>
        <div class="link"><input class="f" readonly value="${esc(link(r.token))}"><button class="ui" data-copy="${esc(r.token)}">Kopieren</button></div>`;
    }
    else if (b.dataset.del) {
      if (!confirm(`Konto von ${b.dataset.name} löschen? Die Stacks und Websites gehen an dich über.`)) return;
      await api(`/api/users/${b.dataset.del}`, {method: 'DELETE'}); toast('Gelöscht'); loadUsers();
    }
  } catch (err) { toast(err.message); }
});
load().catch(e => toast(e.message));
}
