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
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from PIL import Image, ImageOps

from .importer import import_html_files

DATA = Path(os.environ.get("STAPEL_DATA", "/data"))
MEDIA = DATA / "media"
STATIC = Path(__file__).parent / "static"
DATA.mkdir(parents=True, exist_ok=True)
MEDIA.mkdir(exist_ok=True)

MAX_UPLOAD = int(os.environ.get("STAPEL_MAX_UPLOAD_MB", "50")) * 1024 * 1024
VERSION_INTERVAL = 300  # automatische Version höchstens alle 5 Minuten
VERSION_KEEP = 60
VISIBILITY = ("private", "unlisted", "public")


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


def is_admin(req: Request) -> bool:
    t = req.cookies.get("stapel")
    if not t or "." not in t:
        return False
    exp, sig = t.split(".", 1)
    return exp.isdigit() and int(exp) > time.time() and hmac.compare_digest(sig, _sign(exp))


def need_admin(req: Request):
    if not is_admin(req):
        raise HTTPException(401, "Nicht angemeldet")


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


def get_stack(c, slug: str, req: Request, admin_only=False):
    r = c.execute("select * from stacks where slug=?", (slug,)).fetchone()
    if not r:
        raise HTTPException(404, "Stack nicht gefunden")
    if (admin_only or r["visibility"] == "private") and not is_admin(req):
        raise HTTPException(404 if not admin_only else 401, "Stack nicht gefunden")
    return r


def meta(r, with_data=False):
    data = json.loads(r["data"])
    m = {k: r[k] for k in ("id", "slug", "name", "description", "visibility", "created", "updated")}
    m["archived"] = bool(r["archived"])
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


def create_stack(c, name: str, data: dict, visibility="private", description="", sid=None) -> sqlite3.Row:
    sid = sid or uid()
    slug = unique_slug(c, name)
    now = time.time()
    c.execute("insert into stacks values(?,?,?,?,?,0,?,?,?)",
              (sid, slug, name[:120] or "Ohne Titel", description, visibility, json.dumps(data, ensure_ascii=False), now, now))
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


@app.middleware("http")
async def limit_size(req: Request, call_next):
    cl = req.headers.get("content-length")
    if cl and cl.isdigit() and int(cl) > MAX_UPLOAD:
        return JSONResponse({"detail": "Datei zu groß"}, 413)
    return await call_next(req)


@app.post("/api/login")
async def login(req: Request):
    body = await req.json()
    if not hmac.compare_digest(str(body.get("password", "")), ADMIN_PW):
        time.sleep(1)
        raise HTTPException(401, "Falsches Passwort")
    exp = str(int(time.time()) + 60 * 60 * 24 * 30)
    r = JSONResponse({"ok": True})
    secure = req.headers.get("x-forwarded-proto", req.url.scheme) == "https"
    r.set_cookie("stapel", f"{exp}.{_sign(exp)}", max_age=60 * 60 * 24 * 30, httponly=True, samesite="lax", secure=secure)
    return r


@app.post("/api/logout")
def logout():
    r = JSONResponse({"ok": True})
    r.delete_cookie("stapel")
    return r


@app.get("/api/me")
def me(req: Request):
    return {"admin": is_admin(req)}


@app.get("/api/stacks")
def stacks(req: Request):
    admin = is_admin(req)
    with db() as c:
        q = "select * from stacks" + ("" if admin else " where visibility='public' and archived=0") + " order by updated desc"
        return [meta(r) for r in c.execute(q)]


@app.post("/api/stacks")
async def new_stack(req: Request):
    need_admin(req)
    b = await req.json()
    name = str(b.get("name") or "Neuer Stack").strip()[:120]
    data = _fix_self_links(template(str(b.get("template", "blank")), name))
    with db() as c:
        return meta(create_stack(c, name, data))


@app.get("/api/stacks/{slug}")
def stack(slug: str, req: Request):
    with db() as c:
        m = meta(get_stack(c, slug, req), with_data=True)
        m["admin"] = is_admin(req)
        return m


@app.put("/api/stacks/{slug}")
async def save_stack(slug: str, req: Request):
    need_admin(req)
    b = await req.json()
    with db() as c:
        r = get_stack(c, slug, req)
        sets, vals = [], []
        if "data" in b:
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
        if sets:
            sets.append("updated=?"); vals.append(time.time())
            c.execute(f"update stacks set {','.join(sets)} where id=?", (*vals, r["id"]))
        return meta(c.execute("select * from stacks where id=?", (r["id"],)).fetchone())


@app.delete("/api/stacks/{slug}")
def delete_stack(slug: str, req: Request):
    need_admin(req)
    with db() as c:
        r = get_stack(c, slug, req)
        c.execute("delete from stacks where id=?", (r["id"],))
        c.execute("delete from versions where stack_id=?", (r["id"],))
    shutil.rmtree(MEDIA / r["id"], ignore_errors=True)
    return {"ok": True}


@app.post("/api/stacks/{slug}/duplicate")
def duplicate(slug: str, req: Request):
    need_admin(req)
    with db() as c:
        r = get_stack(c, slug, req)
        nid = uid()
        data = json.loads(copy_media(r["id"], nid, r["data"]))
        return meta(create_stack(c, r["name"] + " (Kopie)", data, "private", r["description"], nid))


@app.get("/api/stacks/{slug}/versions")
def versions(slug: str, req: Request):
    need_admin(req)
    with db() as c:
        r = get_stack(c, slug, req)
        return [{"id": v["id"], "created": v["created"], "note": v["note"], "count": len(json.loads(v["data"])["cards"])}
                for v in c.execute("select * from versions where stack_id=? order by created desc", (r["id"],))]


@app.post("/api/stacks/{slug}/versions")
async def save_version(slug: str, req: Request):
    need_admin(req)
    b = await req.json()
    with db() as c:
        snapshot(c, get_stack(c, slug, req), str(b.get("note", ""))[:200], force=True)
    return {"ok": True}


@app.post("/api/stacks/{slug}/versions/{vid}/restore")
def restore(slug: str, vid: int, req: Request):
    need_admin(req)
    with db() as c:
        r = get_stack(c, slug, req)
        v = c.execute("select * from versions where id=? and stack_id=?", (vid, r["id"])).fetchone()
        if not v:
            raise HTTPException(404, "Version nicht gefunden")
        snapshot(c, r, "Vor Wiederherstellung", force=True)
        c.execute("update stacks set data=?, updated=? where id=?", (v["data"], time.time(), r["id"]))
    return {"ok": True}


@app.get("/api/stacks/{slug}/media")
def media_list(slug: str, req: Request):
    need_admin(req)
    with db() as c:
        return list_media(get_stack(c, slug, req)["id"])


@app.post("/api/stacks/{slug}/media")
async def media_upload(slug: str, req: Request, files: list[UploadFile] = File(...)):
    need_admin(req)
    with db() as c:
        sid = get_stack(c, slug, req)["id"]
    return [save_image(sid, await f.read(), f.filename or "") for f in files]


@app.delete("/api/stacks/{slug}/media/{name}")
def media_delete(slug: str, name: str, req: Request):
    need_admin(req)
    with db() as c:
        sid = get_stack(c, slug, req)["id"]
    p = MEDIA / sid / Path(name).name
    if p.exists():
        p.unlink()
    return {"ok": True}


@app.get("/media/{sid}/{name}")
def media_file(sid: str, name: str, req: Request):
    with db() as c:
        r = c.execute("select visibility from stacks where id=?", (sid,)).fetchone()
    if not r or (r["visibility"] == "private" and not is_admin(req)):
        raise HTTPException(404)
    p = MEDIA / Path(sid).name / Path(name).name
    if not p.is_file():
        raise HTTPException(404)
    return FileResponse(p, headers={"Cache-Control": "public, max-age=31536000, immutable"})


@app.get("/api/stacks/{slug}/export")
def export(slug: str, req: Request):
    need_admin(req)
    with db() as c:
        r = get_stack(c, slug, req)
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
async def import_stack(req: Request, file: UploadFile | None = File(None), code: str = Form(""), name: str = Form("")):
    """Importiert: Stapel-Export (.zip), HTML-Seite(n) (.html/.zip), oder einen STAPEL:-Code aus dem Prototyp."""
    need_admin(req)
    nid = uid()
    with db() as c:
        if code.strip():
            try:
                o = json.loads(base64.b64decode(code.strip().removeprefix("STAPEL:")).decode())
            except Exception:
                raise HTTPException(400, "Code ungültig")
            return meta(create_stack(c, name or o.get("name", "Importiert"), clean_data({"cards": o.get("cards")}), sid=nid))
        if not file:
            raise HTTPException(400, "Keine Datei")
        raw = await file.read()
        fname = file.filename or "import"
        stem = re.sub(r"(\.stapel)?\.(zip|html?)$", "", fname, flags=re.I)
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
                    return meta(create_stack(c, name or o.get("name", stem), clean_data(json.loads(txt)), "private", o.get("description", ""), nid))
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
        return meta(create_stack(c, name or title or stem, clean_data({"cards": cards}), sid=nid))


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


@app.get("/healthz")
def health():
    return {"ok": True}
