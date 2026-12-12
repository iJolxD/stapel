"""Macht aus einfachen HTML-Seiten Stapel-Karten.

Jede HTML-Datei wird zu einer Karte (bei vielen Bildern/Links zu mehreren).
Links auf andere Seiten im Upload werden zu Buttons, die auf deren Karte springen,
externe Links zu Link-Kacheln, lokale Bilder landen in der Mediathek.
"""
import posixpath
import re
import uuid
from urllib.parse import unquote, urlparse

from bs4 import BeautifulSoup, UnicodeDammit

BLOCKS = ["p", "div", "h1", "h2", "h3", "h4", "h5", "h6", "li", "tr", "table", "pre", "blockquote",
          "center", "dt", "dd", "ul", "ol", "hr", "form", "section", "article", "header", "footer"]
IMG_EXT = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp")


def _id():
    return uuid.uuid4().hex[:10]


def _norm(p: str) -> str:
    return posixpath.normpath(p.replace("\\", "/")).lstrip("./").lower()


def _resolve(page: str, href: str) -> str:
    u = urlparse(href)
    if u.scheme or u.netloc:
        return ""
    path = unquote(u.path)
    if not path:
        return ""
    base = posixpath.dirname(page)
    return _norm(path.lstrip("/") if path.startswith("/") else posixpath.join(base, path))


def _color(v: str | None) -> str:
    if not v:
        return ""
    v = v.strip()
    if re.fullmatch(r"#?[0-9a-fA-F]{6}", v):
        return "#" + v.lstrip("#").lower()
    named = {"white": "#ffffff", "black": "#000000", "silver": "#c0c0c0", "gray": "#808080", "grey": "#808080",
             "navy": "#000080", "blue": "#0000ff", "teal": "#008080", "maroon": "#800000", "yellow": "#ffff00", "beige": "#f5f5dc"}
    return named.get(v.lower(), "")


def _text_of(body) -> str:
    for br in body.find_all("br"):
        br.replace_with("\n")
    for t in body.find_all(BLOCKS):
        t.insert_before("\n\n")
        t.insert_after("\n\n")
    for li in body.find_all("li"):
        li.insert_before("• ")
    raw = body.get_text("")
    lines = [re.sub(r"[ \t\r\f\v ]+", " ", ln).strip() for ln in raw.split("\n")]
    txt = "\n".join(lines)
    txt = re.sub(r"\n{3,}", "\n\n", txt).strip()
    return re.sub(r"\n\n(?=• )", "\n", txt)


def _el(type_, x, y, w, h, **kw):
    return {"id": _id(), "type": type_, "x": x, "y": y, "w": w, "h": h, **kw}


def import_html_files(files: dict[str, bytes], store_image) -> tuple[str, list]:
    """files: Pfad -> Bytes. store_image(bytes, name) -> URL. Liefert (Stacktitel, Karten)."""
    norm = {_norm(k): v for k, v in files.items()}
    pages = [k for k in norm if k.endswith((".html", ".htm"))]
    if not pages:
        return "", []

    # Startseite zuerst, dann in Link-Reihenfolge (Breitensuche), Rest alphabetisch
    start = next((p for p in pages if posixpath.basename(p) in ("index.html", "index.htm", "default.htm", "default.html")),
                 sorted(pages, key=lambda p: (p.count("/"), p))[0])
    soups = {}
    for p in pages:
        dammit = UnicodeDammit(norm[p], ["utf-8", "windows-1252", "iso-8859-1"])
        s = BeautifulSoup(dammit.unicode_markup or "", "html.parser")
        for t in s(["script", "style", "noscript", "iframe", "object", "embed", "applet"]):
            t.decompose()
        soups[p] = s
    order, seen, queue = [], {start}, [start]
    while queue:
        p = queue.pop(0)
        order.append(p)
        for a in soups[p].find_all("a", href=True):
            t = _resolve(p, a["href"])
            if t in soups and t not in seen:
                seen.add(t)
                queue.append(t)
    order += sorted(p for p in pages if p not in seen)

    card_id = {p: _id() for p in order}
    img_cache: dict[str, str] = {}

    def image(page, src):
        path = _resolve(page, src)
        if not path or path not in norm or not path.endswith(IMG_EXT):
            return ""
        if path not in img_cache:
            try:
                img_cache[path] = store_image(norm[path], path)
            except Exception:
                img_cache[path] = ""
        return img_cache[path]

    titles = {}
    for p in order:
        s = soups[p]
        h1 = s.find(["h1", "h2"])
        t = (s.title.get_text(" ", strip=True) if s.title else "") or (h1.get_text(" ", strip=True) if h1 else "")
        titles[p] = (t or posixpath.splitext(posixpath.basename(p))[0]).strip()[:80]

    cards = []
    for p in order:
        s = soups[p]
        body = s.body or s
        title = titles[p]
        bg = _color(body.get("bgcolor")) or "#ffffff"
        bg_img = image(p, body.get("background")) if body.get("background") else ""
        chapter = posixpath.dirname(p).split("/")[-1].replace("-", " ").replace("_", " ").title() if "/" in p else ""

        imgs, internal, external, seen_l = [], [], [], set()
        for im in body.find_all("img", src=True):
            u = image(p, im["src"])
            if u and u not in imgs:
                imgs.append(u)
        for a in body.find_all("a", href=True):
            href = a["href"].strip()
            label = a.get_text(" ", strip=True)[:60]
            t = _resolve(p, href)
            if t in card_id:
                if t != p and t not in seen_l:
                    seen_l.add(t)
                    internal.append((label or titles[t], card_id[t]))
            elif re.match(r"https?://", href, re.I) and href not in seen_l:
                seen_l.add(href)
                external.append((label or urlparse(href).netloc, href))

        text = _text_of(body)
        if text.startswith(title):
            text = text[len(title):].lstrip()

        def head(name):
            return _el("text", 6, 6, 88, 12, text=name, size="l", weight=700)

        main = {"id": card_id[p], "name": title, "chapter": chapter, "bg": bg, "bgImage": bg_img, "trans": "fade", "els": [head(title)]}
        side_imgs = imgs[:2]
        side_links = external[:3] if not side_imgs else []
        has_side = bool(side_imgs or side_links)
        btns = internal[:4]
        if text:
            main["els"].append(_el("text", 6, 21, 54 if has_side else 88, 58 if btns else 70, text=text, size="m"))
        for i, u in enumerate(side_imgs):
            main["els"].append(_el("image", 64, 21 + i * 31, 30, 28, src=u, fit="contain"))
        for i, (lbl, url) in enumerate(side_links):
            main["els"].append(_el("link", 64, 21 + i * 22, 30, 19, url=url, title=lbl, desc=""))
        for i, (lbl, cid) in enumerate(btns):
            main["els"].append(_el("button", 6 + i * 22, 84, 20, 9, label=lbl[:30], action={"k": "card", "t": cid},
                                   variant="solid" if i == 0 else "outline"))
        cards.append(main)

        # Überlauf: restliche Bilder/Links auf Folgekarten im 2×3-Raster
        rest = [("img", u) for u in imgs[2:]] + [("ext", x) for x in external[len(side_links):]] + [("int", x) for x in internal[4:]]
        for n in range(0, len(rest), 6):
            chunk = rest[n:n + 6]
            k = {"id": _id(), "name": f"{title} ({n // 6 + 2})", "chapter": chapter, "bg": bg, "bgImage": bg_img, "trans": "slide",
                 "els": [head(f"{title} – Fortsetzung")]}
            for i, (kind, v) in enumerate(chunk):
                x, y = (6, 51)[i % 2], (22, 46, 70)[i // 2]
                if kind == "img":
                    k["els"].append(_el("image", x, y, 43, 21, src=v, fit="contain"))
                elif kind == "ext":
                    k["els"].append(_el("link", x, y, 43, 20, url=v[1], title=v[0], desc=""))
                else:
                    k["els"].append(_el("button", x, y + 5, 43, 10, label=v[0][:30], action={"k": "card", "t": v[1]}, variant="outline"))
            cards.append(k)

    return titles[start], cards
