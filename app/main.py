"""Stapel – HyperCard-artige Stacks im Browser. Backend (FastAPI + SQLite)."""
import base64
import hashlib
import hmac
import io
import json
import os
import re
import secrets
import shutil
import sqlite3
import time
import uuid
import zipfile
from contextlib import contextmanager
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from PIL import Image, ImageOps

from .importer import import_html_files
from .sites import Sites

DATA = Path(os.environ.get("STAPEL_DATA", "/data"))
MEDIA = DATA / "media"
STATIC = Path(__file__).parent / "static"
DATA.mkdir(parents=True, exist_ok=True)
MEDIA.mkdir(exist_ok=True)

MAX_UPLOAD = int(os.environ.get("STAPEL_MAX_UPLOAD_MB", "50")) * 1024 * 1024
VERSION_INTERVAL = 300  # automatische Version höchstens alle 5 Minuten
VERSION_KEEP = 60
VISIBILITY = ("private", "shared", "unlisted", "public")
SITES_PORT = int(os.environ.get("STAPEL_SITES_PORT", "8001"))  # Port, unter dem die Websites von außen erreichbar sind
USERNAME_RE = re.compile(r"[a-z0-9][a-z0-9._-]{1,31}")


# ---------- Konfiguration & Login ----------

def _secret() -> bytes:
    if os.environ.get("STAPEL_SECRET"):
        return os.environ["STAPEL_SECRET"].encode()
    p = DATA / "secret.key"
    if not p.exists():
        p.write_text(secrets.token_hex(32))
    return p.read_text().strip().encode()


def _admin_pw() -> str:
    if os.environ.get("STAPEL_ADMIN_PASSWORD"):
        return os.environ["STAPEL_ADMIN_PASSWORD"]
    p = DATA / "admin-password.txt"
    if not p.exists():
        p.write_text(secrets.token_urlsafe(12))
    pw = p.read_text().strip()
    print(f"[stapel] Kein STAPEL_ADMIN_PASSWORD gesetzt – Passwort steht in {p}: {pw}", flush=True)
    return pw


SECRET = _secret()
ADMIN_PW = _admin_pw()


def _sign(v: str) -> str:
    return hmac.new(SECRET, v.encode(), hashlib.sha256).hexdigest()


def hash_pw(pw: str) -> str:
    salt = secrets.token_bytes(16)
    return f"scrypt${salt.hex()}${hashlib.scrypt(pw.encode(), salt=salt, n=2**14, r=8, p=1).hex()}"


def check_pw(pw: str, stored: str) -> bool:
    try:
        _, salt, h = stored.split("$")
        return hmac.compare_digest(hashlib.scrypt(pw.encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=1).hex(), h)
    except Exception:
        return False


def session_token(u) -> str:
    v = f"{u['id']}.{u['gen']}.{int(time.time()) + 60 * 60 * 24 * 30}"
    return f"{v}.{_sign(v)}"


def current_user(req: Request):
    """Angemeldeter Benutzer aus dem signierten Cookie (oder None). Passwortwechsel macht alte Cookies ungültig."""
    if hasattr(req.state, "user"):
        return req.state.user
    u, parts = None, req.cookies.get("stapel", "").split(".")
    if len(parts) == 4 and parts[2].isdigit() and int(parts[2]) > time.time() \
            and hmac.compare_digest(parts[3], _sign(".".join(parts[:3]))):
        with db() as c:
            r = c.execute("select * from users where id=?", (parts[0],)).fetchone()
        if r and str(r["gen"]) == parts[1]:
            u = dict(r)
    req.state.user = u
    return u


def is_admin(req: Request) -> bool:
    u = current_user(req)
    return bool(u and u["role"] == "admin")


def need_user(req: Request):
    u = current_user(req)
    if not u:
        raise HTTPException(401, "Nicht angemeldet")
    return u


def need_admin(req: Request):
    if not is_admin(req):
        raise HTTPException(403 if current_user(req) else 401, "Nur für Admins")
    return current_user(req)


def set_login(resp, req: Request, u):
    secure = req.headers.get("x-forwarded-proto", req.url.scheme) == "https"
    resp.set_cookie("stapel", session_token(u), max_age=60 * 60 * 24 * 30, httponly=True, samesite="lax", secure=secure)
    return resp


# ---------- Datenbank ----------

SCHEMA = """
create table if not exists stacks(
  id text primary key, slug text unique not null, name text not null,
  description text default '', visibility text default 'private',
  archived integer default 0, data text not null, created real, updated real);
create table if not exists versions(
  id integer primary key autoincrement, stack_id text not null, name text,
  data text not null, note text default '', created real);
create index if not exists v_stack on versions(stack_id, created);
create table if not exists users(
  id text primary key, username text unique not null, name text not null, pw text not null,
  role text default 'member', gen integer default 1, created real);
create table if not exists invites(
  token text primary key, kind text default 'invite', role text default 'member',
  user_id text, created_by text, created real, expires real, used integer default 0);
"""


@contextmanager
def db():
    c = sqlite3.connect(DATA / "stapel.db")
    c.row_factory = sqlite3.Row
    try:
        yield c
        c.commit()
    finally:
        c.close()


with db() as _c:
    _c.executescript(SCHEMA)
    _cols = [r["name"] for r in _c.execute("pragma table_info(stacks)")]
    for _col, _def in (("kind", "text default 'cards'"), ("owner", "text"), ("updated_by", "text")):
        if _col not in _cols:
            _c.execute(f"alter table stacks add column {_col} {_def}")
    # Erster Start mit Benutzerverwaltung: Admin-Konto aus dem bisherigen Passwort anlegen
    if not _c.execute("select 1 from users limit 1").fetchone():
        _aid = uuid.uuid4().hex[:10]
        _c.execute("insert into users values(?,?,?,?,?,1,?)",
                   (_aid, os.environ.get("STAPEL_ADMIN_USER", "admin").lower(), "Admin", hash_pw(ADMIN_PW), "admin", time.time()))
        print(f"[stapel] Admin-Konto angelegt: Benutzername „{os.environ.get('STAPEL_ADMIN_USER', 'admin').lower()}“", flush=True)
    elif os.environ.get("STAPEL_RESET_ADMIN") == "1":
        _a = _c.execute("select id from users where role='admin' order by created limit 1").fetchone()
        if _a:
            _c.execute("update users set pw=?, gen=gen+1 where id=?", (hash_pw(ADMIN_PW), _a["id"]))
            print("[stapel] Admin-Passwort aus STAPEL_ADMIN_PASSWORD zurückgesetzt", flush=True)
    _first = _c.execute("select id from users where role='admin' order by created limit 1").fetchone()
    if _first:
        _c.execute("update stacks set owner=? where owner is null", (_first["id"],))

SITES = Sites(DATA, MAX_UPLOAD)


def slugify(s: str) -> str:
    s = s.lower()
    for a, b in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss")):
        s = s.replace(a, b)
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    return s[:60] or "stack"


def unique_slug(c, base: str, own_id: str | None = None) -> str:
    base, s, n = slugify(base), slugify(base), 2
    while True:
        r = c.execute("select id from stacks where slug=?", (s,)).fetchone()
        if not r or r["id"] == own_id:
            return s
        s, n = f"{base}-{n}", n + 1


def uid() -> str:
    return uuid.uuid4().hex[:10]


def can_view(r, u) -> bool:
    if r["visibility"] in ("public", "unlisted"):
        return True
    return bool(u) and (r["visibility"] == "shared" or r["owner"] == u["id"])


def can_edit(r, u) -> bool:
    """Eigene Einträge und alles, was nicht privat ist, dürfen alle Angemeldeten bearbeiten."""
    return bool(u) and (r["owner"] == u["id"] or r["visibility"] != "private")


def can_manage(r, u) -> bool:
    """Sichtbarkeit, Adresse, Archiv und Löschen: Besitzer und Admins."""
    return bool(u) and (r["owner"] == u["id"] or u["role"] == "admin")


def get_stack(c, slug: str, req: Request, need="view"):
    r = c.execute("select * from stacks where slug=?", (slug,)).fetchone()
    u = current_user(req)
    if not r or not can_view(r, u):
        raise HTTPException(404, "Nicht gefunden")
    if need == "edit" and not can_edit(r, u) or need == "manage" and not can_manage(r, u):
        raise HTTPException(403 if u else 401, "Dafür fehlen dir die Rechte" if u else "Nicht angemeldet")
    return r


def user_names() -> dict:
    with db() as c:
        return {r["id"]: r["name"] for r in c.execute("select id, name from users")}


def meta(r, with_data=False, u=None, names=None):
    data = json.loads(r["data"])
    names = names if names is not None else user_names()
    m = {k: r[k] for k in ("id", "slug", "name", "description", "visibility", "created", "updated", "owner")}
    m["archived"] = bool(r["archived"])
    m["kind"] = r["kind"] or "cards"
    m["owner_name"] = names.get(r["owner"], "")
    m["updated_by_name"] = names.get(r["updated_by"], "")
    m["mine"] = bool(u and r["owner"] == u["id"])
    m["can_edit"], m["can_manage"] = can_edit(r, u), can_manage(r, u)
    m["sites_port"] = SITES_PORT
    if m["kind"] == "site":
        m["count"] = SITES.count(r["id"])
        m["entry"] = SITES.entry(r["id"])
        return m
    m["count"] = len(data.get("cards", []))
    if with_data:
        m["data"] = data
    else:
        m["first"] = (data.get("cards") or [None])[0]
    return m


def snapshot(c, r, note="", force=False):
    last = c.execute("select created from versions where stack_id=? order by created desc limit 1", (r["id"],)).fetchone()
    if not force and last and time.time() - last["created"] < VERSION_INTERVAL:
        return
    c.execute("insert into versions(stack_id,name,data,note,created) values(?,?,?,?,?)",
              (r["id"], r["name"], r["data"], note, time.time()))
    c.execute("""delete from versions where stack_id=? and id not in
                 (select id from versions where stack_id=? order by created desc limit ?)""",
              (r["id"], r["id"], VERSION_KEEP))


def clean_data(d) -> dict:
    """Prüft die Kartenstruktur grob, damit kaputte Clients nichts zerschießen."""
    if not isinstance(d, dict) or not isinstance(d.get("cards"), list) or not d["cards"]:
        raise HTTPException(400, "Ungültige Kartendaten")
    cards = []
    for k in d["cards"][:500]:
        if not isinstance(k, dict):
            continue
        els = [e for e in (k.get("els") or []) if isinstance(e, dict) and e.get("type") in ("text", "button", "link", "image")]
        for e in els:
            for f in ("x", "y", "w", "h"):
                try:
                    e[f] = max(0.0, min(100.0, float(e.get(f, 10))))
                except (TypeError, ValueError):
                    e[f] = 10.0
            e["id"] = str(e.get("id") or uid())
        bg = k.get("bg") if isinstance(k.get("bg"), str) and re.fullmatch(r"#[0-9a-fA-F]{3,8}", k.get("bg", "")) else "#ffffff"
        cards.append({
            "id": str(k.get("id") or uid()), "name": str(k.get("name", ""))[:120],
            "chapter": str(k.get("chapter", ""))[:80], "bg": bg,
            "bgImage": k.get("bgImage") if isinstance(k.get("bgImage"), str) and k["bgImage"].startswith("/media/") else "",
            "trans": k.get("trans") if k.get("trans") in ("none", "fade", "slide", "zoom") else "fade",
            "els": els,
        })
    if not cards:
        raise HTTPException(400, "Ungültige Kartendaten")
    return {"cards": cards}


def create_stack(c, name: str, data: dict, visibility="private", description="", sid=None, kind="cards", owner=None) -> sqlite3.Row:
    sid = sid or uid()
    slug = unique_slug(c, name)
    now = time.time()
    if owner is None:
        a = c.execute("select id from users where role='admin' order by created limit 1").fetchone()
        owner = a["id"] if a else None
    c.execute("insert into stacks(id,slug,name,description,visibility,archived,data,created,updated,kind,owner,updated_by) values(?,?,?,?,?,0,?,?,?,?,?,?)",
              (sid, slug, name[:120] or "Ohne Titel", description, visibility, json.dumps(data, ensure_ascii=False), now, now, kind, owner, owner))
    return c.execute("select * from stacks where id=?", (sid,)).fetchone()


# ---------- Vorlagen ----------

def _T(x, y, w, h, text, size="m", **o):
    return {"id": uid(), "type": "text", "x": x, "y": y, "w": w, "h": h, "text": text, "size": size, **o}


def _B(x, y, w, h, label, action, variant="solid"):
    return {"id": uid(), "type": "button", "x": x, "y": y, "w": w, "h": h, "label": label, "action": action, "variant": variant}


def _L(x, y, w, h, url, title, desc):
    return {"id": uid(), "type": "link", "x": x, "y": y, "w": w, "h": h, "url": url, "title": title, "desc": desc}


def _card(name, els, bg="#ffffff", chapter="", trans="slide", cid=None):
    return {"id": cid or uid(), "name": name, "chapter": chapter, "bg": bg, "bgImage": "", "trans": trans, "els": els}


def template(kind: str, name: str) -> dict:
    if kind == "links":
        a, b = uid(), uid()
        return {"cards": [
            _card("Übersicht", [_T(6, 9, 80, 14, name, "xl", weight=700), _T(6, 30, 52, 20, "Links, nach Thema auf Karten sortiert.", "l"),
                                _B(6, 62, 22, 10, "Thema 1", {"k": "card", "t": a}), _B(30, 62, 22, 10, "Thema 2", {"k": "card", "t": b}, "outline")],
                  "#ffffff", "Start", "fade"),
            _card("Thema 1", [_T(6, 8, 70, 12, "Thema 1", "l", weight=700),
                              _L(6, 26, 43, 26, "https://developer.mozilla.org", "MDN Web Docs", "Referenz für HTML, CSS und JavaScript"),
                              _L(51, 26, 43, 26, "https://web.dev", "web.dev", "Leitfäden zu Performance und Web-APIs"),
                              _B(78, 84, 16, 8, "Übersicht", {"k": "card", "t": None}, "ghost")], chapter="Themen", cid=a),
            _card("Thema 2", [_T(6, 8, 70, 12, "Thema 2", "l", weight=700),
                              _L(6, 26, 43, 26, "https://caniuse.com", "Can I use", "Was welcher Browser unterstützt"),
                              _B(78, 84, 16, 8, "Übersicht", {"k": "card", "t": None}, "ghost")], chapter="Themen", cid=b),
        ]}
    if kind == "notebook":
        return {"cards": [_card("Notizen", [_T(6, 8, 80, 12, name, "l", weight=700),
                                            _T(6, 24, 88, 66, "Hier tippen – dieses Feld ist auch im Ansehen-Modus beschreibbar.", "m", editable=True)], "#f3f1ec")]}
    if kind == "slides":
        return {"cards": [
            _card("Titel", [_T(8, 30, 84, 20, name, "xl", weight=700, align="center"), _T(8, 54, 84, 10, "Untertitel", "l", align="center")], "#1b1b1a", "Einleitung", "fade"),
            _card("Punkt 1", [_T(8, 10, 84, 14, "Erster Punkt", "xl", weight=700), _T(8, 32, 60, 50, "• Gedanke eins\n• Gedanke zwei\n• Gedanke drei", "l")], chapter="Hauptteil"),
            _card("Schluss", [_T(8, 30, 84, 20, "Danke!", "xl", weight=700, align="center")], "#fff6c2", "Schluss", "zoom"),
        ]}
    return {"cards": [_card("Start", [_T(6, 9, 80, 14, name, "xl", weight=700), _T(6, 30, 60, 30, "Wechsle in „Bearbeiten“ und leg los.", "m")])]}


def _fix_self_links(data):
    first = data["cards"][0]["id"]
    for k in data["cards"]:
        for e in k["els"]:
            a = e.get("action") or {}
            if a.get("k") == "card" and a.get("t") is None:
                a["t"] = first
    return data


def welcome() -> dict:
    a, b, c3 = uid(), uid(), uid()
    return {"cards": [
        _card("Start", [_T(6, 9, 72, 16, "Willkommen bei Stapel", "xl", weight=700),
                        _T(6, 31, 55, 32, "Stapel ist ein Baukasten für klickbare Karten – HyperCard fürs heutige Web. Ein Stack ist eine Sammlung von Karten; auf Karten liegen Texte, Buttons, Links und Bilder. Buttons verbinden Karten zu Wegen, durch die man sich klickt.", "m"),
                        _B(6, 72, 23, 10, "So funktioniert’s →", {"k": "next"}), _B(31, 72, 25, 10, "Inhaltsverzeichnis", {"k": "toc"}, "outline"),
                        _T(66, 31, 28, 40, "← → blättern\nT Inhalt\nE bearbeiten\n⌘K suchen", "s", align="right")], "#fff6c2", "Einführung", "fade", a),
        _card("Zwei Modi", [_T(6, 9, 80, 14, "Zwei Modi", "xl", weight=700),
                            _T(6, 30, 40, 44, "Ansehen\nButtons und Links anklicken, blättern, in Notizfelder tippen. Jede Karte hat eine eigene Adresse.", "m"),
                            _T(52, 30, 42, 44, "Bearbeiten  (Taste E)\nElemente hinzufügen, verschieben, skalieren. Bilder kommen aus der Mediathek, Kapitel ordnen das Inhaltsverzeichnis.", "m"),
                            _B(6, 80, 16, 9, "← Zurück", {"k": "prev"}, "ghost"), _B(78, 80, 16, 9, "Weiter →", {"k": "next"})], chapter="Einführung", cid=b),
        _card("Teilen", [_T(6, 9, 80, 14, "Teilen & Importieren", "xl", weight=700),
                         _T(6, 30, 60, 44, "Stacks sind privat, nur mit Link oder öffentlich sichtbar. „Teilen“ kopiert die Adresse oder einen Einbettungs-Code.\n\nIn der Bibliothek kannst du HTML-Seiten oder ZIP-Archive hochladen – daraus werden Karten, interne Links werden zu Buttons.", "m"),
                         _B(6, 80, 24, 10, "Zurück zum Start", {"k": "card", "t": a})], "#e6edf5", "Einführung", "zoom", c3),
    ]}


with db() as _c:
    if not _c.execute("select 1 from stacks limit 1").fetchone():
        create_stack(_c, "Willkommen", welcome(), "public", "Kurze Einführung in Stapel")


# ---------- Medien ----------

def save_image(stack_id: str, raw: bytes, name_hint="") -> dict:
    d = MEDIA / stack_id
    d.mkdir(parents=True, exist_ok=True)
    mid = uid()
    try:
        im = Image.open(io.BytesIO(raw))
        fmt = im.format
        animated = getattr(im, "is_animated", False)
    except Exception:
        raise HTTPException(400, f"Kein lesbares Bild: {name_hint}")
    if animated and fmt in ("GIF", "WEBP"):
        fn = f"{mid}.{fmt.lower()}"
        (d / fn).write_bytes(raw)
        w, h = im.size
    else:
        im = ImageOps.exif_transpose(im)
        im = im.convert("RGBA" if im.mode in ("RGBA", "LA", "P") else "RGB")
        im.thumbnail((2000, 2000))
        fn = f"{mid}.webp"
        im.save(d / fn, "WEBP", quality=84)
        w, h = im.size
    return {"name": fn, "url": f"/media/{stack_id}/{fn}", "w": w, "h": h}


def list_media(stack_id: str):
    d = MEDIA / stack_id
    if not d.exists():
        return []
    out = []
    for f in sorted(d.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
        try:
            w, h = Image.open(f).size
        except Exception:
            w = h = 0
        out.append({"name": f.name, "url": f"/media/{stack_id}/{f.name}", "w": w, "h": h, "size": f.stat().st_size})
    return out


def copy_media(src_id: str, dst_id: str, data_json: str) -> str:
    s = MEDIA / src_id
    if s.exists():
        shutil.copytree(s, MEDIA / dst_id, dirs_exist_ok=True)
    return data_json.replace(f"/media/{src_id}/", f"/media/{dst_id}/")


# ---------- App ----------

app = FastAPI(title="Stapel", docs_url=None, redoc_url=None)
app.mount("/static", StaticFiles(directory=STATIC), name="static")

# Websites laufen auf einem eigenen Port: anderer Ursprung, damit deren JavaScript nicht mit Stapel-Rechten handeln kann.
sites_app = FastAPI(title="Stapel Websites", docs_url=None, redoc_url=None, openapi_url=None)


@sites_app.get("/")
def sites_root():
    return Response("<p>Hier liegen die Websites aus Stapel.</p>", media_type="text/html; charset=utf-8")


@app.middleware("http")
async def same_origin_only(req: Request, call_next):
    """Schreibende API-Aufrufe nur von Stapel selbst, nicht von fremden Seiten (CSRF-Schutz)."""
    if req.method in ("POST", "PUT", "PATCH", "DELETE") and req.url.path.startswith("/api/"):
        origin = req.headers.get("origin")
        if origin and origin != "null":
            host = req.headers.get("x-forwarded-host") or req.headers.get("host", "")
            if origin.split("://", 1)[-1] != host:
                return JSONResponse({"detail": "Fremder Ursprung"}, 403)
        elif origin == "null":
            return JSONResponse({"detail": "Fremder Ursprung"}, 403)
    return await call_next(req)


@app.middleware("http")
async def limit_size(req: Request, call_next):
    cl = req.headers.get("content-length")
    if cl and cl.isdigit() and int(cl) > MAX_UPLOAD:
        return JSONResponse({"detail": "Datei zu groß"}, 413)
    return await call_next(req)


@app.post("/api/login")
async def login(req: Request):
    body = await req.json()
    with db() as c:
        u = c.execute("select * from users where username=?", (str(body.get("username", "")).strip().lower(),)).fetchone()
    if not u or not check_pw(str(body.get("password", "")), u["pw"]):
        time.sleep(1)
        raise HTTPException(401, "Benutzername oder Passwort falsch")
    return set_login(JSONResponse({"ok": True}), req, u)


@app.post("/api/logout")
def logout():
    r = JSONResponse({"ok": True})
    r.delete_cookie("stapel")
    return r


@app.get("/api/me")
def me(req: Request):
    u = current_user(req)
    return {"user": {k: u[k] for k in ("id", "username", "name", "role")} if u else None, "sites_port": SITES_PORT}


@app.get("/api/stacks")
def stacks(req: Request):
    u, names = current_user(req), user_names()
    with db() as c:
        rows = c.execute("select * from stacks order by updated desc").fetchall()
    if not u:
        rows = [r for r in rows if r["visibility"] == "public" and not r["archived"]]
    else:
        rows = [r for r in rows if can_view(r, u)]
    return [meta(r, u=u, names=names) for r in rows]


@app.post("/api/stacks")
async def new_stack(req: Request):
    u = need_user(req)
    b = await req.json()
    name = str(b.get("name") or "Neuer Stack").strip()[:120]
    if b.get("template") == "site":
        sid = uid()
        SITES.create(sid, name)
        with db() as c:
            return meta(create_stack(c, name, {}, sid=sid, kind="site", owner=u["id"]), u=u)
    data = _fix_self_links(template(str(b.get("template", "blank")), name))
    with db() as c:
        return meta(create_stack(c, name, data, owner=u["id"]), u=u)


@app.get("/api/stacks/{slug}")
def stack(slug: str, req: Request):
    with db() as c:
        return meta(get_stack(c, slug, req), with_data=True, u=current_user(req))


@app.put("/api/stacks/{slug}")
async def save_stack(slug: str, req: Request):
    u = need_user(req)
    b = await req.json()
    with db() as c:
        r = get_stack(c, slug, req, "edit")
        if any(k in b for k in ("visibility", "slug", "archived")) and not can_manage(r, u):
            raise HTTPException(403, "Sichtbarkeit, Adresse und Archiv ändert nur, wem der Eintrag gehört")
        sets, vals = ["updated_by=?"], [u["id"]]
        if "data" in b and r["kind"] != "site":
            snapshot(c, r)
            sets.append("data=?"); vals.append(json.dumps(clean_data(b["data"]), ensure_ascii=False))
        if "name" in b:
            sets.append("name=?"); vals.append(str(b["name"])[:120] or "Ohne Titel")
        if "description" in b:
            sets.append("description=?"); vals.append(str(b["description"])[:500])
        if b.get("visibility") in VISIBILITY:
            sets.append("visibility=?"); vals.append(b["visibility"])
        if "archived" in b:
            sets.append("archived=?"); vals.append(1 if b["archived"] else 0)
        if b.get("slug"):
            sets.append("slug=?"); vals.append(unique_slug(c, str(b["slug"]), r["id"]))
        sets.append("updated=?"); vals.append(time.time())
        c.execute(f"update stacks set {','.join(sets)} where id=?", (*vals, r["id"]))
        return meta(c.execute("select * from stacks where id=?", (r["id"],)).fetchone(), u=u)


@app.delete("/api/stacks/{slug}")
def delete_stack(slug: str, req: Request):
    with db() as c:
        r = get_stack(c, slug, req, "manage")
        c.execute("delete from stacks where id=?", (r["id"],))
        c.execute("delete from versions where stack_id=?", (r["id"],))
    shutil.rmtree(MEDIA / r["id"], ignore_errors=True)
    SITES.remove_all(r["id"])
    return {"ok": True}


@app.post("/api/stacks/{slug}/duplicate")
def duplicate(slug: str, req: Request):
    u = need_user(req)
    with db() as c:
        r = get_stack(c, slug, req)
        nid = uid()
        if r["kind"] == "site":
            SITES.copy(r["id"], nid)
            return meta(create_stack(c, r["name"] + " (Kopie)", {}, "private", r["description"], nid, "site", u["id"]), u=u)
        data = json.loads(copy_media(r["id"], nid, r["data"]))
        return meta(create_stack(c, r["name"] + " (Kopie)", data, "private", r["description"], nid, owner=u["id"]), u=u)


@app.get("/api/stacks/{slug}/versions")
def versions(slug: str, req: Request):
    with db() as c:
        r = get_stack(c, slug, req, "edit")
        return [{"id": v["id"], "created": v["created"], "note": v["note"], "count": len(json.loads(v["data"])["cards"])}
                for v in c.execute("select * from versions where stack_id=? order by created desc", (r["id"],))]


@app.post("/api/stacks/{slug}/versions")
async def save_version(slug: str, req: Request):
    b = await req.json()
    with db() as c:
        snapshot(c, get_stack(c, slug, req, "edit"), str(b.get("note", ""))[:200], force=True)
    return {"ok": True}


@app.post("/api/stacks/{slug}/versions/{vid}/restore")
def restore(slug: str, vid: int, req: Request):
    with db() as c:
        r = get_stack(c, slug, req, "edit")
        v = c.execute("select * from versions where id=? and stack_id=?", (vid, r["id"])).fetchone()
        if not v:
            raise HTTPException(404, "Version nicht gefunden")
        snapshot(c, r, "Vor Wiederherstellung", force=True)
        c.execute("update stacks set data=?, updated=? where id=?", (v["data"], time.time(), r["id"]))
    return {"ok": True}


@app.get("/api/stacks/{slug}/media")
def media_list(slug: str, req: Request):
    with db() as c:
        return list_media(get_stack(c, slug, req, "edit")["id"])


@app.post("/api/stacks/{slug}/media")
async def media_upload(slug: str, req: Request, files: list[UploadFile] = File(...)):
    with db() as c:
        sid = get_stack(c, slug, req, "edit")["id"]
    return [save_image(sid, await f.read(), f.filename or "") for f in files]


@app.delete("/api/stacks/{slug}/media/{name}")
def media_delete(slug: str, name: str, req: Request):
    with db() as c:
        sid = get_stack(c, slug, req, "edit")["id"]
    p = MEDIA / sid / Path(name).name
    if p.exists():
        p.unlink()
    return {"ok": True}


@app.get("/media/{sid}/{name}")
def media_file(sid: str, name: str, req: Request):
    with db() as c:
        r = c.execute("select visibility, owner from stacks where id=?", (sid,)).fetchone()
    if not r or not can_view(r, current_user(req)):
        raise HTTPException(404)
    p = MEDIA / Path(sid).name / Path(name).name
    if not p.is_file():
        raise HTTPException(404)
    return FileResponse(p, headers={"Cache-Control": "public, max-age=31536000, immutable"})


@app.get("/api/stacks/{slug}/export")
def export(slug: str, req: Request):
    with db() as c:
        r = get_stack(c, slug, req, "edit")
    if r["kind"] == "site":
        return Response(SITES.zip_bytes(r["id"]), media_type="application/zip",
                        headers={"Content-Disposition": f'attachment; filename="{r["slug"]}.zip"'})
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("stapel.json", json.dumps({"format": "stapel/1", "id": r["id"], "name": r["name"], "description": r["description"],
                                              "data": json.loads(r["data"])}, ensure_ascii=False, indent=1))
        d = MEDIA / r["id"]
        if d.exists():
            for f in d.iterdir():
                z.write(f, f"media/{f.name}")
    return Response(buf.getvalue(), media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="{r["slug"]}.stapel.zip"'})


@app.post("/api/import")
async def import_stack(req: Request, file: UploadFile | None = File(None), code: str = Form(""), name: str = Form(""),
                       mode: str = Form("cards")):
    """Importiert: Stapel-Export (.zip), HTML-Seite(n) (.html/.zip), oder einen STAPEL:-Code aus dem Prototyp."""
    u = need_user(req)
    nid = uid()
    with db() as c:
        if code.strip():
            try:
                o = json.loads(base64.b64decode(code.strip().removeprefix("STAPEL:")).decode())
            except Exception:
                raise HTTPException(400, "Code ungültig")
            return meta(create_stack(c, name or o.get("name", "Importiert"), clean_data({"cards": o.get("cards")}), sid=nid, owner=u["id"]), u=u)
        if not file:
            raise HTTPException(400, "Keine Datei")
        raw = await file.read()
        fname = file.filename or "import"
        stem = re.sub(r"(\.stapel)?\.(zip|html?)$", "", fname, flags=re.I)
        if mode == "site":
            is_zip = zipfile.is_zipfile(io.BytesIO(raw))
            if not is_zip and not re.search(r"\.html?$", fname, re.I):
                raise HTTPException(400, "Für eine Website bitte eine .zip oder .html hochladen")
            try:
                if is_zip:
                    n = SITES.extract(nid, raw)
                else:
                    SITES.write(nid, "index.html", raw)
                    n = 1
            except ValueError as e:
                SITES.remove_all(nid)
                raise HTTPException(400, str(e))
            if not n or not SITES.entry(nid):
                SITES.remove_all(nid)
                raise HTTPException(400, "Keine HTML-Seite im Archiv gefunden")
            title = stem
            try:
                t = re.search(r"<title[^>]*>(.*?)</title>", SITES.read_text(nid, SITES.entry(nid)), re.I | re.S)
                title = re.sub(r"\s+", " ", t.group(1)).strip() if t and t.group(1).strip() else stem
            except Exception:
                pass
            return meta(create_stack(c, name or title, {}, sid=nid, kind="site", owner=u["id"]), u=u)
        files: dict[str, bytes] = {}
        if zipfile.is_zipfile(io.BytesIO(raw)):
            with zipfile.ZipFile(io.BytesIO(raw)) as z:
                if "stapel.json" in z.namelist():
                    o = json.loads(z.read("stapel.json"))
                    for n in z.namelist():
                        if n.startswith("media/") and not n.endswith("/"):
                            (MEDIA / nid).mkdir(parents=True, exist_ok=True)
                            (MEDIA / nid / Path(n).name).write_bytes(z.read(n))
                    txt = json.dumps(o["data"]).replace(f"/media/{o.get('id')}/", f"/media/{nid}/")
                    return meta(create_stack(c, name or o.get("name", stem), clean_data(json.loads(txt)), "private", o.get("description", ""), nid, owner=u["id"]), u=u)
                total = 0
                for info in z.infolist():
                    if info.is_dir() or "__MACOSX" in info.filename:
                        continue
                    total += info.file_size
                    if total > MAX_UPLOAD * 4:
                        raise HTTPException(413, "Archiv zu groß")
                    files[info.filename] = z.read(info)
        elif re.search(r"\.html?$", fname, re.I):
            files[fname] = raw
        else:
            raise HTTPException(400, "Erwartet: .zip, .html oder einen Stapel-Code")
        title, cards = import_html_files(files, lambda b, n: save_image(nid, b, n)["url"])
        if not cards:
            raise HTTPException(400, "Keine HTML-Seite gefunden")
        return meta(create_stack(c, name or title or stem, clean_data({"cards": cards}), sid=nid, owner=u["id"]), u=u)



# ---------- Websites ----------

def site_of(c, slug, req):
    r = get_stack(c, slug, req, "edit")
    if r["kind"] != "site":
        raise HTTPException(400, "Das ist keine Website")
    return r


def touch(sid, req=None):
    u = current_user(req) if req else None
    with db() as c:
        c.execute("update stacks set updated=?, updated_by=coalesce(?, updated_by) where id=?", (time.time(), u and u["id"], sid))


def _site_call(fn, *a):
    try:
        return fn(*a)
    except ValueError as e:
        raise HTTPException(400, str(e))
    except FileNotFoundError:
        raise HTTPException(404, "Datei nicht gefunden")
    except FileExistsError:
        raise HTTPException(409, "Es gibt dort schon eine Datei mit diesem Namen")


@app.get("/api/stacks/{slug}/files")
def site_files(slug: str, req: Request):
    with db() as c:
        r = site_of(c, slug, req)
    return {"files": SITES.files(r["id"]), "entry": SITES.entry(r["id"])}


@app.post("/api/stacks/{slug}/files")
async def site_upload(slug: str, req: Request, files: list[UploadFile] = File(...), dir: str = Form(""),
                      paths: list[str] = Form([]), unzip: bool = Form(False)):
    """Lädt Dateien in die Website. paths enthält relative Pfade (Ordner-Upload), unzip entpackt ZIPs."""
    with db() as c:
        r = site_of(c, slug, req)
    SITES.backup(r["id"], "automatisch")
    n = 0
    for i, f in enumerate(files):
        raw = await f.read()
        rel = paths[i] if i < len(paths) and paths[i] else (f.filename or "datei")
        target = f"{dir.strip('/')}/{rel}" if dir.strip("/") else rel
        if unzip and rel.lower().endswith(".zip") and zipfile.is_zipfile(io.BytesIO(raw)):
            n += _site_call(SITES.extract, r["id"], raw, dir.strip("/"))
        else:
            _site_call(SITES.write, r["id"], target, raw)
            n += 1
    touch(r["id"], req)
    return {"ok": True, "count": n}


@app.get("/api/stacks/{slug}/file")
def site_read(slug: str, path: str, req: Request):
    with db() as c:
        r = site_of(c, slug, req)
    if not SITES.is_text(path):
        raise HTTPException(400, "Nur Textdateien lassen sich hier bearbeiten")
    return {"path": path, "content": _site_call(SITES.read_text, r["id"], path)}


@app.put("/api/stacks/{slug}/file")
async def site_save(slug: str, req: Request):
    b = await req.json()
    with db() as c:
        r = site_of(c, slug, req)
    path = str(b.get("path", ""))
    if not SITES.is_text(path) and b.get("content"):
        raise HTTPException(400, "Nur Textdateien lassen sich hier speichern")
    SITES.backup(r["id"], "automatisch")
    _site_call(SITES.write, r["id"], path, str(b.get("content", "")).encode("utf-8"))
    touch(r["id"], req)
    return {"ok": True}


@app.post("/api/stacks/{slug}/folder")
async def site_mkdir(slug: str, req: Request):
    b = await req.json()
    with db() as c:
        r = site_of(c, slug, req)
    _site_call(SITES.mkdir, r["id"], str(b.get("path", "")))
    return {"ok": True}


@app.post("/api/stacks/{slug}/move")
async def site_move(slug: str, req: Request):
    b = await req.json()
    with db() as c:
        r = site_of(c, slug, req)
    SITES.backup(r["id"], "automatisch")
    _site_call(SITES.move, r["id"], str(b.get("from", "")), str(b.get("to", "")))
    touch(r["id"], req)
    return {"ok": True}


@app.delete("/api/stacks/{slug}/file")
def site_delete(slug: str, path: str, req: Request):
    with db() as c:
        r = site_of(c, slug, req)
    SITES.backup(r["id"], "automatisch")
    _site_call(SITES.delete, r["id"], path)
    touch(r["id"], req)
    return {"ok": True}


@app.post("/api/stacks/{slug}/replace")
async def site_replace(slug: str, req: Request, file: UploadFile = File(...)):
    """Ersetzt die ganze Website durch eine neue ZIP; die alte bleibt als Sicherung."""
    with db() as c:
        r = site_of(c, slug, req)
    raw = await file.read()
    if not zipfile.is_zipfile(io.BytesIO(raw)):
        raise HTTPException(400, "Bitte eine .zip hochladen")
    SITES.backup(r["id"], "vor dem Ersetzen", force=True)
    n = _site_call(SITES.extract, r["id"], raw, "", True)
    touch(r["id"], req)
    return {"ok": True, "count": n}


@app.get("/api/stacks/{slug}/backups")
def site_backups(slug: str, req: Request):
    with db() as c:
        r = site_of(c, slug, req)
    return SITES.list_backups(r["id"])


@app.post("/api/stacks/{slug}/backups")
async def site_backup_now(slug: str, req: Request):
    b = await req.json()
    with db() as c:
        r = site_of(c, slug, req)
    SITES.backup(r["id"], str(b.get("note", "")), force=True)
    return {"ok": True}


@app.post("/api/stacks/{slug}/backups/{bid}/restore")
def site_restore(slug: str, bid: str, req: Request):
    with db() as c:
        r = site_of(c, slug, req)
    _site_call(SITES.restore, r["id"], bid)
    touch(r["id"], req)
    return {"ok": True}


@app.post("/api/stacks/{slug}/to-cards")
def site_to_cards(slug: str, req: Request):
    """Macht aus einer gehosteten Website einen neuen Karten-Stack (die Website bleibt erhalten)."""
    with db() as c:
        r = site_of(c, slug, req)
        files = {f["path"]: (SITES.dir(r["id"]) / f["path"]).read_bytes() for f in SITES.files(r["id"])}
        nid = uid()
        title, cards = import_html_files(files, lambda b, n: save_image(nid, b, n)["url"])
        if not cards:
            raise HTTPException(400, "Keine HTML-Seite gefunden")
        u = current_user(req)
        return meta(create_stack(c, r["name"] + " (Karten)", clean_data({"cards": cards}), sid=nid, owner=u["id"]), u=u)



# ---------- Benutzer & Einladungen ----------

def user_out(r, counts=None):
    d = {k: r[k] for k in ("id", "username", "name", "role", "created")}
    if counts is not None:
        d["stacks"] = counts.get(r["id"], 0)
    return d


def check_username(c, name: str, own_id=None) -> str:
    n = name.strip().lower()
    if not USERNAME_RE.fullmatch(n):
        raise HTTPException(400, "Benutzername: 2–32 Zeichen, nur a–z, 0–9, Punkt, Strich, Unterstrich")
    r = c.execute("select id from users where username=?", (n,)).fetchone()
    if r and r["id"] != own_id:
        raise HTTPException(409, "Den Benutzernamen gibt es schon")
    return n


def check_password(pw: str) -> str:
    if len(pw) < 8:
        raise HTTPException(400, "Das Passwort braucht mindestens 8 Zeichen")
    return pw


@app.put("/api/me")
async def update_me(req: Request):
    u = need_user(req)
    b = await req.json()
    resp = JSONResponse({"ok": True})
    with db() as c:
        if b.get("name") is not None:
            c.execute("update users set name=? where id=?", (str(b["name"]).strip()[:60] or u["username"], u["id"]))
        if b.get("username"):
            c.execute("update users set username=? where id=?", (check_username(c, str(b["username"]), u["id"]), u["id"]))
        if b.get("password_new"):
            if not check_pw(str(b.get("password_old", "")), u["pw"]):
                time.sleep(1)
                raise HTTPException(400, "Das bisherige Passwort stimmt nicht")
            c.execute("update users set pw=?, gen=gen+1 where id=?", (hash_pw(check_password(str(b["password_new"]))), u["id"]))
        nu = c.execute("select * from users where id=?", (u["id"],)).fetchone()
    return set_login(resp, req, nu)  # neues Cookie, alte Sitzungen anderswo sind nach Passwortwechsel abgemeldet


@app.get("/api/users")
def list_users(req: Request):
    need_admin(req)
    with db() as c:
        counts = {r["owner"]: r["n"] for r in c.execute("select owner, count(*) n from stacks group by owner")}
        return [user_out(r, counts) for r in c.execute("select * from users order by created")]


@app.put("/api/users/{user_id}")
async def update_user(user_id: str, req: Request):
    me_ = need_admin(req)
    b = await req.json()
    with db() as c:
        if b.get("role") in ("admin", "member"):
            if user_id == me_["id"] and b["role"] != "admin":
                raise HTTPException(400, "Du kannst dir die Admin-Rechte nicht selbst nehmen")
            c.execute("update users set role=? where id=?", (b["role"], user_id))
    return {"ok": True}


@app.delete("/api/users/{user_id}")
def delete_user(user_id: str, req: Request):
    me_ = need_admin(req)
    if user_id == me_["id"]:
        raise HTTPException(400, "Dein eigenes Konto kannst du nicht löschen")
    with db() as c:
        c.execute("update stacks set owner=? where owner=?", (me_["id"], user_id))  # Inhalte gehen an dich über
        c.execute("delete from invites where user_id=?", (user_id,))
        c.execute("delete from users where id=?", (user_id,))
    return {"ok": True}


def new_invite(c, kind, role, user_id, creator) -> str:
    t = secrets.token_urlsafe(18)
    c.execute("insert into invites values(?,?,?,?,?,?,?,0)", (t, kind, role, user_id, creator, time.time(), time.time() + 7 * 86400))
    return t


@app.post("/api/users/{user_id}/reset")
def reset_link(user_id: str, req: Request):
    me_ = need_admin(req)
    with db() as c:
        if not c.execute("select 1 from users where id=?", (user_id,)).fetchone():
            raise HTTPException(404, "Benutzer nicht gefunden")
        c.execute("delete from invites where kind='reset' and user_id=? and used=0", (user_id,))
        return {"token": new_invite(c, "reset", "", user_id, me_["id"])}


@app.get("/api/invites")
def list_invites(req: Request):
    need_admin(req)
    with db() as c:
        return [dict(r) for r in c.execute("select token, kind, role, user_id, created, expires from invites where used=0 and expires>? order by created desc", (time.time(),))]


@app.post("/api/invites")
async def create_invite(req: Request):
    me_ = need_admin(req)
    b = await req.json()
    with db() as c:
        return {"token": new_invite(c, "invite", "admin" if b.get("role") == "admin" else "member", None, me_["id"])}


@app.delete("/api/invites/{token}")
def revoke_invite(token: str, req: Request):
    need_admin(req)
    with db() as c:
        c.execute("delete from invites where token=?", (token,))
    return {"ok": True}


def valid_invite(c, token):
    r = c.execute("select * from invites where token=? and used=0 and expires>?", (token, time.time())).fetchone()
    if not r:
        raise HTTPException(404, "Dieser Link ist abgelaufen oder wurde schon benutzt")
    return r


@app.get("/api/invite/{token}")
def invite_info(token: str):
    with db() as c:
        r = valid_invite(c, token)
        u = c.execute("select username, name from users where id=?", (r["user_id"],)).fetchone() if r["user_id"] else None
    return {"kind": r["kind"], "role": r["role"], "username": u["username"] if u else "", "name": u["name"] if u else ""}


@app.post("/api/invite/{token}")
async def accept_invite(token: str, req: Request):
    b = await req.json()
    pw = check_password(str(b.get("password", "")))
    with db() as c:
        r = valid_invite(c, token)
        if r["kind"] == "reset":
            c.execute("update users set pw=?, gen=gen+1 where id=?", (hash_pw(pw), r["user_id"]))
            uid_ = r["user_id"]
        else:
            uname = check_username(c, str(b.get("username", "")))
            uid_ = uid()
            c.execute("insert into users values(?,?,?,?,?,1,?)",
                      (uid_, uname, str(b.get("name", "")).strip()[:60] or uname, hash_pw(pw), r["role"], time.time()))
        c.execute("update invites set used=1 where token=?", (token,))
        u = c.execute("select * from users where id=?", (uid_,)).fetchone()
    return set_login(JSONResponse({"ok": True}), req, u)


@app.get("/w/{slug}")
@app.get("/w/{slug}/{path:path}")
def site_redirect(slug: str, req: Request, path: str = ""):
    """Alte Links: Websites liegen auf eigenem Port."""
    host = (req.headers.get("x-forwarded-host") or req.headers.get("host", "")).rsplit(":", 1)[0]
    q = f"?{req.url.query}" if req.url.query else ""
    return RedirectResponse(f"{req.url.scheme}://{host}:{SITES_PORT}/w/{slug}/{path}{q}", 307)

@app.get("/site/{slug}")
def site_manager(slug: str):
    return page("site.html")


# ---------- Seiten ----------

def page(n):
    return FileResponse(STATIC / n, headers={"Cache-Control": "no-cache"})


@app.get("/")
def index():
    return page("library.html")


@app.get("/login")
def login_page():
    return page("login.html")


@app.get("/s/{slug}")
@app.get("/s/{slug}/{n}")
@app.get("/embed/{slug}")
@app.get("/embed/{slug}/{n}")
def stack_page(slug: str, n: str = ""):
    return page("stack.html")


@app.get("/konto")
def account_page():
    return page("konto.html")


@app.get("/einladung/{token}")
def invite_page(token: str):
    return page("invite.html")


@app.get("/healthz")
def health():
    return {"ok": True}


@sites_app.get("/w/{slug}")
def site_root(slug: str):
    return RedirectResponse(f"/w/{slug}/", 308)


@sites_app.get("/w/{slug}/{path:path}")
def site_serve(slug: str, path: str, req: Request):
    with db() as c:
        r = c.execute("select * from stacks where slug=? and kind='site'", (slug,)).fetchone()
    if not r or not can_view(r, current_user(req)):
        return Response("<h1>404 – Nicht gefunden</h1>", 404, media_type="text/html; charset=utf-8")
    try:
        p = SITES.path(r["id"], path)
    except ValueError:
        raise HTTPException(404)
    if p.is_dir():
        if path and not path.endswith("/"):
            return RedirectResponse(f"/w/{slug}/{path}/", 308)
        for idx in ("index.html", "index.htm"):
            if (p / idx).is_file():
                p = p / idx
                break
        else:
            if not path:
                e = SITES.entry(r["id"])
                if e:
                    return RedirectResponse(f"/w/{slug}/{e}", 307)
            return Response("<h1>404 – Nicht gefunden</h1>", 404, media_type="text/html; charset=utf-8")
    if not p.is_file():
        return Response("<h1>404 – Nicht gefunden</h1>", 404, media_type="text/html; charset=utf-8")
    return FileResponse(p, headers={"Cache-Control": "no-cache"})


