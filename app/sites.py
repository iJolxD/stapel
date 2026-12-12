"""Website-Modus: HTML-Seiten unverändert speichern und ausliefern, Dateien verwalten, Sicherungen."""
import io
import posixpath
import shutil
import time
import zipfile
from pathlib import Path

SKIP = (".DS_Store", "Thumbs.db", "desktop.ini")
BACKUP_INTERVAL = 1800  # automatische Sicherung höchstens alle 30 Minuten
BACKUP_KEEP = 15
TEXT_EXT = (".html", ".htm", ".css", ".js", ".mjs", ".json", ".txt", ".md", ".xml", ".svg", ".csv", ".php", ".shtml", ".htaccess")

STARTER = """<!DOCTYPE html>
<html lang="de">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{name}</title>
<style>
  body {{ font-family: system-ui, sans-serif; max-width: 680px; margin: 60px auto; padding: 0 20px; line-height: 1.6; }}
</style>
</head>
<body>
  <h1>{name}</h1>
  <p>Diese Seite liegt in Stapel. Öffne die Dateiverwaltung, um sie zu bearbeiten oder Dateien hochzuladen.</p>
</body>
</html>
"""


class Sites:
    def __init__(self, data: Path, max_bytes: int):
        self.root = data / "sites"
        self.backups = data / "site-backups"
        self.root.mkdir(parents=True, exist_ok=True)
        self.backups.mkdir(parents=True, exist_ok=True)
        self.max_bytes = max_bytes

    # ---------- Pfade ----------
    def dir(self, sid: str) -> Path:
        return self.root / Path(sid).name

    @staticmethod
    def rel(p: str) -> str:
        """Normalisiert einen relativen Pfad und verhindert Ausbrüche aus dem Website-Ordner."""
        p = (p or "").replace("\\", "/").strip().lstrip("/")
        if not p:
            return ""
        n = posixpath.normpath(p)
        if n in (".", "") or n.startswith("../") or n == ".." or "/../" in f"/{n}/":
            raise ValueError("Ungültiger Pfad")
        if any(seg.startswith(".") and seg not in (".htaccess", ".well-known") for seg in n.split("/")):
            raise ValueError("Versteckte Dateien sind nicht erlaubt")
        return n

    def path(self, sid: str, rel: str) -> Path:
        r = self.rel(rel)
        base = self.dir(sid).resolve()
        p = (base / r).resolve() if r else base
        if p != base and base not in p.parents:
            raise ValueError("Ungültiger Pfad")
        return p

    # ---------- Inhalt ----------
    def create(self, sid: str, name: str):
        d = self.dir(sid)
        d.mkdir(parents=True, exist_ok=True)
        (d / "index.html").write_text(STARTER.format(name=name.replace("<", "&lt;")), encoding="utf-8")

    def files(self, sid: str) -> list[dict]:
        d = self.dir(sid)
        if not d.exists():
            return []
        out = []
        for p in sorted(d.rglob("*")):
            if p.is_file():
                st = p.stat()
                out.append({"path": p.relative_to(d).as_posix(), "size": st.st_size, "mtime": st.st_mtime})
        return out

    def count(self, sid: str) -> int:
        d = self.dir(sid)
        return sum(1 for p in d.rglob("*") if p.is_file()) if d.exists() else 0

    def entry(self, sid: str) -> str:
        d = self.dir(sid)
        if (d / "index.html").exists():
            return "index.html"
        if (d / "index.htm").exists():
            return "index.htm"
        html = [f["path"] for f in self.files(sid) if f["path"].lower().endswith((".html", ".htm"))]
        return sorted(html, key=lambda p: (p.count("/"), p))[0] if html else ""

    def write(self, sid: str, rel: str, raw: bytes):
        p = self.path(sid, rel)
        if p == self.dir(sid).resolve():
            raise ValueError("Dateiname fehlt")
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(raw)

    def read_text(self, sid: str, rel: str) -> str:
        p = self.path(sid, rel)
        raw = p.read_bytes()
        for enc in ("utf-8", "windows-1252"):
            try:
                return raw.decode(enc)
            except UnicodeDecodeError:
                pass
        return raw.decode("latin-1")

    def mkdir(self, sid: str, rel: str):
        self.path(sid, rel).mkdir(parents=True, exist_ok=True)

    def delete(self, sid: str, rel: str):
        p = self.path(sid, rel)
        if p == self.dir(sid).resolve():
            raise ValueError("Der ganze Website-Ordner kann hier nicht gelöscht werden")
        if p.is_dir():
            shutil.rmtree(p)
        elif p.exists():
            p.unlink()

    def move(self, sid: str, src: str, dst: str):
        a, b = self.path(sid, src), self.path(sid, dst)
        if not a.exists():
            raise FileNotFoundError(src)
        if b.exists():
            raise FileExistsError(dst)
        b.parent.mkdir(parents=True, exist_ok=True)
        a.rename(b)

    def extract(self, sid: str, raw: bytes, subdir: str = "", replace: bool = False) -> int:
        """Entpackt eine ZIP in die Website (optional in einen Unterordner). Liefert die Anzahl Dateien."""
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            items = [i for i in z.infolist() if not i.is_dir() and "__MACOSX" not in i.filename
                     and not Path(i.filename).name.startswith("._") and Path(i.filename).name not in SKIP]
            if sum(i.file_size for i in items) > self.max_bytes * 4:
                raise ValueError("Archiv zu groß")
            names = [i.filename.replace("\\", "/").lstrip("/") for i in items]
            # Gemeinsamen Oberordner abschneiden (typisch: website.zip/website/index.html)
            prefix = ""
            tops = {n.split("/", 1)[0] for n in names}
            if len(tops) == 1 and all("/" in n for n in names):
                prefix = tops.pop() + "/"
            if replace:
                d = self.dir(sid)
                shutil.rmtree(d, ignore_errors=True)
                d.mkdir(parents=True)
            n = 0
            for i, name in zip(items, names):
                rel = name[len(prefix):]
                try:
                    self.write(sid, posixpath.join(subdir, rel) if subdir else rel, z.read(i))
                    n += 1
                except ValueError:
                    continue  # versteckte oder ungültige Pfade überspringen
            return n

    def zip_bytes(self, sid: str) -> bytes:
        buf = io.BytesIO()
        d = self.dir(sid)
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for p in d.rglob("*") if d.exists() else []:
                if p.is_file():
                    z.write(p, p.relative_to(d).as_posix())
        return buf.getvalue()

    def remove_all(self, sid: str):
        shutil.rmtree(self.dir(sid), ignore_errors=True)
        shutil.rmtree(self.backups / Path(sid).name, ignore_errors=True)

    def copy(self, src: str, dst: str):
        if self.dir(src).exists():
            shutil.copytree(self.dir(src), self.dir(dst))

    # ---------- Sicherungen ----------
    def backup(self, sid: str, note: str = "", force: bool = False):
        d = self.backups / Path(sid).name
        d.mkdir(parents=True, exist_ok=True)
        existing = sorted(d.glob("*.zip"))
        if not force and existing and time.time() - existing[-1].stat().st_mtime < BACKUP_INTERVAL:
            return
        if not self.dir(sid).exists():
            return
        safe = "".join(ch for ch in note if ch.isalnum() or ch in " -_äöüÄÖÜß")[:60].strip().replace(" ", "_")
        (d / f"{int(time.time() * 1000)}{'_' + safe if safe else ''}.zip").write_bytes(self.zip_bytes(sid))
        for old in sorted(d.glob("*.zip"))[:-BACKUP_KEEP]:
            old.unlink()

    def list_backups(self, sid: str) -> list[dict]:
        d = self.backups / Path(sid).name
        out = []
        for p in sorted(d.glob("*.zip"), reverse=True) if d.exists() else []:
            ts, _, note = p.stem.partition("_")
            with zipfile.ZipFile(p) as z:
                count = len([i for i in z.infolist() if not i.is_dir()])
            out.append({"id": p.name, "created": int(ts) / 1000, "note": note.replace("_", " "), "count": count, "size": p.stat().st_size})
        return out

    def restore(self, sid: str, bid: str):
        p = self.backups / Path(sid).name / Path(bid).name
        if not p.exists():
            raise FileNotFoundError(bid)
        raw = p.read_bytes()
        self.backup(sid, "vor Wiederherstellung", force=True)
        d = self.dir(sid)
        shutil.rmtree(d, ignore_errors=True)
        d.mkdir(parents=True)
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            z.extractall(d)

    @staticmethod
    def is_text(rel: str) -> bool:
        return rel.lower().endswith(TEXT_EXT)
