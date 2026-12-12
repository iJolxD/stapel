# Stapel

HyperCard fürs heutige Web: **Stacks** aus **Karten**, auf denen Texte, Buttons, Link-Kacheln und Bilder frei platziert werden. Buttons verbinden Karten zu Wegen, durch die man sich klickt. Läuft als ein Docker-Container (FastAPI + SQLite), alle Daten liegen in einem Ordner.

## Was drin ist

- **Benutzer**: Konten mit Benutzername und Passwort, eingeladen per Link (7 Tage gültig, einmal benutzbar). Rollen *Admin* und *Mitglied*. Unter `/konto`: Profil, Passwort, und für Admins Benutzerliste, Einladungen und Passwort-Links.
- **Sichtbarkeit** pro Stack oder Website:
  - *Privat*: nur der Besitzer
  - *Gemeinsam*: alle mit Konto sehen und bearbeiten
  - *Nur mit Link*: jeder mit Link sieht, Angemeldete bearbeiten
  - *Öffentlich*: steht für alle in der Bibliothek, Angemeldete bearbeiten
  
  Sichtbarkeit, Adresse, Archiv und Löschen ändern nur Besitzer und Admins.

- **Bibliothek** (`/`): alle Stacks mit Vorschau, Suche, Filter nach Sichtbarkeit, Archiv. Menü pro Stack: Bearbeiten, Duplizieren, Exportieren, Archivieren, Löschen.
- **Neuer Stack** aus Vorlagen: Leer, Linksammlung, Notizbuch, Präsentation.
- **Echte Adressen**: `/s/<stack>` und `/s/<stack>/<kartennummer>`, Browser-Zurück funktioniert.
- **Einbetten**: `/embed/<stack>` ohne Kopfzeile, z. B. per `<iframe>` in eine Homepage.
- **Inhaltsverzeichnis** (Taste `T`): alle Karten als Miniaturen, gruppiert nach **Kapiteln**.
- **Mediathek** pro Stack: Upload mehrerer Bilder, automatisch verkleinert (WebP). Animierte GIFs bleiben animiert. Bilder lassen sich auch als Kartenhintergrund setzen.
- **Versionen**: automatisch höchstens alle 5 Minuten beim Speichern, dazu „Jetzt sichern“ mit Notiz. Die letzten 60 werden behalten. Wiederherstellen legt vorher selbst eine Version an.
- **Website-Modus**: HTML-Seiten (einzeln oder als ZIP) werden unverändert unter `/w/<name>/` ausgeliefert – mit Unterordnern, Bildern, CSS und JavaScript. In der **Dateiverwaltung** (`/site/<name>`):
  - Dateien, ganze Ordner oder ZIPs hochladen, auch per Ziehen & Ablegen aus dem Finder (Ziel ist der ausgewählte Ordner)
  - HTML, CSS, JS und andere Textdateien direkt im Browser bearbeiten (⌘S speichert), mit Vorschau
  - Umbenennen, Verschieben, Löschen, neue Dateien und Ordner
  - Sicherungen: automatisch vor Änderungen (höchstens alle 30 Minuten, die letzten 15), dazu „Jetzt sichern“ und Wiederherstellen
  - ganze Website per ZIP ersetzen, exportieren, oder als Karten-Stack kopieren
  - Websites laufen auf einem **eigenen Port** (im Container 8001). Dadurch kann JavaScript in hochgeladenen Seiten nicht im Namen eines angemeldeten Benutzers in Stapel handeln.
- **Import**:
  - einzelne **HTML-Seite** oder **ZIP mit mehreren Seiten**: Jede Seite wird zu einer Karte. Links zwischen den Seiten werden zu Buttons, externe Links zu Link-Kacheln, lokale Bilder landen in der Mediathek. `bgcolor` und `background` werden übernommen, Unterordner werden zu Kapiteln. Was nicht auf eine Karte passt, kommt auf Folgekarten.
  - **Stapel-Export** (`.stapel.zip`), also Backup und Umzug mit Bildern.
  - **Code** (`STAPEL:…`) aus dem Browser-Prototyp.
- **Bearbeiten** (Taste `E`): Elemente ziehen und an der gelben Ecke skalieren, Pfeiltasten (mit Shift in großen Schritten), Entf, ⌘Z / Strg+Z. Speichert automatisch.
- **Suche** (⌘K / Strg+K): Karten durchsuchen und Befehle ausführen.

## Installation auf TrueNAS SCALE (24.10 oder neuer)

### 1. Dataset anlegen

Zum Beispiel `tank/apps/stapel`. Unter *Edit Permissions* den Benutzer und die Gruppe **apps (568)** als Besitzer eintragen, denn der Container läuft als UID 568.

### 2. Image bereitstellen

**Variante A – direkt auf dem NAS bauen**

Den Projektordner auf das NAS kopieren, z. B. nach `/mnt/tank/apps/stapel-src`. Dann in der TrueNAS-Shell:

```sh
docker build -t stapel:latest /mnt/tank/apps/stapel-src
```

**Variante B – über GitHub**

Das Projekt in ein GitHub-Repo pushen. Der mitgelieferte Workflow `.github/workflows/docker.yml` baut dann bei jedem Push auf `main` das Image `ghcr.io/<dein-name>/stapel:latest`.

- Das Paket unter *Packages* auf *public* stellen, oder in TrueNAS Zugangsdaten für ghcr.io hinterlegen.

### 3. App installieren

1. *Apps → Discover Apps → ⋮ → Install via YAML*.
2. Den Inhalt von `truenas-app.yaml` einfügen.
3. Passwort, Dataset-Pfad und gegebenenfalls das Image anpassen.

Danach läuft Stapel auf `http://<nas>:8090`.

### 4. Von außen erreichbar machen

In Pangolin eine Ressource auf `http://<nas>:8090` anlegen. Stapel erkennt HTTPS hinter dem Proxy selbst und setzt das Login-Cookie dann als `Secure`.

## Andere Docker-Hosts

```sh
docker compose up -d --build
```

## Einstellungen (Umgebungsvariablen)

| Variable | Bedeutung |
|---|---|
| `STAPEL_ADMIN_PASSWORD` | Passwort für das erste Konto `admin` beim allerersten Start. Fehlt es, wird eins erzeugt und in `/data/admin-password.txt` sowie im Log ausgegeben. Danach ändert man es unter `/konto`. |
| `STAPEL_ADMIN_USER` | Benutzername des ersten Kontos (Standard `admin`). |
| `STAPEL_RESET_ADMIN` | Auf `1` setzen, falls das Admin-Passwort vergessen ist: Beim Start wird es auf `STAPEL_ADMIN_PASSWORD` zurückgesetzt. Danach wieder entfernen. |
| `STAPEL_SITES_PORT` | Äußerer Port, unter dem die Websites erreichbar sind (Standard 8001). Muss zur Port-Zuordnung passen. |
| `STAPEL_SECRET` | Schlüssel für Login-Cookies. Fehlt er, wird einer in `/data/secret.key` angelegt. |
| `STAPEL_MAX_UPLOAD_MB` | Maximale Upload-Größe, Standard 50. |

## Daten & Backup

Alles liegt im Daten-Ordner:

- `stapel.db`: SQLite-Datenbank mit Stacks und Versionen
- `media/<stack-id>/`: die Bilder

Für ein Backup reicht ein Snapshot des Datasets. Einzelne Stacks lassen sich zusätzlich als `.stapel.zip` exportieren und wieder importieren.

## Entwicklung

```sh
pip install -r requirements.txt
STAPEL_DATA=./data STAPEL_ADMIN_PASSWORD=test python -m app.run   # Stapel auf :8000, Websites auf :8001
```

Aufbau:

- `app/main.py`: API, Login, Datenbank, Medien, Versionen
- `app/importer.py`: Umwandlung von HTML in Karten
- `app/static/`: Frontend ohne Build-Schritt
  - `card.js`: gemeinsames Rendering
  - `library.*`: Bibliothek
  - `stack.*`: Anzeige und Editor

## Ideen für Runde zwei

- **Kartenlandkarte**: Grafik, welche Karte per Button wohin führt, mit Markierung toter Enden.
- **Hintergründe** wie bei HyperCard: gemeinsame Elemente für viele Karten.
- **Link-Vorschau**: Titel, Beschreibung und Bild einer URL automatisch holen.
- Markdown in Textfeldern
