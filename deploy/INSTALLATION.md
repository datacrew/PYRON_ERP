# Installation und Betrieb – ERP Mittelstand

Diese Anleitung beschreibt den Produktivbetrieb auf einem eigenen Linux-Server. Es gibt zwei Wege:

| | **A – Docker (empfohlen)** | **B – Nativ (ohne Docker)** |
|---|---|---|
| Inhalt | `deploy/docker-compose.prod.yml` | `deploy/install.sh` |
| Datenbank | PostgreSQL 17 im Container, Volume `pgdata` | PostgreSQL 17 aus dem PGDG-Repository |
| App-Server | Gunicorn im Container | Gunicorn als systemd-Dienst `erp` |
| HTTPS | Caddy-Container (Let's Encrypt) | Caddy-Paket (Let's Encrypt) |
| Sicherung | Container `backup` (täglich) | systemd-Timer `erp-backup.timer` |
| Updates | `update.sh --docker` | `update.sh` |

> **Stand der Prüfung:** Docker stand in der Entwicklungsumgebung nicht zur Verfügung. Compose-Dateien und
> `install.sh` wurden statisch geprüft (YAML-Parser, `bash -n`, shellcheck, Trockenlauf `--trocken`), aber **nicht
> auf einem frischen Server ausgeführt**. Real getestet wurden: Gunicorn mit Produktionseinstellungen gegen
> PostgreSQL 17, `/gesundheit/`, `backup.sh` und `restore.sh` inkl. Integritätsprüfung der Hash-Ketten.
> Bitte die Erstinstallation zunächst auf einem Testserver durchspielen.

---

## 1. Voraussetzungen

### Hardware (Empfehlung)

| Nutzung | CPU | RAM | Speicher |
|---|---|---|---|
| bis 15 gleichzeitige Benutzer | 2 vCPU | 4 GB | 60 GB SSD |
| bis 50 gleichzeitige Benutzer | 4 vCPU | 8 GB | 120 GB SSD |

Den Speicherbedarf bestimmen vor allem das Belegarchiv (PDFs, 10 Jahre Aufbewahrung) und die lokalen
Sicherungen (7 täglich + 4 wöchentlich + 12 monatlich). Planen Sie für Sicherungen mindestens das 5-Fache der
Datenbank- plus Archivgröße ein – oder einen eigenen Datenträger.

### Software und Netzwerk

- **Ubuntu Server 22.04 oder 24.04 LTS** (andere Debian-Derivate möglich, nicht getestet), Root-Zugang per SSH.
- **Domain** (z. B. `erp.ihre-firma.de`) mit DNS-A-Eintrag (und ggf. AAAA) auf die öffentliche IP des Servers.
  Ohne korrekten DNS-Eintrag kann kein Zertifikat ausgestellt werden.
- **Offene Ports:** 80/tcp (Let's-Encrypt-Prüfung, Weiterleitung) und 443/tcp (+ 443/udp für HTTP/3), sowie SSH.
  Die Datenbank wird **nicht** nach außen geöffnet.
- **Firewall (ufw)** – vor dem Aktivieren unbedingt SSH freigeben, sonst sperren Sie sich aus:

  ```bash
  sudo ufw allow OpenSSH
  sudo ufw allow 80/tcp
  sudo ufw allow 443/tcp
  sudo ufw allow 443/udp
  sudo ufw enable
  sudo ufw status
  ```

  Hinweis Docker: Docker veröffentlicht Ports an ufw vorbei. Im Compose-Setup sind bewusst **nur** 80/443
  (Caddy) veröffentlicht; PostgreSQL und Gunicorn sind nur im internen Docker-Netz erreichbar.

- Ausgehend: Internetzugang für Paketquellen, Let's Encrypt und (optional) externes Sicherungsziel.
- **Systempakete für LDAP/Active Directory:** `libldap2-dev` und `libsasl2-dev` (für das Python-Paket
  `python-ldap`, das `django-auth-ldap` nutzt). Docker-Image und `install.sh` installieren sie automatisch –
  auch wenn die LDAP-Anmeldung nicht genutzt wird. Manuell: `sudo apt-get install -y libldap2-dev libsasl2-dev`.
  Einrichtung siehe Abschnitt 14.
  Die Weboberfläche lädt Bootstrap und Chart.js von einem CDN (jsdelivr) – Clients brauchen Internetzugang.

### Release entpacken

```bash
sudo mkdir -p /opt/erp-release && cd /opt/erp-release
sudo tar -xzf ~/erp_system_release.tar.gz      # erzeugt ./erp_system/
cd erp_system
```

(Alternativ per `git clone` aus Ihrem Repository.)

---

## 2. Weg A – Docker Compose (empfohlen)

### 2.1 Docker installieren

```bash
curl -fsSL https://get.docker.com | sudo sh
sudo systemctl enable --now docker
docker compose version          # Compose v2 muss vorhanden sein
```

### 2.2 Konfiguration

```bash
cd erp_system/deploy
cp .env.example .env
chmod 600 .env
nano .env
```

Pflichtwerte (alle mit `<…>` markierten Platzhalter ersetzen):

- `DOMAIN`, `ACME_EMAIL`
- `DJANGO_SECRET_KEY` – erzeugen mit `python3 -c "import secrets; print(secrets.token_urlsafe(50))"`
- `DJANGO_ALLOWED_HOSTS=erp.ihre-firma.de`, `DJANGO_CSRF_TRUSTED_ORIGINS=https://erp.ihre-firma.de`
- `POSTGRES_PASSWORD` – erzeugen mit `python3 -c "import secrets; print(secrets.token_urlsafe(32))"`
- `ERP_DEMODATEN=0` (Standard – im Produktivsystem nie ändern)
- fachlich: `ERP_MINDESTLOHN`, `ERP_EIGENE_GLN`, `ERP_DATEV_BERATERNUMMER`, `ERP_DATEV_MANDANTENNUMMER`

Jede Einstellung ist in `.env.example` auf Deutsch erläutert.

### 2.3 Starten

```bash
docker compose -f docker-compose.prod.yml up -d --build
docker compose -f docker-compose.prod.yml ps        # alle Dienste „running“, app „healthy“
docker compose -f docker-compose.prod.yml logs -f app caddy
```

Beim Start des `app`-Containers laufen automatisch: Warten auf PostgreSQL → `migrate` → `collectstatic` →
`erp_grunddaten` (Module, Gruppen/Profile, Kontenrahmen, Nummernkreise – idempotent). Caddy bezieht das Zertifikat
beim ersten Aufruf von `https://DOMAIN` (dauert einige Sekunden).

### 2.4 Ersten Administrator anlegen

```bash
./scripts/erstbenutzer.sh --docker mmueller m.mueller@ihre-firma.de
# Passwort wird abgefragt
```

Dann anmelden unter `https://erp.ihre-firma.de/anmelden/` – weiter mit [Abschnitt 4](#4-erste-anmeldung-und-einrichtung).

### 2.5 Nützliche Befehle

```bash
cd erp_system/deploy
C="docker compose -f docker-compose.prod.yml"
$C exec app python manage.py erp_pruefen          # GoBD-Trigger + Hash-Ketten prüfen
$C exec backup /skripte/backup.sh --manuell       # sofortige Sicherung
$C exec app python manage.py shell                # Django-Shell (Vorsicht!)
$C restart app                                    # Neustart der Anwendung
$C down                                           # stoppen (Volumes/Daten bleiben erhalten)
```

**Niemals** `docker compose down -v` ausführen – `-v` löscht die Volumes und damit Datenbank und Belegarchiv.

Volumes: `erp_pgdata` (Datenbank), `erp_media` (Belegarchiv), `erp_static`, `erp_caddy_data` (Zertifikate),
`erp_caddy_config`. Sicherungen landen auf dem Host unter `deploy/backups/` (anpassbar: `BACKUP_HOST_VERZEICHNIS`).

---

## 3. Weg B – Native Installation mit `install.sh`

### 3.1 Trockenlauf

Zeigt alle Schritte an, ohne etwas zu verändern (Geheimnisse werden maskiert):

```bash
sudo deploy/install.sh --trocken --domain erp.ihre-firma.de --email it@ihre-firma.de
```

### 3.2 Installation

```bash
sudo deploy/install.sh --domain erp.ihre-firma.de --email it@ihre-firma.de
```

Das Skript (idempotent – darf erneut ausgeführt werden):

1. installiert Systempakete inkl. WeasyPrint-Bibliotheken (Pango, HarfBuzz) und Schriften,
2. richtet das offizielle PostgreSQL-Repository (PGDG) ein und installiert **PostgreSQL 17**,
3. installiert **Caddy** aus dem offiziellen Repository,
4. legt den Systembenutzer `erp` und die Verzeichnisse an,
5. kopiert den Code nach `/opt/erp/app`,
6. legt DB-Benutzer `erp` (zufälliges Passwort, Recht CREATEDB für Wiederherstellungen) und Datenbank `erp` an,
7. erzeugt `/opt/erp/app/.env` mit zufälligem `DJANGO_SECRET_KEY` (Rechte 640, root:erp) – eine vorhandene
   `.env` wird **nie** überschrieben,
8. erstellt die Python-Umgebung `/opt/erp/venv`, führt `migrate`, `erp_grunddaten`, `collectstatic` und
   `check --deploy` aus,
9. richtet `erp.service` (Gunicorn auf 127.0.0.1:8000) und `erp-backup.timer` (täglich 02:30) ein,
10. schreibt `/etc/caddy/Caddyfile` (HTTPS für die Domain) und gibt bei aktiver ufw die Ports 80/443 frei.

Weitere Schalter: `--demo` (Demodaten – **nur** Test-/Schulungssystem), `--basis DIR`, `--backup-verzeichnis DIR`,
`--backup-uhrzeit HH:MM`, `--ohne-caddy` (eigener Reverse Proxy), `--hilfe`.

Ablage:

| Pfad | Inhalt |
|---|---|
| `/opt/erp/app` | Programmcode, `.env` |
| `/opt/erp/venv` | Python-Umgebung |
| `/opt/erp/staticfiles` | Static-Dateien (Caddy) |
| `/var/lib/erp/media` | Belegarchiv (GoBD-PDFs) |
| `/var/log/erp/erp.log` | Anwendungsprotokoll (rotierend) |
| `/var/backups/erp` | Sicherungen |

### 3.3 Ersten Administrator anlegen

```bash
sudo /opt/erp/app/deploy/scripts/erstbenutzer.sh mmueller m.mueller@ihre-firma.de
```

### 3.4 Dienste verwalten

```bash
sudo systemctl status erp                 # Anwendung
sudo journalctl -u erp -f                 # Protokoll (Gunicorn)
sudo systemctl restart erp
sudo systemctl list-timers erp-backup     # nächster Sicherungslauf
sudo systemctl start erp-backup.service   # Sicherung sofort
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py erp_pruefen   # (im Verzeichnis /opt/erp/app)
```

---

## 4. Erste Anmeldung und Einrichtung

1. Unter `https://DOMAIN/anmelden/` mit dem angelegten Administrator anmelden.
2. **Verwaltung → Firma** (`/verwaltung/firma/`): Firmendaten, Anschrift, USt-IdNr., Steuernummer, Bankverbindung prüfen
   (erscheinen auf allen Belegen; `erp_grunddaten` legt „Musterwerk GmbH“ als Platzhalter an).
3. **Verwaltung → Benutzer, Gruppen & Rechte:** persönliche Konten für alle Mitarbeiter anlegen und Gruppen (Profile) zuweisen; nach einem Update von einer Version vor P0/Punkt 5 einmal `python3 manage.py erp_profile` ausführen (legt das Profil „Leitung“ an).
   Keine Sammelkonten – das Audit-Log ordnet Änderungen Personen zu.
4. Nummernkreise, Kontenrahmen (SKR03/SKR04) und Belegvorlagen mit dem Steuerberater abstimmen,
   **bevor** der erste Beleg festgeschrieben wird (festgeschriebene Belege sind unveränderbar).
5. Erste Sicherung auslösen und `gesundheit.sh` ausführen (siehe Abschnitt 6 und 8).

### Keine Demodaten im Produktivsystem

Die Demodaten (`erp_demodaten`, `--demo`, `ERP_DEMODATEN=1`) enthalten Benutzer mit **öffentlich bekannten
Passwörtern** (`admin / Admin!2026`, übrige `Demo!2026`) und den bekannten Shop-Token
`shop_demo_musterwerk_2026`. Sie dürfen nur auf Test- oder Schulungssystemen geladen werden.
Wurden sie versehentlich geladen: System neu aufsetzen (leere Datenbank) – festgeschriebene Demo-Belege
lassen sich aus GoBD-Gründen nicht löschen. Mindestens aber sofort alle Demo-Passwörter ändern bzw. die
Benutzer deaktivieren und den Shop-Token neu erzeugen.

---

## 5. Sicherheitshinweise

- **`DJANGO_SECRET_KEY`** zufällig, mindestens 40 Zeichen, nur in der `.env`. Ohne gültigen Schlüssel startet die
  Anwendung im Produktivmodus nicht. Bei Verdacht auf Offenlegung neu erzeugen (alle Sitzungen werden beendet).
- **`DJANGO_DEBUG=0`** – sonst werden Fehlerdetails öffentlich angezeigt.
- **`.env`** nur für root/erp lesbar (`chmod 600` bzw. `640 root:erp`), nicht in Git, nicht per E-Mail.
- **HSTS** (`DJANGO_HSTS_SEKUNDEN`) erst setzen, wenn HTTPS stabil läuft – dann z. B. `31536000`.
  Ein gesetztes HSTS lässt sich bei Browsern nicht kurzfristig zurücknehmen.
- **Shop-Token:** für jede Shop-Anbindung einen eigenen, neuen Token erzeugen (**Vertrieb → Shops**, `/vertrieb/shops/`, Schaltfläche „Neues Token“; gespeichert wird nur der Hash);
  den Demo-Token nie verwenden. Token wie Passwörter behandeln und bei Personalwechsel/Verdacht erneuern.
- **API-Tokens** (Django-Admin → Tokens) nur für technische Benutzer mit minimalen Rechten.
- **Mindestlohn:** `ERP_MINDESTLOHN` (Stand 2026: 13,90 €/h; ab 01.01.2027 voraussichtlich 14,60 €/h) bei jeder
  gesetzlichen Änderung anpassen und die Anwendung neu starten – er ist Untergrenze der Akkord-/Zeitlohngarantie.
- Sicherheitsupdates des Betriebssystems einspielen (`sudo apt update && sudo apt upgrade`,
  ggf. `unattended-upgrades`), Docker-Images regelmäßig mit `update.sh --docker` neu bauen.
- SSH nur mit Schlüssel, Passwort-Login deaktivieren; Root-Login per SSH abschalten.
- Das Belegarchiv (`/media/`) wird von Caddy nie direkt ausgeliefert, sondern nur über rechtegeprüfte Ansichten.
- `python manage.py check --deploy` meldet ohne HSTS die Warnung `security.W004` (bewusst, s. o.) sowie
  Hinweise von drf-spectacular zur API-Dokumentation – beides ist unkritisch.

---

## 6. Datensicherung

### 6.1 Was wird gesichert?

`backup.sh` erzeugt je Lauf ein Verzeichnis `JJJJ-MM-TT_HHMMSS` mit:

| Datei | Inhalt |
|---|---|
| `db.dump` | vollständiger PostgreSQL-Dump (`pg_dump -Fc`): Schema, Daten, GoBD- und Lagerjournal-Trigger, Funktionen, Hash-Ketten |
| `media.tar.gz` | Belegarchiv (festgeschriebene PDFs) und übrige Uploads |
| `info.txt`, `inhalt.txt` | Zeitpunkt, Versionen, Inhaltsverzeichnis des Dumps |
| `SHA256SUMS` | Prüfsummen aller Dateien (werden bei der Wiederherstellung kontrolliert) |

Rotation: **7 tägliche**, **4 wöchentliche** (Sonntag), **12 monatliche** (1. des Monats), dazu bis zu 10
manuelle (`--manuell`, z. B. vor Updates). Wöchentliche/monatliche Stände sind Hardlinks und belegen keinen
zusätzlichen Platz. Werte über `BACKUP_TAEGLICH`, `BACKUP_WOECHENTLICH`, `BACKUP_MONATLICH`, `BACKUP_MANUELL`.

### 6.2 3-2-1-Regel

**3** Kopien der Daten, auf **2** verschiedenen Medien, davon **1** außer Haus. Die lokalen Sicherungen auf dem
Server reichen allein **nicht** (Brand, Diebstahl, Verschlüsselungstrojaner, Hardwaredefekt).

Externe Kopie einrichten (eine oder beide Varianten):

- **rclone** (S3, Hetzner Storage Box, Backblaze, SFTP, …): `rclone config` ausführen, Remote anlegen.
  - Docker: `rclone.conf` nach `deploy/rclone/rclone.conf` kopieren, `BACKUP_RCLONE_ZIEL=remote:erp-backups`.
  - Nativ: `sudo -u erp rclone config` (Paket `rclone` installieren), `BACKUP_RCLONE_ZIEL` in `/opt/erp/app/.env`.
- **rsync über SSH** (NAS, zweiter Server): `BACKUP_RSYNC_ZIEL=backup@nas:/pfad/`.
  - Docker: Schlüssel `id_ed25519` + `known_hosts` nach `deploy/ssh/` legen.
  - Nativ: Schlüssel unter `~erp/.ssh/` (Home: `/opt/erp`) ablegen.

Die externe Kopie verwendet `copy` (rclone) bzw. `rsync` **ohne** `--delete`: am Ziel wird nichts gelöscht.
Für unveränderbare Aufbewahrung am Ziel **Objektsperre/WORM** (z. B. S3 Object Lock im Compliance-Modus)
oder schreibgeschützte Snapshots verwenden und die Löschung dort per Lebenszyklusregel steuern.

### 6.3 Wiederherstellung

```bash
# nativ
sudo systemctl stop erp
sudo -u erp /opt/erp/app/deploy/scripts/restore.sh letzte                 # oder Pfad einer Sicherung
sudo systemctl start erp

# Docker (im Verzeichnis deploy/)
docker compose -f docker-compose.prod.yml stop app
docker compose -f docker-compose.prod.yml exec backup /skripte/restore.sh /backups/taeglich/2026-11-20_023000
docker compose -f docker-compose.prod.yml start app
docker compose -f docker-compose.prod.yml exec app python manage.py erp_pruefen
```

`restore.sh` prüft die SHA-256-Prüfsummen, verlangt die Eingabe `WIEDERHERSTELLEN` (oder `--ja`), legt die
Zieldatenbank neu an, spielt den Dump in **einer Transaktion** ein, kontrolliert die Trigger, stellt das
Belegarchiv wieder her (der bisherige Stand wird vorher als Archiv unter `manuell/` aufgehoben) und führt
`manage.py erp_pruefen` aus (nativ automatisch).

**GoBD und Wiederherstellung:**

- Es wird immer die **vollständige** Datenbank in eine **leere** Datenbank geladen. pg_restore legt die
  Schutz-Trigger nach dem Laden der Daten an – sie werden nicht umgangen und sind danach sofort aktiv.
- **Nie** `pg_restore --disable-triggers`, reine Daten-Restores (`--data-only`) oder Teil-Restores einzelner
  Tabellen verwenden – das würde Trigger bzw. Hash-Ketten aushebeln.
- Datenbank und Belegarchiv immer aus **derselben** Sicherung wiederherstellen: die PDF-Prüfsummen sind Teil
  der Kette. `erp_pruefen` meldet fehlende oder veränderte PDFs.
- Eine Wiederherstellung ist ein dokumentationspflichtiger Vorgang (Verfahrensdokumentation: Anlass, Zeitpunkt,
  verwendete Sicherung, Ergebnis der Prüfung). Nach einem Restore fehlen alle Buchungen seit der Sicherung –
  diese müssen aus den Originalunterlagen neu erfasst werden.

### 6.4 Regelmäßige Restore-Probe (mindestens quartalsweise)

Eine Sicherung ist erst dann eine Sicherung, wenn die Wiederherstellung geprobt wurde. Die Probe läuft in eine
separate Datenbank und verändert das Produktivsystem nicht:

```bash
# nativ
sudo -u erp /opt/erp/app/deploy/scripts/restore.sh --ja --ziel-db erp_restore_test \
     --media-ziel /var/lib/erp/restore_test letzte
sudo -u erp dropdb erp_restore_test && sudo rm -rf /var/lib/erp/restore_test

# Docker (Datenbankprobe; Media-Probe in ein temporäres Verzeichnis im Container)
docker compose -f docker-compose.prod.yml exec backup /skripte/restore.sh --ja \
     --ziel-db erp_restore_test --media-ziel /tmp/restore_test letzte
docker compose -f docker-compose.prod.yml exec backup dropdb erp_restore_test
```

Erwartetes Ergebnis: „Prüfsummen in Ordnung“, gleiche Tabellenanzahl, alle Trigger aktiv,
„Integritätsprüfung bestanden“. Beim Docker-Weg die Hash-Kette zusätzlich prüfen mit
`docker compose … exec -e POSTGRES_DB=erp_restore_test app python manage.py erp_pruefen --ohne-pdf`.
Ergebnis mit Datum protokollieren.

---

## 7. Updates

```bash
# nativ – mit neuem Release-Archiv
sudo /opt/erp/app/deploy/scripts/update.sh --paket ~/erp_system_release.tar.gz
# nativ – aus Git (wenn /opt/erp/app ein Git-Repository ist)
sudo /opt/erp/app/deploy/scripts/update.sh

# Docker (im entpackten/geklonten Projekt)
cd erp_system && git pull                 # oder: neues Archiv darüber entpacken, deploy/.env bleibt
deploy/scripts/update.sh --docker         # bzw. --docker --paket ~/erp_system_release.tar.gz
```

Ablauf: Sicherung (`manuell/`) → Code aktualisieren (`.env`, Belegarchiv, venv bleiben unangetastet) →
Abhängigkeiten → Migrationen, `collectstatic`, `erp_grunddaten` → Neustart → Gesundheits- und Integritätsprüfung.
Vor größeren Updates die Release-Hinweise lesen und das Update zuerst auf einem Testsystem (Kopie per
Restore-Probe) durchspielen.

PostgreSQL-Hauptversion (z. B. 17 → 18) **nicht** über `update.sh` wechseln: Sicherung erstellen, neue Instanz
aufsetzen, Sicherung mit `restore.sh` einspielen, prüfen.

---

## 8. Monitoring

- **Health-Endpoint:** `https://DOMAIN/gesundheit/` (ohne Anmeldung) liefert
  `{"status": "ok", "datenbank": "ok", "zeit": "…"}` mit HTTP 200, bei Datenbankproblemen HTTP 503.
  Keine sensiblen Angaben. Geeignet für Uptime-Kuma, Uptime Robot, Zabbix usw.
- **`deploy/scripts/gesundheit.sh`** prüft Anwendung, Datenbank, Speicherplatz (Warnung ab 85 %, Fehler ab 95 %)
  und das Alter der letzten Sicherung (Fehler ab 26 h). Exit-Code 0/1/2 (Nagios/Icinga/Checkmk-kompatibel).
  Beispiel-Cronjob mit E-Mail bei Problemen (benötigt eingerichteten Mailversand):

  ```cron
  */15 * * * * root /opt/erp/app/deploy/scripts/gesundheit.sh >/tmp/erp-gesundheit.txt 2>&1 || mail -s "ERP: Problem" it@ihre-firma.de </tmp/erp-gesundheit.txt
  ```

  Docker: `deploy/scripts/gesundheit.sh` im Verzeichnis `deploy/` aufrufen – es prüft `https://DOMAIN/gesundheit/`
  und `deploy/backups/`.
- **Protokolle:** nativ `journalctl -u erp`, `/var/log/erp/erp.log`, `/var/log/caddy/erp.log`;
  Docker `docker compose -f docker-compose.prod.yml logs app caddy backup` (rotiert, 5 × 20 MB je Dienst).
- **Zertifikat:** Caddy erneuert automatisch; Ablauf trotzdem extern überwachen.
- **Integrität:** monatlich `manage.py erp_pruefen` ausführen (GoBD-Trigger aktiv, Hash-Ketten unverändert).

---

## 9. GoBD-Hinweise zur Aufbewahrung

- **Aufbewahrungsfrist:** Buchungsbelege, Rechnungen, Buchungen und Jahresabschlussunterlagen **10 Jahre**
  (§ 147 AO, § 257 HGB; Handels-/Geschäftsbriefe 6 Jahre). Die Frist beginnt mit Ende des Kalenderjahres.
  Das System löscht keine festgeschriebenen Belege; Datenbank und Belegarchiv müssen über die gesamte Frist
  lesbar und auswertbar bleiben (auch nach einem Systemwechsel – Datenzugriff der Finanzverwaltung, Z1–Z3).
- **Unveränderbarkeit:** Festgeschriebene Belege und Fibu-Buchungen sind per Datenbank-Trigger und
  SHA-256-Hash-Kette geschützt, das Lagerjournal per Trigger unveränderlich. Diese Schutzmechanismen dürfen
  nicht deaktiviert werden (keine `ALTER TABLE … DISABLE TRIGGER`, kein `--disable-triggers`).
- **Sicherungen unveränderbar aufbewahren:** Für die 10-jährige Aufbewahrung zusätzlich zur rollierenden
  Sicherung z. B. einmal jährlich (nach dem Jahresabschluss) eine Sicherung auf ein WORM-Medium bzw. einen
  Speicher mit Objektsperre legen und **nicht** rotieren. Die monatlichen Sicherungen (12) decken nur ein Jahr ab.
- **Verfahrensdokumentation:** Installation, Rollen/Rechte, Sicherungskonzept, Restore-Proben und Updates
  dokumentieren; Änderungen an Einstellungen (z. B. Mindestlohn, Nummernkreise) nachvollziehbar festhalten.
- Diese Hinweise ersetzen keine steuerliche Beratung – Konzept mit dem Steuerberater/Wirtschaftsprüfer abstimmen.

---

## 10. Fehlerbehebung

| Problem | Ursache / Lösung |
|---|---|
| App startet nicht: „DJANGO_SECRET_KEY muss gesetzt sein“ | `.env` prüfen: Schlüssel mind. 40 Zeichen, `DJANGO_DEBUG=0`. |
| „DJANGO_ALLOWED_HOSTS muss die Domain(s) enthalten“ | Domain ohne `https://` eintragen; `*` ist im Produktivmodus nicht erlaubt. |
| HTTP 400 „Bad Request“ | Aufgerufener Hostname fehlt in `DJANGO_ALLOWED_HOSTS`. |
| CSRF-Fehler (403) beim Anmelden | `DJANGO_CSRF_TRUSTED_ORIGINS=https://DOMAIN` setzen (mit `https://`). |
| Endlose Weiterleitung / „zu viele Umleitungen“ | Reverse Proxy setzt `X-Forwarded-Proto` nicht. Caddy macht das automatisch; bei eigenem Proxy Header setzen oder `DJANGO_SSL_REDIRECT=0`. |
| Kein Zertifikat / Caddy-Fehler „challenge failed“ | DNS zeigt nicht auf den Server oder Port 80/443 gesperrt. `docker compose … logs caddy` bzw. `journalctl -u caddy`. Nach mehreren Fehlversuchen greift das Let's-Encrypt-Limit – 1 Stunde warten. |
| `app` bleibt „unhealthy“ | `docker compose … logs app` – meist DB-Zugang (`POSTGRES_PASSWORD` nach erstem Start geändert? Das Passwort wird nur beim ersten Anlegen des Volumes gesetzt; später per `ALTER ROLE` ändern). |
| PDF-Erzeugung schlägt fehl | WeasyPrint-Bibliotheken fehlen (nativ: `libpango-1.0-0 libpangoft2-1.0-0`), Schriften: `fonts-dejavu`. |
| Static-Dateien fehlen (Admin ohne Layout) | `collectstatic` erneut (nativ: `sudo -u erp /opt/erp/venv/bin/python manage.py collectstatic --noinput`), Rechte `/opt/erp/staticfiles` 755. |
| Sicherung fehlt laut `gesundheit.sh` | nativ `systemctl status erp-backup.service`, `journalctl -u erp-backup`; Docker `docker compose … logs backup`. Speicherplatz prüfen. |
| `restore.sh`: „Prüfsummen stimmen nicht“ | Sicherung beschädigt oder verändert – eine andere Sicherung wählen, Ursache klären. |
| `erp_pruefen`: „Archiv-PDF fehlt/verändert“ | Belegarchiv nicht aus derselben Sicherung wie die Datenbank wiederhergestellt – Media aus passender Sicherung einspielen. |
| GoBD-Fehlermeldung „Festgeschriebener Beleg … unveränderbar“ | Gewolltes Verhalten. Korrekturen nur per Storno/Gutschrift bzw. Gegenbuchung. |
| Timeout bei großen Berichten/PDF-Läufen | `GUNICORN_TIMEOUT` erhöhen (Standard 120 s). |
| DMS: Dokument bleibt im Status „Fehler: Tesseract ist nicht installiert" | Pakete aus Abschnitt 11.1 installieren, danach im Stapel „Erneut verarbeiten". |
| DMS: OCRmyPDF meldet Ghostscript-Regression | Ghostscript 10.0.0–10.02.0 ist bei `--skip-text` fehlerhaft; das ERP nutzt deshalb `--force-ocr` (nur für Seiten ohne Textlayer). Bei anderen Fehlern Ghostscript aktualisieren. |

Hilfe zur Diagnose: `python manage.py check --deploy`, `python manage.py erp_pruefen`,
`deploy/scripts/gesundheit.sh`.

---

## 11. Dokumentenmanagement (DMS) und OCR

### 11.1 Systempakete

Die Texterkennung nutzt Tesseract (Sprachpaket Deutsch) über OCRmyPDF; Ghostscript erzeugt das durchsuchbare
PDF/A, zbar liest Barcode-Trennblätter. Im Docker-Image und in `install.sh` sind die Pakete bereits enthalten.
Manuell (Ubuntu/Debian):

```bash
sudo apt-get install -y tesseract-ocr tesseract-ocr-deu ghostscript poppler-utils unpaper pngquant libzbar0
tesseract --list-langs   # muss „deu" enthalten
```

Die Python-Pakete (`ocrmypdf`, `pytesseract`, `pymupdf`, `pikepdf`, `pypdf`, `pyzbar`) stehen in
`requirements.txt`. Fehlt OCRmyPDF/Ghostscript, liest das System Scans hilfsweise nur mit pytesseract
(Volltext ja, aber kein PDF/A); fehlt Tesseract ganz, landen Scans im Status „Fehler". Digitale PDFs,
ZUGFeRD/Factur-X und XRechnung (XML) brauchen **kein** OCR.

### 11.2 Einstellungen (`.env` bzw. `config/settings.py`)

| Variable | Bedeutung | Standard |
|---|---|---|
| `ERP_DMS_OCR_SPRACHE` | Tesseract-Sprache(n), z. B. `deu+eng` | `deu` |
| `ERP_DMS_OCR_TIMEOUT` | Zeitlimit je Seite in Sekunden | `180` |
| `ERP_DMS_IMAP_*` | E-Mail-Rechnungseingang, siehe 11.4 | deaktiviert |
| `ERP_DMS_TOLERANZ_MENGE_PROZENT` | Dreifach-Abgleich: zulässige Mehrmenge gegenüber geliefert − bereits berechnet (%) | `0` |
| `ERP_DMS_TOLERANZ_PREIS_PROZENT` | Dreifach-Abgleich: zulässige Preisabweichung gegenüber Wareneingang/Bestellung (%) | `1` |
| `ERP_DMS_TOLERANZ_BETRAG` | Preisabweichung je Position erst ab diesem Betrag in € (beide Grenzen müssen überschritten sein) | `0.50` |
| `ERP_DMS_ABWEICHUNG_RECHTE` | Rechte (Modul.Aktion, kommagetrennt), die Abweichungen mit Begründung freigeben dürfen | `einkauf.freigeben,fibu.freigeben` |

Dokumente werden unter `MEDIA_ROOT/dms/JJJJ/MM/` abgelegt und sind Teil der normalen Datensicherung
(Abschnitt 6). `python manage.py erp_pruefen` prüft zusätzlich die SHA-256-Siegel aller DMS-Dateien.

### 11.3 Eingangsordner (Hotfolder) und Stapelverarbeitung

Scanner oder Mail-Ablage legen Dateien in den Eingangsordner; `python manage.py dms_eingang` übernimmt sie in
einen Stapel, teilt Sammel-PDFs an Trennblättern und führt OCR/Belegerkennung aus – ohne Celery/Redis.

| Betrieb | Eingangsordner | Zeitplan |
|---|---|---|
| nativ (`install.sh`) | `/var/lib/erp/eingang` (Gruppe `erp` darf schreiben, setgid) | `erp-dms-eingang.timer` alle 5 Minuten |
| Docker | `deploy/eingang/` (`DMS_EINGANG_HOST_VERZEICHNIS`) | Dienst `dms-eingang` (Schleife, 5 Minuten) |

- Dateien im Hauptordner gelten als **Eingangsrechnung** (`--art` ändert die Vorgabe); Unterordner mit dem Namen
  einer Dokumentart (`vertrag/`, `lieferschein/`, `ausgangsrechnung/`, `sonstiges/`) legen die Art fest.
- Übernommene Dateien wandern nach `verarbeitet/JJJJ-MM-TT/`, abgelehnte nach `fehler/` (mit `.txt`-Begründung),
  bereits vorhandene (gleicher SHA-256) nach `doppelt/`. Dateien, die jünger als 10 s sind (Scanner schreibt noch),
  sowie `.part`/`.tmp` werden erst beim nächsten Lauf übernommen. Eine Sperrdatei verhindert parallele Läufe.
- `python manage.py dms_verarbeiten [--limit N]` arbeitet zusätzlich alle wartenden Dokumente ab
  (z. B. aus Uploads, die nicht sofort verarbeitet wurden).
- **Trennblatt:** Im DMS unter „Hochladen“ → „Trennblatt“ (PDF) ausdrucken und vor jedes Dokument eines
  Stapelscans legen. Erkannt wird der Barcode „PYRON-TRENNBLATT“ (zbar) bzw. das Wort „TRENNBLATT“ im Textlayer.
  Alternativ lassen sich Sammel-PDFs im Dokument über „Trennen“ manuell nach Seitenbereichen aufteilen.
- Uploads über die Oberfläche werden im Browser schrittweise verarbeitet (ein Dokument je Anfrage,
  Fortschrittsbalken) – auch das braucht keinen Hintergrunddienst.

Manuell testen (nativ):

```bash
sudo systemctl start erp-dms-eingang.service && journalctl -u erp-dms-eingang -n 20
systemctl list-timers erp-dms-eingang.timer
```

Demo-/Schulungsinstanz: `python manage.py dms_demodaten` legt synthetische Beispielrechnungen an (bei
`ERP_DEMODATEN=1` bzw. `install.sh --demo` automatisch) – **nie im Produktivsystem**.

### 11.4 Rechnungseingang per E-Mail (IMAP oder Microsoft 365)

`python manage.py dms_mailabruf` ruft **alle aktiven Postfächer mit „Für Belegempfang"** (Oberfläche
*E-Mail & Postfächer → Postfächer*, siehe Abschnitt 12 – IMAP oder Microsoft 365/Graph) und zusätzlich das
optionale **Umgebungs-Postfach** aus den Variablen `ERP_DMS_IMAP_*` ab und legt die Anhänge jeder ungelesenen Mail
als Stapel im DMS an (anschließend OCR/Belegerkennung wie beim Eingangsordner). Ein Fehler in einem Postfach
stoppt die anderen nicht; der Lauf endet dann mit Exit-Code ≠ 0. Einzelnes Postfach: `--postfach "Bezeichnung"`
bzw. `--postfach umgebung`. Zugangsdaten des Umgebungs-Postfachs stehen **nur** in der `.env` (bzw. als Datei über
`ERP_DMS_IMAP_PASSWORD_FILE`), nie im Code. Am besten ein eigenes Postfach (z. B. `rechnungen@ihre-firma.de`) nur
für Eingangsrechnungen anlegen.

Variablen des Umgebungs-Postfachs (Postfächer aus der Oberfläche haben dieselben Einstellungen als Felder):

| Variable | Bedeutung | Standard |
|---|---|---|
| `ERP_DMS_IMAP_HOST` | IMAP-Server; leer = Abruf deaktiviert | – |
| `ERP_DMS_IMAP_PORT` | Port (IMAPS) | `993` |
| `ERP_DMS_IMAP_SICHERHEIT` | `SSL` (993) oder `STARTTLS` (143) | `SSL` |
| `ERP_DMS_IMAP_USER` / `ERP_DMS_IMAP_PASSWORD` | Anmeldung (App-Passwort empfohlen) | – |
| `ERP_DMS_IMAP_PASSWORD_FILE` | Alternativ: Datei mit dem Passwort (z. B. Docker-Secret, Rechte 600) | – |
| `ERP_DMS_IMAP_ORDNER` | abzurufender Ordner | `INBOX` |
| `ERP_DMS_IMAP_ZIELORDNER` | verarbeitete Mails dorthin verschieben (Ordner vorher anlegen); leer = nur als gelesen markieren | leer |
| `ERP_DMS_IMAP_FEHLERORDNER` | Mails ohne verwertbaren Anhang bzw. nach 3 Fehlversuchen | leer |
| `ERP_DMS_IMAP_ABSENDER` | optional nur diese Absender (`a@b.de,@lieferant.de`), andere werden als gelesen markiert | alle |
| `ERP_DMS_IMAP_ART` | Dokumentart der Anhänge | `ER` |
| `ERP_DMS_IMAP_MAX_MAILS` / `ERP_DMS_IMAP_TIMEOUT` | Mails je Lauf / Netzwerk-Zeitlimit (s) | `50` / `60` |

| Betrieb | Zeitplan |
|---|---|
| nativ (`install.sh`) | `erp-dms-mailabruf.timer` alle 5 Minuten (Dienst `erp-dms-mailabruf.service`) |
| Docker | Dienst `dms-mailabruf` in `deploy/docker-compose.prod.yml` (Schleife, 5 Minuten) |

- **Dubletten:** Jede Message-ID wird in „E-Mail-Eingang" gespeichert und nie zweimal übernommen – auch wenn die
  Mail im Postfach wieder auf „ungelesen" gesetzt wird. Identische Dateien (SHA-256) werden ebenfalls übersprungen.
- **Fehler:** Verbindungs-/Anmeldefehler beenden den Lauf mit Fehlermeldung (Exit-Code ≠ 0, im Journal sichtbar).
  Fehler bei einer einzelnen Mail stoppen den Lauf nicht; die Mail bleibt ungelesen und wird bis zu 3-mal erneut
  versucht. Parallele Läufe verhindert eine PostgreSQL-Sperre (Advisory Lock).
- **Prüfen ohne Änderungen:** `python manage.py dms_mailabruf --trocken` listet die Mails nur auf.
- Microsoft 365/Exchange Online erlaubt IMAP mit Passwort (Basic Auth) nicht mehr – dafür ein Postfach mit der
  Anbindung **Microsoft 365 (Graph, OAuth2)** anlegen (Abschnitt 12.3).
- **Nicht getestet:** Der Abruf ist nur mit simuliertem IMAP-Server bzw. simulierter Graph-API automatisiert getestet; vor dem
  Produktivbetrieb mit dem echten Postfach `--trocken` und einen ersten Lauf prüfen.

```bash
sudo systemctl start erp-dms-mailabruf.service && journalctl -u erp-dms-mailabruf -n 20
```

### 11.5 Aufbewahrung

Archivierte Dokumente sind per Datenbank-Trigger unveränderbar und nicht löschbar. Die Frist läuft bis zum
31.12. des Jahres „Dokumentdatum + N Jahre": Eingangs-/Ausgangsrechnungen 8 Jahre (Buchungsbelege, § 147 AO
in der Fassung ab 2025), Verträge 10 Jahre (vorsichtig gewählt), Lieferscheine/Sonstiges 6 Jahre.
Abweichende Fristen über `ERP_DMS_AUFBEWAHRUNG` in den Settings (z. B. `{"VERTRAG": 6}`) – bitte mit dem
Steuerberater abstimmen. Nach Fristende wird **nichts** automatisch gelöscht.

### WORM-Speicher (revisionssichere Ablage)

Beim Archivieren legt das DMS jede Dateiversion zusätzlich inhaltsadressiert unter `ERP_DMS_WORM_PFAD`
(Standard `media/worm/<sha[:2]>/<sha256>`) ab und schreibt einen Eintrag in das Append-only-Manifest
(`dms_wormeintrag`, Hash-Kette, PostgreSQL-Trigger verbietet UPDATE/DELETE). Prüfung (z. B. nächtlich per Cron/systemd):

    python manage.py dms_worm_pruefen   # Exit-Code 1 bei Abweichungen

- `ERP_DMS_WORM_MODUS=logisch` (Standard): Schutz auf Applikations- und Datenbankebene.
- `ERP_DMS_WORM_MODUS=os` (nur Produktion, optional): zusätzlich `chattr +i` je WORM-Datei; benötigt ein
  Dateisystem mit Immutable-Flag (ext4/xfs) und CAP_LINUX_IMMUTABLE. Schlägt es fehl, bleibt der logische Schutz
  aktiv. Achtung: unveränderliche Dateien lassen sich erst nach `chattr -i` durch root wieder löschen – nach Ablauf
  der Aufbewahrungsfrist bewusst manuell durchführen. In Entwicklungs-/Testumgebungen nicht verwenden.
- `ERP_DMS_WORM_MODUS=aus`: keine WORM-Ablage.
- S3 Object Lock (optional, `pip install boto3`): `ERP_DMS_WORM_S3_BUCKET` (Bucket mit aktiviertem Object Lock),
  `ERP_DMS_WORM_S3_PRAEFIX`, `ERP_DMS_WORM_S3_ENDPOINT` (z. B. MinIO), `ERP_DMS_WORM_S3_REGION`; Zugangsdaten über
  die üblichen AWS-Umgebungsvariablen. Upload im Modus COMPLIANCE mit „Retain until“ = Aufbewahrungsfrist.

---

## 12. E-Mail-Postfächer (Belegversand und Belegempfang)

Postfächer werden in der Oberfläche unter **E-Mail & Postfächer → Postfächer** angelegt (Recht
`postfach.freigeben`, standardmäßig nur Administrator). Je Postfach wählbar: Anbindung **SMTP/IMAP** oder
**Microsoft 365 (Graph, OAuth2)**, Verwendung „Für Belegversand" und/oder „Für Belegempfang", Standard-Postfach
für den Versand, Absender, Reply-To und automatische BCC-Kopie.

### 12.1 Schlüssel für die Zugangsdaten

Passwörter und Client-Secrets werden verschlüsselt in der Datenbank gespeichert (Fernet). Für den Produktivbetrieb
einen eigenen Schlüssel erzeugen und in die `.env` eintragen (ohne eigenen Schlüssel wird er aus `SECRET_KEY`
abgeleitet – dann darf `SECRET_KEY` nie geändert werden):

```bash
python3 -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
# Ausgabe als ERP_MAIL_SCHLUESSEL=... in die .env (oder als Datei über ERP_MAIL_SCHLUESSEL_FILE)
```

- **Rotation:** neuen Schlüssel vorne anfügen (`ERP_MAIL_SCHLUESSEL=neu,alt`), Dienste neu starten, die
  Geheimnisse der Postfächer neu speichern, danach den alten Schlüssel entfernen.
- **Ohne Datenbank-Geheimnis:** Im Feld „Geheimnis aus Umgebungsvariable" den Namen einer Variablen eintragen
  (z. B. `ERP_MAIL_PW_RECHNUNG`) und den Wert nur in der `.env` bzw. als Docker-/systemd-Secret pflegen; die
  Variable hat Vorrang vor dem gespeicherten Wert.
- Schlüssel, Passwörter und Secrets **nie** in Tickets, Doku oder Chats kopieren. Das ERP zeigt gespeicherte
  Geheimnisse nicht wieder an und schreibt sie nicht in Logs oder Fehlermeldungen.
- **Datensicherung:** Ohne den Schlüssel sind die gespeicherten Geheimnisse nach einer Wiederherstellung nicht
  lesbar – den Schlüssel getrennt von der Datenbanksicherung sicher aufbewahren.

### 12.2 Klassisches Postfach (SMTP/IMAP)

| Feld | Typische Werte |
|---|---|
| SMTP-Server / Port / Verschlüsselung | `smtp.ihre-firma.de`, `587` + STARTTLS oder `465` + SSL/TLS |
| IMAP-Server / Port / Verschlüsselung | `imap.ihre-firma.de`, `993` + SSL/TLS oder `143` + STARTTLS |
| Benutzer / Passwort | Postfachanmeldung (App-Passwort empfohlen); IMAP-Zugang optional abweichend |
| Abrufordner / Zielordner / Fehlerordner | `INBOX`, `ERP/Verarbeitet`, `ERP/Fehler` (Ordner vorher anlegen) |

Zertifikate werden immer geprüft; „Unverschlüsselt" ist nur für Test-/Intranetserver gedacht.

### 12.3 Microsoft 365 / Exchange Online (Microsoft Graph, OAuth2)

Das ERP meldet sich als **Anwendung** (Client-Credentials-Flow, ohne Benutzerinteraktion) an. Einmalig im
Microsoft-Entra-Admin-Center (https://entra.microsoft.com) durch eine globale Administratorin bzw. einen
Administrator:

1. **Identität → Anwendungen → App-Registrierungen → Neue Registrierung**: Name z. B. „PYRON ERP Mail",
   Kontotyp „Nur Konten in diesem Organisationsverzeichnis", keine Umleitungs-URI.
2. In der Übersicht **Anwendungs-ID (Client-ID)** und **Verzeichnis-ID (Tenant-ID)** notieren.
3. **Zertifikate & Geheimnisse → Neuer geheimer Clientschlüssel**: Laufzeit wählen (z. B. 12 oder 24 Monate),
   den **Wert** sofort kopieren (er wird nur einmal angezeigt) und Ablaufdatum im Kalender vormerken.
4. **API-Berechtigungen → Berechtigung hinzufügen → Microsoft Graph → Anwendungsberechtigungen**:
   - `Mail.Send` – Versand im Namen des Postfachs
   - `Mail.ReadWrite` – Abruf, Gelesen-Markieren und Verschieben für den Belegempfang
   (nur für reine Versandpostfächer genügt `Mail.Send`).
5. **Administratorzustimmung für <Mandant> erteilen** klicken; Status muss „Gewährt" zeigen.
6. **Zugriff auf die benötigten Postfächer beschränken** (dringend empfohlen – Anwendungsberechtigungen gelten
   sonst für *alle* Postfächer der Organisation). In der Exchange Online PowerShell:

   ```powershell
   Connect-ExchangeOnline
   New-DistributionGroup -Name "ERP-Postfaecher" -Type Security -PrimarySmtpAddress erp-postfaecher@ihre-firma.de
   Add-DistributionGroupMember -Identity "ERP-Postfaecher" -Member rechnungen@ihre-firma.de
   New-ApplicationAccessPolicy -AppId <Client-ID> -PolicyScopeGroupId erp-postfaecher@ihre-firma.de `
       -AccessRight RestrictAccess -Description "PYRON ERP nur Belegpostfächer"
   Test-ApplicationAccessPolicy -AppId <Client-ID> -Identity rechnungen@ihre-firma.de
   ```

   Alternativ (Nachfolger der Access Policies) **RBAC for Applications** in Exchange Online mit einem auf die
   Postfächer begrenzten Management Scope und den Rollen „Application Mail.Send" / „Application Mail.ReadWrite".
   Änderungen können bis zu einer Stunde dauern.

Im ERP dann ein Postfach mit Anbindung **Microsoft 365 (Graph, OAuth2)** anlegen: Tenant-ID, Client-ID,
Client-Secret (oder „Geheimnis aus Umgebungsvariable"), Postfach (UPN/Adresse; leer = Absenderadresse) und
Abrufordner (z. B. `Inbox` oder `Posteingang/Rechnungen`). Anhänge über 3 MB werden automatisch per
Upload-Session gesendet.

Benötigte ausgehende Verbindungen (HTTPS/443): `login.microsoftonline.com` und `graph.microsoft.com`.
Für nationale Clouds lassen sich die Endpunkte über `ERP_MAIL_GRAPH_LOGIN` und `ERP_MAIL_GRAPH_BASIS`
anpassen (Standard: `https://login.microsoftonline.com`, `https://graph.microsoft.com/v1.0`).

### 12.4 Verbindungstest

In der Postfachliste **„Verbindung testen"**: prüft Anmeldung/Token, Versandweg und Abrufordner; optional wird
eine Testmail an die eigene Adresse gesendet. Das Ergebnis steht am Postfach (Zeitpunkt, Erfolg, Meldung).
Typische Fehler: `AADSTS7000215` (Secret falsch/abgelaufen), `AADSTS700016` (Client-ID/Tenant falsch),
HTTP 403 `ErrorAccessDenied` (Berechtigung/Zustimmung fehlt oder Access Policy schließt das Postfach aus).

### 12.5 Hintergrunddienste

| Aufgabe | nativ (`install.sh`) | Docker |
|---|---|---|
| Postfachabruf ins DMS | `erp-dms-mailabruf.timer` (5 Minuten) | Dienst `dms-mailabruf` |
| Wiederholversuch fehlgeschlagener Sendungen | `erp-mail-wiederholen.timer` (15 Minuten) | Dienst `dms-mailabruf` (jeder 3. Zyklus) |

```bash
sudo systemctl list-timers 'erp-*'
journalctl -u erp-mail-wiederholen -n 20
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py mail_versand_wiederholen --trocken
```

Der Versand selbst erfolgt beim Klick auf „Senden" synchron; vorübergehende Fehler (Netzwerk, Server
4xx/5xx, Drosselung) werden automatisch wiederholt (bis zu 3 Versuche insgesamt), dauerhafte Fehler (z. B. abgelehnte Adresse)
nur manuell über das Versandprotokoll.

### 12.6 Grenzen

- Automatisiert nur mit simulierten SMTP-/IMAP-Servern und simulierter Graph-API getestet – vor dem
  Produktivbetrieb Verbindungstest, Testmail und einen Abruf mit `--trocken` gegen das echte Postfach ausführen.
- Mails werden als Text versendet (kein HTML), Unzustellbarkeitsmeldungen (Bounces) werden nicht ausgewertet.
- Nur Anwendungs-Anmeldung (Client-Credentials) für Microsoft 365, kein delegierter Benutzer-Login.

---

## 13. Datenbank-Performance (Indizes, pg_stat_statements, Cache)

Messbasis, Budgets und Ergebnisse stehen in `docs/PERFORMANCE.md`.

### 13.1 Indizes und `pg_trgm` (automatisch per `migrate`)

Die Migrationen `stammdaten 0005`, `belege 0003` und `fibu 0005` legen die Extension `pg_trgm` und die
Performance-Indizes an. Indizes entstehen mit `CREATE INDEX CONCURRENTLY` (keine Schreibsperre, Betrieb läuft
weiter); bei großen Datenbanken kann `migrate` dadurch einige Minuten dauern.

- `pg_trgm` ist ab PostgreSQL 13 eine „vertrauenswürdige“ Extension: der Datenbankeigentümer (`erp`, so legt es
  `install.sh` an) darf sie selbst anlegen. Ist `erp` nicht Eigentümer, vorher als Superuser:
  `sudo -u postgres psql -d erp -c "CREATE EXTENSION IF NOT EXISTS pg_trgm;"`
- Bricht `migrate` während eines `CREATE INDEX CONCURRENTLY` ab, bleibt ein ungültiger Index zurück. Prüfen und
  bereinigen, dann `migrate` erneut:
  ```bash
  sudo -u postgres psql -d erp -c "SELECT indexrelid::regclass FROM pg_index WHERE NOT indisvalid;"
  sudo -u postgres psql -d erp -c "DROP INDEX CONCURRENTLY IF EXISTS <indexname>;"
  ```

### 13.2 `pg_stat_statements` (empfohlen, für die Auswertung `erp_pg_statistik`)

Die Extension muss beim Serverstart geladen werden (einmalig, Neustart nötig):

```bash
# nativ (Debian/Ubuntu, PostgreSQL 17)
echo "shared_preload_libraries = 'pg_stat_statements'" | sudo tee /etc/postgresql/17/main/conf.d/pg_stat_statements.conf
sudo systemctl restart postgresql
sudo -u postgres psql -d erp -c "CREATE EXTENSION IF NOT EXISTS pg_stat_statements;"
sudo -u postgres psql -c "GRANT pg_read_all_stats TO erp;"     # damit erp alle Statements sehen darf
```

Existiert bereits eine Zeile `shared_preload_libraries`, den Wert ergänzen (kommagetrennt) statt eine zweite
anzulegen. Docker: `deploy/docker-compose.prod.yml` startet PostgreSQL bereits mit
`-c shared_preload_libraries=pg_stat_statements`; nach dem Update einmalig
`docker compose -f deploy/docker-compose.prod.yml up -d postgres` (Neustart des DB-Containers) und
`docker compose -f deploy/docker-compose.prod.yml exec postgres psql -U erp -d erp -c "CREATE EXTENSION IF NOT EXISTS pg_stat_statements;"`.

Auswertung: `python manage.py erp_pg_statistik` (Top-20 nach Gesamtzeit), Zurücksetzen mit `--zuruecksetzen`.
Ohne Extension meldet der Befehl dies verständlich; das ERP läuft auch ohne `pg_stat_statements`.

### 13.3 Cache (optional konfigurierbar)

Ohne weitere Einstellung nutzt der Produktivbetrieb (`DJANGO_DEBUG=0`) einen **Dateicache** im temporären
Verzeichnis, den alle Gunicorn-Worker teilen – keine zusätzliche Software nötig. Gecacht werden nur Rechte/Menü,
Oberflächen-Stammdaten und Dashboard-Kennzahlen (10 min), **nie** Belege, Buchungen, Salden oder das DMS-Archiv.

| Variable | Standard | Bedeutung |
|---|---|---|
| `ERP_CACHE_BACKEND` | `datei` (Betrieb) / `lokal` (Entwicklung) | `lokal`, `datei`, `redis`, `aus` |
| `ERP_CACHE_PFAD` | `<tmp>/pyron_erp_cache` | Verzeichnis des Dateicaches (muss für den Dienstbenutzer beschreibbar sein) |
| `ERP_REDIS_URL` | leer | z. B. `redis://localhost:6379/1` – schaltet auf Redis um |
| `ERP_CACHE_RECHTE_SEKUNDEN` | 300 | Höchstalter von Rechte-/Menü-Einträgen |
| `ERP_CACHE_KENNZAHLEN_SEKUNDEN` | 600 | Aktualisierungsintervall der Dashboard-/Cockpit-Kennzahlen |

Redis (nur bei mehreren App-Servern sinnvoll): `sudo apt install redis-server`, im venv `pip install redis`,
dann `ERP_REDIS_URL=redis://localhost:6379/1` in `.env` und Dienst neu starten. Nach Rechteänderungen direkt
per SQL oder nach einem Restore: `python manage.py erp_cache_leeren`.

### 13.4 Nur Entwicklung: django-debug-toolbar

`pip install -r requirements-dev.txt`, dann `DJANGO_DEBUG=1 ERP_DEBUG_TOOLBAR=1`. Das Paket ist nicht in
`requirements.txt` und wird im Produktivbetrieb weder installiert noch geladen.

---

## 14. LDAP / Active Directory (optional)

Mitarbeitende melden sich mit ihrem Windows-/Verzeichnis-Konto am ERP an; ihre Berechtigungsprofile ergeben sich
aus den AD-/LDAP-Gruppen. **Ohne `ERP_LDAP_AKTIV=1` ändert sich nichts** – dann gilt wie bisher ausschließlich die
lokale Anmeldung, `python-ldap` wird nicht einmal geladen.

### 14.1 Funktionsweise und festgelegtes Verhalten

- **Reihenfolge:** Zuerst wird das lokale Konto geprüft (Service- und Notfall-Admins, kein Netzwerkzugriff),
  danach LDAP. Ein LDAP-Ausfall blockiert die lokale Anmeldung daher nie; LDAP-Benutzer warten höchstens
  `ERP_LDAP_TIMEOUT` Sekunden (Standard 5) und erhalten dann die übliche Fehlermeldung der Anmeldeseite.
- **Erste Anmeldung** legt den Benutzer an (Benutzername in Kleinschreibung), übernimmt Vorname, Nachname und
  E-Mail und setzt ein **unbrauchbares lokales Passwort** – LDAP-Benutzer können sich nur über LDAP anmelden.
  Die Benutzerverwaltung kennzeichnet sie mit „LDAP“, lokale Konten mit „lokal“.
- **Bei jeder Anmeldung** werden Name/E-Mail aktualisiert und die Gruppen anhand des Mappings
  (Verwaltung → LDAP / Active Directory) gesetzt. Ohne passende Zuordnung erhält der Benutzer **keine** Rechte.
- **Gruppenmodus `ergaenzen` (Standard):** LDAP fügt gemappte Gruppen hinzu und entfernt nur Gruppen, die es
  selbst vergeben hat. Lokal in der Benutzerverwaltung vergebene Gruppen bleiben immer erhalten.
  **Modus `strikt`:** alle Gruppen, die im Mapping vorkommen, folgen ausschließlich LDAP (auch lokal vergebene
  werden entfernt, wenn die AD-Gruppe fehlt); nicht gemappte Gruppen bleiben unberührt.
- **Gesperrte Konten:** AD-Konten mit gesetztem Deaktiviert-Bit (`userAccountControl`), OpenLDAP-Konten mit
  `pwdAccountLockedTime` und 389-DS/FreeIPA-Konten mit `nsAccountLock=TRUE` werden abgelehnt und im ERP
  deaktiviert; wird das Konto im Verzeichnis wieder freigegeben, aktiviert die nächste Anmeldung es wieder.
  Ein **im ERP** deaktivierter Benutzer bleibt gesperrt, auch wenn LDAP das Passwort akzeptiert.
- **Lokale Konten gleichen Namens** werden nicht von LDAP übernommen (Schutz vor Konto-Übernahme), außer mit
  `ERP_LDAP_LOKALE_UEBERNEHMEN=1`.
- Rechte- und Menü-Cache werden bei jeder Gruppenänderung automatisch invalidiert.
- **Protokoll:** Logger `apps.core.ldap` und `apps.core.anmeldung` (Benutzername, IP, Dauer, Grund) – Passwörter
  werden nie protokolliert.

### 14.2 Variablen (`.env`)

| Variable | Standard | Bedeutung |
|---|---|---|
| `ERP_LDAP_AKTIV` | `0` | `1` schaltet LDAP ein |
| `ERP_LDAP_SERVER_URI` | – (Pflicht) | `ldaps://dc1.firma.local` oder `ldap://…` (mehrere durch Leerzeichen getrennt) |
| `ERP_LDAP_STARTTLS` | `0` | StartTLS auf `ldap://` (Port 389) |
| `ERP_LDAP_ZERTIFIKAT_PRUEFEN` | `1` | Serverzertifikat prüfen; `0` nur für Tests |
| `ERP_LDAP_CA_DATEI` | leer | eigene Firmen-CA als PEM-Datei |
| `ERP_LDAP_TIMEOUT` | `5` | Netzwerk-/Such-Timeout in Sekunden |
| `ERP_LDAP_BIND_DN` / `ERP_LDAP_BIND_PASSWORT` | leer (anonym) | Dienstkonto mit Leserechten; Passwort auch als Datei über `ERP_LDAP_BIND_PASSWORT_FILE` |
| `ERP_LDAP_BENUTZER_SUCHBASIS` | – | Suchbasis für Benutzer (Pflicht, wenn keine DN-Vorlage) |
| `ERP_LDAP_BENUTZER_FILTER` | `(sAMAccountName=%(user)s)` | Suchfilter, `%(user)s` = eingegebener Name |
| `ERP_LDAP_BENUTZER_DN_VORLAGE` | leer | Alternative ohne Suche: direkter Bind, z. B. `uid=%(user)s,ou=people,dc=firma,dc=de` |
| `ERP_LDAP_GRUPPEN_TYP` | `memberof` | `memberof` (Attribut am Benutzer), `ad` (verschachtelte AD-Gruppen), `groupofnames`, `groupofuniquenames`, `posix` |
| `ERP_LDAP_GRUPPEN_SUCHBASIS` / `ERP_LDAP_GRUPPEN_FILTER` | leer / je Typ | Pflicht für alle Typen außer `memberof` |
| `ERP_LDAP_GRUPPEN_MODUS` | `ergaenzen` | `ergaenzen` oder `strikt` (siehe 14.1) |
| `ERP_LDAP_PFLICHTGRUPPE` | leer | nur Mitglieder dieser Gruppe (DN) dürfen sich anmelden |
| `ERP_LDAP_ATTR_VORNAME` / `_NACHNAME` / `_EMAIL` | `givenName` / `sn` / `mail` | Attributnamen |
| `ERP_LDAP_LOKALE_UEBERNEHMEN` | `0` | vorhandenes lokales Konto gleichen Namens darf zum LDAP-Konto werden |
| `ERP_LDAP_BENUTZERNAME_KLEIN` | `1` | Benutzernamen in Kleinschreibung speichern |

### 14.3 Beispiel Active Directory

```ini
ERP_LDAP_AKTIV=1
ERP_LDAP_SERVER_URI=ldaps://dc1.firma.local
ERP_LDAP_CA_DATEI=/etc/ssl/certs/firma-ca.pem
ERP_LDAP_BIND_DN=CN=svc-erp,OU=Dienstkonten,DC=firma,DC=local
ERP_LDAP_BIND_PASSWORT=<geheim>
ERP_LDAP_BENUTZER_SUCHBASIS=OU=Mitarbeiter,DC=firma,DC=local
ERP_LDAP_BENUTZER_FILTER=(&(objectClass=user)(sAMAccountName=%(user)s))
ERP_LDAP_GRUPPEN_TYP=memberof
# verschachtelte Gruppen stattdessen: ERP_LDAP_GRUPPEN_TYP=ad und ERP_LDAP_GRUPPEN_SUCHBASIS=OU=Gruppen,DC=firma,DC=local
ERP_LDAP_PFLICHTGRUPPE=CN=ERP-Benutzer,OU=Gruppen,DC=firma,DC=local
```

Das Dienstkonto braucht nur Leserechte (normaler Domänenbenutzer genügt). Ohne LDAPS: `ldap://dc1.firma.local`
mit `ERP_LDAP_STARTTLS=1`. Unverschlüsseltes LDAP ohne StartTLS nicht verwenden – das Passwort ginge im Klartext über das Netz.

### 14.4 Beispiel OpenLDAP

```ini
ERP_LDAP_AKTIV=1
ERP_LDAP_SERVER_URI=ldap://ldap.firma.de
ERP_LDAP_STARTTLS=1
ERP_LDAP_BIND_DN=cn=erp-leser,ou=dienste,dc=firma,dc=de
ERP_LDAP_BIND_PASSWORT=<geheim>
ERP_LDAP_BENUTZER_SUCHBASIS=ou=people,dc=firma,dc=de
ERP_LDAP_BENUTZER_FILTER=(uid=%(user)s)
# alternativ ohne Suche: ERP_LDAP_BENUTZER_DN_VORLAGE=uid=%(user)s,ou=people,dc=firma,dc=de
ERP_LDAP_GRUPPEN_TYP=groupofnames
ERP_LDAP_GRUPPEN_SUCHBASIS=ou=groups,dc=firma,dc=de
# mit memberof-Overlay genügt ERP_LDAP_GRUPPEN_TYP=memberof
```

### 14.5 Inbetriebnahme und Test

1. Systempakete und Python-Pakete installieren (bei Docker: Image neu bauen):
   `sudo apt install libldap2-dev libsasl2-dev` und im venv `pip install -r requirements.txt`, dann
   `python manage.py migrate`.
2. Variablen in `.env` setzen und Dienst neu starten (`sudo systemctl restart erp` bzw.
   `docker compose -f deploy/docker-compose.prod.yml up -d --build`).
3. Verbindung prüfen (zeigt Konfiguration ohne Passwörter, Dienstkonto-Bind, Dauer):
   `python manage.py erp_ldap_test`
4. Einen Benutzer prüfen (gefunden?, Sperrstatus, LDAP-Gruppen, daraus folgende ERP-Gruppen):
   `python manage.py erp_ldap_test --benutzer mmustermann`
5. Unter **Verwaltung → LDAP / Active Directory** die Zuordnungen „Gruppen-DN → Berechtigungsprofil“ anlegen
   (nur mit Verwaltungs-Änderungsrecht; die Seite zeigt auch den Verbindungsstatus).
6. Test-Anmeldung mit einem AD-Konto; in **Verwaltung → Benutzer** erscheint es mit „LDAP“ und den gemappten Gruppen.
7. Optional regelmäßig abgleichen (Name/E-Mail, Sperren, Gruppen ohne Anmeldung), zuerst als Trockenlauf:
   `python manage.py erp_ldap_sync --trocken`, danach ohne `--trocken` (z. B. nächtlich per Cron/systemd-Timer).
   Neue Benutzer legt der Abgleich nicht an; bei einem LDAP-Fehler bricht er ab, bevor jemand deaktiviert wird.
8. **Mindestens einen lokalen Administrator behalten** (Notfallzugang bei LDAP-Ausfall), z. B. über
   `deploy/scripts/erstbenutzer.sh`.

Fehlersuche: `journalctl -u erp | grep -E "apps.core.(ldap|anmeldung)|django_auth_ldap"`. Häufige Ursachen:
Zertifikat unbekannt (→ `ERP_LDAP_CA_DATEI`), Filter ohne `%(user)s`, Dienstkonto-Passwort abgelaufen,
Firewall zu Port 636/389.

**Grenzen:** automatisiert nur gegen ein simuliertes Verzeichnis getestet (kein echter AD-/OpenLDAP-Server);
kein Single Sign-on (Kerberos/SAML); die Gruppentypen `ad`, `groupofnames` usw. nur über die Konfiguration geprüft.

## 15. Dashboard & Widgets (Feature 14)

Nach dem Update auf eine Version mit persönlichem Dashboard:

1. Datenbank migrieren (neue Tabelle `core_dashboardlayout`): `python manage.py migrate`
2. Statische Dateien neu einsammeln, weil Chart.js 4.4.4 jetzt lokal unter `static/vendor/chartjs/` liegt (kein CDN mehr):
   `python manage.py collectstatic --noinput`
3. Rollen-Standard-Dashboards für die Standardprofile anlegen (idempotent, vorhandene Standards bleiben unverändert):
   `python manage.py erp_dashboard_standards` (`--zuruecksetzen` überschreibt mit den Vorschlägen)
4. Dienst neu starten (`sudo systemctl restart erp` bzw. `docker compose -f deploy/docker-compose.prod.yml up -d --build`).
5. Unter **Verwaltung → Dashboard-Standards** die Standards je Gruppe/Profil anpassen (nur mit
   Verwaltungs-Änderungsrecht). Benutzer passen ihre Startseite über „Dashboard anpassen“ selbst an.

Neue Python-Pakete sind nicht nötig. Fehlersuche bei einzelnen Widgets: `journalctl -u erp | grep erp.dashboard`.

**Grenzen:** Bootstrap und Bootstrap-Icons kommen weiter per CDN. Kennzahlen sind bis zu 10 Minuten alt
(„Neu laden“ aktualisiert sofort). Beim Dateicache gilt die Invalidierung je Server/Container. Drag&Drop nur mit der
Maus, auf Touch-Geräten über die Auf/Ab-Buttons.

## 16. Hilfe & Einführung (Feature 16)

Nach dem Update auf eine Version mit Hilfe-Panel und Einführung:

1. Datenbank migrieren (neue Tabelle `core_einfuehrung`, Migration `core 0007_einfuehrung`): `python manage.py migrate`
2. Dienst neu starten (`sudo systemctl restart erp` bzw. `docker compose -f deploy/docker-compose.prod.yml up -d --build`).
   `collectstatic` ist nicht nötig, es kommen keine statischen Dateien hinzu. Neue Python-Pakete sind nicht nötig.
3. Optional: Einführung für bestehende Benutzer zurücksetzen bzw. gezielt anbieten. Ohne diesen Schritt sehen alle
   Benutzer, die noch keinen Einführungs-Datensatz haben (also auch bestehende), die Einführung einmal auf der
   Startseite und können sie überspringen.
   - `python manage.py erp_einfuehrung_zuruecksetzen --alle --nur-anzeigen` (nur auflisten)
   - `python manage.py erp_einfuehrung_zuruecksetzen --gruppe Buchhaltung` bzw. `--benutzer NAME` (mehrfach möglich)
   - Einzelne Benutzer auch unter **Verwaltung → Benutzer → Bearbeiten**, Karte „Einführung“.
   Jeder Reset steht im Audit-Log.

**Hilfetexte pflegen:** Die Artikel liegen unter `hilfe/<slug>.md` im Repository und werden mit dem Code
ausgeliefert (`git pull`). Sie werden einmal je Prozess eingelesen. Nach Änderungen den Dienst neu starten.
Ein anderer Ordner lässt sich über die Einstellung `ERP_HILFE_PFAD` setzen. Fehlerhafte Dateien werden übersprungen
und protokolliert: `journalctl -u erp | grep erp.hilfe`.

**Grenzen:** Das Panel nutzt das Offcanvas von Bootstrap, das weiter per CDN geladen wird. Die Hilfe-Übersicht und
die Artikel funktionieren auch ohne JavaScript. Hilfetexte gibt es nur auf Deutsch.


## 17. Hintergrundaufträge / Job-Worker (Feature 18)

Langlaufende Arbeiten (Berichtsexporte, Postfachabruf, DMS-Texterkennung, Aufräumen) laufen als Aufträge in einer
Warteschlange in PostgreSQL. Ein eigener Dienst arbeitet sie ab. **Redis oder Celery sind nicht nötig.**
Ein Wechsel lohnt sich erst bei sehr hohem Volumen (dauerhaft viele Aufträge pro Sekunde).

### 17.1 Update auf diese Version

1. Code holen und migrieren (neue Tabellen `jobs_job`, `jobs_zeitplan`, `jobs_worker`, Migration `jobs 0001_initial`):
   ```bash
   git pull
   sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py migrate
   sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py erp_grunddaten   # legt die Standard-Zeitpläne an
   ```
2. Worker-Dienst einrichten:
   - **nativ:** `deploy/scripts/update.sh` installiert `erp-worker.service` automatisch und startet ihn neu. Von Hand:
     ```bash
     sudo cp deploy/systemd/erp-worker.service /etc/systemd/system/
     sudo systemctl daemon-reload && sudo systemctl enable --now erp-worker
     systemctl status erp-worker; journalctl -u erp-worker -n 50
     ```
   - **Docker:** `docker compose -f deploy/docker-compose.prod.yml up -d --build worker` (Dienst `worker`).
3. Kontrolle: Der Menüpunkt **Hintergrundaufträge** zeigt bei „Worker“ die Zahl der aktiven Worker. `/gesundheit/` liefert das Feld
   `"worker": "ok"`, und `deploy/scripts/gesundheit.sh` prüft den Worker mit. Fehlt der Worker, bleiben Aufträge
   im Status „Wartend“. Der HTTP-Status der Gesundheitsprüfung bleibt trotzdem 200, damit die Anwendung nicht als
   ausgefallen gilt.

Neue Python-Pakete und `collectstatic` sind nicht nötig.

### 17.2 Timer auf Zeitpläne umstellen (optional)

Die bisherigen systemd-Timer bzw. der Docker-Dienst `dms-mailabruf` **laufen unverändert weiter**. Die gleichwertigen
Zeitpläne werden deshalb **inaktiv** angelegt. Nur „Erledigte Aufträge aufräumen“ ist sofort aktiv. Umstellung je
Ablauf:

| Ablauf | Timer (abschalten) | Zeitplan (aktivieren) |
|---|---|---|
| Postfachabruf ins DMS | `erp-dms-mailabruf.timer` | „Belegempfang per E-Mail“ (5 Minuten) |
| Versand wiederholen | `erp-mail-wiederholen.timer` | „E-Mail-Versand wiederholen“ (15 Minuten) |
| DMS-Eingangsordner und OCR | `erp-dms-eingang.timer` | „DMS-Eingangsordner und Texterkennung“ (5 Minuten) |

```bash
sudo systemctl disable --now erp-dms-mailabruf.timer
# danach unter Hintergrundaufträge → Zeitpläne den passenden Zeitplan aktivieren
```

Timer und Worker schließen sich über PostgreSQL-Advisory-Locks gegenseitig aus. Laufen beide eine Zeit lang
parallel, wird also nichts doppelt verarbeitet, der zweite Lauf meldet nur „läuft bereits“. Unter Docker bleibt
der Dienst `dms-mailabruf` bestehen, bis alle drei Zeitpläne aktiv sind, und kann dann entfernt werden.
`backup.timer` bleibt in jedem Fall ein Timer, denn die Datensicherung soll nicht vom ERP selbst abhängen.

### 17.3 Einstellungen (`.env`)

| Variable | Standard | Bedeutung |
|---|---|---|
| `ERP_JOBS_VERWAIST_MINUTEN` | 15 | laufender Auftrag ohne Lebenszeichen gilt danach als verwaist und wird erneut eingereiht |
| `ERP_JOBS_WORKER_TOLERANZ_SEKUNDEN` | 120 | Worker gilt als aktiv, solange sein letztes Lebenszeichen jünger ist |
| `ERP_JOBS_AUFBEWAHRUNG_TAGE` | 30 | erledigte und abgebrochene Aufträge (samt Datei) danach löschen |
| `ERP_JOBS_AUFBEWAHRUNG_FEHLER_TAGE` | 90 | fehlgeschlagene Aufträge danach löschen |
| `ERP_REPORTING_ASYNC_SEKUNDEN` | 2 | Berichte, die zuletzt länger liefen, werden automatisch im Hintergrund exportiert |

Ergebnisdateien liegen unter `MEDIA_ROOT/jobs/` und werden damit von der normalen Datensicherung erfasst.
Die gemessenen Berichtslaufzeiten liegen im Cache (siehe 13.3). Ohne Redis gehen sie bei einem Neustart verloren.

### 17.4 Befehle und Fehlersuche

```bash
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py erp_worker --einmal     # fällige Aufträge abarbeiten, dann beenden
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py erp_worker --job 123    # einen wartenden Auftrag sofort ausführen
journalctl -u erp-worker -f
```

Mehrere Worker (auch auf mehreren Servern) dürfen parallel laufen, etwa als zweite Instanz mit
`--name worker2`. Beim Stoppen (SIGTERM) führt der Worker den laufenden Auftrag noch zu Ende.
`TimeoutStopSec` in der Unit begrenzt die Wartezeit.

**Rechte:** Jeder Benutzer sieht seine eigenen Aufträge unter „Meine Aufträge“. Für die Übersicht aller Aufträge
und die Zeitpläne braucht es das Modul „Hintergrundaufträge“ (`jobs`) im Berechtigungsprofil: Lesen für die
Übersicht, Ändern zum Steuern fremder Aufträge, Freigeben für Zeitpläne und fremde Ergebnisdateien. Standardmäßig
hat nur das Administrator-Profil diese Rechte.

**Grenzen:** Zeitpläne kennen nur Intervalle in Minuten, keine festen Uhrzeiten und keine Cron-Ausdrücke.
Verpasste Läufe, etwa bei gestopptem Worker, werden nicht einzeln nachgeholt, sondern einmal ausgeführt.
Bei Fertigstellung gibt es keine Benachrichtigung per E-Mail.


## 18. REST-API: einheitliche Seiten, Filter und Sortierung (Feature 19)

Keine neue Abhängigkeit, keine Migration, keine neuen Einstellungen. Nach dem Update genügt ein Neustart:

```bash
git pull
sudo systemctl restart erp erp-worker
# bzw. docker compose -f deploy/docker-compose.prod.yml up -d --build
```

Angebundene Programme prüfen: Listen liefern weiterhin `count`, `next`, `previous`, `results` und zusätzlich
`seite`, `seiten`, `seitengroesse`. Ungültige Filterwerte (z. B. ein falsch geschriebener Status oder ein Datum
im Format `TT.MM.JJJJ`) führen jetzt zu HTTP 400 statt zu einer leeren Liste. Die Shop-API für Bestellungen und
Bestände ist unverändert. Details: README, Abschnitt „REST-API-Konventionen".

## 19. Lieferantenkatalog (Feature 6)

Keine neuen Pakete und keine neuen Einstellungen. Das Update bringt die Migrationen `einkauf 0003` (Tabellen
`einkauf_lieferantenartikel`, `einkauf_lieferantenpreisstaffel`) und `einkauf 0004` (verlustfreie Übernahme der
bevorzugten Lieferanten aus den Lagerdaten und der Lieferant/Artikel-Paare aus nicht stornierten Bestellungen).
Die Übernahme ist idempotent und ändert keine Bestellungen oder Belege.

```bash
# Native Installation
cd /opt/erp/app && sudo -u erp git pull
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py migrate
sudo systemctl restart erp erp-worker

# Docker Compose (migrate läuft beim Start des Containers)
git pull
docker compose -f deploy/docker-compose.prod.yml up -d --build
```

Alternativ erledigt `deploy/scripts/update.sh` (Abschnitt 7) Sicherung, Migration und Neustart in einem Schritt.
Vorher wie bei jedem Update eine Datensicherung anlegen (Abschnitt 6). Der Job-Worker (Abschnitt 17) muss laufen,
damit große Preislisten (ab 2.000 Zeilen oder mit Häkchen „Im Hintergrund“) importiert werden. Hochgeladene Dateien
für die Importvorschau liegen unter `MEDIA_ROOT/einkauf_import/`; nicht abgeschlossene Vorschauen können dort bei
Bedarf gelöscht werden. Berechtigungen: Der Katalog nutzt die vorhandenen Rechte des Moduls Einkauf, es sind keine
Profiländerungen nötig.

## 20. Shops & Marktplätze (Feature 1)

Keine neuen Pakete (`requests` ist bereits in `requirements.txt`). Das Update bringt die Migrationen `shopapi 0001`
(Tabellen für Verkaufskanäle, Artikel-Zuordnungen, Kanalbestellungen, Versandmeldungen, Sync-Läufe und Klärfälle)
und `vertrieb 0002` (neue Auftragsquelle „Marktplatz“, nur Auswahlliste). Bestehende Daten und die Shop-API
(`/api/v1/shop/…`) bleiben unverändert.

```bash
# Native Installation
cd /opt/erp/app && sudo -u erp git pull
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py migrate
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py erp_grunddaten   # legt den Zeitplan an
sudo systemctl restart erp erp-worker

# Docker Compose (migrate und erp_grunddaten laufen beim Start des Containers)
git pull
docker compose -f deploy/docker-compose.prod.yml up -d --build
```

`erp_grunddaten` legt den Zeitplan **„Marktplätze & Shops synchronisieren“** (`shopapi.planer`, alle 5 Minuten,
aktiv) an; ohne angelegte Kanäle tut er nichts. Der **Job-Worker (Abschnitt 17) ist Pflicht** – ohne ihn werden
weder Bestellungen abgerufen noch Bestände oder Versandmeldungen übertragen. Der Server braucht ausgehenden
HTTPS-Zugriff auf die Marktplatz-APIs (Shopify `*.myshopify.com`, Amazon `api.amazon.com` und
`sellingpartnerapi-eu.amazon.com`, eBay `api.ebay.com`).

### Zugangsdaten ablegen

Zugangsdaten können in der Kanalmaske eingegeben werden; sie werden dann verschlüsselt gespeichert (Schlüssel
`ERP_MAIL_SCHLUESSEL` wie beim Postfach, ohne diesen aus `DJANGO_SECRET_KEY` abgeleitet – ein Wechsel des Schlüssels
macht gespeicherte Geheimnisse unlesbar). **Empfohlen** ist die Ablage in der `.env` (`/opt/erp/app/.env`, Rechte wie
in Abschnitt 5): Im Kanal wird ein **Umgebungsvariablen-Präfix** eingetragen, z. B. `ERP_KANAL_SHOPIFY`; das ERP liest
dann

```bash
ERP_KANAL_SHOPIFY_TOKEN=...           # Zugangstoken bzw. Refresh-Token
ERP_KANAL_SHOPIFY_CLIENT_SECRET=...   # nur Amazon/eBay
ERP_KANAL_SHOPIFY_WEBHOOK_SECRET=...  # nur Shopify-Webhook
```

Gesetzte Variablen haben Vorrang vor gespeicherten Werten. Nach Änderungen an der `.env`
`sudo systemctl restart erp erp-worker` (bzw. `docker compose … up -d`). In Oberfläche, API und Änderungsprotokoll
werden Geheimnisse nur maskiert angezeigt. Nach dem Speichern **Verbindung testen** in der Kanalmaske ausführen.

### Einrichtung je Kanal

- **Shopify:** Im Shopify-Admin unter *Einstellungen → Apps und Vertriebskanäle → Apps entwickeln* eine eigene App
  anlegen, Admin-API-Berechtigungen `read_orders`, `read_products`, `read_inventory`, `write_inventory`,
  `read_locations`, `read_merchant_managed_fulfillment_orders` und `write_merchant_managed_fulfillment_orders`
  vergeben (bei Bestellungen älter als 60 Tage zusätzlich `read_all_orders`), App installieren. Im Kanal eintragen:
  Shop-Adresse `https://<shop>.myshopify.com`, Location-ID des Lagerstandorts (*Einstellungen → Standorte*),
  API-Version (leer = 2024-10). Admin-API-Access-Token → `<PRÄFIX>_TOKEN`, App-Secret (Signaturschlüssel) →
  `<PRÄFIX>_WEBHOOK_SECRET`.
  Optionaler Webhook: unter *Einstellungen → Benachrichtigungen → Webhooks* für `orders/create` und
  `orders/updated` (Format JSON) die Adresse `https://<erp-server>/marktplaetze/webhook/shopify/<kanal-id>/`
  eintragen (wird in der Kanalmaske angezeigt).
- **Amazon (SP-API):** Im Seller Central als Entwickler registrieren (*Apps & Services → Apps entwickeln*), private
  App mit den Rollen *Bestandsverwaltung und Produktlisten*, *Bestellungen/Inventory and Order Tracking* und
  *Direct-to-Consumer Shipping* (Versandbestätigung) anlegen, per Self-Authorization einen Refresh-Token erzeugen.
  Im Kanal eintragen: Verkäufer-ID (Merchant Token), LWA-Client-ID, Marktplatz-ID (Deutschland
  `A1PA6795UKMFR9`), Basis-URL leer (EU-Endpunkt `sellingpartnerapi-eu.amazon.com`). Refresh-Token →
  `<PRÄFIX>_TOKEN`, LWA-Client-Secret → `<PRÄFIX>_CLIENT_SECRET`. Ohne PII-Rolle liefert Amazon Käuferadressen
  ggf. unvollständig.
- **eBay:** Im eBay Developers Program einen Produktiv-Schlüsselsatz anlegen (App-ID = Client-ID, Cert-ID = Client-
  Secret) und über den *User Token*-Ablauf (OAuth) einen Refresh-Token mit den Scopes `sell.fulfillment` und
  `sell.inventory` erzeugen (gültig 18 Monate, danach erneuern). Im Kanal eintragen: App-ID, Marktplatz
  `EBAY_DE`, Basis-URL leer. Refresh-Token → `<PRÄFIX>_TOKEN`, Cert-ID → `<PRÄFIX>_CLIENT_SECRET`. Bestand kann nur
  für Angebote gemeldet werden, die über die eBay-Inventory-API angelegt sind.
- **Generisch REST:** Basis-URL der eigenen Schnittstelle und API-Schlüssel (`<PRÄFIX>_TOKEN`, gesendet als
  `Authorization: Bearer …`); Endpunkte und Datenformat siehe Hilfeseite „Shops & Marktplätze“.

Je Kanal außerdem Lager, Versandartikel (für Versandkosten), ggf. Sammelkunde und die Abrufintervalle prüfen und
unter **Zuordnungen** die SKUs pflegen (gleiche Artikelnummer wird automatisch zugeordnet).

### Hinweise

- Für den Shopify-Webhook muss Caddy (bzw. ein vorgeschalteter Reverse-Proxy) den Pfad `/marktplaetze/webhook/` öffentlich per
  HTTPS erreichbar machen; ohne Webhook genügt der regelmäßige Abruf, dann ist kein eingehender Zugriff nötig.
- Berechtigungen: Modul **shopapi** („Shops & Marktplätze“); das Standardprofil Vertrieb darf lesen, anlegen und
  ändern, Löschen nur Administratoren. Keine Profiländerungen nötig.
- Die Anbindung wurde nur mit nachgebildeten (gemockten) API-Antworten getestet. Vor dem Produktivbetrieb je Kanal
  zunächst mit „Bestellungen seit“ in der jüngsten Vergangenheit und wenigen Artikeln einen Probelauf machen und das
  **Protokoll** sowie die **Klärfälle** kontrollieren.


## 21. Mobile Nutzung und PWA (Feature 15)

Keine neuen Pakete, keine Migrationen, keine neuen Umgebungsvariablen. Neu sind statische Dateien (CSS, JavaScript,
Icons), deshalb ist `collectstatic` nötig.

**Nativ:**

```bash
cd /opt/erp/app && sudo -u erp git pull
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py collectstatic --noinput
sudo systemctl restart erp erp-worker
```

**Docker:**

```bash
git pull
docker compose -f deploy/docker-compose.prod.yml up -d --build   # collectstatic läuft beim Start
docker compose -f deploy/docker-compose.prod.yml restart caddy  # neue Caddy-Konfiguration übernehmen
```

### Caddy anpassen (Kamera-Scan)

Die Caddy-Vorlagen setzen jetzt `Permissions-Policy "camera=(self), microphone=(), geolocation=()"` (vorher
`camera=()`, das hätte den Kamera-Scan gesperrt). Docker liest `deploy/caddy/Caddyfile` direkt (Neustart oben genügt).
Bei der nativen Installation wurde `/etc/caddy/Caddyfile` aus `deploy/caddy/Caddyfile.nativ` erzeugt; dort die Zeile
`Permissions-Policy` von Hand entsprechend ändern (oder die Vorlage erneut mit Domain, E-Mail und Static-Pfad
einsetzen) und dann

```bash
sudo caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile
sudo systemctl reload caddy
```

Bei einem eigenen Reverse-Proxy (`--ohne-caddy`) muss dieser die Kamera für die eigene Seite erlauben (oder keinen
`Permissions-Policy`-Header setzen).

### Hinweise

- **HTTPS ist Voraussetzung** für Kamera-Scan und PWA-Installation („Zum Startbildschirm hinzufügen“); über reines
  HTTP erscheinen weder Kamera-Knopf noch Service Worker. Handscanner (Tastatur-Emulation) funktionieren immer.
- Kamera-Scan nutzt die im Browser eingebaute BarcodeDetector-API (Chrome/Edge unter Android). iOS Safari und
  Firefox unterstützen sie nicht – dort Handscanner oder manuelle Eingabe.
- `/sw.js`, `/manifest.webmanifest` und `/offline/` liefert die Anwendung selbst aus; sie dürfen nicht durch eigene
  Proxy-Regeln umgeleitet oder lange zwischengespeichert werden (die App sendet für `/sw.js` `Cache-Control:
  no-cache`). Nach Updates aktualisiert sich der Service Worker selbst; bei Darstellungsproblemen auf einem Gerät
  die Website-Daten im Browser löschen.
- Der Service Worker speichert nur statische Dateien. Seiten, API-Antworten und Formulare werden nie zwischengespeichert,
  Offline-Erfassung gibt es nicht (GoBD).
- Bootstrap und Bootstrap-Icons kommen weiterhin vom CDN; die mobilen Geräte brauchen daher Internetzugang zum CDN
  (wie die Arbeitsplätze).
- Rechte: keine Profiländerungen nötig. Die Freigaben-Übersicht (`/freigaben/`) zeigt nur Bereiche mit Recht
  „freigeben“, die Leiste den Eintrag „Terminal“ nur mit Leserecht BDE.

## 22. Chargen- und Seriennummernverfolgung (Feature 7)

Keine neuen Pakete und keine neuen Einstellungen. Das Update bringt zwei Migrationen:

- `stammdaten 0006`: Artikelfelder `seriennummernpflicht`, `mhd_pflicht`, `mindestrestlaufzeit_tage` (Standard
  „nein“ bzw. 0 – bestehende Artikel verhalten sich unverändert).
- `lager 0003`: Chargenfelder `art`, `gesperrt`, `sperrgrund`, `gesperrt_am`, `gesperrt_von`, Tabelle
  `lager_chargenprotokoll` und der PL/pgSQL-Trigger `lager_chargenprotokoll_unveraenderlich` (verbietet UPDATE/DELETE
  auf dem Protokoll). Vorhandene Chargen bleiben ungesperrte Chargen (Art `CHARGE`); Bestände, Bewegungen und Belege
  werden nicht verändert.

```bash
# Native Installation
cd /opt/erp/app && sudo -u erp git pull
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py migrate
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py collectstatic --noinput
sudo systemctl restart erp erp-worker

# Docker Compose (migrate und collectstatic laufen beim Start des Containers)
git pull
docker compose -f deploy/docker-compose.prod.yml up -d --build
```

Alternativ erledigt `deploy/scripts/update.sh` (Abschnitt 7) Sicherung, Migration und Neustart in einem Schritt.
Vorher wie bei jedem Update eine Datensicherung anlegen (Abschnitt 6).

### Hinweise

- **Rechte:** Sperren und Entsperren erfordern das Recht „freigeben“ im Modul Lager (im Standardprofil „Lagerist“
  enthalten); Rückverfolgung und Rückrufliste brauchen nur Leserecht Lager. Links auf Wareneingänge,
  Fertigungsaufträge und Lieferscheine erscheinen nur mit Leserecht auf das jeweilige Modul. Keine Profiländerungen
  nötig.
- **Nach dem Update einrichten:** Im Artikelstamm bei den betroffenen Artikeln Seriennummern- bzw. MHD-Pflicht und
  ggf. die Mindestrestlaufzeit setzen. Bereits vorhandene Chargen solcher Artikel bleiben Chargen (keine
  automatische Umdeutung in Seriennummern).
- **PDF der Rückrufliste** nutzt WeasyPrint wie die übrigen Belege (keine zusätzlichen Pakete).
- **API:** `/api/v1/chargen/` hat neue Felder und die Aktionen `sperren`, `entsperren` (POST, Body `{"grund": …}`),
  `rueckverfolgung` und `rueckruf` (`?als=csv`). Die Sperrfelder sind per PUT/PATCH nicht änderbar – bestehende
  Integrationen, die Chargen anlegen oder ändern, laufen unverändert weiter.
- **Hintergrund:** Gesperrte Chargen werden bei Auslieferung und Materialentnahme nicht mehr automatisch gezogen;
  LVS-Rückmeldungen mit einer gesperrten Charge schlagen beim Warenausgang mit einer deutschen Fehlermeldung fehl.


## 23. Kapazitäts- & Ressourcenplanung (Feature 8)

Keine neuen Pakete. Das Update bringt zwei Migrationen:

- `stammdaten 0007`: Tabelle `stammdaten_schichtmodell` mit einem Standardmodell (Mo–Fr, Stunden je Tag aus
  `ERP_KAPAZITAET_STUNDEN_TAG`, Standard 8 h ab 06:00) sowie die Arbeitsplatzfelder `anzahl` (Standard 1),
  `effizienz` (Standard 100 %), `kapazitaet_begrenzt` (Standard „ja“) und `schichtmodell`; neue Arbeitsplatzart
  `PERSONAL` (Personalgruppe).
- `produktion 0002`: Planfelder an Fertigungsaufträgen und Arbeitsgängen (Plan-Beginn/-Ende, fixiert) sowie die
  Tabellen Betriebskalender, Ausfallzeit, Belegung und Umplanung (Protokoll).

Bestehende Arbeitsplätze, Fertigungsaufträge, Arbeitsgänge, Stempelzeiten, Akkord- und Buchungsdaten bleiben
unverändert; Planfelder sind anfangs leer, bis ein Auftrag terminiert wird.

Neue optionale Einstellungen (in `deploy/.env.example` dokumentiert, `ERP_FEIERTAGE_LAND` auch in `.env.example`):

| Variable | Standard | Bedeutung |
|---|---|---|
| `ERP_FEIERTAGE_LAND` | `BY` | Bundesland für die Feiertagsvorlage des Betriebskalenders |
| `ERP_KAPAZITAET_HORIZONT_TAGE` | `730` | Maximaler Planungshorizont der Terminierung in Tagen |
| `ERP_KAPAZITAET_JOB_AB` | `30` | Ab dieser Anzahl offener Aufträge läuft die Neuplanung als Hintergrund-Job |

```bash
# Native Installation
cd /opt/erp/app && sudo -u erp git pull
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py migrate
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py collectstatic --noinput
sudo systemctl restart erp erp-worker

# Feiertage in den Betriebskalender übernehmen (alternativ Knopf im Betriebskalender)
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py erp_feiertage --jahr 2026 --jahr 2027 --land BY

# Docker Compose (migrate und collectstatic laufen beim Start des Containers)
git pull
docker compose -f deploy/docker-compose.prod.yml up -d --build
```

`erp_grunddaten` legt die Feiertage für das laufende und das nächste Jahr automatisch an, sofern für das Jahr noch
keine Kalendereinträge existieren. Alternativ erledigt `deploy/scripts/update.sh` (Abschnitt 7) Sicherung, Migration
und Neustart in einem Schritt. Vorher wie bei jedem Update eine Datensicherung anlegen (Abschnitt 6).

### Hinweise

- **Rechte:** Alles läuft über das vorhandene Modul Produktion. Kapazitätsübersicht, Plantafel und Plan/Ist brauchen
  Leserecht; Terminieren, Umplanen sowie Pflege von Schichtmodellen, Betriebskalender und Ausfallzeiten erfordern
  „ändern“. Keine Profiländerungen nötig; das Widget „Kapazitätsauslastung“ ist im Profil Fertigungsleitung
  vorgesehen.
- **Worker:** Die Neuplanung ab 30 offenen Aufträgen (bzw. mit Option „im Hintergrund“) läuft über die Job-Queue
  (`produktion.neuplanung`) – der Dienst `erp-worker` muss laufen.
- **Nach dem Update einrichten:** Schichtmodelle anlegen bzw. anpassen, Arbeitsplätzen Schichtmodell, Anzahl und
  Effizienz zuordnen und die Feiertage prüfen (regionale Feiertage wie Mariä Himmelfahrt oder Friedensfest Augsburg
  ggf. manuell ergänzen bzw. entfernen).
- **API:** Neue Endpunkte `/api/v1/arbeitsgaenge/` (inkl. `umplanen`, `umplanungen`),
  `/api/v1/kapazitaet/schichtmodelle/`, `/api/v1/kapazitaet/kalender/`, `/api/v1/kapazitaet/ausfallzeiten/`,
  `/api/v1/kapazitaet/auslastung/` sowie die Auftragsaktionen `terminieren`, `plan-ist` und `neuplanung`. Die
  Planfelder sind in den bestehenden Serializern nur lesbar – vorhandene Integrationen laufen unverändert weiter.
- **Berichte:** Der Produktions-Auslastungsbericht zeigt jetzt Plan gegen Ist; Titel und Spalten wurden erweitert.

## 24. Forecasting & Bestellvorschläge (Feature 12)

Keine neuen Pakete. Das Update bringt eine Migration:

- `einkauf 0005_forecasting`: neue Tabellen `einkauf_prognoseeinstellung`, `einkauf_prognoselauf`,
  `einkauf_prognose`, `einkauf_bestellvorschlag` und `einkauf_bestellvorschlagprotokoll`.

Bestehende Artikel, Lagerdaten, Bestellungen, Aufträge und Fertigungsaufträge bleiben unverändert. Prognosen und
Vorschläge entstehen erst mit dem ersten Prognoselauf. Der bisherige einfache Bestellvorschlag aus dem Meldebestand
(Einkauf → Bestellvorschlag) bleibt erhalten.

Neue optionale Einstellungen (in `deploy/.env.example` dokumentiert, `ERP_FORECAST_REICHWEITE_TAGE` auch in
`.env.example`):

| Variable | Standard | Bedeutung |
|---|---|---|
| `ERP_FORECAST_HISTORIE_MONATE` | `24` | Ausgewertete Verbrauchshistorie in Monaten |
| `ERP_FORECAST_HORIZONT_MONATE` | `6` | Prognosehorizont in Monaten (Anzeige/Diagramm) |
| `ERP_FORECAST_REICHWEITE_TAGE` | `30` | Reichweite über die Wiederbeschaffungszeit hinaus, die ein Vorschlag abdecken soll |
| `ERP_FORECAST_VERWERFEN_TAGE` | `7` | So lange wird ein verworfener Artikel nicht erneut vorgeschlagen |
| `ERP_FORECAST_JOB_AB` | `200` | Ab dieser Artikelanzahl läuft ein Prognoselauf aus Oberfläche/API im Hintergrund |

```bash
# Native Installation
cd /opt/erp/app && sudo -u erp git pull
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py migrate
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py collectstatic --noinput
sudo systemctl restart erp erp-worker

# Zeitplan „Prognoselauf & Bestellvorschläge“ anlegen (inaktiv) und ersten Lauf ausführen
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py erp_grunddaten
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py erp_forecast
# bei vielen Artikeln stattdessen im Hintergrund über die Job-Queue:
# sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py erp_forecast --hintergrund

# Docker Compose (migrate und collectstatic laufen beim Start des Containers)
git pull
docker compose -f deploy/docker-compose.prod.yml up -d --build
docker compose -f deploy/docker-compose.prod.yml exec app python manage.py erp_grunddaten
docker compose -f deploy/docker-compose.prod.yml exec app python manage.py erp_forecast
```

Alternativ erledigt `deploy/scripts/update.sh` (Abschnitt 7) Sicherung, Migration und Neustart in einem Schritt.
Vorher wie bei jedem Update eine Datensicherung anlegen (Abschnitt 6).

### Hinweise

- **Täglicher Lauf:** Der Zeitplan „Prognoselauf & Bestellvorschläge“ (Typ `einkauf.prognoselauf`, alle 1440 min)
  wird **inaktiv** angelegt. Unter *Hintergrundaufträge → Zeitpläne* aktivieren, sobald Lagerdaten (Melde- und
  Sicherheitsbestand, Wiederbeschaffungszeit, Losgröße, bevorzugter Lieferant) gepflegt sind. Der Dienst
  `erp-worker` muss laufen.
- **Rechte:** Alles läuft über das vorhandene Modul Einkauf: Lesen = Vorschläge und Prognosen sehen; „anlegen“ =
  Prognoselauf starten und Vorschläge in Bestellentwürfe übernehmen; „ändern“ = Vorschläge ändern/verwerfen und
  Prognoseeinstellung je Artikel. Keine Profiländerungen nötig.
- **Dashboard:** Das Widget „Bestellvorschläge“ ist Standard im Profil Sachbearbeiter Einkauf. Bereits gespeicherte
  persönliche Layouts bleiben unverändert; Benutzer können das Widget selbst hinzufügen oder ihr Layout zurücksetzen.
- **GoBD:** Die Übernahme erzeugt Bestellentwürfe **ohne Nummer**; die Bestellnummer vergibt wie bisher erst die
  Freigabe. Änderungen, Verwerfen und Übernahmen stehen im unveränderlichen Vorschlagsprotokoll und im Audit-Log.
- **Datenqualität:** Die Prognose nutzt Lagerabgänge aus Lieferscheinen und Produktion. Ohne Historie (neue
  Artikel, frische Installation) entstehen Vorschläge nur aus Melde- und Sicherheitsbestand sowie offenen
  Reservierungen und Fertigungsbedarfen.
- **API:** Neue Endpunkte `/api/v1/einkauf/bestellvorschlaege/` (inkl. `uebernehmen`, `verwerfen`, `PATCH`),
  `/api/v1/einkauf/prognosen/` und `/api/v1/einkauf/prognoselaeufe/`. Bestehende Endpunkte bleiben unverändert.

## 25. Lieferantenqualität & Abweichungsmanagement (Feature 9)

Keine neuen Pakete. Das Update bringt ein neues Modul mit zwei Migrationen:

- `qualitaet 0001_initial`: neue Tabellen `qualitaet_lieferantenstatus`, `qualitaet_abweichung`,
  `qualitaet_lieferantenbewertung` und `qualitaet_qualitaetsprotokoll`.
- `qualitaet 0002_gobd_trigger`: Datenbank-Trigger `qualitaet_bewertung_unveraenderlich` und
  `qualitaet_protokoll_unveraenderlich` (festgeschriebene Bewertungen und Protokoll sind unveränderlich).

Bestehende Lieferanten, Bestellungen und Wareneingänge bleiben unverändert. Ohne Eintrag gilt jeder Lieferant als
**freigegeben**; die Scorecard wertet die bereits gebuchten Wareneingänge sofort aus (live, ohne Datenübernahme).

Neue optionale Einstellungen (in `deploy/.env.example` dokumentiert):

| Variable | Standard | Bedeutung |
|---|---|---|
| `ERP_LQ_GEWICHTE` | `30,20,40,10` | Gewichte Termin, Menge, Qualität, Preis (werden normiert) |
| `ERP_LQ_TERMIN_FRUEH_TAGE` | `5` | so viele Tage vor dem Solltermin gilt eine Lieferung noch als termingerecht |
| `ERP_LQ_TERMIN_SPAET_TAGE` | `2` | so viele Tage nach dem Solltermin gilt eine Lieferung noch als termingerecht |
| `ERP_LQ_MENGE_TOLERANZ_PROZENT` | `5` | zulässige Mengenabweichung gegenüber der offenen Bestellmenge |
| `ERP_LQ_KLASSE_A` / `ERP_LQ_KLASSE_B` | `90` / `75` | Klassengrenzen in Punkten (darunter C) |
| `ERP_LQ_ANTWORTFRIST_TAGE` | `14` | Antwortfrist des Lieferanten ab Meldung |
| `ERP_LQ_AUTO_ABWEICHUNG` | `1` | QS-Sperre im Wareneingang legt automatisch eine Abweichung an |
| `ERP_LQ_C_VERSCHAERFT` | `1` | Klasse C beim Festschreiben → bedingt freigegeben + verschärfte Eingangsprüfung |

```bash
# Native Installation
cd /opt/erp/app && sudo -u erp git pull
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py migrate
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py collectstatic --noinput
sudo systemctl restart erp erp-worker

# Nummernkreis „QS_ABWEICHUNG“ (QA-) anlegen und Modulrechte in den Standardprofilen ergänzen
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py erp_grunddaten
# optional: Rollen-Standard-Dashboards neu setzen (überschreibt angepasste Rollen-Standards, nicht persönliche Layouts)
# sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py erp_dashboard_standards --zuruecksetzen
# Prüfung: Pflicht-Trigger inkl. der zwei neuen Qualitäts-Trigger vorhanden?
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py erp_pruefen

# Docker Compose (migrate und collectstatic laufen beim Start des Containers)
git pull
docker compose -f deploy/docker-compose.prod.yml up -d --build
docker compose -f deploy/docker-compose.prod.yml exec app python manage.py erp_grunddaten
docker compose -f deploy/docker-compose.prod.yml exec app python manage.py erp_pruefen
```

Alternativ erledigt `deploy/scripts/update.sh` (Abschnitt 7) Sicherung, Migration und Neustart in einem Schritt.
Vorher wie bei jedem Update eine Datensicherung anlegen (Abschnitt 6).

### Hinweise

- **Rechte:** Neues Modul `qualitaet`. `erp_grunddaten` ergänzt die Standardprofile (Sachbearbeiter Einkauf: alle
  Rechte; Leitung: lesen + freigeben; Lagerist: lesen + anlegen; Fertigungsleitung und Buchhaltung: lesen).
  Eigene Gruppen erhalten keine Rechte automatisch – bei Bedarf unter *Verwaltung → Benutzergruppen* vergeben.
- **Dashboard:** Das Widget „Lieferantenqualität“ ist Standard bei Leitung, Sachbearbeiter Einkauf und Lagerist.
  Bereits vorhandene Rollen-Standards und persönliche Layouts bleiben unverändert; das Widget kann jeder Benutzer
  selbst hinzufügen, oder die Administration setzt die Rollen-Standards mit
  `erp_dashboard_standards --zuruecksetzen` neu (eigene Anpassungen der Rollen-Standards gehen dabei verloren).
- **Bestellsperre:** Ein auf *gesperrt* gesetzter Lieferant blockiert die Freigabe neuer **Bestellungen**;
  Anfragen bleiben möglich, bereits freigegebene Bestellungen und Wareneingänge sind nicht betroffen.
- **Verschärfte Prüfung:** Wareneingänge solcher Lieferanten landen vollständig im QS-Sperrbestand und müssen im
  Wareneingang geprüft werden – das Lager darauf hinweisen.
- **Automatik abschalten:** Wer keine automatische Abweichung bei QS-Sperre bzw. keine automatische Verschärfung
  bei Klasse C möchte, setzt `ERP_LQ_AUTO_ABWEICHUNG=0` bzw. `ERP_LQ_C_VERSCHAERFT=0` und startet `erp` neu.
- **GoBD:** Festgeschriebene Bewertungen und das Qualitätsprotokoll sind per Trigger gegen UPDATE/DELETE geschützt;
  Abweichungen werden nie gelöscht, sondern storniert. `erp_pruefen` meldet fehlende Trigger.
- **API:** Neue Endpunkte unter `/api/v1/qualitaet/` (`abweichungen`, `lieferantenkennzahlen`,
  `lieferantenbewertungen`, `lieferantenstatus`). Bestehende Endpunkte bleiben unverändert.

## 26. Anlagen & Investitionsplanung (P3 / Feature 2)

Keine neuen Pakete. Das Update bringt ein neues Modul mit zwei Migrationen:

- `anlagen 0001_initial`: neue Tabellen `anlagen_anlagenklasse`, `anlagen_investition`, `anlagen_anlage`,
  `anlagen_afalauf`, `anlagen_afaposition` und `anlagen_anlagenprotokoll`.
- `anlagen 0002_gobd_trigger`: Datenbank-Trigger `anlagen_position_unveraenderlich`,
  `anlagen_protokoll_unveraenderlich` (UPDATE/DELETE verboten) und `anlagen_afalauf_gobd` (gebuchte AfA-Läufe nur
  stornierbar, nie änderbar oder löschbar).

Bestehende Daten bleiben unverändert. `erp_grunddaten` ergänzt neue Konten (SKR03: 0485, 2310, 4822, 4840, 4862;
SKR04: 0675, 6200, 6230, 6264, 6895), die Nummernkreise `ANLAGE` (`ANL-000001`, ohne Jahr) und `INVESTITION`
(`IP-JJJJ-0001`), acht Standard-Anlagenklassen passend zum Kontenrahmen des Mandanten sowie die Modulrechte.

Neue optionale Einstellungen (in `deploy/.env.example` dokumentiert):

| Variable | Standard | Bedeutung |
|---|---|---|
| `ERP_ANLAGEN_GWG_GRENZE` | `800` | bis zu diesem Nettobetrag wird automatisch als GWG sofort abgeschrieben (§ 6 Abs. 2 EStG) |
| `ERP_ANLAGEN_SAMMELPOSTEN_UNTERGRENZE` / `_OBERGRENZE` | `250` / `1000` | Grenzen des Sammelpostens (§ 6 Abs. 2a EStG) |
| `ERP_ANLAGEN_ERINNERUNGSWERT` | `0` | Restbuchwert am Ende der Nutzungsdauer (z. B. `1` für 1 € Erinnerungswert) |
| `ERP_ANLAGEN_DEGRESSIV_FREI` | `0` | `1` = degressive AfA auch außerhalb der steuerlichen Zeitfenster bzw. über dem Höchstsatz |
| `ERP_ANLAGEN_VIER_AUGEN` | `1` | Investitionen dürfen nicht vom Ersteller selbst genehmigt werden |

```bash
# Native Installation
cd /opt/erp/app && sudo -u erp git pull
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py migrate
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py collectstatic --noinput
sudo systemctl restart erp erp-worker

# Konten, Nummernkreise ANLAGE/INVESTITION, Standard-Anlagenklassen und Modulrechte anlegen
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py erp_grunddaten
# optional: Rollen-Standard-Dashboards neu setzen (überschreibt angepasste Rollen-Standards, nicht persönliche Layouts)
# sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py erp_dashboard_standards --zuruecksetzen
# Prüfung: Pflicht-Trigger inkl. der drei neuen Anlagen-Trigger vorhanden?
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py erp_pruefen

# Docker Compose (migrate und collectstatic laufen beim Start des Containers)
git pull
docker compose -f deploy/docker-compose.prod.yml up -d --build
docker compose -f deploy/docker-compose.prod.yml exec app python manage.py erp_grunddaten
docker compose -f deploy/docker-compose.prod.yml exec app python manage.py erp_pruefen
```

Alternativ erledigt `deploy/scripts/update.sh` (Abschnitt 7) Sicherung, Migration und Neustart in einem Schritt.
Vorher wie bei jedem Update eine Datensicherung anlegen (Abschnitt 6).

### Hinweise

- **Rechte:** Neues Modul `anlagen`. `erp_grunddaten` ergänzt die Standardprofile (Buchhaltung: alle Rechte;
  Leitung: lesen + freigeben). Eigene Gruppen erhalten keine Rechte automatisch – bei Bedarf unter
  *Verwaltung → Benutzergruppen* vergeben.
- **Anlagenklassen prüfen:** Vor der ersten Aktivierung unter *Anlagen & Investitionen → Anlagenklassen* Konten und
  Nutzungsdauern mit dem Steuerberater abstimmen. Bereits vorhandene Klassen werden von `erp_grunddaten` nicht
  überschrieben.
- **Kontierung der Eingangsrechnung:** Die Aktivierung einer Anlage bucht keine Anschaffungskosten. Die
  Eingangsrechnung muss auf das **Bestandskonto** der Anlagenklasse (z. B. SKR03 0210 Maschinen, 0480 GWG) gebucht
  werden, sonst stimmen Fibu und Anlagenspiegel nicht überein. Danach in der Eingangsrechnung „Als Anlage
  aktivieren“ wählen.
- **Altbestand übernehmen:** Anlagen aus einem Vorsystem mit Anschaffungsdatum, Anschaffungskosten,
  „AfA außerhalb gebucht bis“ und „übernommene kumulierte AfA“ erfassen (Erweiterte Optionen). Die AK und die
  kumulierte AfA müssen bereits per Eröffnungsbuchung in der Fibu stehen; der AfA-Lauf bucht nur die Monate danach.
- **AfA-Lauf:** Monatlich unter *Anlagen & Investitionen → AfA-Lauf* (Recht Freigeben). Voraussetzung ist ein
  angelegtes Geschäftsjahr mit offener Periode; nicht gebuchte Vormonate werden nachgeholt. Vor dem Monats- bzw.
  Jahresabschluss (Periodenabschluss) laufen lassen.
- **Dashboard:** Das Widget „Anlagen & Investitionen“ ist Standard bei Leitung und Buchhaltung. Vorhandene
  Rollen-Standards und persönliche Layouts bleiben unverändert (siehe Abschnitt 25).
- **GoBD:** AfA-Positionen und Anlagenprotokoll sind per Trigger unveränderlich, gebuchte AfA-Läufe nur stornierbar
  (jeweils der letzte Lauf). Anlagen werden nie gelöscht, sondern über einen Abgang ausgebucht. `erp_pruefen`
  meldet fehlende Trigger.
- **API:** Neue Endpunkte unter `/api/v1/anlagen/` (`anlagen`, `klassen`, `afa-laeufe`, `investitionen`).
  Bestehende Endpunkte bleiben unverändert.

## 27. Projektplanung (P3 / Feature 3)

Keine neuen Pakete. Das Update bringt ein neues Modul mit zwei Migrationen:

- `projekte 0001_initial`: neue Tabellen `projekte_projekt`, `projekte_projektphase`, `projekte_meilenstein`,
  `projekte_projektzuordnung`, `projekte_projektbuchung` und `projekte_projektprotokoll`.
- `projekte 0002_gobd_trigger`: Datenbank-Trigger `projekte_buchung_unveraenderlich` und
  `projekte_protokoll_unveraenderlich` (UPDATE/DELETE verboten, Funktion `projekte_unveraenderlich()`).

Bestehende Daten bleiben unverändert. `erp_grunddaten` ergänzt den Nummernkreis `PROJEKT` (`PRJ-JJJJ-0001`) sowie
die Modulrechte in den Standardprofilen.

Neue optionale Einstellungen (in `deploy/.env.example` dokumentiert):

| Variable | Standard | Bedeutung |
|---|---|---|
| `ERP_PROJEKTE_BUDGET_WARNUNG_PROZENT` | `90` | ab diesem Verbrauch (Ist + Obligo in % des Budgets) wird die Budgetampel gelb, ab 100 % rot |
| `ERP_PROJEKTE_STUNDENSATZ` | `65` | Standard-Stundensatz (€) für manuell gebuchte Projektstunden, wenn am Projekt keiner hinterlegt ist |

```bash
# Native Installation
cd /opt/erp/app && sudo -u erp git pull
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py migrate
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py collectstatic --noinput
sudo systemctl restart erp erp-worker

# Nummernkreis PROJEKT und Modulrechte anlegen
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py erp_grunddaten
# optional: Rollen-Standard-Dashboards neu setzen (überschreibt angepasste Rollen-Standards, nicht persönliche Layouts)
# sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py erp_dashboard_standards --zuruecksetzen
# Prüfung: Pflicht-Trigger inkl. der zwei neuen Projekt-Trigger vorhanden?
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py erp_pruefen

# Docker Compose (migrate und collectstatic laufen beim Start des Containers)
git pull
docker compose -f deploy/docker-compose.prod.yml up -d --build
docker compose -f deploy/docker-compose.prod.yml exec app python manage.py erp_grunddaten
docker compose -f deploy/docker-compose.prod.yml exec app python manage.py erp_pruefen
```

Alternativ erledigt `deploy/scripts/update.sh` (Abschnitt 7) Sicherung, Migration und Neustart in einem Schritt.
Vorher wie bei jedem Update eine Datensicherung anlegen (Abschnitt 6).

### Hinweise

- **Rechte:** Neues Modul `projekte`. `erp_grunddaten` ergänzt die Standardprofile (Leitung: alle Rechte;
  Vertrieb: lesen, anlegen, ändern; Einkauf und Buchhaltung: lesen). Eigene Gruppen erhalten keine Rechte
  automatisch – bei Bedarf unter *Verwaltung → Benutzergruppen* vergeben. Abschließen, Abbrechen, Wiederaufnehmen
  und Budgetänderungen nach dem Start erfordern das Recht **Freigeben**, Stornos und das Lösen von Zuordnungen
  das Recht **Löschen**.
- **Kostenquellen:** Ist-Kosten entstehen aus zugeordneten Bestellungen (über deren Eingangsrechnungen; Rest =
  Obligo), direkt zugeordneten Eingangsrechnungen, Fertigungsaufträgen (zugeordnet oder über den Kundenauftrag des
  Projekts) und Projektbuchungen. Ein Beleg kann nur einem Projekt zugeordnet werden.
- **Dashboard:** Das Widget „Projekte“ ist Standard bei Leitung und Vertrieb. Vorhandene Rollen-Standards und
  persönliche Layouts bleiben unverändert (siehe Abschnitt 25).
- **GoBD:** Projektbuchungen und Projektprotokoll sind per Trigger unveränderlich (Korrektur per Storno). Projekte
  werden nie gelöscht. `erp_pruefen` meldet fehlende Trigger.
- **API:** Neue Endpunkte unter `/api/v1/projekte/` (`projekte`, `phasen`, `meilensteine`, `zuordnungen`,
  `buchungen`). Bestehende Endpunkte bleiben unverändert.

## 28. Workflows / Freigabeketten (P3 / Feature 10)

Keine neuen Pakete. Das Update bringt ein neues Modul mit zwei Migrationen:

- `workflows 0001_initial`: neue Tabellen `workflows_workflowdefinition`, `workflows_definitionsschritt`,
  `workflows_vertretung`, `workflows_workflowinstanz`, `workflows_instanzschritt` und `workflows_workflowprotokoll`.
- `workflows 0002_gobd_trigger`: Datenbank-Trigger `workflows_protokoll_unveraenderlich` (UPDATE/DELETE im
  Protokoll verboten).

Bestehende Daten und Abläufe bleiben unverändert: Solange keine aktive Freigabekette angelegt ist, arbeiten
Einkauf, Fibu, DMS und Anlagen wie bisher. `erp_grunddaten` ergänzt den Nummernkreis `WORKFLOW` (`WF-JJJJ-0001`),
die Modulrechte in den Standardprofilen und den Zeitplan „Workflow-Fristen & Eskalation" (alle 15 Minuten).

Neue optionale Einstellungen (in `deploy/.env.example` dokumentiert):

| Variable | Standard | Bedeutung |
|---|---|---|
| `ERP_WORKFLOW_FRIST_STUNDEN` | `48` | Standardfrist je Freigabestufe in Kalenderstunden (danach Eskalation bzw. Erinnerung) |
| `ERP_WORKFLOW_MAIL` | `1` | E-Mail-Benachrichtigung über das Standard-Versandpostfach (`0` = nur Dashboard/Freigabeliste) |
| `ERP_BASIS_URL` | leer | Basisadresse für Links in E-Mails, z. B. `https://erp.example.de` (leer = relative Links) |

```bash
# Native Installation
cd /opt/erp/app && sudo -u erp git pull
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py migrate
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py collectstatic --noinput
sudo systemctl restart erp erp-worker

# Nummernkreis WORKFLOW, Modulrechte und Zeitplan anlegen
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py erp_grunddaten
# optional: Rollen-Standard-Dashboards neu setzen (überschreibt angepasste Rollen-Standards, nicht persönliche Layouts)
# sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py erp_dashboard_standards --zuruecksetzen
# Prüfung: Pflicht-Trigger inkl. des neuen Workflow-Triggers vorhanden?
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py erp_pruefen
# manuelle Fristprüfung (läuft sonst automatisch über den Worker)
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py erp_workflow_fristen

# Docker Compose (migrate und collectstatic laufen beim Start des Containers)
git pull
docker compose -f deploy/docker-compose.prod.yml up -d --build
docker compose -f deploy/docker-compose.prod.yml exec app python manage.py erp_grunddaten
docker compose -f deploy/docker-compose.prod.yml exec app python manage.py erp_pruefen
```

Alternativ erledigt `deploy/scripts/update.sh` (Abschnitt 7) Sicherung, Migration und Neustart in einem Schritt.
Vorher wie bei jedem Update eine Datensicherung anlegen (Abschnitt 6).

### Hinweise

- **Worker:** Eskalationen und Erinnerungen laufen über den Hintergrund-Worker (`erp-worker` bzw. Container
  `worker`). Den Zeitplan unter *Verwaltung → Hintergrundaufträge* prüfen und bei Bedarf anpassen.
- **Rechte:** Neues Modul `workflows`. `erp_grunddaten` ergänzt die Standardprofile (Leitung: alle Rechte;
  Einkauf, Vertrieb, Buchhaltung: lesen). Freigabeketten verwaltet, wer im Modul `workflows` die Rechte
  **Anlegen/Ändern/Löschen** hat; fremde Vertretungen erfordern **Ändern**, das Abbrechen fremder Vorgänge **Freigeben**. Genehmigen darf, wer in der jeweiligen Stufe zuständig ist.
- **Einrichtung:** Unter *Workflows → Freigabeketten* je Prozess eine Kette mit Stufen anlegen und aktivieren.
  Erst dann sind die betroffenen Vorgänge freigabepflichtig. Bereits freigegebene/gebuchte Belege sind nicht
  betroffen.
- **E-Mail:** Benachrichtigungen setzen ein aktives Standard-Versandpostfach (Abschnitt E-Mail) und eine
  E-Mail-Adresse am Benutzer voraus; sonst erscheinen Aufgaben nur im Dashboard-Widget und in der Freigabeliste.
- **Dashboard:** Das Widget „Meine Freigaben" ist Standard bei Leitung, Einkauf und Buchhaltung. Vorhandene
  Rollen-Standards und persönliche Layouts bleiben unverändert (siehe Abschnitt 25).
- **GoBD:** Das Workflow-Protokoll ist per Trigger unveränderlich; benutzte Ketten werden nie gelöscht, nur
  deaktiviert. `erp_pruefen` meldet einen fehlenden Trigger.
- **API:** Neue Endpunkte unter `/api/v1/workflows/` (`definitionen`, `vorgaenge`, `aufgaben`, `vertretungen`).
  Bestehende Endpunkte bleiben unverändert.

## 29. Betriebsrat & Zeiterfassungs-Compliance (P4 / Feature 11)

Keine neuen Pakete. Das Update bringt das neue Modul `zeiterfassung` und das reine Rechte-Modul `zeitdaten`
(ohne Tabellen) mit zwei Migrationen:

- `zeiterfassung 0001_initial`: neue Tabellen `zeiterfassung_betriebsvereinbarung`, `zeiterfassung_pruefungslauf`,
  `zeiterfassung_verstoss`, `zeiterfassung_zeitkorrektur`, `zeiterfassung_zugriff` und `zeiterfassung_loeschlauf`.
- `zeiterfassung 0002_gobd_trigger`: Datenbank-Trigger `zeiterfassung_korrektur_unveraenderlich`,
  `zeiterfassung_zugriff_unveraenderlich` (UPDATE verboten, DELETE nur im Löschlauf) und
  `zeiterfassung_loeschlauf_unveraenderlich` (UPDATE/DELETE verboten).

Bestehende Tabellen und Daten werden nicht verändert; Anwesenheiten und Stempelungen bleiben, wie sie sind.
**Solange keine Betriebsvereinbarung in Kraft ist, wird nichts gelöscht** – die Prüfung und die Protokolle laufen
trotzdem. `erp_grunddaten` ergänzt die Module, die Rechte in den Standardprofilen, das neue Profil „Betriebsrat" und
die Zeitpläne „ArbZG-Prüfung der Stempelzeiten" und „Löschfristen Zeitdaten" (je täglich).

Neue optionale Einstellungen (in `deploy/.env.example` dokumentiert):

| Variable | Standard | Bedeutung |
|---|---|---|
| `ERP_ZEIT_MINDESTGRUPPE` | `5` | Mindestgruppengröße der anonymisierten Auswertung, solange keine Betriebsvereinbarung in Kraft ist (mindestens 2) |
| `ERP_ZEIT_PRUEFUNG_TAGE` | `14` | Zeitraum (Tage rückwirkend) des täglichen ArbZG-Prüflaufs |
| `ERP_FEIERTAGE_LAND` | `BY` | (bestehend) Bundesland für gesetzliche Feiertage – jetzt auch für die Feiertagsprüfung |

```bash
# Native Installation
cd /opt/erp/app && sudo -u erp git pull
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py migrate
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py collectstatic --noinput
sudo systemctl restart erp erp-worker

# Module, Rechte, Profil „Betriebsrat" und Zeitpläne anlegen
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py erp_grunddaten
# optional: Rollen-Standard-Dashboards neu setzen (Widget „ArbZG-Befunde"; überschreibt angepasste Rollen-Standards)
# sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py erp_dashboard_standards --zuruecksetzen
# Prüfung: Pflicht-Trigger und Hash-Kette des Korrekturprotokolls
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py erp_pruefen
# erster Prüflauf für die letzten 14 Tage (läuft sonst täglich über den Worker)
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py erp_arbzg_pruefen
# Löschfristen nur anzeigen (ohne zu löschen)
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py erp_zeit_loeschfristen --trocken

# Docker Compose (migrate und collectstatic laufen beim Start des Containers)
git pull
docker compose -f deploy/docker-compose.prod.yml up -d --build
docker compose -f deploy/docker-compose.prod.yml exec app python manage.py erp_grunddaten
docker compose -f deploy/docker-compose.prod.yml exec app python manage.py erp_pruefen
```

Alternativ erledigt `deploy/scripts/update.sh` (Abschnitt 7) Sicherung, Migration und Neustart in einem Schritt.
Vorher wie bei jedem Update eine Datensicherung anlegen (Abschnitt 6).

### Hinweise

- **Mitbestimmung:** Technische Einrichtungen zur Verhaltens- und Leistungskontrolle sind nach § 87 Abs. 1 Nr. 6
  BetrVG mitbestimmungspflichtig. Vor dem produktiven Einsatz die Betriebsvereinbarung unter *Zeiterfassung &
  Compliance → Betriebsvereinbarungen* als Entwurf erfassen (Gültigkeit, Funktionen, Mindestgruppe, Fristen) und erst
  nach Unterzeichnung **in Kraft setzen** (Recht „freigeben"). Leistungsprofile bleiben ohne entsprechende
  Vereinbarung gesperrt.
- **Rechte:** Personenbezogene Auswertungen erfordern das Recht `zeitdaten` lesen (Standard: Administrator, Leitung,
  Fertigungsleitung). Bestehende eigene Gruppen erhalten es nicht automatisch. Betriebsratsmitgliedern die Gruppe
  „Betriebsrat" zuweisen. Jeder Benutzer, der am Mitarbeiterstamm im Feld „Benutzer" verknüpft ist, sieht
  seine eigenen Zeiten unter „Meine Arbeitszeiten".
- **Worker:** Prüflauf und Löschfristen laufen über den Hintergrund-Worker (`erp-worker` bzw. Container `worker`).
  Zeitpläne unter *Verwaltung → Hintergrundaufträge* prüfen.
- **Aufbewahrung:** § 16 Abs. 2 ArbZG verlangt mindestens 2 Jahre für Arbeitszeitnachweise, Lohnunterlagen 6 Jahre
  (§ 257 HGB, § 147 AO). Vor dem ersten echten Löschlauf die Vorschau (`--trocken` bzw. *Zeiterfassung & Compliance → Löschläufe → Vorschau*)
  kontrollieren; gelöschte Daten lassen sich nur aus einer Datensicherung wiederherstellen.
- **GoBD:** Korrektur-, Zugriffs- und Löschprotokoll sind per Trigger unveränderlich; `erp_pruefen` meldet fehlende
  Trigger und Brüche der Hash-Kette.
- **API:** Neue Endpunkte unter `/api/v1/zeiterfassung/` (`vereinbarungen`, `auswertung`, `pruefungslaeufe`,
  `befunde`, `korrekturen`, `zugriffe`, `meine-zeiten`). Bestehende Endpunkte bleiben unverändert.

## 30. Intercompany-Buchhaltung (P4 / Feature 13)

Keine neuen Pakete und keine neuen Einstellungen. Das Update bringt das neue Modul `intercompany` mit zwei
Migrationen:

- `intercompany 0001_initial`: neue Tabellen `intercompany_gesellschaft`, `intercompany_icverrechnung`,
  `intercompany_icabstimmung` und `intercompany_icprotokoll`.
- `intercompany 0002_gobd_trigger`: Datenbank-Trigger `intercompany_verrechnung_gobd` (gebuchte Verrechnungen nur
  noch stornierbar, nicht löschbar), `intercompany_abstimmung_gobd` (abgeschlossene Abstimmungen versiegelt) und
  `intercompany_protokoll_unveraenderlich` (UPDATE/DELETE verboten).

Bestehende Tabellen und Daten werden nicht verändert. Die IC-Konten (Sachkonten „Forderungen gegen bzw.
Verbindlichkeiten gegenüber verbundenen Unternehmen") legt PYRON erst beim Anlegen einer verbundenen Gesellschaft
an. `erp_grunddaten` ergänzt das Modul, die Rechte in den Standardprofilen (Buchhaltung alle, Leitung lesen +
freigeben) und die Nummernkreise `IC_VERRECHNUNG` („IC-JJJJ-nnnnn") und `IC_ABSTIMMUNG` („ICA-JJJJ-nnnn").

```bash
# Native Installation
cd /opt/erp/app && sudo -u erp git pull
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py migrate
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py collectstatic --noinput
sudo systemctl restart erp erp-worker

# Modul, Rechte und Nummernkreise anlegen
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py erp_grunddaten
# optional: Rollen-Standard-Dashboards neu setzen (Widget „Intercompany"; überschreibt angepasste Rollen-Standards)
# sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py erp_dashboard_standards --zuruecksetzen
# Prüfung: Pflicht-Trigger (u. a. die drei Intercompany-Trigger)
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py erp_pruefen

# Docker Compose (migrate und collectstatic laufen beim Start des Containers)
git pull
docker compose -f deploy/docker-compose.prod.yml up -d --build
docker compose -f deploy/docker-compose.prod.yml exec app python manage.py erp_grunddaten
docker compose -f deploy/docker-compose.prod.yml exec app python manage.py erp_pruefen
```

Alternativ erledigt `deploy/scripts/update.sh` (Abschnitt 7) Sicherung, Migration und Neustart in einem Schritt.
Vorher wie bei jedem Update eine Datensicherung anlegen (Abschnitt 6).

### Hinweise

- **Eine Installation je Gesellschaft:** Jede Konzerngesellschaft arbeitet in ihrer eigenen PYRON-Installation. Das
  **Kürzel** jeder Gesellschaft (z. B. `MW-PL`) muss in allen Installationen identisch sein, sonst weist der Import
  die Dateien ab. Beim ersten Aufruf von *Intercompany → Gesellschaften* wird die eigene Gesellschaft aus den
  Firmendaten angelegt – Kürzel prüfen und mit den Partnern abstimmen.
- **Konten mit dem Steuerberater abstimmen:** Die vorgeschlagenen IC-Konten (SKR03 1310 ff./0700 ff., SKR04
  1260 ff./3400 ff.) und die Steuerschlüssel-Vorschläge sind Standardwerte. Abweichende Konten können je
  Gesellschaft hinterlegt werden, bevor die erste Verrechnung gebucht wird.
- **Geschäftspartner:** Jede verbundene Gesellschaft braucht einen Geschäftspartner (Debitor/Kreditor); dessen
  Personenkonten fließen in Saldenabstimmung und Eliminierungsliste ein.
- **Dateiaustausch:** Beleg- und Saldendateien (JSON mit SHA-256-Prüfsumme) per E-Mail oder gesichertem
  Austauschordner übertragen; veränderte Dateien werden beim Import abgewiesen.
- **GoBD:** Gebuchte Verrechnungen, abgeschlossene Abstimmungen und das Protokoll sind per Trigger geschützt;
  `erp_pruefen` meldet fehlende Trigger.
- **API:** Neue Endpunkte unter `/api/v1/intercompany/` (`gesellschaften`, `verrechnungen`, `abstimmungen`,
  `protokoll`, `salden`, `eliminierung`). Bestehende Endpunkte bleiben unverändert.


## 31. Drucken über CUPS – Druckerverwaltung & Druckaufträge (P5 / Feature A1)

PYRON druckt Lieferscheine, Rechnungen, Mahnungen und (vorbereitet) ZPL-Etiketten direkt auf Drucker eines
**CUPS-Servers**. Treiber, Anschlüsse und Warteschlangen richtet der Administrator im CUPS ein; PYRON verwaltet
keine Treiber. **Ohne CUPS ändert sich nichts:** die Drucken-Schaltflächen bleiben ausgeblendet, Belege werden wie
bisher als PDF heruntergeladen.

Das Update bringt das neue Modul `druck` mit zwei Migrationen:

- `druck 0001_initial`: neue Tabellen `druck_drucker`, `druck_druckregel`, `druck_druckauftrag` und
  `druck_druckprotokoll`.
- `druck 0002_gobd_trigger`: Datenbank-Trigger `druck_protokoll_unveraenderlich` (Druckprotokoll: UPDATE/DELETE
  verboten). `erp_pruefen` prüft ihn als Pflicht-Trigger.

Bestehende Tabellen und Daten – insbesondere archivierte Beleg-PDFs – werden nicht verändert. `erp_grunddaten`
ergänzt das Modul, das Recht `druck` in den Standardprofilen und den Zeitplan „Druckstatus abgleichen“ (alle
2 Minuten, Job `druck.status`).

### Pakete

Das ERP spricht CUPS über einen von zwei Wegen an (Auswahl automatisch, `ERP_DRUCK_ADAPTER=auto`):

1. **Kommandozeile `lp`/`lpstat`/`cancel`** aus dem Paket `cups-client` (Standard, keine Python-Abhängigkeit).
   `install.sh` und das Docker-Image installieren `cups-client` ab diesem Update mit.
2. **pycups** (optional, Python-Bibliothek, wird bevorzugt, wenn installiert) – braucht zum Bauen `libcups2-dev` und
   `gcc`. pycups steht bewusst **nicht** in `requirements.txt`.

```bash
# Native Installation: Client-Werkzeuge (falls nicht schon durch install.sh vorhanden)
sudo apt-get install -y cups-client
# optional pycups statt Kommandozeile
sudo apt-get install -y libcups2-dev gcc
sudo -u erp /opt/erp/venv/bin/pip install "pycups>=2.0"

# Optional: CUPS-Server auf demselben Rechner (Drucker per Weboberfläche http://localhost:631 einrichten)
sudo apt-get install -y cups
sudo usermod -aG lpadmin <admin-benutzer>
```

### Einstellungen (`.env`)

| Variable | Standard | Bedeutung |
|---|---|---|
| `ERP_DRUCK_ADAPTER` | `auto` | `auto` = pycups, sonst `lp`, sonst aus; `pycups`, `lp` fest; `aus` = nur PDF-Download |
| `ERP_DRUCK_CUPS_SERVER` | leer | `host`, `host:port` oder Socket-Pfad; leer = lokaler CUPS bzw. Umgebungsvariable `CUPS_SERVER` |
| `ERP_DRUCK_SOFORT` | `auto` | `auto` = über den Worker, wenn einer läuft, sonst sofort im Request; `ja` = immer sofort; `nein` = nur Worker |
| `ERP_DRUCK_TIMEOUT` | `30` | Zeitlimit (Sekunden) für Aufrufe von `lp`/`lpstat` |

**Docker:** Im Container läuft kein CUPS-Dienst. `ERP_DRUCK_CUPS_SERVER` auf den CUPS-Server im Netz setzen (z. B.
`druckserver.firma.local:631`). Der CUPS-Server muss Aufträge aus dem Netz annehmen (`cupsctl --share-printers`
bzw. `Listen`/`Allow` in `cupsd.conf`) und Port **631/TCP** vom ERP-Host aus erreichbar sein (Firewall).

```bash
# Native Installation
cd /opt/erp/app && sudo -u erp git pull
sudo apt-get install -y cups-client
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py migrate
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py collectstatic --noinput
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py erp_grunddaten
sudo systemctl restart erp erp-worker
# Prüfung: Pflicht-Trigger (u. a. druck_protokoll_unveraenderlich) und Erreichbarkeit des CUPS-Servers
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py erp_pruefen
lpstat -h "${ERP_DRUCK_CUPS_SERVER:-localhost}" -p

# Docker Compose (Image neu bauen wegen cups-client)
git pull
docker compose -f deploy/docker-compose.prod.yml up -d --build
docker compose -f deploy/docker-compose.prod.yml exec app python manage.py erp_grunddaten
docker compose -f deploy/docker-compose.prod.yml exec app python manage.py erp_pruefen
docker compose -f deploy/docker-compose.prod.yml exec app lpstat -h druckserver.firma.local:631 -p
```

Alternativ erledigt `deploy/scripts/update.sh` (Abschnitt 7) Sicherung, Migration und Neustart in einem Schritt.
Vorher wie bei jedem Update eine Datensicherung anlegen (Abschnitt 6).

### Einrichtung in PYRON

1. *Druck → Drucker → Aus CUPS übernehmen* legt alle Warteschlangen des Servers als **inaktive** Drucker an (oder
   *Neuer Drucker* mit dem Warteschlangennamen aus `lpstat -p`). Papierformat, Schacht (`InputSlot`), Duplex
   festlegen, **Status prüfen**, **Testseite** drucken, dann aktivieren.
2. *Druck → Druckregeln:* Standarddrucker je Belegart (Lieferschein, Rechnung, Mahnung, Etikett, Sonstige) –
   mindestens eine Regel „Sonstige“ als Rückfallebene; Regeln mit Benutzer überschreiben den Standard.
3. Etikettendrucker (Zebra o. Ä.) als **Raw-Drucker** anlegen (in CUPS als Raw-Warteschlange ohne Treiber); sie
   erhalten ZPL/EPL unverändert und drucken keine PDFs.

### Hinweise

- **Rechte:** Modul `druck` – lesen = Listen und Protokoll; anlegen = drucken sowie eigene Aufträge wiederholen/
  abbrechen; ändern = Druckerverwaltung (Drucker, Regeln, Testseite, Aufträge anderer Benutzer); löschen = Drucker
  ohne Aufträge und Regeln. Standardprofile: Leitung, Einkauf, Vertrieb, Produktion, Fertigungsleitung, Lagerist
  und Buchhaltung lesen + anlegen; die Druckerverwaltung (ändern/löschen) hat standardmäßig nur der Administrator.
- **Worker:** Druckaufträge laufen als Job `druck.senden` über die Job-Queue. Läuft kein Worker, sendet PYRON im
  Standard `ERP_DRUCK_SOFORT=auto` direkt im Request – Drucken funktioniert also auch ohne Worker; der
  Statusabgleich (gedruckt/Fehler) braucht den Worker bzw. den Zeitplan.
- **GoBD:** Festgeschriebene Belege werden aus dem PDF-Archiv gedruckt, das Archiv wird nur gelesen. Jede Druckdatei
  wird mit SHA-256-Prüfsumme als Kopie unter `MEDIA_ROOT/druck/` abgelegt (in der Datensicherung enthalten) und vor
  dem Senden geprüft. Das Druckprotokoll (wer, was, wann) ist per Trigger unveränderlich.
- **Abnahme:** Die Tests mocken CUPS vollständig; die Abnahme am echten Drucker (Schacht-/Medien-Namen sind
  treiberabhängig, z. B. `Tray2` vs. `Cassette2`) erfolgt beim Betreiber.
- **API:** Neue Endpunkte unter `/api/v1/druck/` (`drucker`, `regeln`, `auftraege`, `protokoll`). Bestehende
  Endpunkte bleiben unverändert.

## 32. Etiketten-Designer & Etikettendruck (P5 / Feature A2)

PYRON gestaltet Artikel-, Lagerplatz-, Chargen-/Seriennummern-, Wareneingangs- und Packstück-Etiketten im Browser
und druckt sie über die Druckverwaltung (Abschnitt 31) – als PDF auf normalen Druckern bzw. Etikettendruckern mit
Treiber oder als **ZPL** auf Raw-Druckern (Zebra o. Ä.). **Ohne CUPS** funktionieren Designer, Vorschau und der
Download als PDF/ZPL trotzdem.

Das Update bringt das Modul `etiketten` (plus das reine Rechte-Modul `etiketten_vorlagen`) mit drei Migrationen:

- `etiketten 0001_initial`: neue Tabellen `etiketten_etikettenformat`, `etiketten_etikettenvorlage`,
  `etiketten_vorlagenversion` und `etiketten_etikettendruck`.
- `etiketten 0002_gobd_trigger`: Datenbank-Trigger `etiketten_version_unveraenderlich` (Versionshistorie) und
  `etiketten_druck_unveraenderlich` (Etikettenprotokoll) – UPDATE/DELETE verboten. `erp_pruefen` prüft beide.
- `etiketten 0003_standardvorlagen`: Datenmigration mit den Standardformaten 100 × 50 mm, 62 × 29 mm und
  A4-Bogen 3 × 7 sowie sieben Standardvorlagen (schreibgeschützt, kopierbar).

Bestehende Tabellen werden nicht verändert. `erp_grunddaten` ergänzt die Module und das Recht `etiketten`
(lesen + drucken) in den Standardprofilen mit Druckrecht; das Pflegen von Vorlagen (`etiketten_vorlagen`) hat
standardmäßig nur der Administrator.

### Pakete

Zwei neue, reine Python-Abhängigkeiten in `requirements.txt` (keine Systempakete nötig):

- `segno` (BSD-Lizenz) – QR-Codes,
- `ppf-datamatrix` (MIT-Lizenz) – DataMatrix.

Code-128, Code-39 und EAN-13 nutzen das bereits vorhandene `python-barcode`, PDF entsteht wie bisher mit WeasyPrint.
Der Designer läuft vollständig aus `static/etiketten/` (kein CDN) – nach dem Update `collectstatic` ausführen.

```bash
# Native Installation
cd /opt/erp/app && sudo -u erp git pull
sudo -u erp /opt/erp/venv/bin/pip install -r /opt/erp/app/requirements.txt
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py migrate
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py collectstatic --noinput
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py erp_grunddaten
sudo systemctl restart erp erp-worker
# Prüfung: Pflicht-Trigger etiketten_version_unveraenderlich / etiketten_druck_unveraenderlich
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py erp_pruefen

# Docker Compose (Image neu bauen wegen neuer Python-Pakete)
git pull
docker compose -f deploy/docker-compose.prod.yml up -d --build
docker compose -f deploy/docker-compose.prod.yml exec app python manage.py erp_grunddaten
docker compose -f deploy/docker-compose.prod.yml exec app python manage.py erp_pruefen
```

Alternativ erledigt `deploy/scripts/update.sh` (Abschnitt 7) Sicherung, Migration und Neustart in einem Schritt.
Vorher wie bei jedem Update eine Datensicherung anlegen (Abschnitt 6).

### Einstellungen (`.env`)

| Variable | Standard | Bedeutung |
|---|---|---|
| `ERP_ETIKETTEN_ZPL_DPI` | `203` | Auflösung des Etikettendruckers für den ZPL-Export (203, 300 oder 600 dpi) |
| `ERP_ETIKETTEN_MAX` | `1000` | Höchstzahl Etiketten je Druck bzw. Export |

### Einrichtung in PYRON

1. *Druck → Drucker:* Etikettendrucker anlegen – mit Treiber (PDF, Papierformat z. B. `Custom.100x50mm`) oder als
   **Raw-Drucker** (CUPS-Warteschlange ohne Treiber, erhält ZPL). *Druck → Druckregeln:* Standarddrucker für die
   Belegart **Etikett** festlegen.
2. *Etiketten drucken → Formate:* Standardformat kopieren und an das eigene Material anpassen (Größe, Ränder,
   Abstände; bei Bögen Spalten × Zeilen).
3. *Etiketten drucken → Vorlagen:* Standardvorlage kopieren, im **Designer** anpassen (Logo, Texte, Barcodes) und
   speichern; jede Speicherung ist eine neue Version.
4. Testdruck über die Schaltfläche **Etikett** an einem Artikel, Lagerort, einer Charge, einem Wareneingang oder
   Lieferschein; bei ZPL ggf. `ERP_ETIKETTEN_ZPL_DPI` an den Drucker anpassen.

### Hinweise

- **Rechte:** Modul `etiketten` – lesen = Vorlagen, Vorschau, Protokoll; anlegen = drucken bzw. PDF/ZPL ausgeben
  (Senden an einen Drucker erfordert zusätzlich `druck`/anlegen). Modul `etiketten_vorlagen` – Formate und Vorlagen
  anlegen, ändern, löschen bzw. deaktivieren. Gedruckt werden nur Daten, die der Benutzer auch lesen darf.
- **GoBD:** Vorlagenänderungen werden versioniert (unveränderliche Versionen mit SHA-256), jeder Druck und jeder
  Download wird im Etikettenprotokoll festgehalten (wer, was, wann, Vorlagenversion, Anzahl, Ausgabe, Druckauftrag).
- **ZPL:** Text (Druckerschrift `^A0`, UTF-8 `^CI28`), Linien/Rahmen, Code-128, EAN-13, Code-39, DataMatrix und QR.
  Bilder/Logos werden in ZPL weggelassen (Hinweis beim Druck) – für Logos PDF über einen Treiber verwenden.
- **Abnahme:** Die Tests prüfen Rendering, Barcodes und ZPL-Befehle ohne echten Drucker; die Abnahme am
  Etikettendrucker (Ausrichtung, Dunkelheit, Medienkalibrierung) erfolgt beim Betreiber.
- **API:** Neue Endpunkte unter `/api/v1/etiketten/` (`formate`, `vorlagen`, `protokoll`). Bestehende Endpunkte
  bleiben unverändert.

## 33. Retouren/RMA – Kundenreklamationen (P5 / Feature B1)

PYRON bildet Kundenretouren vom Antrag bis zur Gutschrift ab: Antrag (aus dem Lieferschein oder frei) →
Genehmigung → Wareneingang in den Sperrbestand → Prüfung/Befund → Entscheidung je Position (zurück an Lager,
Sperrlager, Verschrottung, Nacharbeit, Rücksendung an Lieferant mit Lieferantenreklamation, Rücksendung an Kunden)
→ Erledigung per Gutschrift (bestehender Belegweg inkl. Fibu), Ersatzlieferung, Reparatur oder Ablehnung.

Das Update bringt das Modul `rma` mit drei Migrationen:

- `rma 0001_initial`: neue Tabellen `rma_rueckgabegrund`, `rma_rueckgabe`, `rma_rueckgabeposition` und
  `rma_rueckgabeprotokoll`.
- `rma 0002_gobd_trigger`: Datenbank-Trigger `rma_protokoll_unveraenderlich` (UPDATE/DELETE auf dem Protokoll
  verboten). `erp_pruefen` prüft ihn.
- `rma 0003_grunddaten`: Datenmigration mit dem Gründe-Katalog (sieben Gründe) und dem Nummernkreis `RMA`
  (RMA-JJJJ-NNNNN, jahresbezogen); vorhandene Einträge bleiben unverändert.

Bestehende Tabellen werden nicht verändert, **neue Python-Pakete gibt es nicht** (Barcodes über das vorhandene
`python-barcode`/`segno` aus A2, PDF mit WeasyPrint). `erp_grunddaten` ergänzt das Modul `rma` in den
Standardprofilen.

```bash
# Native Installation
cd /opt/erp/app && sudo -u erp git pull
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py migrate
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py collectstatic --noinput
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py erp_grunddaten
sudo systemctl restart erp erp-worker
# Prüfung: Pflicht-Trigger rma_protokoll_unveraenderlich
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py erp_pruefen

# Docker Compose
git pull
docker compose -f deploy/docker-compose.prod.yml up -d --build
docker compose -f deploy/docker-compose.prod.yml exec app python manage.py erp_grunddaten
docker compose -f deploy/docker-compose.prod.yml exec app python manage.py erp_pruefen
```

Alternativ erledigt `deploy/scripts/update.sh` (Abschnitt 7) Sicherung, Migration und Neustart in einem Schritt.
Vorher wie bei jedem Update eine Datensicherung anlegen (Abschnitt 6).

### Einstellungen (`.env`)

| Variable | Standard | Bedeutung |
|---|---|---|
| `ERP_RMA_GEWAEHRLEISTUNG_MONATE` | `24` | Gewährleistungsfrist ab Lieferdatum; spätere Anträge werden als Kulanzfall gekennzeichnet |
| `ERP_RMA_LAGERORT` | leer | Code des Retourenlagers (Wareneingang in dessen Sperrbestand); leer = Versandlager |

### Einrichtung in PYRON

1. *Benutzer & Rechte:* Modul **Retouren (RMA)** prüfen – anlegen (Antrag, Wareneingang, Befund), freigeben
   (genehmigen/ablehnen), ändern (Entscheidung, Erledigung), löschen (stornieren). Standard: Vertrieb
   lesen/anlegen/löschen, Lagerist lesen/anlegen, Leitung lesen/ändern/freigeben, übrige Fachprofile lesen.
2. *Druck → Druckregeln:* Standarddrucker für die Belegart **Sonstige** festlegen – darüber werden RMA-Beleg und
   Retourenschein gedruckt (ohne CUPS: PDF-Download).
3. Optional *Freigabeketten* (Modul Workflows): Kette für den Prozess **„rma.genehmigung“** anlegen (z. B. ab einem
   Warenwert); ohne Kette genehmigt jeder Benutzer mit Recht *freigeben* direkt.
4. Optional eigenen Lagerort „Retouren“ anlegen und in `ERP_RMA_LAGERORT` eintragen; Gründe im Admin
   (*Rückgabegründe*) ergänzen oder deaktivieren.

### Hinweise

- **GoBD:** Jeder Statuswechsel, jeder Befund und jeder Druck steht im unveränderlichen Retourenprotokoll; Retouren
  werden nie gelöscht, nur storniert (vor dem Wareneingang). Gutschriften entstehen ausschließlich über den
  bestehenden Belegweg (Hashkette, Festschreibung, automatische Fibu-Buchung).
- **Lager:** Lagerbewegungen der Retouren tragen die Quelle `rma` und die RMA-Nummer als Belegnummer; zurückgesandte Ware steht
  bis zur Entscheidung im Sperrbestand und ist nicht verfügbar.
- **API:** Neue Endpunkte unter `/api/v1/rma/` (`rueckgaben`, `gruende`, `protokoll`, `statistik`). Bestehende
  Endpunkte bleiben unverändert.

## 34. Inventur-Ausbau (P5 / Feature B2)

Die vorhandene Inventur im Lager wird zur vollständigen Inventurlösung: Stichtags- und permanente Inventur,
Zählaufträge je Lagerort/Zone, Blind- und Zweitzählung, mobile Zählung mit Barcode-Scanner (inkl. Chargen und
Seriennummern), Zähletiketten, Freigabe mit Bewertung zum Bestandspreis, unveränderliches Inventurprotokoll und je
Inventur wählbar **Buchungssperre** oder **Fortschreibung**.

Das Update bringt drei Migrationen:

- `lager 0004_inventur_ausbau`: neue Felder an `lager_inventur` (Art, Zone, Artikelbereich, Verfahren, Blind-/
  Zweitzählung, Toleranz, Abschluss/Freigabe/Storno mit Benutzer und Zeitpunkt) und `lager_inventurposition`
  (Zählauftrag, Erst-/Zweitzählung mit Benutzer und Zeitpunkt, Buchbestand bei Zählung, Bewertungspreis, Werte,
  Nachtrag), neues Feld `lager_lagerplatz.zone`, neue Tabellen `lager_zaehlauftrag` und `lager_inventurprotokoll`.
  Vorhandene Inventuren bleiben erhalten (bisherige Zählmengen werden als Erstzählung übernommen; sie gelten als
  Stichtagsinventur mit Fortschreibung).
- `lager 0005_inventur_trigger`: Datenbank-Trigger `lager_inventurprotokoll_unveraenderlich` (UPDATE/DELETE auf dem
  Protokoll verboten), `lager_inventur_festgeschrieben` und `lager_inventurposition_festgeschrieben` (keine Änderung
  oder Löschung gebuchter bzw. stornierter Inventuren). `erp_pruefen` prüft alle drei.
- `etiketten 0004_kontext_inventur`: neuer Etiketten-Datenkontext „Zähletikett (Inventur)" mit Standardvorlage
  (vorhandene Vorlagen bleiben unverändert).

**Neue Python-Pakete gibt es nicht, neue `.env`-Variablen auch nicht.**

```bash
# Native Installation
cd /opt/erp/app && sudo -u erp git pull
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py migrate
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py collectstatic --noinput
sudo systemctl restart erp erp-worker
# Prüfung: Pflicht-Trigger inkl. der drei Inventur-Trigger
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py erp_pruefen

# Docker Compose
git pull
docker compose -f deploy/docker-compose.prod.yml up -d --build
docker compose -f deploy/docker-compose.prod.yml exec app python manage.py erp_pruefen
```

Alternativ erledigt `deploy/scripts/update.sh` (Abschnitt 7) Sicherung, Migration und Neustart in einem Schritt.
Vorher wie bei jedem Update eine Datensicherung anlegen (Abschnitt 6). **Laufende Inventuren** vor dem Update am
besten abschließen und buchen.

### Einrichtung in PYRON

1. *Benutzer & Rechte:* Im Modul **Lager** sind Zählen und Freigeben getrennt – *anlegen* (Inventur anlegen,
   Zählperson zuweisen), *ändern* (zählen, Nachtrag, Zählauftrag/Zählung abschließen), *freigeben* (Freigabe mit
   Buchung, Zurückweisen; sieht bei Blindzählung den Buchbestand), *löschen* (Storno ohne Buchung). Das Profil
   **Lagerist** enthält alle Rechte; sollen Zähler nicht freigeben, das Recht *freigeben* in ihrer Rolle entziehen.
2. *Zonen:* Im Admin unter **Lagerorte → Lagerplätze** das Feld **Zone** pflegen (z. B. `A`, `B`, `HOCHREGAL`).
   Mit „Zählaufträge je Zone" entsteht je Zone ein eigener Zählauftrag; ohne Zonen gibt es einen Auftrag je
   Inventur.
3. *Zähletiketten:* Optional die Standardvorlage „Zähletikett" im Etiketten-Designer an Format und Drucker anpassen
   (Druck über die Druckverwaltung A1, ohne CUPS als PDF).
4. *Scanner:* Handscanner im Tastatur-Modus mit Enter-Suffix einrichten; die Zählseite setzt den Fokus automatisch
   ins Scanfeld.

### Hinweise

- **GoBD:** Jede Zählung, Zweitzählung, jeder Nachtrag, Abschluss und jede Freigabe steht im unveränderlichen
  Inventurprotokoll; Differenzen werden ausschließlich als Inventurkorrektur ins unveränderliche Lagerjournal
  gebucht (Quelle `inventur`, Belegnummer = Inventurnummer). Gebuchte Inventuren sind festgeschrieben; Korrekturen
  nur per Gegenbuchung oder neuer Inventur.
- **Buchungssperre:** Bei Inventuren mit Verfahren „Buchungssperre" werden Zu-, Ab- und Umbuchungen (auch aus
  Wareneingang, Versand, Produktion) für den Umfang der Inventur bis zur Freigabe oder zum Storno abgelehnt.
  Standard ist die Fortschreibung ohne Sperre.
- **API:** Neue Endpunkte `/api/v1/inventuren/` (mit Aktionen), `/api/v1/inventurpositionen/` und
  `/api/v1/inventurprotokoll/` (nur lesend). `/api/v1/lagerorte/` liefert zusätzlich die Zone je Lagerplatz.
  Bestehende Endpunkte bleiben sonst unverändert.


## 35. Zoll-Stammdaten & Einfuhr-Referenzkalkulation (P5 / Feature C1)

Am Artikel werden Zolltarifnummer (mit Formatprüfung 8-stellig KN bzw. 10-stellig TARIC), Ursprungsland,
Netto-/Bruttogewicht und Präferenzursprung gepflegt. Zollsätze werden je Warennummer und Ursprungsland mit
Gültigkeitszeitraum erfasst (einzeln oder per CSV-Import). Die Einfuhr-Referenzkalkulation ermittelt Zollwert,
Zoll, Einfuhrumsatzsteuer und Nebenkosten – aus einer Bestellung heraus oder frei – und zeigt den
Referenz-Einstandspreis am Artikel sowie im Bericht „Artikelbewertung: Referenz-Einstandspreise (Einfuhr)".

Das Update bringt drei Migrationen:

- `stammdaten 0008_zoll_stammdaten`: neue Felder `ursprungsland`, `nettogewicht_kg` und `praeferenzberechtigt` an
  `stammdaten_artikel`; `gewicht_kg` heißt in der Oberfläche jetzt „Bruttogewicht (kg)", `zolltarifnummer` erhält
  die Formatprüfung. Vorhandene Zolltarifnummern werden normalisiert (Leerzeichen, Punkte und Bindestriche
  entfernt). Nummern, die danach nicht 8- oder 10-stellig sind, bleiben unverändert in der Datenbank, werden aber
  beim nächsten Speichern des Artikels abgelehnt – vorher prüfen (siehe unten).
- `zoll 0001_initial`: neue Tabellen `zoll_zollsatz`, `zoll_einfuhrkalkulation` und
  `zoll_einfuhrkalkulationsposition`.
- `zoll 0002_gobd_trigger`: Datenbank-Trigger `zoll_kalkulation_unveraenderlich` und `zoll_kalkpos_unveraenderlich`
  (gespeicherte Kalkulationen sind unveränderlich) sowie `zoll_zollsatz_historie` (wirksame Sätze nicht löschbar,
  Sätze und Gültigkeit nicht rückwirkend änderbar, abgelaufene Sätze unveränderbar). `erp_pruefen` prüft alle drei.

**Neue Python-Pakete gibt es nicht, neue `.env`-Variablen auch nicht.**

Vor dem Update optional ungültige Zolltarifnummern ermitteln (PostgreSQL-Shell, z. B. `sudo -u postgres psql erp`):

```sql
SELECT nummer, zolltarifnummer FROM stammdaten_artikel
 WHERE zolltarifnummer <> ''
   AND regexp_replace(zolltarifnummer, '[\s.\-]', '', 'g') !~ '^([0-9]{8}|[0-9]{10})$';
```

```bash
# Native Installation
cd /opt/erp/app && sudo -u erp git pull
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py migrate
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py collectstatic --noinput
sudo systemctl restart erp erp-worker
# Prüfung: Pflicht-Trigger inkl. der drei Zoll-Trigger
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py erp_pruefen

# Docker Compose
git pull
docker compose -f deploy/docker-compose.prod.yml up -d --build
docker compose -f deploy/docker-compose.prod.yml exec app python manage.py erp_pruefen
```

Alternativ erledigt `deploy/scripts/update.sh` (Abschnitt 7) Sicherung, Migration und Neustart in einem Schritt.
Vorher wie bei jedem Update eine Datensicherung anlegen (Abschnitt 6).

### Einrichtung in PYRON

1. *Benutzer & Rechte:* Zollsätze pflegen, importieren und beenden erfordert das Recht *ändern* im Modul
   **Stammdaten**; lesen genügt zum Ansehen. Einfuhrkalkulationen anlegen erfordert *anlegen* im Modul **Einkauf**
   (Profil „Sachbearbeiter Einkauf" enthält beides).
2. *Zollsätze:* Unter **Stammdaten → Zollsätze** einzeln erfassen oder die CSV-Vorlage herunterladen, befüllen
   (Semikolon oder Komma, UTF-8 oder Windows-1252, Dezimalkomma erlaubt) und importieren. Fehlerhafte Zeilen werden mit Zeilennummer gemeldet und
   nicht übernommen; gültige Zeilen werden gespeichert. Die Warennummer darf kürzer als 10 Stellen sein (z. B.
   Kapitel `8471`) – es gilt die längste Übereinstimmung; ein leeres Ursprungsland gilt für alle Drittländer.
   Die Sätze bitte aus EZT-Online/TARIC übernehmen und die Quelle mit Abrufdatum eintragen.
3. *Artikel:* Zolltarifnummer, Ursprungsland, Gewichte und ggf. „Präferenzursprung nachgewiesen" am Artikel pflegen
   (auch über die Artikel-API). Diese Felder nutzt später auch die Intrastat-Meldung (Feature C2).

### Hinweise

- **GoBD:** Kalkulationen sind **Referenzwerte** (kein Zollbescheid, keine Buchung) und werden mit allen
  Eingangswerten und den verwendeten Sätzen unveränderlich gespeichert. Zollsätze haben einen Gültigkeitszeitraum;
  geänderte Sätze werden als neuer Satz mit „Gültig ab" frühestens heute angelegt, der laufende Satz wird dabei
  automatisch zum Vortag beendet. Rückwirkende
  Änderungen lehnen Anwendung und Datenbank-Trigger ab.
- **API:** Neue Endpunkte `/api/v1/zoll/saetze/` (inkl. Aktionen `finden` und `beenden`) und
  `/api/v1/zoll/kalkulationen/` (Lesen und Aktion `berechnen`). `/api/v1/artikel/` liefert zusätzlich
  Ursprungsland, Nettogewicht und Präferenz. Bestehende Endpunkte bleiben sonst unverändert.
- **Grenzen:** Keine Online-Abfrage von EZT/TARIC, keine ATLAS-Zollanmeldung, keine Verarbeitung von Zollbescheiden.


## 36. Intrastat-Meldungen (P5 / Feature C2)

Die neue App **Intrastat** erstellt die monatlichen Meldungen über den innergemeinschaftlichen Warenverkehr
(Eingang aus Wareneingängen, Versendung aus gebuchten Lieferscheinen), prüft Meldeschwellen und Plausibilität und
erzeugt INSTAT/XML- und CSV-Dateien für den **manuellen** Upload in IDEV. Eine direkte Übermittlung an Destatis
findet nicht statt.

Das Update bringt drei Migrationen:

- `intrastat 0001_initial`: neue Tabellen `intrastat_intrastateinstellung`, `intrastat_intrastatmeldung`,
  `intrastat_intrastatposition` und `intrastat_intrastatquelle`.
- `intrastat 0002_gobd_trigger`: Datenbank-Trigger `intrastat_meldung_gobd` (abgeschlossene Meldungen samt
  Exportdateien unveränderbar und nicht löschbar; beim Abschluss werden die SHA-256-Prüfsummen geprüft),
  `intrastat_position_gobd` und `intrastat_quelle_gobd` (Positionen/Vorgänge abgeschlossener Meldungen gesperrt).
  `erp_pruefen` prüft alle drei.
- `intrastat 0003_grunddaten`: Nummernkreis `INTRA` (`INTRA-JJJJ-nnnn`, jährlich neu) und der Einstellungsdatensatz.

Das Rechte-Modul **Intrastat** wird beim nächsten `erp_grunddaten` bzw. automatisch über die App-Registrierung
angelegt; die Standardprofile erhalten: Buchhaltung alle Rechte, Leitung *lesen* + *freigeben*, Sachbearbeiter
Einkauf und Vertrieb *lesen*.

**Neue Python-Pakete gibt es nicht, neue `.env`-Variablen auch nicht.**

```bash
# Native Installation
cd /opt/erp/app && sudo -u erp git pull
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py migrate
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py erp_grunddaten
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py collectstatic --noinput
sudo systemctl restart erp erp-worker
# Prüfung: Pflicht-Trigger inkl. der drei Intrastat-Trigger
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py erp_pruefen

# Docker Compose
git pull
docker compose -f deploy/docker-compose.prod.yml up -d --build
docker compose -f deploy/docker-compose.prod.yml exec app python manage.py erp_grunddaten
docker compose -f deploy/docker-compose.prod.yml exec app python manage.py erp_pruefen
```

Alternativ erledigt `deploy/scripts/update.sh` (Abschnitt 7) Sicherung, Migration und Neustart in einem Schritt.
Vorher wie bei jedem Update eine Datensicherung anlegen (Abschnitt 6).

### Einrichtung in PYRON

1. *Einstellungen* (**Intrastat → Einstellungen**, Recht *ändern*): Bundesland-Schlüssel des Finanzamts,
   Steuernummer (ohne Trennzeichen) und Unterscheidungsnummer ergeben die 16-stellige **Melder-ID**. Dazu Bundesland
   des Betriebs, Standard-Art des Geschäfts und -Verkehrszweig, Ansprechpartner, Meldeschwellen (jährlich prüfen)
   und ggf. „immer meldepflichtig“. Das **Testkennzeichen** bis zur Abstimmung mit Destatis eingeschaltet lassen.
2. *Mandant:* Firmenname und Anschrift müssen gepflegt sein (gehen in den XML-Umschlag).
3. *Stammdaten:* Am Artikel Zolltarifnummer (mind. 8 Stellen), Ursprungsland und Nettogewicht pflegen (siehe
   Abschnitt 35); bei Partnern das Land der Hauptadresse und für Kunden die USt-IdNr.
4. *IDEV:* Für den CSV-Upload einmalig eine Importdefinition mit den 15 Spalten der Kopfzeile anlegen (siehe
   `hilfe/intrastat.md` und `docs/beispiele/intrastat_*.csv`); für XML ist keine Definition nötig.

### Hinweise

- **GoBD:** Mit dem Abschluss werden XML und CSV erzeugt, mit SHA-256 archiviert und gesperrt. Korrekturen sind nur
  über eine **Berichtigungsmeldung** möglich, das Original bleibt unverändert.
- **API:** Neue Endpunkte `/api/v1/intrastat/meldungen/` (Aktionen `aktualisieren`, `pruefung`, `abschliessen`,
  `berichtigen`, `xml`, `csv`, `schwellen`) und `/api/v1/intrastat/positionen/` (PATCH im Entwurf). Bestehende
  Endpunkte bleiben unverändert.
- **Grenzen:** Keine direkte Übermittlung; Formate (INSTAT/XML 6.2, CSV) und Schwellenwerte vor dem Produktivbetrieb
  mit Steuerberater bzw. Destatis abgleichen. Retouren, Gutschriften, Lohnveredelung und Dreiecksgeschäfte werden
  nicht automatisch erfasst (Positionen im Entwurf korrigierbar).

## 37. Kalkulation (P5 / Feature D1)

Die neue App **Kalkulation** ermittelt aus den Fibu-Ist-Kosten monatlich einen Betriebsabrechnungsbogen (BAB) mit
Umlage nach Stufenleiter- oder Gleichungsverfahren, verwaltet Zuschlags- und Stundensätze mit Gültigkeitszeitraum und
erstellt Vor- und Angebotskalkulationen mit Soll/Ist-Vergleich.

Das Update bringt drei Migrationen:

- `kalkulation 0001_initial`: neue Tabellen `kalkulation_kostenstelle`, `kalkulation_kostenart`,
  `kalkulation_verteilungsschluessel`, `kalkulation_leistungsbeziehung`, `kalkulation_babperiode`,
  `kalkulation_babkostenzeile`, `kalkulation_zuschlagssatz`, `kalkulation_stundensatz` und `kalkulation_kalkulation`.
- `kalkulation 0002_gobd_trigger`: Datenbank-Trigger `kalkulation_bab_gobd` (abgeschlossene BAB-Perioden weder
  änderbar noch löschbar; Prüfsumme beim Abschluss), `kalkulation_babzeile_gobd` (Kosten abgeschlossener Perioden
  gesperrt) und `kalkulation_kalkulation_gobd` (festgeschriebene Kalkulationen unveränderbar). `erp_pruefen` prüft
  alle drei (insgesamt 41 Pflicht-Trigger).
- `kalkulation 0003_grunddaten`: Nummernkreis `KALK` (`KALK-JJJJ-nnnn`, jährlich neu).

Das Rechte-Modul **Kalkulation** wird beim nächsten `erp_grunddaten` angelegt; die Standardprofile erhalten:
Buchhaltung alle Rechte, Leitung *lesen* + *freigeben*, Vertrieb *lesen* + *anlegen*, Sachbearbeiter Einkauf und
Produktion *lesen*. „Sätze pflegen" ist das Recht *ändern*.

**Neue Python-Pakete gibt es nicht, neue `.env`-Variablen auch nicht.**

```bash
# Native Installation
cd /opt/erp/app && sudo -u erp git pull
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py migrate
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py erp_grunddaten
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py collectstatic --noinput
sudo systemctl restart erp erp-worker
# Prüfung: Pflicht-Trigger inkl. der drei Kalkulations-Trigger
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py erp_pruefen

# Docker Compose
git pull
docker compose -f deploy/docker-compose.prod.yml up -d --build
docker compose -f deploy/docker-compose.prod.yml exec app python manage.py erp_grunddaten
docker compose -f deploy/docker-compose.prod.yml exec app python manage.py erp_pruefen
```

Alternativ erledigt `deploy/scripts/update.sh` (Abschnitt 7) Sicherung, Migration und Neustart in einem Schritt.
Vorher wie bei jedem Update eine Datensicherung anlegen (Abschnitt 6).

### Einrichtung in PYRON

1. *Grundlagen* (**Kalkulation → Grundlagen**, Recht *ändern*): Kostenstellen anlegen (mindestens je eine
   Hauptkostenstelle Material, Fertigung, Verwaltung, Vertrieb; Vorkostenstellen mit Reihenfolge), die Nummern wie in
   Arbeitsplatz/Anlage/Projekt verwenden. Kostenarten mit Kontenbereich der Fibu (gleiche Stellenzahl wie die Konten
   des aktiven Kontenrahmens), Verteilungsschlüssel je Gemeinkostenart und Leistungsbeziehungen der Vorkostenstellen.
2. *Erster BAB* (**Kalkulation → BAB → Neu**): abgeschlossenen Vormonat wählen, Ergebnis und Hinweise prüfen,
   ggf. Materialeinzelkosten/Fertigungslöhne und Bestandsveränderung unter *Einstellungen* eintragen, dann
   **Abschließen** und **Sätze übernehmen**.
3. *Stundensätze* (**Kalkulation → Sätze**): Maschinen-/Platzkostensätze je Arbeitsplatz ab Stichtag; ohne Eintrag
   gilt der Platzkostensatz aus dem Arbeitsplatz-Stamm.

### Hinweise

- **GoBD:** Abgeschlossene BAB-Perioden und festgeschriebene Kalkulationen sind mit SHA-256 gesperrt. Sätze, die in
  festgeschriebenen Kalkulationen verwendet wurden, sind unveränderbar; Korrekturen nur als neuer Satz mit späterem
  Gültigkeitsbeginn (keine Rückwirkung).
- **API:** Neue Endpunkte unter `/api/v1/kalkulation/` (`kostenstellen`, `kostenarten`, `schluessel`, `leistungen`,
  `bab`, `zuschlagssaetze`, `stundensaetze`, `kalkulationen`). Bestehende Endpunkte bleiben unverändert;
  `docs/schema.yml` ist neu erzeugt (bestehende Enum-Namen bleiben über `ENUM_NAME_OVERRIDES` stabil).
- **Grenzen:** Kostenstellenstruktur und Umlageverfahren mit Steuerberater/Controlling abstimmen. Stücklisten nur
  erste Ebene; Ist-Platzkosten im Soll/Ist mit dem Platzkostensatz aus dem Stamm.

## 38. Versanddienstleister & Versandetiketten (P5 / Feature E1)

Die neue App **Paketversand** meldet Lieferscheine bei DHL, DPD, UPS oder GLS an, speichert Sendungsnummer und
Versandetikett (PDF/ZPL), druckt das Etikett über das Druckmodul (A1) und fragt die Sendungsverfolgung ab. Nach dem
Update arbeiten alle Dienstleister mit dem Adapter **Mock** (ohne Verbindung) – es wird nichts an einen Paketdienst
gesendet, bis Sie Zugangsdaten hinterlegen und den Adapter umstellen. Die bestehende App **Versand** (Touren,
Ladelisten, LVS) bleibt unverändert.

> Hinweis zur Nummerierung: Abschnitt 37 ist für die Kalkulation (P5 / Feature D1, PR #31) vorgesehen.

Das Update bringt vier Migrationen:

- `etiketten 0005_kontext_versand`: Etikettenkontext *Versandetikett*, Format „Etikett 100 × 150 mm“ und die
  Standardvorlage „Versandetikett 100 × 150“ (ein Etikett je Packstück).
- `paketversand 0001_initial`: neue Tabellen `paketversand_versanddienstleister`, `paketversand_sendung`,
  `paketversand_packstueck`, `paketversand_trackingereignis` und `paketversand_versandprotokoll`.
- `paketversand 0002_gobd_trigger`: Datenbank-Trigger `paketversand_protokoll_unveraenderlich`,
  `paketversand_ereignis_unveraenderlich`, `paketversand_packstueck_unveraenderlich` (nur Anfügen) und
  `paketversand_sendung_gobd` (Sendungen nicht löschbar; Nummer, Lieferschein und Dienstleister fest; Sendungsnummer
  und Etikett-Prüfsumme nach dem ersten Setzen fest; Storno endgültig). `erp_pruefen` prüft alle vier.
- `paketversand 0003_grunddaten`: Dienstleister DHL, DPD, UPS und GLS (Adapter *Mock*, *Sandbox* an) und der
  Nummernkreis `SEND` (`SEND-JJJJ-nnnnn`, jährlich neu).

Das Rechte-Modul **Paketversand** wird beim nächsten `erp_grunddaten` bzw. automatisch über die App-Registrierung
angelegt; die Standardprofile erhalten: Lagerist *lesen*, *anlegen*, *löschen* (Storno), Vertrieb *lesen*,
*anlegen*, Leitung *lesen*. Dienstleister und Zugangsdaten pflegt nur, wer *ändern* hat (Administrator).

**Neue Python-Pakete gibt es nicht** (`requests`, `pypdf` und Pillow sind bereits enthalten). Neue, optionale
`.env`-Variablen (siehe `deploy/.env.example`):

| Variable | Standard | Bedeutung |
|---|---|---|
| `ERP_VERSAND_ADAPTER` | `auto` | `auto` = Adapter je Dienstleister; `mock` erzwingt global den Mock (Test-/Schulungssystem) |
| `ERP_VERSAND_TIMEOUT` | `15` | Sekunden je Aufruf der Dienstleister-API, danach Meldung „Zeitüberschreitung“ |
| `ERP_VERSAND_<CODE>_<FELD>` | – | Zugangsdaten, z. B. `ERP_VERSAND_DHL_PASSWORT`; FELD = `BENUTZERNAME`, `PASSWORT`, `API_SCHLUESSEL`, `API_GEHEIMNIS`, `KUNDENNUMMER`, `ABRECHNUNGSNUMMER`; Vorrang vor den gespeicherten Werten |

In der Oberfläche eingegebene Passwörter, API-Schlüssel und -Geheimnisse werden mit `ERP_MAIL_SCHLUESSEL`
(Fernet, siehe Abschnitt 12 „E-Mail-Postfächer“) verschlüsselt gespeichert. Wird der Schlüssel gewechselt, ohne den alten
weiter anzugeben, sind gespeicherte Zugangsdaten nicht mehr lesbar und müssen neu eingegeben werden –
Umgebungsvariablen sind davon nicht betroffen.

```bash
# Native Installation
cd /opt/erp/app && sudo -u erp git pull
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py migrate
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py erp_grunddaten
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py collectstatic --noinput
sudo systemctl restart erp erp-worker
# Prüfung: Pflicht-Trigger inkl. der vier Paketversand-Trigger
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py erp_pruefen

# Docker Compose
git pull
docker compose -f deploy/docker-compose.prod.yml up -d --build
docker compose -f deploy/docker-compose.prod.yml exec app python manage.py erp_grunddaten
docker compose -f deploy/docker-compose.prod.yml exec app python manage.py erp_pruefen
```

Alternativ erledigt `deploy/scripts/update.sh` (Abschnitt 7) Sicherung, Migration und Neustart in einem Schritt.
Vorher wie bei jedem Update eine Datensicherung anlegen (Abschnitt 6).

### Einrichtung in PYRON

1. *Mandant:* Firmenname und Anschrift pflegen – sie sind der Absender auf dem Versandetikett.
2. *Druck:* Unter **Druck → Druckregeln** eine Regel für die Belegart **„Etikett“** auf den Etikettendrucker
   (100 × 150 mm) anlegen. Für ZPL den Drucker als *Raw* kennzeichnen und beim Dienstleister das Etikettformat ZPL
   wählen; sonst PDF.
3. *Zugangsdaten:* beim Paketdienst beantragen (DHL Geschäftskundenportal + developer.dhl.com, DPD Cloud Webservice,
   UPS Developer Portal, GLS ShipIT) und als `ERP_VERSAND_<CODE>_…` in die `.env` eintragen (empfohlen) oder unter
   **Paketversand → Dienstleister** erfassen.
4. *Abnahme in der Sandbox:* Adapter auf den Dienstleister umstellen, *Sandbox* eingeschaltet lassen, eine
   Testsendung anlegen, Etikett drucken, Status abfragen und stornieren. Erst danach *Sandbox* ausschalten.
5. *Sendungsverfolgung automatisch (optional):* Cron bzw. systemd-Timer, z. B. stündlich:

```bash
# /etc/cron.d/erp-paketversand
0 * * * * erp /opt/erp/venv/bin/python /opt/erp/app/manage.py paketversand_verfolgen --limit 500
# Docker: docker compose -f deploy/docker-compose.prod.yml exec -T app python manage.py paketversand_verfolgen
```

Ausgehend werden nur HTTPS-Verbindungen zu den API-Hosts der Dienstleister benötigt (z. B. `api-eu.dhl.com`,
`api-sandbox.dhl.com`, `cloud.dpd.com`, `onlinetools.ups.com`, `wwwcie.ups.com`, `shipit-wbm-de01.gls-group.eu`);
bei einer restriktiven Firewall freigeben.

### Hinweise

- **GoBD:** Der Lieferschein wird nie verändert. Sendungsnummern, Etiketten (SHA-256), Drucke, Statusabfragen,
  Stornos, Fehler und Änderungen an Zugangsdaten (nur Feldnamen, nie Werte) stehen im unveränderbaren
  Versandprotokoll.
- **API:** Neue Endpunkte `/api/v1/paketversand/sendungen/` (Aktionen `etikett`, `drucken`, `verfolgen`,
  `stornieren`), `/api/v1/paketversand/dienstleister/` (GET/PATCH, Geheimnisse nur schreibbar) und
  `/api/v1/paketversand/protokoll/`. Bestehende Endpunkte bleiben unverändert.
- **Grenzen:** Die HTTP-Adapter sind gegen nachgebildete Antworten getestet, nicht gegen die Live-Systeme – die
  Abnahme in der Sandbox (Schritt 4) ist Pflicht. DHL legt je Packstück eine Sendung an. Keine Zoll-/Exportdokumente,
  Rücksendeetiketten oder Abholaufträge; Sendungsverfolgung nur per Abfrage (keine Webhooks).


## 39. Umsatzsteuer-Voranmeldung, ZM und OSS (P5 / Feature E2)

Die neue App **Umsatzsteuer-Meldungen** berechnet Umsatzsteuer-Voranmeldung (UStVA), Zusammenfassende Meldung (ZM)
und OSS-Meldung aus den Buchungen der Finanzbuchhaltung, dokumentiert die Freigabe durch den Steuerberater und
schreibt abgegebene Meldungen samt Exportdateien (SHA-256) fest. **Es wird nichts an das Finanzamt oder das BZSt
übermittelt** – die Dateien (ELSTER-XML, CSV) geben Sie an den Steuerberater weiter bzw. laden sie im Portal hoch.

Das Update bringt drei Migrationen:

- `ustva 0001_initial`: neue Tabellen `ustva_usteinstellung`, `ustva_steuerzuordnung`, `ustva_ustmeldung`,
  `ustva_ustmeldezeile` und `ustva_ustprotokoll`.
- `ustva 0002_gobd_trigger`: Datenbank-Trigger `ustva_meldung_gobd` (abgegebene Meldungen unveränderbar und nicht
  löschbar; freigegebene nur abgeben oder zurücknehmen; Abgabe nur mit dokumentierter Freigabe, Exportdateien und
  passender SHA-256), `ustva_zeile_gobd` (Meldezeilen ab Freigabe fest) und `ustva_protokoll_unveraenderlich`
  (nur Anfügen). `erp_pruefen` prüft alle drei.
- `ustva 0003_grunddaten`: Nummernkreis `UST_MELDUNG` (`UST-JJJJ-nnnn`, jährlich neu) und der Einstellungsdatensatz
  (monatliche Voranmeldung, Testmerker an).

Das Rechte-Modul **Umsatzsteuer-Meldungen** (`ustva`) wird über die App-Registrierung angelegt. Nach
`erp_grunddaten` erhalten **Buchhaltung** alle Rechte und **Leitung** *lesen* und *freigeben*; alle anderen
Standardprofile (auch „Nur Lesen") erhalten keinen Zugriff. Wurden Profile individuell angepasst, ergänzt
`erp_grunddaten` nur fehlende Module und überschreibt nichts.

**Neue Python-Pakete und `.env`-Variablen gibt es nicht.**

```bash
# Native Installation
cd /opt/erp/app && sudo -u erp git pull
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py migrate
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py erp_grunddaten
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py collectstatic --noinput
sudo systemctl restart erp erp-worker
# Prüfung: Pflicht-Trigger inkl. der drei USt-Trigger
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py erp_pruefen

# Docker Compose
git pull
docker compose -f deploy/docker-compose.prod.yml up -d --build
docker compose -f deploy/docker-compose.prod.yml exec app python manage.py erp_grunddaten
docker compose -f deploy/docker-compose.prod.yml exec app python manage.py erp_pruefen
```

Nach dem Update (einmalig, durch die Buchhaltung):

1. **Umsatzsteuer-Meldungen → Einstellungen:** Steuernummer im 13-stelligen ELSTER-Format (z. B. `9181081508155`),
   Voranmeldungszeitraum, Dauerfristverlängerung, ZM-Zeitraum, OSS-Teilnahme und Steuerberater pflegen. Der
   **Testmerker** bleibt an, bis der Steuerberater das Dateiformat abgenommen hat.
2. **Verwaltung → Firmendaten:** eigene USt-IdNr. (`DE` + 9 Ziffern) hinterlegen – Pflicht für ZM und OSS.
3. **Umsatzsteuer-Meldungen → Zuordnungen:** Steuerschlüssel für sonstige Leistungen (ZM-Art „S"),
   Dreiecksgeschäfte („D") bzw. OSS-Bestimmungsländer zuordnen. Ohne Zuordnung gehen IGL-Schlüssel als „L" in die ZM.
4. **Kunden mit EU-Lieferungen:** USt-IdNr. am Geschäftspartner pflegen (sonst Prüffehler in der ZM).
5. Die erste Meldung (Vormonat) mit dem Steuerberater gegen dessen Auswertung abgleichen.

- **REST-API:** neue Endpunkte `/api/v1/ustva/meldungen/` (Aktionen `neu_berechnen`, `freigabe`,
  `freigabe_zuruecknehmen`, `abgeben`, `korrektur`, `pruefung`, `xml`, `csv`), `/api/v1/ustva/zeilen/` und
  `/api/v1/ustva/protokoll/`. Bestehende Endpunkte bleiben unverändert.
- **Grenzen:** keine Direktübermittlung (kein ERiC); das ELSTER-XML ist nicht gegen das offizielle Schema validiert;
  Feiertage bleiben bei den Fristen unberücksichtigt; keine Sondervorauszahlung (Kz 39) und keine Jahreserklärung.


## 40. Instandhaltung / Wartungsplanung (P5 / Feature E3)

Die neue App **Instandhaltung** verwaltet Wartungspläne (zeit- und zählerbasiert), Zähler, Störmeldungen und
Wartungsaufträge. Eingeplante Aufträge wirken als **Ausfallzeit** in der Kapazitätsplanung, Ersatzteile werden aus
dem Lager entnommen, und jeder erledigte Auftrag erhält einen unveränderbaren **Wartungsnachweis** (SHA-256).

Das Update bringt drei Migrationen:

- `instandhaltung 0001_initial`: neue Tabellen `instandhaltung_zaehler`, `instandhaltung_zaehlerstand`,
  `instandhaltung_wartungsplan`, `instandhaltung_wartungsplanteil`, `instandhaltung_stoermeldung`,
  `instandhaltung_wartungsauftrag`, `instandhaltung_ersatzteilentnahme` und `instandhaltung_ihprotokoll`.
- `instandhaltung 0002_gobd_trigger`: Datenbank-Trigger `ih_auftrag_gobd` (erledigte und stornierte Aufträge
  unveränderbar und nicht löschbar; Erledigung nur mit Nachweis und passender SHA-256), `ih_entnahme_unveraenderlich`
  (Ersatzteilbuchungen nur an offenen Aufträgen, danach unveränderbar), `ih_zaehlerstand_unveraenderlich` und
  `ih_protokoll_unveraenderlich`. `erp_pruefen` prüft alle vier.
- `instandhaltung 0003_grunddaten`: Nummernkreise `WARTUNG` (`WA-JJJJ-nnnnn`) und `STOERUNG` (`SM-JJJJ-nnnnn`),
  jährlich neu.

`erp_grunddaten` legt außerdem den täglichen Zeitplan **„Instandhaltung: Wartungsfälligkeiten"** (Job
`instandhaltung.faelligkeit`) an – er läuft über den vorhandenen Worker (`erp-worker`), ein eigener Dienst ist nicht
nötig. Das Rechte-Modul **Instandhaltung** (`instandhaltung`) wird über die App-Registrierung angelegt; nach
`erp_grunddaten` gibt es das neue Profil **Instandhaltung** (alle Rechte), **Fertigungsleitung** erhält alle Rechte,
**Produktion** und **Terminal** lesen und melden, **Leitung** lesen und erledigen, **Lagerist** und „Nur Lesen" lesen.
Wurden Profile individuell angepasst, ergänzt `erp_grunddaten` nur fehlende Module und überschreibt nichts.

**Neue Python-Pakete und `.env`-Variablen gibt es nicht.**

```bash
# Native Installation
cd /opt/erp/app && sudo -u erp git pull
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py migrate
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py erp_grunddaten
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py collectstatic --noinput
sudo systemctl restart erp erp-worker
# Prüfung: Pflicht-Trigger inkl. der vier Instandhaltungs-Trigger
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py erp_pruefen

# Docker Compose
git pull
docker compose -f deploy/docker-compose.prod.yml up -d --build
docker compose -f deploy/docker-compose.prod.yml exec app python manage.py erp_grunddaten
docker compose -f deploy/docker-compose.prod.yml exec app python manage.py erp_pruefen
```

Nach dem Update (einmalig):

1. **Verwaltung → Benutzer:** Instandhaltern das Profil **Instandhaltung** zuweisen. Werker (Profil Produktion bzw.
   Terminal) können danach Störungen melden und Zählerstände erfassen, aber nichts planen oder erledigen.
2. **Instandhaltung → Zähler:** Betriebsstunden-/Stückzähler je Maschine anlegen und den aktuellen Stand erfassen.
3. **Instandhaltung → Wartungspläne:** Pläne je Arbeitsplatz (für die Kapazitätswirkung) und/oder Anlage anlegen,
   „Letzte Ausführung" bzw. „Erste Fälligkeit ab" so setzen, dass keine ungewollten Altaufträge entstehen.
4. **Jobs → Zeitpläne:** prüfen, dass „Instandhaltung: Wartungsfälligkeiten" aktiv ist; den ersten Lauf in der
   Übersicht mit **Fälligkeiten jetzt prüfen** anstoßen und die erzeugten Aufträge kontrollieren.
5. Für die Fertigung die Seite **Instandhaltung → Störung melden** (`/instandhaltung/melden/`) am Terminal bzw.
   als Lesezeichen auf den Smartphones hinterlegen.

- **REST-API:** neue Endpunkte unter `/api/v1/instandhaltung/` (`zaehler`, `zaehlerstaende`, `plaene` mit Aktion
  `ausloesen`, `stoermeldungen` mit `uebernehmen`/`ablehnen`, `auftraege` mit `einplanen`, `beginnen`, `ersatzteil`,
  `entnahmen`, `erledigen`, `stornieren`, `nachweis`, `protokoll`). Bestehende Endpunkte bleiben unverändert.
- **Grenzen:** keine automatische Zählerübernahme aus BDE/Maschinensteuerung (manuell, mobil oder per API); keine
  Fremdfirmen-Bestellung aus dem Auftrag; keine Kostenauswertung je Anlage; Wartungen nur an einer Anlage (ohne
  Arbeitsplatz) wirken nicht in der Kapazitätsplanung.

## 41. Gefahrgut / Gefahrstoffe – ADR, SDB (P5 / Feature E4)

1. Code aktualisieren: `git pull` (keine neuen Python-Pakete; WeasyPrint/pypdf sind bereits vorhanden).
2. Migrationen: `python manage.py migrate` (legt `apps/gefahrgut` inkl. GoBD-Trigger, UN-Grunddaten und
   Etikettenvorlagen an).
3. Grunddaten/Rechte: `python manage.py erp_grunddaten` (Modul `gefahrgut`, Nummernkreis `BEFOERDERUNGSPAPIER`,
   Profil **Gefahrgutbeauftragter**, Zeitplan **„Gefahrgut: Sicherheitsdatenblätter prüfen"**).
4. `python manage.py collectstatic --noinput`, Dienste neu starten (Web und Job-Worker).
5. Prüfung: `python manage.py erp_pruefen` (Trigger `gg_sdb_unveraenderlich`, `gg_papier_gobd`,
   `gg_protokoll_unveraenderlich`).
6. Optionale Settings: `ERP_GEFAHRGUT_SDB_MONATE` (Überprüfungsintervall ohne Gültig-bis, Standard 36),
   `ERP_GEFAHRGUT_VERSAND_SPERRE` (1 = Sperre, 0 = nur Warnung bei Dienstleister ohne Freigabe; Standard 1).
7. Unter **Gefahrgut → Freigaben** die Dienstleister mit Gefahrgut-Vertrag freigeben, UN-Stamm per CSV ergänzen.

**Rechtlicher Hinweis:** Die Umsetzung orientiert sich am ADR 2025 (Beförderungspapier 5.4.1, Freistellung 1.1.3.6, LQ 3.4, EQ 3.5). Die Software ersetzt keinen Gefahrgutbeauftragten: Stammdaten, Vorlagen und Abläufe sind vor dem Produktivbetrieb durch den Gefahrgutbeauftragten zu prüfen; die UN-Grunddaten sind nur ein Auszug und keine amtliche Tabelle A.

## 42. Preislisten, Staffeln & Rabattmatrix (P5 / Feature E5)

1. Code aktualisieren: `git pull` (keine neuen Python-Pakete).
2. Migrationen: `python manage.py migrate` (legt `apps/preise` inkl. GoBD-Trigger an und ergänzt das Feld
   `preisherkunft` an Auftrags- und Belegpositionen; bestehende Positionen bleiben unverändert, Herkunft leer).
3. Grunddaten/Rechte: `python manage.py erp_grunddaten` (Modul `preise`, Profil **Preisverantwortlicher**).
   **Achtung:** Kundenpreise werden jetzt über das Modul `preise` berechtigt. Wer bisher Kundenpreise im Vertrieb
   gepflegt hat, braucht das Profil Preisverantwortlicher (oder Recht `preise` anlegen/aendern/loeschen).
4. `python manage.py collectstatic --noinput`, Dienste neu starten.
5. Prüfung: `python manage.py erp_pruefen` (Trigger `preise_protokoll_unveraenderlich`).
6. Optional für Test-/Vorführsysteme: `python manage.py preise_demodaten`.
7. Kundengruppen/Artikelgruppen anlegen, Preislisten erfassen und mit **Preise → Preisauskunft** prüfen.

## 43. Prüfmittel & Qualitätsdokumentation – 8D, Erstmuster (P5 / Feature E6)

Die neue App **Prüfmittel & QS-Dokumentation** verwaltet Prüfmittel mit Kalibrierintervallen, Kalibriernachweise,
8D-Reports (verknüpft mit Lieferanten- und Kundenreklamationen) und Erstmusterprüfberichte (EMPB). Keine neuen
Python-Pakete.

Das Update bringt drei Migrationen:

- `pruefmittel 0001_initial`: neue Tabellen `pruefmittel_pruefmittel`, `pruefmittel_kalibrierung`,
  `pruefmittel_achtdreport`, `pruefmittel_erstmusterbericht`, `pruefmittel_empbmerkmal` und `pruefmittel_pmprotokoll`.
- `pruefmittel 0002_gobd_trigger`: Datenbank-Trigger `pm_kalibrierung_unveraenderlich` (Kalibriernachweise nur mit
  passender SHA-256 einfügbar, danach unveränderbar), `pm_achtd_gobd` und `pm_empb_gobd` (abgeschlossene/stornierte
  Berichte unveränderbar, nie löschbar; Abschluss nur mit Nachweis und Prüfsumme), `pm_merkmal_gobd` (Merkmale nur bei
  offenem Bericht) und `pm_protokoll_unveraenderlich`. `erp_pruefen` prüft alle fünf.
- `pruefmittel 0003_grunddaten`: Nummernkreise `PRUEFMITTEL` (`PM-nnnnn`), `KALIBRIERUNG` (`KAL-JJJJ-nnnnn`),
  `ACHTD` (`8D-JJJJ-nnnn`) und `EMPB` (`EMPB-JJJJ-nnnn`).

Schritte:

1. Code aktualisieren: `git pull`.
2. Migrationen: `python manage.py migrate`.
3. Grunddaten/Rechte: `python manage.py erp_grunddaten` (Modul `pruefmittel`, neues Profil **Qualitätsbeauftragter**,
   erweiterte Profile Leitung, Sachbearbeitung Einkauf, Produktion, Fertigungsleitung, Lagerist). Legt außerdem den
   täglichen Zeitplan **„Prüfmittel: Kalibrierfälligkeiten"** (Job `pruefmittel.faelligkeit`) an: er sperrt aktive
   Prüfmittel mit überfälliger Kalibrierung und meldet bald fällige. Ohne Prüfmittel bleibt er wirkungslos.
4. `python manage.py collectstatic --noinput`, Dienste (inkl. Job-Worker) neu starten.
5. Prüfung: `python manage.py erp_pruefen` (fünf `pm_`-Trigger).
6. Optional für Test-/Vorführsysteme: `python manage.py pruefmittel_demodaten` (5 Prüfmittel, ein 8D-Report, ein EMPB).
7. Bestehende Prüfmittel erfassen: je Prüfmittel Intervall und Warnfrist pflegen und die letzte Kalibrierung als
   Nachweis erfassen – erst dann rechnet die Fälligkeit. **Achtung:** Prüfmittel ohne Kalibrierung gelten als
   überfällig und werden vom nächsten Job-Lauf gesperrt. Der Zeitplan wird **aktiv** angelegt; bei Bedarf bis zum
   Ende der Ersterfassung unter **Hintergrundaufträge → Zeitpläne** deaktivieren (gesperrte Prüfmittel werden durch
   eine Kalibrierung „i. O.“ wieder freigegeben).

## 44. Stücklistenrevisionen & Änderungswesen – ECO (P5 / Feature E7)

Die neue App **Änderungswesen** führt Revisionen für Stücklisten und Arbeitspläne, Änderungsanträge (ECO) mit
Freigabe-Workflow und Vier-Augen-Prinzip, Gültigkeit ab Datum oder Charge, Revisionsvergleich und ein lückenloses
Änderungsprotokoll. Keine neuen Python-Pakete.

Das Update bringt fünf Migrationen:

- `stammdaten 0009_revisionen`: Revisionsfelder `status`, `gueltig_ab`, `gueltig_ab_charge`, `freigegeben_am` an
  Stückliste und Arbeitsplan. Bestehende Stücklisten/Arbeitspläne erhalten den Status **Frei** und bleiben
  unverändert nutzbar; sie werden erst beim ersten Änderungsantrag als freigegebene Revision eingefroren.
- `produktion 0003_fa_charge`: Feld `charge` am Fertigungsauftrag (Revisionsauswahl nach Ab-Charge).
- `aenderungswesen 0001_initial`: Tabellen `aenderungswesen_aenderungsantrag` und
  `aenderungswesen_aenderungsprotokoll`.
- `aenderungswesen 0002_gobd_trigger`: Trigger `eco_stueckliste_gobd`, `eco_arbeitsplan_gobd`, `eco_stklpos_gobd`,
  `eco_arbeitsgang_gobd` (freigegebene Revisionen samt Positionen/Arbeitsgängen unveränderbar), `eco_antrag_gobd`
  (entschiedene Anträge unveränderbar, nie löschbar) und `eco_protokoll_unveraenderlich`.
- `aenderungswesen 0003_grunddaten`: Nummernkreis `AENDERUNGSANTRAG` (`ECO-JJJJ-nnnn`).

Schritte:

1. Code aktualisieren: `git pull`.
2. Migrationen: `python manage.py migrate`.
3. Profile/Rechte: `python manage.py erp_profile` (bzw. `erp_grunddaten`): Modul `aenderungswesen`, neues Profil
   **Arbeitsvorbereitung** (beantragen), erweiterte Profile Produktion, Fertigungsleitung, Leitung und
   Qualitätsbeauftragter.
4. Optional in `.env`: `ERP_ECO_VIER_AUGEN=1` (Standard; Freigeben nur durch eine andere Person als den
   Antragsteller). `0` erlaubt die Selbstfreigabe, z. B. in Kleinbetrieben.
5. `python manage.py collectstatic --noinput`, Dienste neu starten.
6. Prüfung: `python manage.py erp_pruefen` (sechs zusätzliche `eco_`-Trigger).
7. Optional für Test-/Vorführsysteme: `python manage.py aenderungswesen_demodaten` (drei Änderungsanträge:
   freigegeben mit künftiger Gültigkeit, beantragt, Entwurf).

Hinweis: Abschnitt 43 (Prüfmittel, Feature E6) ist bereits im Hauptzweig enthalten.

## 45. Kunden-/Lieferantenportal (P5 / Feature E8)

Die neue App **Portale** stellt Kunden und Lieferanten ein vom internen ERP getrenntes Portal unter `/portal/` bereit
(eigene Portalbenutzer, eigene Sitzung, Rate-Limit, Zugriffsprotokoll) und ergänzt die interne **Portalverwaltung**
unter `/portale/`. Keine neuen Python-Pakete.

Das Update bringt drei Migrationen:

- `portale 0001_initial`: Tabellen `portale_portalbenutzer`, `portale_lieferantenbestaetigung` und
  `portale_portalprotokoll`.
- `portale 0002_gobd_trigger`: Trigger `portal_protokoll_unveraenderlich` (Zugriffsprotokoll append-only),
  `portal_lb_gobd` (Lieferantenbestätigungen inhaltlich unveränderbar, nach Übernahme/Verwerfen eingefroren, nie
  löschbar) und `portal_benutzer_kein_loeschen` (Portalbenutzer nur deaktivieren).
- `portale 0003_grunddaten`: Nummernkreis `LIEFERANTENBESTAETIGUNG` (`LB-JJJJ-nnnn`).

Schritte:

1. Code aktualisieren: `git pull`.
2. Migrationen: `python manage.py migrate`.
3. Profile/Rechte: `python manage.py erp_profile` (bzw. `erp_grunddaten`): Modul `portale`, neues Profil
   **Portalverwaltung**, erweiterte Profile Einkauf (inkl. Übernahme von Lieferantenbestätigungen), Vertrieb,
   Buchhaltung und Leitung.
4. E-Mail-Versand prüfen (Einladungen und „Passwort vergessen" werden per E-Mail verschickt). Ohne funktionierenden
   Versand zeigt die Portalverwaltung den Einladungslink an, der dann manuell weitergegeben werden kann.
5. Optional in `.env` (Standardwerte in Klammern):
   - `ERP_PORTAL_SITZUNG_MINUTEN` (30) – Abmeldung nach Inaktivität;
     `ERP_PORTAL_SITZUNG_MAX_STUNDEN` (8) – Höchstdauer einer Sitzung.
   - `ERP_PORTAL_MAX_FEHLVERSUCHE` (5) und `ERP_PORTAL_SPERRE_MINUTEN` (15) – automatische Kontosperre.
   - `ERP_PORTAL_MAX_FEHLVERSUCHE_IP` (20) und `ERP_PORTAL_IP_FENSTER_MINUTEN` (15) – Sperre je IP-Adresse.
   - `ERP_PORTAL_EINLADUNG_TAGE` (7) und `ERP_PORTAL_RESET_STUNDEN` (2) – Gültigkeit der Einmal-Links.
   - `ERP_PORTAL_BASIS_URL` (leer = Adresse der aktuellen Anfrage) – Basis für Links in E-Mails, z. B.
     `https://portal.firma.de`.
   - `ERP_PORTAL_PROXY_IP` (Standard = `ERP_HTTPS`) – Client-IP aus dem letzten Eintrag von `X-Forwarded-For`
     lesen. Nur aktivieren, wenn die Anwendung ausschließlich hinter dem Reverse Proxy erreichbar ist.
   - `ERP_PORTAL_COOKIE` (`pyron_portal`) – Name des Portal-Sitzungscookies (Pfad `/portal/`).
6. `python manage.py collectstatic --noinput`, Dienste neu starten.
7. Prüfung: `python manage.py erp_pruefen` (drei zusätzliche `portal_`-Trigger).
8. Optional für Test-/Vorführsysteme: `python manage.py portale_demodaten` (drei Portalbenutzer mit Passwort
   `Portal!Demo2026`, eine offene Einladung, eine Lieferantenbestätigung).

**Betrieb über eine eigene Subdomain (optional):** Das Portal läuft standardmäßig unter `https://erp.firma.de/portal/`.
Soll es für Externe unter einer eigenen Adresse erreichbar sein, ohne die internen Seiten freizugeben, genügt ein
zusätzlicher Block im Caddyfile, der nur `/portal/*` und `/static/*` durchreicht (Caddy setzt `X-Forwarded-For`
automatisch):

```
portal.firma.de {
        encode zstd gzip
        handle_path /static/* {
                root * /srv/static
                file_server
        }
        handle /portal/* {
                reverse_proxy app:8000
        }
        handle {
                redir * /portal/ 302
        }
}
```

Dazu `portal.firma.de` in `DJANGO_ALLOWED_HOSTS` und `DJANGO_CSRF_TRUSTED_ORIGINS` (`https://portal.firma.de`)
aufnehmen und `ERP_PORTAL_BASIS_URL=https://portal.firma.de` setzen. Beim nativen Weg statt `app:8000` bzw.
`/srv/static` die Werte aus `/etc/caddy/Caddyfile` verwenden. Interne Sitzungen gelten im Portal ohnehin nicht;
die Subdomain trennt zusätzlich die Cookies vollständig.

Hinweis: Abschnitt 44 (Änderungswesen, Feature E7) ist bereits im Hauptzweig enthalten.

## 46. Vertragsverwaltung mit Fristen (P5 / Feature E9)

Die neue App **Verträge** verwaltet Kunden-, Lieferanten- und sonstige Verträge mit Laufzeit, Kündigungsfrist,
Verlängerungsautomatik, Fristenkalender, Erinnerung, Freigabe (optional per Workflow), DMS-Dokumenten und
Versionshistorie. Keine neuen Python-Pakete.

Das Update bringt vier Migrationen:

- `vertraege 0001_initial`: Tabellen `vertraege_vertragsart`, `vertraege_vertrag`, `vertraege_vertragversion`,
  `vertraege_vertragsfrist`, `vertraege_vertragdokument` und `vertraege_vertragprotokoll`.
- `vertraege 0002_gobd_trigger`: Trigger `vt_vertrag_gobd` (Verträge nicht löschbar, beendete/stornierte
  unveränderbar, Freigabe-Nachweis festgeschrieben), `vt_version_gobd` (Hashkette, Versionen unveränderbar) und
  `vt_protokoll_unveraenderlich`.
- `vertraege 0003_grunddaten`: Nummernkreis `VERTRAG` (`V-JJJJ-nnnn`) und Standard-Vertragsarten.
- `vertraege 0004_vertraulich`: Feld `vertraulich` und berechtigte Gruppen am Vertrag.

Schritte:

1. Code aktualisieren: `git pull`.
2. Migrationen: `python manage.py migrate`.
3. Grunddaten/Rechte: `python manage.py erp_grunddaten` (bzw. `erp_profile`): Modul `vertraege`, neues Profil
   **Vertragsverwaltung**, erweiterte Profile Leitung, Einkauf, Vertrieb, Buchhaltung und Nur Lesen. Legt außerdem den
   täglichen Zeitplan **„Verträge: Fristenüberwachung"** (Job `vertraege.fristen`) aktiv an; ohne Verträge bleibt er
   wirkungslos.
4. E-Mail-Erinnerungen gehen über das Standard-Versandpostfach; ohne aktives Versandpostfach erscheinen sie nur als
   Dashboard-Hinweis. Abschalten mit `ERP_VERTRAEGE_MAIL=0` in `.env` (Standard `1`). Für Links in E-Mails
   `ERP_BASIS_URL` setzen.
5. Optional: unter **Workflows** eine Definition für den Prozess **„Vertragsfreigabe"** (`vertraege.freigabe`)
   anlegen, z. B. ab einem Jahreswert – dann ist die Freigabe erst nach genehmigtem Workflow möglich.
6. `python manage.py collectstatic --noinput`, Dienste (inkl. Job-Worker) neu starten.
7. Prüfung: `python manage.py erp_pruefen` (drei zusätzliche `vt_`-Trigger).
8. Optional für Test-/Vorführsysteme: `python manage.py vertraege_demodaten` (5 Verträge, davon einer vertraulich
   für die Gruppe Leitung).

Hinweis: Abschnitt 45 (Portale, Feature E8) ist ggf. noch nicht im Hauptzweig enthalten.

## 47. Zwei-Faktor-Anmeldung & Passwortrichtlinie (P5 / Feature E10)

Erweiterung des Moduls Core: TOTP-Zwei-Faktor-Anmeldung mit Wiederherstellungscodes, Pflicht je Berechtigungsprofil
mit Übergangsfrist, Passwortrichtlinie (Länge, Zeichenklassen, Historie, optionaler Ablauf, Sperre nach
Fehlversuchen) und append-only Sicherheitsprotokoll. Bedienung: Hilfeartikel „Zwei-Faktor-Anmeldung und
Passwortrichtlinie" (`hilfe/sicherheit.md`).

**Neues Python-Paket:** `pyotp` (in `requirements.txt`); `segno` (QR-Code) und `cryptography` sind bereits vorhanden.

Das Update bringt drei Migrationen:

- `core 0008_sicherheit`: Tabellen `core_sicherheitsrichtlinie`, `core_benutzersicherheit`,
  `core_passworthistorie`, `core_zweifaktorgeraet`, `core_wiederherstellungscode`, `core_sicherheitsprotokoll`.
- `core 0009_sicherheit_trigger`: Trigger `core_sicherheitsprotokoll_unveraenderlich` (Protokoll unveränderbar und
  nicht löschbar; nur das Leeren der Benutzerverweise beim Löschen eines Benutzers ist erlaubt).
- `core 0010_sicherheitsrichtlinie_start`: legt die Sicherheitsrichtlinie mit den Startwerten aus der `.env` an.

**Standardwerte** (Startwerte über `.env`, danach unter **Verwaltung → Sicherheit & 2FA → Richtlinie** änderbar):

| Einstellung | Variable | Standard |
|---|---|---|
| Mindestlänge Passwort | `ERP_PASSWORT_MIN_LAENGE` | 12 |
| Zeichenklassen (von 4) | `ERP_PASSWORT_ZEICHENKLASSEN` | 3 |
| Passwort-Historie | `ERP_PASSWORT_HISTORIE` | 5 |
| Maximales Passwortalter in Tagen | `ERP_PASSWORT_MAX_ALTER_TAGE` | 0 (kein Ablauf) |
| Sperre nach Fehlversuchen | `ERP_ANMELDUNG_SPERRE_VERSUCHE` | 5 |
| Sperrdauer in Minuten | `ERP_ANMELDUNG_SPERRE_MINUTEN` | 15 |
| 2FA-Pflicht für Superuser | `ERP_2FA_SUPERUSER` | 1 |
| 2FA-Pflicht für Profile | `ERP_2FA_GRUPPEN` | Administrator,Buchhaltung,Leitung |
| Übergangsfrist in Tagen | `ERP_2FA_FRIST_TAGE` | 14 |
| Name in der Authenticator-App | `ERP_2FA_AUSSTELLER` | PYRON ERP |
| Schlüssel für TOTP-Geheimnisse | `ERP_2FA_SCHLUESSEL` (bzw. `_FILE`) | leer = aus `DJANGO_SECRET_KEY` abgeleitet |

Schritte:

1. Code aktualisieren: `git pull`.
2. Pakete: `pip install -r requirements.txt` (neu: `pyotp`).
3. Empfohlen: eigenen Schlüssel für die TOTP-Geheimnisse in die `.env` eintragen, **bevor** Benutzer Geräte
   einrichten: `ERP_2FA_SCHLUESSEL=` mit der Ausgabe von
   `python3 -c "import secrets; print(secrets.token_urlsafe(32))"`. Ohne eigenen Schlüssel wird er aus
   `DJANGO_SECRET_KEY` abgeleitet – dann darf dieser nie geändert werden, sonst sind alle Geräte unbrauchbar.
4. Migrationen: `python manage.py migrate`.
5. Grunddaten: `python manage.py erp_grunddaten` – ordnet bei einer Neuinstallation die Pflichtprofile aus
   `ERP_2FA_GRUPPEN` der Richtlinie zu (eine bereits bearbeitete Richtlinie bleibt unverändert). Neue Rechte gibt
   es nicht: Die Verwaltung der Sicherheit hängt am Modul `verwaltung` (lesen = Übersicht/Protokoll, ändern =
   zurücksetzen/entsperren/Passwortwechsel/Richtlinie).
6. `python manage.py collectstatic --noinput`, Dienste neu starten.
7. Prüfung: `python manage.py erp_pruefen` (zusätzlicher Trigger `core_sicherheitsprotokoll_unveraenderlich`,
   Zeile „Hash-Kette Sicherheitsprotokoll").
8. Richtlinie kontrollieren und Benutzer informieren: Pflichtbenutzer sehen ab der nächsten Anmeldung einen
   Hinweis und haben die Übergangsfrist Zeit für die Einrichtung (Authenticator-App auf dem Handy nötig).
   Mindestens einen **Notfall-Administrator** mit hinterlegten Wiederherstellungscodes vorhalten.

Hinweise:

- **Bestehende Passwörter** bleiben gültig, auch wenn sie kürzer sind als die neue Mindestlänge; die Richtlinie
  greift beim nächsten Wechsel. Mit **Passwortwechsel erzwingen** (je Benutzer) lässt sich der Wechsel anordnen.
  Das Passwortalter zählt bei Bestandskonten ab der ersten Anmeldung nach dem Update.
- **Schlüsselwechsel:** neuen Schlüssel vorne anfügen (`ERP_2FA_SCHLUESSEL=neu,alt`; war bisher nichts gesetzt,
  ist „alt" der `DJANGO_SECRET_KEY`), Dienste neu starten, `python manage.py erp_2fa_schluessel` ausführen, danach
  den alten Schlüssel entfernen.
- **LDAP:** Die Sperre nach Fehlversuchen greift vor dem LDAP-Bind; Passwortregeln für LDAP-Konten verwaltet das
  Verzeichnis. Lokale Notfall-Admins unterliegen der vollen Richtlinie.
- **API:** API-Token bleiben gültig. Skripte, die **Basic-Auth** mit einem Konto mit 2FA (oder nach Fristablauf)
  nutzen, auf Token umstellen: `POST /api/v1/token/` mit `username`, `password` und `code`.
- **IP-Adressen:** Das Sicherheitsprotokoll übernimmt wie das bisherige Anmelde-Log `REMOTE_ADDR`. Hinter einem
  Reverse-Proxy steht dort die Adresse des Proxys, solange der Applikationsserver die Client-Adresse nicht
  durchreicht (`X-Forwarded-For` wird bewusst nicht ungeprüft übernommen, da fälschbar).
- **Kunden-/Lieferantenportal** (`/portal/`, Abschnitt 45): eigene Anmeldung ohne Zwei-Faktor-Anmeldung.
- Ausgesperrt (kein Gerät, keine Codes, einziger Administrator): `python manage.py shell -c "from django.contrib.auth
  import get_user_model as g; from apps.core import sicherheit as s; s.zwei_faktor_zuruecksetzen(g().objects.get(
  username='admin'), durch=None, grund='Notfall-Reset per Shell')"` – wird im Sicherheitsprotokoll vermerkt.

## 48. Kennzahlenbibliothek (P6 / Feature A1)

Die neue App **Kennzahlen** berechnet Produktionskennzahlen zentral und nachvollziehbar: Auftragsfortschritt,
Ausschussquote, Termintreue und Durchlaufzeit, jeweils mit Wert, Datenstand und Status (gültig / zu wenig Daten /
veraltet / Fehler). Management-Cockpit und Bericht „Ausschussquote“ rechnen jetzt über die Bibliothek – die Zahlen
bleiben gleich, bei fehlenden Daten zeigt die Cockpit-Kachel „–“ statt 0. Definitionen: `docs/Kennzahlen.md`.

**Keine Migrationen, keine neuen Tabellen, keine neuen `.env`-Variablen.** Die Kennzahlen sind im Code registriert.
Das Rechte-Modul **Kennzahlen** legt der Modulabgleich beim `migrate` an; `erp_grunddaten` ergänzt das Leserecht in
den Standardprofilen Leitung, Produktion, Fertigungsleitung, Qualitätsbeauftragter, Arbeitsvorbereitung,
Buchhaltung und Nur Lesen (bereits bearbeitete Profile ggf. unter **Verwaltung → Benutzer & Rechte** ergänzen).

Hinweis Pakete (vorbestehend, nicht durch A1): `apps/rma/services.py` importiert `python-dateutil`, das nicht in
`requirements.txt` steht; in einer frischen virtuellen Umgebung fehlte das Paket. Falls
`ModuleNotFoundError: No module named 'dateutil'` auftritt: `pip install python-dateutil`.

```bash
# Native Installation
cd /opt/erp/app && sudo -u erp git pull
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py migrate
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py erp_grunddaten
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py collectstatic --noinput
sudo systemctl restart erp erp-worker

# Docker Compose
git pull
docker compose -f deploy/docker-compose.prod.yml up -d --build
docker compose -f deploy/docker-compose.prod.yml exec app python manage.py erp_grunddaten
```

Hinweise:

- **Oberfläche:** Menüeintrag **Kennzahlen** (`/kennzahlen/`) mit Definitionen und Probeberechnung (Filter Zeitraum,
  Stichtag, Arbeitsplatz, Artikel, Fertigungsauftrag). Ohne Angabe: letzte 30 Tage bis heute.
- **API:** `GET /api/v1/kennzahlen/` (paginiert, `?seite`, `?seitengroesse`, Filter `von`, `bis`, `stichtag`,
  `arbeitsplatz`, `artikel`, `auftrag`, `schluessel`) und `GET /api/v1/kennzahlen/<schluessel>/`; Recht
  *Kennzahlen – lesen*. Bestehende Endpunkte bleiben unverändert; `docs/schema.yml` ist neu erzeugt.
- **Cache:** Seite und API rechnen live. Optionaler Cache nur über den bestehenden Kennzahlen-Cache
  (`apps.core.cache.kennzahl`); jede Änderung an Produktionsdaten macht ihn ungültig. GoBD-relevante Daten werden
  nicht gecacht.
- **Datenschutz:** Keine Kennzahlen je Mitarbeiter; der Leistungsgrad bleibt bei Akkord/Zeiterfassung.
- **Grenzen:** Durchlaufzeit in Kalendertagen; Termintreue nur für Aufträge mit Endtermin; Auftragsfortschritt ist
  eine Momentaufnahme.

## 49. Konfigurierbare Produktions-Dashboards / Hallenmonitore (P6 / Feature A2)

Die neue App **Produktions-Dashboards** (`apps/hallenmonitor`, Menü **Produktions-Dashboards**, `/hallenmonitor/`)
zeigt je Produktionslinie einen Hallenmonitor im Vollbild: laufende und nächste Aufträge mit Soll/Ist und
Fortschritt, Materialhinweise, Kennzahlen aus der Kennzahlenbibliothek (§48), Arbeitsanweisungen, fällige
Prüfungen sowie Wartungen und Störungen. Die Konfiguration läuft über Entwurf, Vorschau und Freigabe mit Versionen
und Vorlagen. Der Monitor braucht keine Maschinenanbindung und zeigt keine personenbezogenen Daten.
Entwicklerdoku: `docs/Dashboards.md`, Anwenderhilfe: `hilfe/hallenmonitor.md`.

**Eine Migration** (`hallenmonitor.0001_initial`, nur neue Tabellen `hallenmonitor_*`), **keine neuen
`.env`-Variablen, keine neuen Pakete, keine neuen API-Endpunkte** (`docs/schema.yml` unverändert). Das
Rechte-Modul **Produktions-Dashboards** (`hallenmonitor`) legt der Modulabgleich beim `migrate` an.
`erp_grunddaten` (bzw. `erp_profile`) ergänzt die Rechte in den Standardprofilen und legt das neue Profil
**Hallenmonitor** an:

| Profil | Rechte *Produktions-Dashboards* |
|---|---|
| Administrator, Fertigungsleitung | alle |
| Arbeitsvorbereitung | lesen, anlegen, ändern |
| Leitung | lesen, freigeben |
| Produktion, Instandhaltung, Qualitätsbeauftragter, Nur Lesen | lesen |
| **Hallenmonitor** (neu) | lesen; zusätzlich nur Leserecht auf Produktion, Kennzahlen, Lager, Instandhaltung, Prüfmittel |

Bereits bearbeitete Profile ggf. unter **Verwaltung → Benutzer & Rechte** ergänzen.

```bash
# Native Installation
cd /opt/erp/app && sudo -u erp git pull
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py migrate
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py erp_grunddaten
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py collectstatic --noinput
sudo systemctl restart erp erp-worker

# Docker Compose
git pull
docker compose -f deploy/docker-compose.prod.yml up -d --build
docker compose -f deploy/docker-compose.prod.yml exec app python manage.py erp_grunddaten
```

Einrichtung nach dem Update:

1. **Produktions-Dashboards → Linien:** Produktionslinien mit ihren Arbeitsplätzen anlegen, optional mit
   Prüfmittel-Standort (Teiltext des Standorts der Prüfmittel, z. B. „Halle 1“).
2. **+ Monitor:** Monitor je Bildschirm anlegen, konfigurieren, in der Vorschau prüfen und freigeben.
3. **Bildschirm in der Halle:** eigenen Benutzer je Bildschirm anlegen (z. B. `monitor-linie1`) und nur dem Profil
   **Hallenmonitor** zuordnen. Am Bildschirm anmelden, `https://<server>/hallenmonitor/anzeige/<code>/` öffnen,
   Browser im Vollbild bzw. Kiosk-Modus starten (z. B. `chromium --kiosk <url>`).

Hinweise:

- **Anmeldung am Bildschirm:** Die Sitzung läuft nach `SESSION_COOKIE_AGE` ab (Standard 10 Stunden,
  `.env`-Variable `ERP_SITZUNG_SEKUNDEN`). Die automatische Aktualisierung
  verlängert die Sitzung nicht. Danach zeigt der Monitor sichtbar „Aktualisierung fehlgeschlagen – Sitzung
  abgelaufen“ und behält den letzten Stand. Empfehlung: am Schichtbeginn neu anmelden. `ERP_SITZUNG_SEKUNDEN` gilt
  für alle Benutzer und sollte nur bewusst erhöht werden. Das Profil „Hallenmonitor“ steht nicht in
  `ERP_2FA_GRUPPEN`; wird es dort ergänzt, braucht auch der Monitor-Benutzer den zweiten Faktor.
- **Datenstand und Fehler:** Kopfzeile mit „Abgefragt“ und „Datenstand“. Fehlgeschlagene Aktualisierungen und
  fehlerhafte einzelne Anzeigen sind rot markiert. Widget-Fehler protokolliert der Logger `erp.hallenmonitor`.
- **Cache:** Kennzahlen hält der Monitor je Monitor bis zu `cache_minuten` (Standard 5, einstellbar 0–15) im
  bestehenden Django-Cache (`ERP_CACHE_BACKEND`). Alle anderen Anzeigen werden bei jeder Aktualisierung live
  gelesen. Gemessen: 12 Abfragen und p95 ≈ 22 ms je Aktualisierung (bei leerem Cache 31 Abfragen, p95 ≈ 48 ms).
- **Netzwerk:** Wie die übrigen Seiten lädt der Monitor Bootstrap und die Icons per CDN. Ohne Internetzugang am
  Bildschirm fehlen die Styles, die Daten werden trotzdem angezeigt.
- **Datenschutz:** Keine Mitarbeiternamen, Melder, Verantwortlichen oder Leistungsgrade auf dem Monitor.
- **Grenzen:** Aktualisierung per Abfrage im Intervall (15–3600 s, kein WebSocket); Prüfmittel nur über den
  Standorttext zugeordnet; Kennzahlen je Arbeitsplatz für höchstens 8 Arbeitsplätze je Widget.

## 50. Schichtübergabebuch (P6 / Feature A3)

Die neue App **Schichtübergabebuch** (`apps/schichtbuch`, Menü **Schichtübergabebuch**, `/schichtbuch/`) hält
offene Punkte, Störungen und Besonderheiten je Produktionslinie (aus §49), Arbeitsplatz oder Schicht fest und
übergibt sie strukturiert an die Folgeschicht. Einträge haben eine Kategorie (Störung, Material, Qualität, offene
Aufgabe, Information), Zuständigkeit, Bearbeitungsstatus und optional eine Lesebestätigung und lassen sich mit
Fertigungsaufträgen, Wartungsaufträgen und Störmeldungen verknüpfen. Nach der Freigabe sind Einträge unveränderlich
(GoBD-analog); Korrekturen entstehen als neue Version mit Verweis auf den Vorgänger.
Entwicklerdoku: `docs/Schichtbuch.md`, Anwenderhilfe: `hilfe/schichtuebergabebuch.md`.

**Drei Migrationen** (`schichtbuch.0001_initial` – nur neue Tabellen `schichtbuch_*`; `0002_gobd_trigger` – sieben
PostgreSQL-Trigger; `0003_grunddaten` – Nummernkreise `SCHICHTBUCH` (SB-) und `SCHICHTUEBERGABE` (SU-) sowie die
Schichten Früh 06–14, Spät 14–22, Nacht 22–06), **keine neuen `.env`-Variablen, keine neuen Pakete, keine neuen
API-Endpunkte** (`docs/schema.yml` unverändert). Vorhandene Nummernkreise oder Schichten mit gleichem Code werden
nicht überschrieben. Das Rechte-Modul **Schichtübergabebuch** (`schichtbuch`) legt der Modulabgleich beim `migrate`
an. `erp_grunddaten` (bzw. `erp_profile`) ergänzt die Rechte in den Standardprofilen:

| Profil | Rechte *Schichtübergabebuch* |
|---|---|
| Administrator, Fertigungsleitung | alle |
| Leitung | lesen, freigeben |
| Produktion, Instandhaltung, Qualitätsbeauftragter | lesen, anlegen, ändern |
| Nur Lesen | lesen |
| Terminal, Hallenmonitor | keine |

Das Recht **Freigeben** kennzeichnet die **Schichtleitung**: Sie sieht alle Linien und pflegt Schichten und
Linienzuordnungen. Bereits bearbeitete Profile ggf. unter **Verwaltung → Benutzer & Rechte** ergänzen.

```bash
# Native Installation
cd /opt/erp/app && sudo -u erp git pull
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py migrate
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py erp_grunddaten
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py collectstatic --noinput
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py erp_pruefen
sudo systemctl restart erp erp-worker

# Docker Compose
git pull
docker compose -f deploy/docker-compose.prod.yml up -d --build
docker compose -f deploy/docker-compose.prod.yml exec app python manage.py erp_grunddaten
docker compose -f deploy/docker-compose.prod.yml exec app python manage.py erp_pruefen
```

Einrichtung nach dem Update:

1. **Schichtübergabebuch → Schichten:** Schichtzeiten an den Betrieb anpassen (Ende vor Beginn = endet am Folgetag).
   Die **Reihenfolge** bestimmt die Folgeschicht; nach der letzten aktiven Schicht folgt die erste am nächsten Tag.
   Nicht benötigte Schichten auf inaktiv setzen statt löschen.
2. **Schichtübergabebuch → Linienzuordnungen:** Benutzer den Produktionslinien zuordnen, die sie betreuen. Ohne
   Zuordnung sehen Benutzer ohne Schichtleitungsrecht nur linienlose, eigene und ihnen zugewiesene Punkte.
3. **`erp_pruefen`:** Die Ausgabe muss die sieben neuen Trigger `schichtbuch_*` als aktiv melden und die Zeile
   „Prüfsummen Schichtübergabebuch: n geprüft, 0 Fehler“ enthalten.

Hinweise:

- **GoBD-analog:** Freigegebene Eintragsversionen, abgeschlossene Übergaben samt Punkten, Verlauf,
  Lesebestätigungen und Übernahmen sind per Datenbank-Trigger gegen Änderung und Löschung gesperrt; Versionen und
  Übergaben tragen eine SHA-256-Prüfsumme. Die Trigger nicht deaktivieren. Ein Restore aus der Datensicherung
  (§6) übernimmt sie mit.
- **Bearbeitungsstand:** Status und Zuständigkeit eines Eintrags bleiben änderbar; jede Änderung landet mit altem
  und neuem Wert im unveränderlichen Verlauf.
- **Datenschutz:** Namen nur für Ersteller, Zuständige, Lesebestätigungen und Übernahmen. Keine Auswertungen je
  Person. Für den Betriebsrat ggf. in der Verfahrensdokumentation ergänzen.
- **Grenzen:** keine Benachrichtigung per E-Mail oder Push, kein Druck/PDF der Übergabe, keine REST-API; Schichten
  sind unabhängig vom Schichtmodell der Kapazitätsplanung; keine Personalplanung; Störmeldungen werden ohne
  Detailseite verlinkt; Trigger nur für PostgreSQL.

## 51. Produktions-Engpassradar (P6 / Feature A4)

Die neue App **Engpassradar** (`apps/engpassradar`, Menü **Engpassradar**, `/engpassradar/`) zeigt gefährdete
Fertigungsaufträge im gewählten Zeitraum mit Ursache (Material, Kapazität, Freigabe, Termin), Datenquelle mit
Verweis und Datenstand. Unvollständige und veraltete Daten werden gekennzeichnet, fehlende Werte nie als 0
gewertet. Das Radar ist **nur lesend** und verändert keine Planungsdaten.
Entwicklerdoku: `docs/Engpassradar.md`, Anwenderhilfe: `hilfe/engpassradar.md`.

**Keine Migrationen, keine neuen Tabellen, keine neuen `.env`-Variablen, keine neuen Pakete, keine neuen
API-Endpunkte** (`docs/schema.yml` unverändert). Datenquellen sind die vorhandenen Fertigungsaufträge,
Kapazitätsplanung (Belegungen, Schichtmodelle, Betriebskalender, Ausfallzeiten), Lagerbestand, Bestellungen,
Kundenaufträge, Änderungsanträge, Störmeldungen und die Produktionslinien aus §49. Das Rechte-Modul
**Engpassradar** (`engpassradar`, nur Aktion *lesen*) legt der Modulabgleich beim `migrate` an. `erp_grunddaten`
(bzw. `erp_profile`) ergänzt die Rechte in den Standardprofilen:

| Profil | Rechte *Engpassradar* |
|---|---|
| Administrator, Leitung, Nur Lesen | lesen (über die Sammelrechte) |
| Produktion, Fertigungsleitung, Arbeitsvorbereitung, Sachbearbeiter Einkauf, Vertrieb | lesen |
| Terminal, Hallenmonitor, übrige Profile | keine |

Bereits bearbeitete Profile ggf. unter **Verwaltung → Benutzer & Rechte** ergänzen. Verweise auf Datenquellen
erscheinen nur, wenn der Benutzer im Zielmodul lesen darf.

```bash
# Native Installation
cd /opt/erp/app && sudo -u erp git pull
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py migrate          # nur Modulabgleich, keine Migration
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py erp_grunddaten
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py collectstatic --noinput
sudo systemctl restart erp erp-worker

# Docker Compose
git pull
docker compose -f deploy/docker-compose.prod.yml up -d --build
docker compose -f deploy/docker-compose.prod.yml exec app python manage.py erp_grunddaten
```

Standardwerte (optional per Django-Setting `ERP_ENGPASSRADAR_<NAME>` in `config/settings.py` überschreibbar):

| Setting | Standard | Bedeutung |
|---|---|---|
| `ERP_ENGPASSRADAR_HORIZONT_TAGE` | 14 | Standardzeitraum ab heute |
| `ERP_ENGPASSRADAR_MAX_ZEITRAUM_TAGE` | 90 | längster wählbarer Zeitraum |
| `ERP_ENGPASSRADAR_PUFFER_TAGE` | 2 | Mindestpuffer zum End-/Kundentermin |
| `ERP_ENGPASSRADAR_FREIGABE_VORLAUF_TAGE` | 3 | Entwurf mit Start innerhalb dieser Tage = kritisch |
| `ERP_ENGPASSRADAR_VERALTET_TAGE` | 7 | Terminierung älter = veraltet |
| `ERP_ENGPASSRADAR_CACHE_SEKUNDEN` | 120 | Ergebnis-Cache (0 = aus) |
| `ERP_ENGPASSRADAR_MAX_AUFTRAEGE` | 500 | höchstens so viele Aufträge je Auswertung |
| `ERP_ENGPASSRADAR_MAX_BEFUNDE_JE_ART` | 5 | Befunde je Auftrag und Ursache |

Einrichtung nach dem Update:

1. **Kapazitätsplanung:** Aufträge regelmäßig terminieren (bzw. Neuplanung über den Job). Nicht terminierte
   Aufträge erscheinen als „unvollständig“, Terminierungen älter als 7 Tage als „veraltet“.
2. **Produktionslinien (§49):** Für den Linienfilter müssen die Arbeitsplätze den Linien zugeordnet sein.
3. **Stammdaten pflegen:** Endtermine an Fertigungsaufträgen, Liefertermine an Bestell- und Kundenauftragspositionen
   sowie Arbeitsplätze an Arbeitsgängen – fehlende Angaben meldet das Radar als Datenhinweis.

Hinweise:

- **Performance:** Konstante Abfragezahl je Auswertung (≤ 15 je Seite, Test), Ergebnis-Cache 120 s im
  ERP-Kennzahlen-Cache (Redis bzw. lokaler Cache wie §48). Die Seite zeigt den Stand; „Neu berechnen“ umgeht den
  Cache.
- **Datenschutz:** keine Personennamen, keine Auswertung je Person; „Nur meine Aufträge“ filtert nur nach
  Ersteller, Freigebendem und Vertriebszuständigkeit.
- **Grenzen:** Tagesraster der Kapazitätsplanung (keine Uhrzeitprüfung); Material ohne Reservierungen, Chargen-,
  Lagerort- und Sperrbestandsbindung; Entwürfe nur mit Freigabeprüfung; Verantwortlichkeit nur über Ersteller,
  Freigebende und Vertriebszuständige; Schichtübergabebuch und Prüfmittel nicht ausgewertet; höchstens 500 Aufträge
  je Auswertung; keine Benachrichtigung, kein Export, keine REST-API.

## 52. KI-Anbieteranbindung (P6 / Feature B1)

Die neue App **KI-Anbindung** (`apps/ki`, Menü **KI-Anbindung**, `/ki/`) verwaltet Sprachmodell-Anbieter
(**Ollama** lokal, **OpenAI** bzw. OpenAI-kompatible Server, **Azure OpenAI**) hinter einer gemeinsamen
Schnittstelle: Auswahl, Verbindungstest, Freigabe, Deaktivierung, je Anbieter freigegebene **Datenkategorien** und
ein unveränderliches **Übermittlungsprotokoll** (nur Metadaten, nie Inhalte). B1 enthält noch **keine
Anwenderfunktion**, die Daten an eine KI sendet (folgt mit B2–B4). Ohne eingerichteten Anbieter ändert sich am
ERP-Betrieb nichts. Entwicklerdoku: `docs/KI.md`, Anwenderhilfe: `hilfe/ki.md`.

**Migrationen:** `ki.0001_initial` (Tabellen `ki_kianbieter`, `ki_kiprotokoll`) und `ki.0002_protokoll_trigger`
(PostgreSQL-Trigger `ki_protokoll_unveraenderlich`; `erp_pruefen` prüft ihn als Pflicht-Trigger). **Keine neuen
Pakete** (`requests` und `cryptography` sind vorhanden), **keine neuen API-Endpunkte** (`docs/schema.yml`
unverändert), kein Nummernkreis. Das Rechte-Modul **KI-Anbindung** (`ki`; Aktionen *lesen*, *freigeben*,
*loeschen*) legt der Modulabgleich beim `migrate` an; `erp_grunddaten` (bzw. `erp_profile`) ergänzt die Profile:

| Profil | Rechte *KI-Anbindung* |
|---|---|
| Administrator | alle (lesen, freigeben, löschen) |
| Leitung | lesen (Anbieterliste ohne Schlüssel, Protokoll) |
| Nur Lesen und alle übrigen Profile | keine |

```bash
# Native Installation
cd /opt/erp/app && sudo -u erp git pull
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py migrate          # ki 0001 + 0002
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py erp_grunddaten
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py collectstatic --noinput
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py erp_pruefen --ohne-pdf
sudo systemctl restart erp erp-worker

# Docker Compose
git pull
docker compose -f deploy/docker-compose.prod.yml up -d --build                # migrate läuft beim Start
docker compose -f deploy/docker-compose.prod.yml exec app python manage.py erp_grunddaten
docker compose -f deploy/docker-compose.prod.yml exec app python manage.py erp_pruefen --ohne-pdf
```

Neue, optionale Variablen in `.env` (siehe `deploy/.env.example`):

| Variable | Standard | Bedeutung |
|---|---|---|
| `ERP_KI_AKTIV` | `1` | Notschalter: `0` = keinerlei Übermittlung an KI-Dienste (auch kein Verbindungstest) |
| `ERP_KI_SCHLUESSEL` / `ERP_KI_SCHLUESSEL_FILE` | leer | Fernet-Schlüssel für die API-Schlüssel in der DB; kommagetrennt = Rotation; leer = aus `DJANGO_SECRET_KEY` abgeleitet |
| `ERP_KI_SPERRE_SEKUNDEN` | `60` | Anbieter nach Zeitüberschreitung/Netzwerk-/Serverfehler so lange überspringen (0 = aus) |
| `ERP_KI_MAX_ZEICHEN` | `50000` | Höchstumfang einer Anfrage in Zeichen (0 = ohne Grenze) |

Empfehlung: einen eigenen `ERP_KI_SCHLUESSEL` setzen (Erzeugen:
`python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`). Ohne eigenen Schlüssel
werden gespeicherte API-Schlüssel bei einem Wechsel des `DJANGO_SECRET_KEY` unlesbar und müssen neu eingegeben
werden. Noch besser: API-Schlüssel gar nicht in der DB speichern, sondern je Anbieter im Feld „API-Schlüssel aus
Umgebungsvariable“ einen Variablennamen eintragen (z. B. `ERP_KI_OPENAI_KEY`) und den Wert in `.env` bzw. als
systemd-/Docker-Secret hinterlegen (Neustart von `erp` und `erp-worker` nötig). **Schlüssel nie in Git.**

### Ollama (lokal, empfohlen für personenbezogene Daten)

```bash
# Auf dem ERP-Server oder einem Server im Firmennetz (GPU empfohlen, CPU geht für kleine Modelle)
curl -fsSL https://ollama.com/install.sh | sh
ollama pull llama3.1:8b                       # Modell nach Bedarf, z. B. qwen2.5:7b, mistral
# Läuft Ollama auf einem anderen Rechner: OLLAMA_HOST=0.0.0.0 setzen und den Port 11434 nur für den ERP-Server öffnen
```

Docker Compose: optional einen Dienst ergänzen (eigene Datei `deploy/docker-compose.override.yml`, nicht Teil des
Repos):

```yaml
services:
  ollama:
    image: ollama/ollama
    restart: unless-stopped
    volumes: [ollama:/root/.ollama]
volumes:
  ollama:
```

Im ERP dann Adresse `http://ollama:11434` (Docker) bzw. `http://localhost:11434` (nativ), Verarbeitungsort
**Lokal**. Modell vorher laden: `docker compose exec ollama ollama pull llama3.1:8b`.

### OpenAI bzw. Azure OpenAI

- **OpenAI:** API-Schlüssel im OpenAI-Konto anlegen (Projektschlüssel mit Ausgabenlimit empfohlen). Im ERP Art
  *OpenAI*, Adresse leer (= `https://api.openai.com/v1`), Modell z. B. `gpt-4o-mini`, Verarbeitungsort
  **Drittland** (bzw. EU bei vertraglich vereinbarter EU-Datenresidenz).
- **Azure OpenAI:** Ressource in einer EU-Region anlegen, ein Modell als *Deployment* bereitstellen. Im ERP Art
  *Azure OpenAI*, Adresse `https://<ressource>.openai.azure.com`, Modell = **Deployment-Name**, API-Version
  `2024-10-21` (Standard), Schlüssel aus „Schlüssel und Endpunkt“, Verarbeitungsort **EU**.
- Ausgehende HTTPS-Verbindungen vom ERP-Server zu `api.openai.com` bzw. `*.openai.azure.com` (Port 443) in der
  Firewall/Proxy erlauben. Ein HTTP-Proxy wird über die üblichen Variablen `HTTPS_PROXY`/`NO_PROXY` berücksichtigt.

### Einrichtung nach dem Update

1. Als Administrator **KI-Anbindung → Anbieter anlegen**; Verbindungsdaten und freigegebene Datenkategorien
   eintragen (Standard: keine Kategorie). Neue Anbieter sind **inaktiv**.
2. **Verbindung testen** (feste Prüffrage ohne ERP-Daten) und bei Erfolg **Freigeben**. Ändern sich später Verbindungsdaten,
   wird der Anbieter automatisch deaktiviert und muss neu getestet und freigegeben werden.
3. **Datenschutz:** Personenbezogene Kategorien (Belege, Geschäftspartner, Finanzen, Dokumente & E-Mails) an
   externe Dienste erst nach geprüfter Auftragsverarbeitung (AVV, ggf. Drittlandtransfer/DSFA) freigeben – das
   System erzwingt die Bestätigung. Personaldaten nur an lokal betriebene Anbieter. Betriebsrat einbinden, sobald
   KI-Funktionen für Beschäftigte eingeführt werden (B2 ff.).

Hinweise:

- **Ausfallsicherheit:** Verbindungsaufbau höchstens 5 s, Zeitlimit je Anbieter (Standard 30 s); danach Störungssperre
  60 s. Die Sperre liegt im Django-Cache (mit Datei- oder Redis-Cache von allen Workern geteilt, `ERP_CACHE_BACKEND`, siehe §13).
  Seitenaufrufe des ERP lösen keine KI-Anfragen aus.
- **Protokoll:** `ki_kiprotokoll` ist unveränderlich (Trigger) und wächst mit jeder Übermittlung; keine
  automatische Löschung – Aufbewahrungsfrist fachlich festlegen. Inhalte von Anfragen/Antworten werden nicht
  gespeichert (nur SHA-256).
- **Grenzen:** noch keine Anwenderfunktion (B2–B4), kein Streaming, keine Embeddings/RAG, keine REST-API; nur gegen
  Attrappen getestet (nicht gegen echte Dienste); keine Kostenerfassung; Azure nur mit API-Schlüssel (keine
  Entra-ID); Trigger nur für PostgreSQL.

## 53. Lesender KI-Assistent (P6 / Feature B2)

Die neue App **KI-Assistent** (`apps/assistent`, Menü **KI-Assistent**, `/assistent/`) beantwortet Fragen in
natürlicher Sprache zur Hilfe und zu ERP-Daten, die der angemeldete Benutzer ohnehin lesen darf – mit
Quellenverweisen, Datenstand und Kennzeichnung unbelegter Aussagen. Der Assistent ist **rein lesend** (keine
Buchungen/Statuswechsel, keine freie SQL) und sendet nur über die KI-Anbindung (§52) an **freigegebene Anbieter** in
deren **freigegebenen Datenkategorien**. Ohne freigegebenen Anbieter zeigt er nur die gefundenen Quellen.
Entwicklerdoku: `docs/KI.md` (Abschnitt „KI-Assistent (B2)“), Anwenderhilfe: `hilfe/assistent.md`.

**Migrationen:** `assistent.0001_initial` (Tabelle `assistent_assistentanfrage`) und `assistent.0002_anfrage_trigger`
(PostgreSQL-Trigger `assistent_anfrage_unveraenderlich`; `erp_pruefen` prüft ihn als Pflicht-Trigger, danach
83 Pflicht-Trigger). **Keine neuen Pakete**, **keine neuen API-Endpunkte** (`docs/schema.yml` unverändert), kein
Nummernkreis. Das Rechte-Modul **KI-Assistent** (`assistent`; Aktionen *lesen*, *freigeben*) legt der Modulabgleich
beim `migrate` an; `erp_grunddaten` (bzw. `erp_profile`) ergänzt die Profile:

| Profil | Rechte *KI-Assistent* |
|---|---|
| Administrator | alle |
| Leitung | lesen, freigeben (Anfrageprotokoll aller Benutzer) |
| Sachbearbeiter Einkauf, Vertrieb, Produktion, Fertigungsleitung, Instandhaltung, Qualitätsbeauftragter, Arbeitsvorbereitung, Lagerist, Buchhaltung, Nur Lesen | lesen |
| Terminal, Hallenmonitor, Betriebsrat, Portal-, Gefahrgut-, Preis- und Vertragsverwaltung | keine |

Was der Assistent liest, hängt zusätzlich von den **Fachmodulrechten** ab (z. B. Kundenaufträge nur mit *Vertrieb
lesen*). Bestehende Benutzer mit individuellen Rechten erhalten das Modul nicht automatisch – bei Bedarf unter
Verwaltung → Benutzer/Gruppen zuweisen.

```bash
# Native Installation
cd /opt/erp/app && sudo -u erp git pull
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py migrate          # assistent 0001 + 0002
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py erp_grunddaten
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py collectstatic --noinput
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py erp_pruefen --ohne-pdf
sudo systemctl restart erp erp-worker

# Docker Compose
git pull
docker compose -f deploy/docker-compose.prod.yml up -d --build                # migrate läuft beim Start
docker compose -f deploy/docker-compose.prod.yml exec app python manage.py erp_grunddaten
docker compose -f deploy/docker-compose.prod.yml exec app python manage.py erp_pruefen --ohne-pdf
```

Neue, optionale Variablen in `.env` (siehe `deploy/.env.example`):

| Variable | Standard | Bedeutung |
|---|---|---|
| `ERP_ASSISTENT_LIMIT_MINUTE` | `10` | Fragen je Benutzer und Minute (0 = ohne Grenze) |
| `ERP_ASSISTENT_LIMIT_TAG` | `200` | Fragen je Benutzer und Tag (0 = ohne Grenze) |
| `ERP_ASSISTENT_MAX_FRAGE` | `1000` | Höchstlänge einer Frage in Zeichen |
| `ERP_ASSISTENT_MAX_QUELLEN` | `12` | höchstens so viele Quellen je Antwort |
| `ERP_ASSISTENT_FRAGEN_SPEICHERN` | `0` | `1` = Fragetext im Anfrageprotokoll speichern; sonst nur SHA-256 und Länge |

### Einrichtung nach dem Update

1. Unter **KI-Anbindung** (§52) einen Anbieter freigeben und die Datenkategorien festlegen, die der Assistent nutzen
   darf: *Hilfetexte* (Hilfefragen), *Artikel*, *Produktion*, *Lager* (Fertigung, Engpassradar, Kennzahlen,
   Kalkulation), *Belege* (Kunden-/Bestellaufträge, Retouren – personenbezogen, extern nur mit AVV). Finanzen,
   Personal und Dokumente/E-Mails nutzt der Assistent nicht.
2. Fehlt einem Anbieter eine Kategorie, übermittelt der Assistent nur die erlaubten Quellen (Hinweis in der
   Antwort) oder gar nichts und zeigt dann nur die Quellen an.
3. **Datenschutz/Betriebsrat:** Das Anfrageprotokoll enthält Benutzer, Zeitpunkt und verwendete Quellen
   (Leistungs-/Verhaltenskontrolle denkbar, § 87 Abs. 1 Nr. 6 BetrVG). Einsicht in alle Anfragen nur mit Recht
   *freigeben*; Fragetexte werden standardmäßig nicht gespeichert. Einführung mit Betriebsrat und
   Datenschutzbeauftragtem abstimmen.

Hinweise:

- **Rate-Limit:** liegt im Django-Cache (`ERP_CACHE_BACKEND`, §13). Mit Datei- oder Redis-Cache gilt es für alle
  Worker gemeinsam, mit dem lokalen Cache je Prozess.
- **Schreibschutz:** Die Quellensammlung läuft auf PostgreSQL in einer schreibgeschützten Transaktion; geschrieben
  werden nur das Anfrageprotokoll und das KI-Übermittlungsprotokoll.
- **Protokoll:** `assistent_assistentanfrage` ist unveränderlich (Trigger) und wächst mit jeder Frage; keine
  automatische Löschung – Aufbewahrungsfrist fachlich festlegen.
- **Grenzen:** Einzelfragen ohne Chatverlauf/Streaming; Quellensuche über Stichworte, Nummern und feste Regeln (keine
  Embeddings); keine DMS-/E-Mail-, Finanz- oder Personaldaten; keine REST-API; nur gegen gemockte KI getestet –
  Antwortqualität hängt vom Modell ab; Trigger und Schreibschutz nur für PostgreSQL.

## 54. Personalstammdaten und Vertragsverläufe (P6 / Feature C1)

Die neue App **Personal** (`apps/personal`, Menü **Personal**, `/personal/`) führt Personalakten zum
Mitarbeiterstamm, **historisierte Vertrags- und Entgeltstände** mit „gültig ab“, Art und Quelle der Änderung
(Stichtags- und Wissensstandsabfrage, Korrektur nur als neuer Stand), **Personalunterlagen** mit Fristen und
Aufbewahrungsfrist, ein **unveränderliches Änderungsprotokoll** (Hash-Kette) und den Mitarbeiterbereich
**Meine Personaldaten** (`/personal/meine/`, eigene Daten ohne Personal-Recht). Anwenderhilfe: `hilfe/personal.md`;
Datenmodell: `docs/DATENMODELL.md`, Abschnitt „Personalstammdaten und Vertragsverläufe“.

**Migrationen:** `personal.0001_initial` (Tabellen `personal_team`, `personal_arbeitszeitmodell`,
`personal_lohngruppe`, `personal_personalakte`, `personal_vertragsstand`, `personal_personalunterlage`,
`personal_personalprotokoll`), `personal.0002_gobd_trigger` (PostgreSQL-Trigger `personal_vertragsstand_gobd`,
`personal_protokoll_unveraenderlich`, `personal_unterlage_gobd`; `erp_pruefen` prüft sie als Pflicht-Trigger,
danach **86 Pflicht-Trigger**) und `personal.0003_grunddaten` (Nummernkreise `PERSONALVORGANG` „PV-“ und
`PERSONALUNTERLAGE` „PU-“, jahresbezogen; Arbeitszeitmodelle `VZ40` und `TZ20`, nur wenn noch keine vorhanden sind).
`erp_grunddaten` ergänzt die beiden Nummernkreise ebenfalls. **Keine neuen Pakete**, **keine neuen
API-Endpunkte** (`docs/schema.yml` unverändert), **keine neuen `.env`-Variablen** (Mindestlohnprüfung über das
vorhandene `ERP_MINDESTLOHN`, Standard 13,90 €/h).

Drei Rechte-Module legt der Modulabgleich beim `migrate` an; `erp_grunddaten` (bzw. `erp_profile`) ergänzt die
Profile und legt das neue Profil **Personalverwaltung** an:

| Profil | *Personal* (`personal`) | *Personal – Entgelt* (`personal_entgelt`) | *Personalunterlagen* (`personal_unterlagen`) |
|---|---|---|---|
| Administrator | alle | alle | alle |
| Personalverwaltung (neu) | alle | alle | alle |
| Leitung | lesen | lesen | keine |
| alle anderen (inkl. Nur Lesen, Betriebsrat) | keine | keine | keine |

Das Profil *Personalverwaltung* erhält zusätzlich Stammdaten (lesen, anlegen, ändern), Kalkulation, Zeiterfassung
und Berichte lesend. Bestehende Benutzer erhalten die Module nicht automatisch – Personalverantwortliche unter
Verwaltung → Benutzer/Gruppen dem Profil *Personalverwaltung* zuordnen. Für **Meine Personaldaten** muss der
Benutzer im Mitarbeiterstamm (Stammdaten → Mitarbeiter → Benutzer) zugeordnet sein.

```bash
# Native Installation
cd /opt/erp/app && sudo -u erp git pull
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py migrate          # personal 0001–0003
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py erp_grunddaten   # Profil Personalverwaltung, Nummernkreise
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py collectstatic --noinput
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py erp_pruefen --ohne-pdf   # erwartet „Trigger: 86/86“
sudo systemctl restart erp erp-worker

# Docker Compose
git pull
docker compose -f deploy/docker-compose.prod.yml up -d --build                # migrate läuft beim Start
docker compose -f deploy/docker-compose.prod.yml exec app python manage.py erp_grunddaten
docker compose -f deploy/docker-compose.prod.yml exec app python manage.py erp_pruefen --ohne-pdf
```

### Einrichtung nach dem Update

1. Personalverantwortliche dem Profil **Personalverwaltung** zuordnen; Entgelt- und Unterlagenrechte nur gezielt
   vergeben (z. B. Teamleitung: *Personal* lesen ohne Entgelt).
2. Grunddaten pflegen: **Teams**, **Arbeitszeitmodelle** (VZ40/TZ20 anpassen), **Lohngruppen** (Code wie im
   Mitarbeiterstamm, z. B. „LG3“); Kostenstellen kommen aus Kalkulation → Kostenstellen.
3. Je Mitarbeiter eine **Personalakte** anlegen und den aktuellen Vertrag als ersten Stand erfassen (Art *Eintritt*,
   Quelle z. B. *Übernahme aus Altdaten*) und freigeben. Die Freigabe überträgt Lohngruppe, Stundenlohn (nur bei
   Stundenlohn) und Aktiv-Kennzeichen in den Mitarbeiterstamm (Akkord/Zeiterfassung nutzen diese Werte weiter).
4. Stände mit künftigem „gültig ab“ wirken erst ab diesem Tag: am Stichtag auf der Personalübersicht
   **Mitarbeiterstamm abgleichen** ausführen (ein automatischer Nachtlauf ist noch nicht eingerichtet).

### Datenschutz, Aufbewahrung, Betriebsrat (vor dem Produktivbetrieb klären)

Die Agenda verlangt vor dem Produktivbetrieb: **Datenschutzkonzept, Betriebsvereinbarung, Aufbewahrungsfristen**.
Diese fachlich-rechtlichen Festlegungen trifft die Software nicht; sie stellt die Mechanismen bereit:

- **Zugriff:** drei getrennte Rechte (Akte/Vertrag, Entgelt, Unterlagen). Entgeltwerte sind ohne Recht weder in
  Oberfläche noch Protokoll sichtbar (`***`); Downloads werden protokolliert.
- **KI:** Personaldaten gehören zur KI-Datenkategorie *Personal* (nur lokale Anbieter, §52); der KI-Assistent (§53)
  liest keine Personaldaten.
- **Audit-Log:** Personalakte, Vertragsstände, Unterlagen und Protokoll stehen nicht im allgemeinen Audit-Log,
  sondern nur im Personalprotokoll (Datensparsamkeit); Grunddaten (Teams, Arbeitszeitmodelle, Lohngruppen) schon.
- **Aufbewahrung/Löschung – Vorschlag als Ausgangspunkt für das Löschkonzept** (vom Datenschutzbeauftragten zu
  bestätigen): Lohnrelevante Unterlagen und Vertragsstände 6 Jahre (§ 257 HGB, § 147 AO; Lohnkonto § 41 EStG),
  sonstige Personalunterlagen in der Regel bis 3 Jahre nach Austritt (Verjährung § 195 BGB), Bewerbungsunterlagen
  abgelehnter Bewerber höchstens 6 Monate. Je Unterlage wird **„Aufbewahren bis“** gesetzt; löschbar ist sie erst
  danach (Trigger), leer = unbefristet. **Vertragsstände und Protokoll sind bewusst nicht löschbar** (GoBD-analog);
  eine Löschung/Anonymisierung ganzer Akten nach Fristablauf ist noch nicht umgesetzt und muss vor dem
  Produktivbetrieb im Löschkonzept geregelt werden (ggf. Folgefeature).
- **Betriebsrat:** Personalakten sind keine Leistungs-/Verhaltenskontrolle; die Einführung (insbesondere
  Mitarbeiterbereich und Protokollierung von Zugriffen) mit dem Betriebsrat abstimmen.

Hinweise:

- **Unveränderlichkeit:** Freigegebene Vertragsstände sind per Trigger weder änderbar noch löschbar; der Trigger
  prüft bei der Freigabe Vorgangsnummer und SHA-256-Prüfsumme über alle fachlichen Felder. Unterlagen: Datei,
  Prüfsumme, Nummer, Kategorie, Titel unveränderlich, Aufbewahrungsfrist nur verlängerbar.
- **Dateien:** Personalunterlagen liegen unter `MEDIA_ROOT/personal/` und werden nur über die rechtegeprüfte Ansicht
  ausgeliefert (wie das Belegarchiv: `/media/` liefert Caddy nie direkt aus – bei abweichender Webserver-
  Konfiguration sicherstellen). Das Verzeichnis ist Teil der Media-Sicherung (§6 Datensicherung).
- **Grenzen:** keine Lohnabrechnung (C4/C5), keine Anträge im Mitarbeiterbereich (nur Anzeige), kein automatischer
  Nachtlauf für den Abgleich, keine REST-API, keine Anonymisierung ausgeschiedener Mitarbeiter, Trigger nur für
  PostgreSQL.

## 55. Qualifikationsmatrix und Unterweisungen (P6 / Feature C2)

Die neue App **Qualifikationen** (`apps/qualifikationen`, Menü **Qualifikationen**, `/qualifikationen/`) führt einen
**Katalog** aus Qualifikationen, Pflichtunterweisungen und Berechtigungen mit Standard-Gültigkeit, **Anforderungen je
Arbeitsplatz** (Pflicht/empfohlen, Mindestanzahl), **Nachweise je Person** mit Gültigkeitszeitraum (Entwurf →
Freigabe → unveränderlich; Korrektur und Widerruf nur als neuer Nachweis), die **Qualifikationsmatrix**, die
**Verlängerungsplanung** (Fristen), **Schulungen und Unterweisungen** mit Teilnehmerliste, druckbarer
Unterschriftenliste und Abschluss (erzeugt die Nachweise), ein **unveränderliches Qualifikationsprotokoll**
(Hash-Kette) und den Mitarbeiterbereich **Meine Qualifikationen** (`/qualifikationen/meine/`, ohne Modulrecht).
Anwenderhilfe: `hilfe/qualifikationen.md`; Datenmodell: `docs/DATENMODELL.md`, Abschnitt „Qualifikationsmatrix und
Unterweisungen".

**Migrationen:** `qualifikationen.0001_initial` (Tabellen `qualifikationen_qualifikation`,
`qualifikationen_anforderung`, `qualifikationen_schulung`, `qualifikationen_teilnahme`, `qualifikationen_nachweis`,
`qualifikationen_qualifikationsprotokoll`), `qualifikationen.0002_gobd_trigger` (PostgreSQL-Trigger
`qualifikationen_nachweis_gobd`, `qualifikationen_schulung_gobd`, `qualifikationen_teilnahme_gobd`,
`qualifikationen_protokoll_unveraenderlich`; `erp_pruefen` prüft sie als Pflicht-Trigger, danach **90
Pflicht-Trigger**) und `qualifikationen.0003_grunddaten` (Nummernkreise `QUALINACHWEIS` „QN-" und `SCHULUNG` „SCH-",
jahresbezogen; Beispielkatalog, nur wenn der Katalog leer ist). `erp_grunddaten` ergänzt die beiden Nummernkreise
ebenfalls. Abhängigkeit: `personal` (C1, Team-Filter der Matrix). **Keine neuen Pakete**, **keine neuen
API-Endpunkte** (`docs/schema.yml` unverändert), **keine neuen `.env`-Variablen**.

**Beispielkatalog (Standardwerte, vom Betrieb zu prüfen):**

| Code | Bezeichnung | Art | Gültigkeit | Vorlauf |
|---|---|---|---|---|
| `UW-ARBSCH` | Unterweisung Arbeitsschutz (jährlich; § 12 ArbSchG, DGUV V1) | Pflichtunterweisung | 12 Monate | 30 Tage |
| `EH` | Ersthelfer/in (DGUV V1 § 26) | Qualifikation | 24 Monate | 60 Tage |
| `STAPLER` | Fahrausweis Flurförderzeuge (Stapler, DGUV G 308-001) | Berechtigung | unbefristet | 60 Tage |
| `UW-STAPLER` | Unterweisung Flurförderzeuge (jährlich, DGUV V68) | Pflichtunterweisung | 12 Monate | 30 Tage |
| `BSH` | Brandschutzhelfer/in (ASR A2.2) | Qualifikation | 36 Monate | 60 Tage |

Die Fristen sind übliche Richtwerte, **keine Rechtsauskunft**; maßgeblich sind Gefährdungsbeurteilung, Fachkraft für
Arbeitssicherheit und Berufsgenossenschaft. Einträge können geändert oder deaktiviert werden (Qualifikationen →
Grunddaten → Qualifikationskatalog); Anforderungen je Arbeitsplatz legt der Betrieb selbst an (es werden keine vorbelegt).

Das Rechte-Modul *Qualifikationen* (`qualifikationen`) legt der Modulabgleich beim `migrate` an; `erp_grunddaten`
(bzw. `erp_profile`) ergänzt die Profile. Es ist personenbezogen und daher **nicht** in *Nur Lesen* enthalten:

| Profil | *Qualifikationen* (`qualifikationen`) |
|---|---|
| Administrator, Personalverwaltung | alle |
| Fertigungsleitung | lesen, anlegen, ändern, freigeben (Schulungen planen und abschließen) |
| Qualitätsbeauftragter | lesen, anlegen, ändern (Nachweise erfassen, Freigabe durch Berechtigte) |
| Leitung | lesen, freigeben |
| alle anderen (inkl. Produktion, Terminal, Hallenmonitor, Nur Lesen, Betriebsrat) | keine |

Rechte: *lesen* = Matrix, Fristen, Nachweise, Schulungen; *anlegen* = Nachweis-Entwürfe, Schulungen planen, Katalogeinträge und
Anforderungen anlegen; *ändern* = Katalog, Anforderungen, Entwürfe/geplante Schulungen, Absage; *freigeben* = Nachweise freigeben/korrigieren/widerrufen,
Schulungen abschließen, Protokoll einsehen; *löschen* = Nachweis-Entwürfe und unbenutzte Katalogeinträge/Anforderungen löschen. Bestehende Benutzer
erhalten das Modul nur über ihr Profil; für **Meine Qualifikationen** muss der Benutzer im Mitarbeiterstamm
zugeordnet sein.

```bash
# Native Installation
cd /opt/erp/app && sudo -u erp git pull
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py migrate          # qualifikationen 0001–0003
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py erp_grunddaten   # Profilrechte, Nummernkreise
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py collectstatic --noinput
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py erp_pruefen --ohne-pdf   # erwartet „Trigger: 90/90"
sudo systemctl restart erp erp-worker

# Docker Compose
git pull
docker compose -f deploy/docker-compose.prod.yml up -d --build                # migrate läuft beim Start
docker compose -f deploy/docker-compose.prod.yml exec app python manage.py erp_grunddaten
docker compose -f deploy/docker-compose.prod.yml exec app python manage.py erp_pruefen --ohne-pdf
```

### Einrichtung nach dem Update

1. Verantwortliche über ihr Profil berechtigen (siehe Tabelle); angepasste Profile erhalten das neue Modul nur, wenn
   es für sie noch nie konfiguriert wurde – sonst unter Verwaltung → Gruppen ergänzen.
2. **Katalog** (Grunddaten → Qualifikationskatalog) prüfen (Gültigkeit und Vorlauf an die eigene Gefährdungsbeurteilung anpassen, eigene Einträge
   ergänzen).
3. **Anforderungen je Arbeitsplatz** anlegen (Pflicht/empfohlen, Mindestanzahl für die Abdeckungsampel).
4. **Bestehende Nachweise** übernehmen: je Person und Qualifikation einen Nachweis mit Quelle *Übernahme aus Altdaten*,
   dem tatsächlichen Erwerbs- und Ablaufdatum und ggf. dem Scan erfassen und freigeben.
5. Optional im **Hallenmonitor** das Widget *Qualifikationsabdeckung* hinzufügen (anonym, ohne Namen).

### Datenschutz, Betriebsrat, Produktion

- **Personenbezug:** Qualifikationen und Unterweisungsnachweise sind Beschäftigtendaten (§ 26 BDSG). Die Matrix ist
  nur mit dem Recht *Qualifikationen* sichtbar; Dateiabrufe werden protokolliert. Nachweise, Schulungen und Protokoll
  stehen nicht im allgemeinen Audit-Log, sondern nur im Qualifikationsprotokoll.
- **Produktionsanzeige nur das Nötige:** Der Hallenmonitor zeigt je Arbeitsplatz nur die *Anzahl* einsetzbarer Personen
  gegen die Mindestanzahl (ohne Namen, ohne Ablaufdaten). Das BDE-Terminal zeigt nach einer Buchung nur der buchenden
  Person selbst einen Hinweis, wenn für den angestempelten Arbeitsplatz eine Pflichtqualifikation fehlt, abgelaufen ist
  oder bald abläuft – **die Buchung wird nie verhindert** (keine automatische Sperre; Fehler im Hinweis werden nur
  protokolliert).
- **KI:** Qualifikationsdaten gehören zur KI-Datenkategorie *Personal* (nur lokale Anbieter, §52); der KI-Assistent
  (§53) hat keine Quelle für dieses Modul.
- **Betriebsrat:** Die Qualifikationsmatrix ist kein Instrument der Leistungs- oder Verhaltenskontrolle; Einführung,
  Terminal-Hinweis und Hallenmonitor-Widget sind dennoch mit dem Betriebsrat abzustimmen (§ 87 Abs. 1 Nr. 6 und 7,
  § 96 ff. BetrVG – Berufsbildung). Das Profil *Betriebsrat* erhält standardmäßig keinen Zugriff.
- **Aufbewahrung:** Freigegebene Nachweise und abgeschlossene Schulungen sind per Trigger nicht löschbar
  (Nachweispflicht über Unterweisungen, GoBD-analog). Eine Löschung/Anonymisierung nach Austritt ist noch nicht
  umgesetzt und im Löschkonzept (§54) zu regeln.

Hinweise:

- **Unveränderlichkeit:** Der Trigger prüft bei der Freigabe Nachweisnummer und SHA-256-Prüfsumme über alle
  fachlichen Felder; danach sind Nachweise weder änderbar noch löschbar. Schulungen und ihre Teilnehmerliste sind nach
  Abschluss oder Absage unveränderlich.
- **Dateien:** Nachweisdateien (höchstens 20 MB) liegen unter `MEDIA_ROOT/qualifikationen/` und werden nur über die
  rechtegeprüfte Ansicht ausgeliefert; das Verzeichnis ist Teil der Media-Sicherung (§6 Datensicherung).
- **Grenzen:** keine Schichtplanung (C3 nutzt später `services.abdeckung`/`status_am`), keine Sperre am Terminal,
  keine automatischen E-Mails an Mitarbeiter (Hinweise auf Startseite und in der Fristenübersicht), keine Wirksamkeits-
  kontrolle/E-Learning, keine REST-API, keine Löschung nach Austritt, Trigger nur für PostgreSQL.


## 56. Schicht- und Personalplanung (P6 / Feature C3)

Die neue App **Schichtplanung** (`apps/schichtplanung`, Menü **Schichtplanung**, `/schichtplanung/`) plant Personal je
**Produktionslinie** (aus dem Hallenmonitor) und **Schicht** (Früh/Spät/Nacht aus dem Schichtübergabebuch, Feature A3):
**Besetzungsbedarf** (Mindestbesetzung je Linie/Schicht, optional je Arbeitsplatz und Wochentag), **Schichtmodelle**
(wiederkehrende Folgen, z. B. Wechselschicht) mit **Zuordnungen** je Person, **Schichtpläne** mit dem Ablauf
*erstellen → prüfen → freigeben* (Versionen, unveränderlich nach Freigabe), **Warnungen** (Mindestbesetzung,
Arbeitszeitgesetz mit Paragraph, Abwesenheit, Doppeleinsatz, Pflichtqualifikation aus C2), **Abwesenheiten** mit
Antrag und Genehmigung, **Schichttausch** mit Freigabe, den **Soll/Ist-Vergleich** gegen die Zeiterfassung (nur
zusammengefasst je Tag und Schicht), ein **unveränderliches Schichtplanprotokoll** (Hash-Kette) und den
Mitarbeiterbereich **Mein Dienstplan** (`/schichtplanung/mein/`, nur lesend, ohne Modulrecht). Anwenderhilfe:
`hilfe/schichtplanung.md`; Datenmodell: `docs/DATENMODELL.md`, Abschnitt „Schicht- und Personalplanung".

**Migrationen:** `schichtplanung.0001_initial` (Tabellen `schichtplanung_bedarf`, `schichtplanung_schichtmodell`,
`schichtplanung_modellzuordnung`, `schichtplanung_plan`, `schichtplanung_einsatz`, `schichtplanung_abwesenheit`,
`schichtplanung_tausch`, `schichtplanung_schichtplanprotokoll`), `schichtplanung.0002_gobd_trigger` (PostgreSQL-Trigger
`schichtplanung_plan_gobd`, `schichtplanung_einsatz_gobd`, `schichtplanung_protokoll_unveraenderlich`; `erp_pruefen`
prüft sie als Pflicht-Trigger, danach **93 Pflicht-Trigger**, außerdem Hash-Kette und Plan-Prüfsummen) und
`schichtplanung.0003_grunddaten` (Nummernkreis `SCHICHTPLAN` „SP-", jahresbezogen; drei Beispiel-Schichtmodelle, nur
wenn noch keine Modelle existieren und die Schichten `F`/`S`/`N` vorhanden sind). `erp_grunddaten` ergänzt den
Nummernkreis ebenfalls. Abhängigkeiten: `schichtbuch` (Schichten), `hallenmonitor` (Linien), `stammdaten`
(Mitarbeiter, Arbeitsplätze), `zeiterfassung` (Soll/Ist, Paragraphen der ArbZG-Regeln); `qualifikationen` (C2) wird
nur genutzt, wenn installiert. Die zusätzliche App `apps.schichtplanung_abwesenheit` hat keine Tabellen, sie
registriert nur das eigene Rechte-Modul. **Keine neuen Pakete**, **keine neuen API-Endpunkte** (`docs/schema.yml`
unverändert), **keine neuen `.env`-Variablen** (Feiertage über das bestehende `ERP_FEIERTAGE_LAND`).

**Beispiel-Schichtmodelle (Standardwerte, vom Betrieb zu prüfen):**

| Code | Bezeichnung | Folge |
|---|---|---|
| `F5` | Tagdienst Früh (Mo–Fr) | 1 Woche: F F F F F – – |
| `WS2` | Wechselschicht Früh/Spät (2 Wochen) | Woche 1 Früh, Woche 2 Spät, jeweils Mo–Fr |
| `3S` | Dreischicht Früh/Spät/Nacht (3 Wochen, Mo–Fr) | Woche 1 Früh, Woche 2 Spät, Woche 3 Nacht |

Ein **Besetzungsbedarf** wird nicht vorbelegt; die Mindestbesetzung legt der Betrieb je Linie und Schicht selbst fest.

Die Rechte-Module *Schichtplanung* (`schichtplanung`) und *Schichtplanung – Abwesenheiten*
(`schichtplanung_abwesenheit`) legt der Modulabgleich beim `migrate` an; `erp_grunddaten` (bzw. `erp_profile`)
ergänzt die Profile. Beide sind personenbezogen und daher **nicht** in *Nur Lesen* enthalten:

| Profil | *Schichtplanung* | *Schichtplanung – Abwesenheiten* |
|---|---|---|
| Administrator, Personalverwaltung | alle | alle |
| Fertigungsleitung | alle | keine (sieht im Plan nur „abwesend") |
| Leitung | lesen, freigeben | lesen |
| alle anderen (inkl. Produktion, Terminal, Hallenmonitor, Nur Lesen, Betriebsrat) | keine | keine |

Rechte *Schichtplanung*: *lesen* = Pläne, Raster, Warnungen, Tausch, Grunddaten, Druckansicht; *anlegen* = Pläne
anlegen, Einsätze erfassen/erzeugen, prüfen, Tausch beantragen; *ändern* = Planköpfe, Grunddaten, neue Version;
*freigeben* = Pläne freigeben, Tausch entscheiden, Soll/Ist, Protokoll; *löschen* = Plan-Entwürfe, Einsätze von
Entwürfen, Grunddaten. Rechte *Abwesenheiten*: *lesen* = Art und Grund einsehen; *anlegen/ändern* = erfassen,
bearbeiten, stornieren; *freigeben* = genehmigen/ablehnen. Für **Mein Dienstplan** muss der Benutzer im
Mitarbeiterstamm zugeordnet sein.

```bash
# Native Installation
cd /opt/erp/app && sudo -u erp git pull
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py migrate          # schichtplanung 0001–0003
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py erp_grunddaten   # Profilrechte, Nummernkreis SP-
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py collectstatic --noinput
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py erp_pruefen --ohne-pdf   # erwartet „Trigger: 93/93"
sudo systemctl restart erp erp-worker

# Docker Compose
git pull
docker compose -f deploy/docker-compose.prod.yml up -d --build                # migrate läuft beim Start
docker compose -f deploy/docker-compose.prod.yml exec app python manage.py erp_grunddaten
docker compose -f deploy/docker-compose.prod.yml exec app python manage.py erp_pruefen --ohne-pdf
```

### Einrichtung nach dem Update

1. Verantwortliche über ihr Profil berechtigen (siehe Tabelle); angepasste Profile erhalten die neuen Module nur, wenn
   sie für sie noch nie konfiguriert wurden – sonst unter Verwaltung → Gruppen ergänzen.
2. **Schichten** (Schichtübergabebuch → Schichten: Beginn/Ende) und **Linien** (Hallenmonitor → Linien) prüfen; die
   Beispielmodelle werden nur angelegt, wenn die Schichten mit den Codes `F`, `S` und `N` beim Migrieren existieren.
3. **Besetzungsbedarf** je Linie und Schicht anlegen (Mindestbesetzung, Wochentage, ggf. „auch an Feiertagen").
4. **Schichtmodelle** prüfen/ergänzen und **Zuordnungen** je Person anlegen („Gültig ab" = Tag 1 der Folge, bei
   Wochenrhythmus ein Montag).
5. Bekannte **Abwesenheiten** (genehmigter Urlaub) durch die Personalverwaltung erfassen, bevor der erste Plan erzeugt
   wird; Benutzerkonten im Mitarbeiterstamm verknüpfen, damit **Mein Dienstplan** funktioniert.

### Datenschutz, Betriebsrat, Arbeitszeitgesetz

- **Personenbezug:** Schichtpläne, Abwesenheiten und Soll/Ist sind Beschäftigtendaten (Art. 88 DSGVO, § 26 BDSG).
  Art und Grund einer Abwesenheit sieht nur, wer das Recht *Schichtplanung – Abwesenheiten* hat; Plan, Warnungen und
  Druck zeigen nur „abwesend". Bei Arbeitsunfähigkeit keine Diagnose erfassen. Planungsdaten stehen nicht im
  allgemeinen Audit-Log, sondern im Schichtplanprotokoll (Abwesenheiten dort ohne Art und Grund).
- **Keine Auswertungen je Person:** keine Fehlzeiten-, Krankheits- oder Tauschstatistik; Soll/Ist nur aggregiert je
  Tag und Schicht, jeder Abruf wird protokolliert.
- **Betriebsrat:** Die Einführung ist mitbestimmungspflichtig (§ 87 Abs. 1 Nr. 2 BetrVG – Lage der Arbeitszeit,
  Nr. 6 – technische Einrichtungen). Vor dem Produktivbetrieb Betriebsvereinbarung abschließen und die
  Datenschutz-Folgenabschätzung prüfen. Das Profil *Betriebsrat* erhält standardmäßig keinen Zugriff.
- **KI:** Schichtpläne und Abwesenheiten gehören zur KI-Datenkategorie *Personal* (nur lokale Anbieter, §52); der
  KI-Assistent (§53) hat keine Quelle für dieses Modul.
- **Arbeitszeitgesetz:** Die Warnungen (§ 3, § 4, § 5, § 9 ArbZG) sind Hinweise auf Basis des Plans, **keine Sperre
  und keine rechtliche Prüfung**. Nicht abgedeckt: Ausgleichszeitraum (§ 3 Satz 2), tarifliche Abweichungen (§ 7),
  Ausnahmen nach §§ 10–15, Jugendarbeitsschutz, Mutterschutz.

Hinweise:

- **Unveränderlichkeit:** Bei der Freigabe erhält der Plan Nummer und SHA-256-Prüfsumme über Kopf und Einsätze; der
  Trigger sperrt danach Plan und Einsätze (einzige Ausnahme: Übergang auf *Ersetzt* durch eine neue Version).
  Änderungen nach der Freigabe nur über genehmigten Schichttausch oder neue Version. Je Linie und Tag ist nur ein Plan
  freigegeben.
- **Rückbau:** `migrate schichtplanung zero` entfernt Tabellen und Trigger (nur vor Produktivnutzung; freigegebene
  Pläne sind aufbewahrungspflichtig) – danach erwartet `erp_pruefen` wieder 90 Trigger nur mit dem alten Stand.
- **Grenzen:** keine automatische Optimierung/Besetzungsvorschläge, kein Self-Service-Urlaubsantrag (Erfassung durch
  die Personalverwaltung), ein Tausch je Einsatz, Plan höchstens 62 Tage, keine Lohn-/Zuschlagsberechnung, keine
  REST-API, keine E-Mail-Benachrichtigungen, Trigger nur für PostgreSQL.

## 57. Lohnvorbereitung und externe Übergabe (P6 / Feature C4)

Die neue App **Lohnvorbereitung** (`apps/lohnvorbereitung`, Menü **Lohnvorbereitung**, `/lohnvorbereitung/`) bereitet
je Monat die abrechnungsrelevanten Daten auf und übergibt sie an das Lohnbüro bzw. den Steuerberater: **Lohnperiode**
mit dem Ablauf *anlegen → ermitteln → Prüfung abschließen → freigeben* (Vier-Augen-Prinzip, danach unveränderlich mit
SHA-256-Prüfsumme, Korrekturen über neue Versionen), **Bewegungen** je Person und Lohnart (Arbeitsstunden aus
abgeschlossenen Anwesenheiten der Zeiterfassung, Nacht-/Sonntags-/Feiertagszuschläge minutengenau, Akkordmehrverdienst
aus der Akkordauswertung, Fehlzeiten aus genehmigten Abwesenheiten der Schichtplanung, Monatsgehalt anteilig aus der
Personalakte, manuell erfasste Prämien/Zulagen), **Mindestlohnprüfung** mit zeitlich gültigen, freigegebenen
Regelständen (tageweise), **Lohnarten** mit fachlich freigegebener Anrechenbarkeitsregel (Nachtzuschlag nie
anrechenbar), konfigurierbare **Exportprofile** (CSV, DATEV-LODAS-ähnlich) und die **Übergabe** (Vorschau, ausdrückliche
Freigabe, unveränderlich archivierte Exportdatei mit SHA-256) sowie ein **unveränderliches Lohnprotokoll**
(Hash-Kette). **Es wird keine Lohnabrechnung erstellt** – keine Lohnsteuer, keine Sozialversicherung, keine
Nettobeträge. Anwenderhilfe: `hilfe/lohnvorbereitung.md`; Datenmodell: `docs/DATENMODELL.md`, Abschnitt
„Lohnvorbereitung und externe Übergabe".

**Migrationen:** `lohnvorbereitung.0001_initial` (Tabellen `lohnvorbereitung_mindestlohnsatz`,
`lohnvorbereitung_lohnart`, `lohnvorbereitung_exportprofil`, `lohnvorbereitung_erfassung`,
`lohnvorbereitung_lohnperiode`, `lohnvorbereitung_lohnposition`, `lohnvorbereitung_personenergebnis`,
`lohnvorbereitung_uebergabe`, `lohnvorbereitung_lohnprotokoll`), `lohnvorbereitung.0002_gobd_trigger` (PostgreSQL-Trigger
`lohnvorbereitung_mindestlohn_gobd`, `lohnvorbereitung_lohnperiode_gobd`, `lohnvorbereitung_lohnposition_gobd`,
`lohnvorbereitung_personenergebnis_gobd`, `lohnvorbereitung_uebergabe_unveraenderlich`,
`lohnvorbereitung_protokoll_unveraenderlich`; `erp_pruefen` prüft sie als Pflicht-Trigger, danach **99 Pflicht-Trigger**,
außerdem Hash-Kette, Prüfsummen freigegebener Regelstände und Perioden sowie die SHA-256 der archivierten
Exportdateien) und `lohnvorbereitung.0003_grunddaten` (Nummernkreise `LOHNPERIODE` „LP-" und `LOHNUEBERGABE` „LU-",
jahresbezogen; 13 gesetzliche Mindestlohnsätze 2015–2027 als freigegebene Regelstände; 12 Standard-Lohnarten; die
Exportprofile „CSV Lohnbüro" und „LODAS-ähnlich" – jeweils nur, wenn noch nicht vorhanden). `erp_grunddaten` ergänzt
die Nummernkreise ebenfalls. Abhängigkeiten (alle in `main`): `personal` (C1, Vertragsstände), `zeiterfassung`
(Anwesenheiten, Betriebsvereinbarung, Feiertage), `produktion` (Akkordauswertung), `schichtplanung` (C3, genehmigte
Abwesenheiten), `stammdaten` (Mitarbeiter). **Keine neuen Pakete**, **keine neuen API-Endpunkte** (`docs/schema.yml`
unverändert), **keine neuen `.env`-Variablen** (Feiertage über das bestehende `ERP_FEIERTAGE_LAND`; der bisherige
Festwert `ERP_MINDESTLOHN` der Personalakte bleibt für C1 unverändert, die Lohnvorbereitung nutzt ausschließlich die
Regelstände).

**Gesetzlicher Mindestlohn (Grunddaten, Quelle BMAS / MiLoV5, BGBl. 2025 I Nr. 268):** 8,50 € (01.01.2015), 8,84 €
(01.01.2017), 9,19 € (01.01.2019), 9,35 € (01.01.2020), 9,50 € (01.01.2021), 9,60 € (01.07.2021), 9,82 € (01.01.2022),
10,45 € (01.07.2022), 12,00 € (01.10.2022), 12,41 € (01.01.2024), 12,82 € (01.01.2025), 13,90 € (01.01.2026), 14,60 €
(01.01.2027). Künftige Sätze unter *Lohnvorbereitung → Mindestlohn* als Entwurf erfassen und von einer zweiten Person
freigeben lassen – **vor Beginn des Abrechnungszeitraums**. Rückwirkende Sätze für bereits freigegebene Perioden werden
abgewiesen.

**Standard-Lohnarten (Vorschlag, mit dem Lohnbüro abzustimmen):**

| Nr. | Lohnart | Einheit | Zuschlag | auf Mindestlohn anrechenbar |
|---|---|---|---|---|
| 100 | Arbeitsstunden | Stunden | – | ja |
| 110 | Akkordmehrverdienst | Euro | – | ja |
| 200 | Monatsgehalt (anteilig) | Euro | – | ja |
| 300 | Nachtzuschlag (23–6 Uhr) | Stunden | 25 % | nie (§ 6 Abs. 5 ArbZG, BAG 5 AZR 135/16; DB-Constraint) |
| 310 | Sonntagszuschlag | Stunden | 50 % | nein |
| 320 | Feiertagszuschlag | Stunden | 125 % | nein |
| 400/410/420/430/440 | Urlaub, Arbeitsunfähigkeit, Schulung/Dienstreise, Freizeitausgleich, Sonstige | Tage | – | nein |
| 500 | Prämie (manuell) | Euro | – | nein |

Das Rechte-Modul *Lohnvorbereitung* (`lohnvorbereitung`) legt der Modulabgleich beim `migrate` an; `erp_grunddaten`
(bzw. `erp_profile`) ergänzt die Profile. Es enthält Entgeltdaten und ist daher **nicht** in *Nur Lesen* enthalten:

| Profil | *Lohnvorbereitung* |
|---|---|
| Administrator, Personalverwaltung | alle |
| Leitung | lesen, freigeben |
| Buchhaltung | lesen |
| alle anderen (inkl. Fertigungsleitung, Produktion, Terminal, Nur Lesen, Betriebsrat) | keine |

Rechte: *lesen* = Perioden, Bewegungen und Prüfergebnisse je Person, Regelstände, Lohnarten, manuelle Bewegungen,
Exportprofile, Übergabeliste; *anlegen* = Perioden anlegen und ermitteln, manuelle Bewegungen und Mindestlohn-Entwürfe
erfassen; *ändern* = Klärungsvermerke, Prüfung abschließen, Korrekturversion, Lohnarten, Exportprofile, Entwürfe;
*freigeben* = Perioden, Regelstände und Lohnart-Regeln freigeben, Übergabe freigeben und Dateien herunterladen, Abgleich
mit aktuellen Quelldaten, Lohnprotokoll; *löschen* = offene Perioden, Mindestlohn-Entwürfe, manuelle Bewegungen.
Das Vier-Augen-Prinzip wird fachlich erzwungen (Freigebende ≠ Ermittelnde/Prüfende; Freigebende eines Regelstands ≠
Erfassende) – für den Betrieb also **mindestens zwei Personen** mit den passenden Rechten einplanen.

```bash
# Native Installation
cd /opt/erp/app && sudo -u erp git pull
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py migrate          # lohnvorbereitung 0001–0003
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py erp_grunddaten   # Profilrechte, Nummernkreise LP-/LU-
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py collectstatic --noinput
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py erp_pruefen --ohne-pdf   # erwartet „Trigger: 99/99"
sudo systemctl restart erp erp-worker

# Docker Compose
git pull
docker compose -f deploy/docker-compose.prod.yml up -d --build                # migrate läuft beim Start
docker compose -f deploy/docker-compose.prod.yml exec app python manage.py erp_grunddaten
docker compose -f deploy/docker-compose.prod.yml exec app python manage.py erp_pruefen --ohne-pdf
```

### Einrichtung nach dem Update

1. Verantwortliche über ihr Profil berechtigen (siehe Tabelle); angepasste Profile erhalten das neue Modul nur, wenn es
   für sie noch nie konfiguriert wurde – sonst unter Verwaltung → Gruppen ergänzen.
2. Mit dem **Lohnbüro** abstimmen und unter *Lohnarten* bzw. *Exportprofile* eintragen: Zielsystem und Format (CSV oder
   LODAS-ähnlich), **Lohnartennummern**, Zuschlagsprozente, Einheiten, bei LODAS **Berater-/Mandantennummer** und
   **Bearbeitungsschlüssel** (Voreinstellung 1 = Stunden, 2 = Tage, 4 = Betrag). Jede Regeländerung muss danach fachlich
   freigegeben werden. Vor dem Echtbetrieb eine **Testdatei** vom Lohnbüro einspielen lassen.
3. **Anrechenbarkeit** der Zulagen fachlich (Lohnbüro bzw. Fachberatung) bestätigen lassen; Voreinstellung: Stunden,
   Gehalt, Akkord anrechenbar; Nacht nie; Sonntag, Feiertag und Prämien nicht.
4. **Personalakten** mit freigegebenen Vertragsständen (Entgeltart, Stundenlohn/Monatsgehalt, Wochenstunden,
   Kostenstelle) pflegen; ohne Akte wird der Stundenlohn des Mitarbeiterstamms mit Hinweis verwendet.
5. Abwesenheiten in der Schichtplanung genehmigen und offene Anwesenheiten der Zeiterfassung abschließen, bevor ein
   Monat ermittelt wird.
6. **Datensicherung**: Die archivierten Exportdateien liegen unter `MEDIA_ROOT/lohnvorbereitung/uebergaben/` (nicht
   öffentlich ausgeliefert, Download nur über die rechtegeprüfte Ansicht) – dieses Verzeichnis in die Sicherung
   aufnehmen; `erp_pruefen` meldet fehlende oder veränderte Dateien.

### Datenschutz und Grenzen

- **Personenbezug:** Entgelt- und Lohndaten sind Beschäftigtendaten (Art. 88 DSGVO, § 26 BDSG). Sie stehen nicht im
  allgemeinen Audit-Log (Ausschluss aller Lohnvorbereitungs-Modelle), sondern im Lohnprotokoll – dort ohne
  Entgeltbeträge einzelner Personen. KI-Datenkategorie *Personal* (nur lokale Anbieter, §52); der KI-Assistent (§53) hat
  keine Quelle für dieses Modul.
- **Keine Lohnabrechnung:** keine Lohnsteuer, keine Sozialversicherung, kein Netto, keine Meldungen (DEÜV, eAU),
  keine Pfändungen, keine Steuerfreiheit nach § 3b EStG – die Beträge dienen nur der Plausibilitäts- und
  Mindestlohnprüfung. Die Mindestlohnprüfung ist ein Hinweis zur Klärung, **keine rechtliche Prüfung**; Branchen-
  oder tarifliche Mindestlöhne, Arbeitszeitkonten (§ 2 Abs. 2 MiLoG) und Fälligkeitsregeln sind nicht abgebildet.
- **LODAS:** Das Format ist an die DATEV-LODAS-ASCII-Schnittstelle angelehnt, aber **nicht zertifiziert**; die
  Übermittlung erfolgt außerhalb des ERP.
- **Unveränderlichkeit:** Trigger sperren freigegebene Regelstände, freigegebene/ersetzte Perioden samt Positionen und
  Ergebnissen (einzige Ausnahme: Übergang *Freigegeben → Ersetzt* durch eine freigegebene Korrekturversion), alle
  Übergaben und das Protokoll.
- **Rückbau:** `migrate lohnvorbereitung zero` entfernt Tabellen und Trigger (nur vor Produktivnutzung; freigegebene
  Perioden und Übergaben sind aufbewahrungspflichtig) – danach erwartet `erp_pruefen` wieder 93 Trigger nur mit dem alten
  Stand.

## 58. MCP-Schnittstelle (P6 / Feature B3)

Die neue App **MCP-Schnittstelle** (`apps/mcp`, Menü **MCP-Schnittstelle**, `/mcp/`) stellt externen KI-Clients
ausgewählte ERP-Daten über das **Model Context Protocol** bereit – **rein lesend** über den Endpunkt
`POST /mcp/api/` (JSON-RPC 2.0, Anmeldung per `Authorization: Bearer <Token>`). Jeder Client erhält einen eigenen
**Zugang**, der genau einem ERP-Benutzer gehört; der Client sieht nur die **ausdrücklich freigegebenen Funktionen**,
nur Daten aus **freigegebenen Datenbereichen** und nie mehr als dieser Benutzer über seine regulären Rechte.
Personal-, Finanz-, Dokument-/E-Mail-Daten und der Geschäftspartnerstamm sind nicht freigebbar.
Entwicklerdoku und Client-Konfiguration: `docs/MCP.md`, Anwenderhilfe: `hilfe/mcp.md`.

**Migrationen:** `mcp.0001_initial` (Tabellen `mcp_mcpzugang`, `mcp_mcpprotokoll`) und `mcp.0002_trigger`
(PostgreSQL-Trigger `mcp_protokoll_unveraenderlich` – Protokoll weder änderbar noch löschbar – und
`mcp_zugang_widerruf_endgueltig` – Zugänge nie löschbar, widerrufene Zugänge nicht mehr änderbar). `erp_pruefen`
prüft beide als Pflicht-Trigger, danach **101 Pflicht-Trigger**. **Keine neuen Pakete**, kein Nummernkreis,
`docs/schema.yml` unverändert (der MCP-Endpunkt ist kein Teil der REST-API). Das Rechte-Modul **MCP-Schnittstelle**
(`mcp`; Aktionen *lesen*, *freigeben*) legt der Modulabgleich beim `migrate` an; `erp_grunddaten` (bzw.
`erp_profile`) ergänzt die Profile:

| Profil | Rechte *MCP-Schnittstelle* |
|---|---|
| Administrator | alle (*freigeben* = alle Zugänge verwalten, gesamtes Protokoll) |
| Leitung | lesen (eigene Zugänge und deren Protokoll) |
| alle anderen Profile, auch *Nur Lesen* | keine |

Der **Benutzer eines Zugangs** braucht *MCP-Schnittstelle lesen* sowie die Leserechte der Fachmodule, deren
Funktionen er nutzen soll (z. B. *Produktion lesen* für Fertigungsaufträge). Superuser und inaktive oder gesperrte
Benutzer sind als Zugangsbenutzer nicht zulässig.

```bash
# Native Installation
cd /opt/erp/app && sudo -u erp git pull
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py migrate          # mcp 0001 + 0002
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py erp_grunddaten   # Profilrechte
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py collectstatic --noinput
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py erp_pruefen --ohne-pdf   # erwartet „Trigger: 101/101"
sudo systemctl restart erp erp-worker

# Docker Compose
git pull
docker compose -f deploy/docker-compose.prod.yml up -d --build                # migrate läuft beim Start
docker compose -f deploy/docker-compose.prod.yml exec app python manage.py erp_grunddaten
docker compose -f deploy/docker-compose.prod.yml exec app python manage.py erp_pruefen --ohne-pdf
```

Neue, optionale Variablen in `.env` (siehe `deploy/.env.example`):

| Variable | Standard | Bedeutung |
|---|---|---|
| `ERP_MCP_AKTIV` | `0` | **Notschalter**: nur mit `1` ist `/mcp/api/` erreichbar, sonst 503 für jede Anfrage |
| `ERP_MCP_LIMIT_MINUTE` | `60` | Aufrufe je ERP-Benutzer und Minute über alle Zugänge (0 = ohne Grenze) |
| `ERP_MCP_LIMIT_TAG` | `2000` | Aufrufe je ERP-Benutzer und Tag (0 = ohne Grenze) |
| `ERP_MCP_FEHLVERSUCHE` | `10` | Fehlanmeldungen je IP-Adresse in 15 Minuten bis zur Sperre (0 = keine Sperre) |
| `ERP_MCP_MAX_BYTES` | `65536` | maximale Größe einer Anfrage in Byte |
| `ERP_MCP_GUELTIG_TAGE` | `90` | Vorschlag für „gültig bis“ neuer Zugänge |
| `ERP_MCP_MAX_GUELTIG_TAGE` | `365` | höchste zulässige Gültigkeit eines Zugangs |
| `ERP_MCP_ORIGINS` | leer | kommagetrennte erlaubte `Origin`-Köpfe (nur Browser-Clients); leer = Anfragen mit Origin abweisen |
| `ERP_MCP_PROXY_IP` | = `ERP_HTTPS` | Client-IP aus dem letzten Eintrag von `X-Forwarded-For` lesen (nur hinter dem Reverse Proxy aktivieren) |

Zusätzlich lässt sich die Schnittstelle unter Verwaltung → Module durch Deaktivieren des Moduls `mcp` sofort abschalten.

### Einrichtung nach dem Update

1. **Technischen Benutzer** je Client oder Einsatzzweck anlegen (z. B. `ki-arbeitsvorbereitung`), nur mit
   *MCP-Schnittstelle lesen* und den nötigen Fachmodul-Leserechten; kein Superuser, keine Schreibrechte nötig.
2. `ERP_MCP_AKTIV=1` in `.env` setzen und den Dienst neu starten.
3. Unter **MCP-Schnittstelle → Neuer Zugang** (Recht *freigeben*) den Zugang anlegen: Funktionen und Datenbereiche
   freigeben, *gültig bis* setzen, möglichst **erlaubte IP-Adressen/Netze** eintragen. Für den Datenbereich *Belege*
   (Kunden-/Lieferantennamen) ist die Bestätigung *Datenschutz geprüft* Pflicht.
4. Das **einmalig angezeigte Token** im Client hinterlegen (Beispielkonfiguration in `docs/MCP.md`); das ERP kann es
   später nicht erneut anzeigen. Bei Verlust *Token erneuern*, bei Ende der Nutzung **widerrufen** (endgültig).
5. Verbindung prüfen, z. B.
   `curl -s https://<erp-host>/mcp/api/ -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" -d '{"jsonrpc":"2.0","id":1,"method":"tools/list"}'`
   – die Antwort listet nur die freigegebenen Funktionen; im **Protokoll** erscheint der Eintrag *Werkzeugliste*.

Hinweise:

- **HTTPS:** Der Endpunkt darf nur über HTTPS erreichbar sein (Token im Klartext im Kopf). Caddy
  reicht den `Authorization`-Kopf unverändert weiter und setzt `X-Forwarded-For`; bei anderen Proxys darauf achten,
  dass beide Köpfe ankommen. Mit `ERP_MCP_PROXY_IP=1` gilt die echte Client-IP für erlaubte Netze, Protokoll und
  Fehlanmelde-Sperre – ohne diese Einstellung sähe das ERP hinter dem Proxy nur dessen IP (eine Sperre träfe dann
  alle Clients). Nur aktivieren, wenn die Anwendung ausschließlich über den Proxy erreichbar ist. Soll MCP nur intern nutzbar sein, den
  Pfad `/mcp/api/` am Proxy auf interne Netze beschränken.
- **Limits und Sperre** liegen im Django-Cache (`ERP_CACHE_BACKEND`, §13): mit Datei- oder Redis-Cache gemeinsam für
  alle Worker, mit dem lokalen Cache je Prozess.
- **Schreibschutz:** Die Funktionen laufen auf PostgreSQL in einer schreibgeschützten Transaktion; geschrieben werden
  nur das MCP-Protokoll und Zeitpunkt/IP der letzten Nutzung am Zugang.
- **Protokoll:** `mcp_mcpprotokoll` enthält Anmeldungen, Aufrufe (Funktion, SHA-256 der Argumente, gelieferte
  Datensätze, Datenbereiche), Ablehnungen, Limits, Anmeldefehler und Verwaltungsaktionen – keine Antwortinhalte, keine
  Tokens. Es ist unveränderlich (Trigger) und wird nicht automatisch gelöscht; Aufbewahrungsfrist fachlich festlegen.
- **Datenschutz/Betriebsrat:** Über MCP gelangen ERP-Daten an das KI-System des Clients – für externe KI-Dienste
  Auftragsverarbeitung (AVV) und Datenübermittlung prüfen. Das Protokoll ist personenbeziehbar (§ 87 Abs. 1 Nr. 6
  BetrVG); Einsicht in alle Einträge nur mit *freigeben*.
- **Grenzen:** nur die 7 lesenden Funktionen, keine Schreibfunktionen; kein Ereignisstrom (SSE/GET), keine
  Stapelanfragen, keine Ressourcen/Prompts; Anmeldung nur per statischem Token (kein OAuth); nur mit dem
  Django-Testclient getestet; Trigger und Schreibschutz nur für PostgreSQL.
- **Rückbau:** `migrate mcp zero` entfernt Tabellen und Trigger (nur vor Produktivnutzung, das Protokoll ist
  nachweisrelevant) – danach erwartet `erp_pruefen` mit dem alten Stand wieder 99 Trigger.

## 59. Materialbereitstellung (P6 / Feature A5)

Die neue App **Materialbereitstellung** (`apps/materialbereitstellung`, Menü **Materialbereitstellung**,
`/materialbereitstellung/`) stellt das Material freigegebener Fertigungsaufträge über **Bereitstelllisten** an Linie
bzw. Arbeitsplatz bereit: Kommissionierung (auch per Barcode/Charge), Fehlteilübersicht je Auftrag, Quittierung
durch Produktion oder Lager mit Abweichungen, Verbrauch über die Materialentnahme und Rücklagerung. **Alle
Bestandsänderungen laufen über die bestehenden Lager- und Produktionsabläufe** (Umbuchung im Lagerjournal,
Materialentnahme mit Charge); Lagerjournal, Inventursperre und Chargenrückverfolgung gelten unverändert.
Entwicklerdoku: `docs/Materialbereitstellung.md`, Anwenderhilfe: `hilfe/materialbereitstellung.md`.

**Migrationen:** `materialbereitstellung.0001_initial` (Tabellen `materialbereitstellung_bereitstellort`,
`…_bereitstellliste`, `…_bereitstellposition`, `…_bereitstellbuchung`), `materialbereitstellung.0002_gobd_trigger`
(PostgreSQL-Trigger `mb_liste_gobd`, `mb_position_gobd`, `mb_buchung_unveraenderlich` – quittierte/stornierte Listen
unveränderlich, Quittierung nur mit Prüfsumme, Bereitstelljournal nur fortschreibbar) und
`materialbereitstellung.0003_grunddaten` (Nummernkreis **BEREITSTELLUNG**, Präfix `BS-`, jahresbezogen).
`erp_pruefen` prüft die drei Trigger als Pflicht-Trigger, danach **104 Pflicht-Trigger**, und gleicht
Prüfsummen sowie Bereitstelljournal ↔ Lagerjournal ab. **Keine neuen Pakete**, keine neuen `.env`-Variablen,
`docs/schema.yml` unverändert (keine REST-Endpunkte). Das Rechte-Modul **Materialbereitstellung**
(`materialbereitstellung`) legt der Modulabgleich beim `migrate` an; `erp_grunddaten` (bzw. `erp_profile`) ergänzt
die Profile:

| Profil | Rechte *Materialbereitstellung* |
|---|---|
| Administrator, Fertigungsleitung, Lagerist | alle |
| Produktion | lesen, anlegen, ändern, freigeben (quittieren) |
| Leitung | lesen, freigeben |
| Sachbearbeiter Einkauf, Arbeitsvorbereitung, *Nur Lesen* | lesen |
| Terminal, Hallenmonitor, Betriebsrat | keine |

Bedeutung: *lesen* = ansehen/drucken, *anlegen* = Listen und Bereitstellorte anlegen, *ändern* = kommissionieren,
abschließen, zurücklagern, *freigeben* = quittieren, *löschen* = stornieren. **Verbrauch** buchen erfordert
zusätzlich *Produktion – ändern*.

```bash
# Native Installation
cd /opt/erp/app && sudo -u erp git pull
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py migrate          # materialbereitstellung 0001–0003
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py erp_grunddaten   # Profilrechte
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py collectstatic --noinput
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py erp_pruefen --ohne-pdf   # erwartet „Trigger: 104/104"
sudo systemctl restart erp erp-worker

# Docker Compose
git pull
docker compose -f deploy/docker-compose.prod.yml up -d --build                # migrate läuft beim Start
docker compose -f deploy/docker-compose.prod.yml exec app python manage.py erp_grunddaten
docker compose -f deploy/docker-compose.prod.yml exec app python manage.py erp_pruefen --ohne-pdf
```

### Einrichtung nach dem Update

Bereitstellorte werden **nicht automatisch angelegt** (Standard), weil sie zur Lagerstruktur des Betriebs passen
müssen:

1. **Lagerort je Bereitstellfläche** anlegen (Lager → Lagerorte), z. B. `PV-L1` „Produktionsversorgung Linie 1“,
   optional mit Lagerplätzen. Diesen Lagerort ausschließlich für die Bereitstellung verwenden – Bestände dort gelten
   als bereitgestellt und sind keine Quelle für weitere Kommissionierungen.
2. **Bereitstellort** anlegen (Materialbereitstellung → Bereitstellorte → Neu): Lagerort (und ggf. Lagerplatz)
   zuordnen, optional **Arbeitsplatz** bzw. **Produktionslinie** (A2) für den automatischen Vorschlag; genau einen
   Bereitstellort als **Standard** markieren.
3. Probe: zu einem freigegebenen Fertigungsauftrag eine Bereitstellliste anlegen, eine Position kommissionieren und
   im Lagerjournal die Umbuchung mit Belegnummer `BS-…` prüfen.

Hinweise:

- **Werte und Inventur:** Die Bereitstellung ist eine Umbuchung ohne Werteffekt; Material an der Linie bleibt
  Lagerbestand und wird bei der Inventur des Bereitstell-Lagerorts mitgezählt. Eine laufende Inventur sperrt die
  Bereitstellung auf den betroffenen Lagerorten.
- **Chargen:** Gesperrte und abgelaufene Chargen werden nicht bereitgestellt. Die Charge läuft über
  Bereitstellbuchung, Lagerbewegung und Materialentnahme – die Chargenrückverfolgung bleibt vollständig.
- **Datenschutz/Betriebsrat:** Benutzer erscheinen nur als Beleg- und Journalangabe (wer hat gebucht/quittiert);
  es gibt keine Auswertungen oder Kennzahlen je Person.
- **Grenzen:** keine Reservierung des Lagerbestands, keine automatische Listenanlage bei Freigabe, keine
  Nachschub-/Kanban-Steuerung, nur erste Stücklistenebene, kein Etikettendruck über den Druckdienst, keine REST-API;
  Trigger nur für PostgreSQL.
- **Rückbau:** `migrate materialbereitstellung zero` entfernt Tabellen und Trigger (nur vor Produktivnutzung,
  quittierte Listen sind Belege; vorher Material von den Bereitstellorten zurücklagern) – danach erwartet
  `erp_pruefen` mit dem alten Stand wieder 101 Trigger.

## 60. Ausschuss- und Nacharbeitsanalyse (P6 / Feature D1)

Die neue App **Ausschussanalyse** (`apps/ausschuss`, Menü **Ausschussanalyse**, `/ausschuss/`) wertet Ausschuss und
Nacharbeit nach Artikel, Produktionslinie, Arbeitsplatz, Fertigungsauftrag, Ausschussgrund, Fehlerart und Zeitraum aus
(Quoten, Pareto, Drilldown, CSV-Export) und ergänzt die Rückmeldungen um **Befunde** (Fehlerart, Ursache, Maßnahme,
Verknüpfung mit 8D-Report bzw. Lieferantenreklamation). **Einzige Mengenquelle sind die Rückmeldungen der
Fertigung** – das Modul speichert keine eigenen Mengen und schreibt keine Rückmeldungen. Entwicklerdoku:
`docs/Ausschussanalyse.md`, Anwenderhilfe: `hilfe/ausschuss.md`.

**Migrationen:** `ausschuss.0001_initial` (Tabellen `ausschuss_fehlerart`, `ausschuss_befund`,
`ausschuss_befundprotokoll`), `ausschuss.0002_trigger` (PostgreSQL-Trigger `ausschuss_befund_schutz`,
`ausschuss_protokoll_unveraenderlich`, `ausschuss_fehlerart_schutz` – Befunde nicht löschbar, abgeschlossene Befunde
unveränderlich, Protokoll nur fortschreibbar, Code/Grund verwendeter Fehlerarten fest) und
`ausschuss.0003_fehlerkatalog` (Standard-Fehlerkatalog mit 15 Fehlerarten, idempotent – vorhandene Codes bleiben
unverändert). `erp_pruefen` prüft die drei Trigger als Pflicht-Trigger, danach **107 Pflicht-Trigger**. **Keine
neuen Pakete**, keine neuen `.env`-Variablen, kein neuer Nummernkreis (8D-Reports nutzen den bestehenden Kreis
`ACHTD`), `docs/schema.yml` unverändert (keine REST-Endpunkte). Das Rechte-Modul **Ausschussanalyse** (`ausschuss`)
legt der Modulabgleich beim `migrate` an; `erp_grunddaten` (bzw. `erp_profile`) ergänzt die Profile:

| Profil | Rechte *Ausschussanalyse* |
|---|---|
| Administrator, Qualitätsbeauftragter | alle |
| Fertigungsleitung | lesen, anlegen, ändern, freigeben |
| Produktion | lesen, anlegen, ändern |
| Leitung | lesen, freigeben |
| Arbeitsvorbereitung, *Nur Lesen* | lesen |
| Terminal, Hallenmonitor, Betriebsrat | keine |

Bedeutung: *lesen* = Analyse, Befunde, CSV-Export, *anlegen* = Befunde erfassen, Fehlerarten anlegen, *ändern* =
offene Befunde bearbeiten, Fehlerarten ändern, *freigeben* = Befunde abschließen/wiedereröffnen, *löschen* =
Fehlerarten löschen (nur ohne Befunde). **8D-Report aus Befund** erfordert zusätzlich *Prüfmittel & QS – anlegen*.

```bash
# Native Installation
cd /opt/erp/app && sudo -u erp git pull
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py migrate          # ausschuss 0001–0003
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py erp_grunddaten   # Profilrechte
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py collectstatic --noinput
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py erp_pruefen --ohne-pdf   # erwartet „Trigger: 107/107"
sudo systemctl restart erp erp-worker

# Docker Compose
git pull
docker compose -f deploy/docker-compose.prod.yml up -d --build                # migrate läuft beim Start
docker compose -f deploy/docker-compose.prod.yml exec app python manage.py erp_grunddaten
docker compose -f deploy/docker-compose.prod.yml exec app python manage.py erp_pruefen --ohne-pdf
```

### Einrichtung nach dem Update

1. **Fehlerkatalog prüfen** (Ausschussanalyse → Fehlerkatalog): Standard-Fehlerarten an die eigene Fertigung
   anpassen – umbenennen, ergänzen, nicht benötigte **deaktivieren**. Jede Fehlerart gehört zu genau einem der
   Ausschussgründe der Rückmeldung (Material, Maß, Bearbeitung, Einrichten, Beschädigung, Sonstiges).
2. **Produktionslinien** (Produktions-Dashboards, A2) mit ihren Arbeitsplätzen pflegen – sonst erscheinen Mengen
   in der Linien-Gruppierung unter „Keiner Linie zugeordnet".
3. Probe: Analyse der letzten 30 Tage öffnen, Gesamt-Ausschussquote mit der Kennzahl „Ausschussquote" (Kennzahlen)
   für denselben Zeitraum vergleichen (ohne Grund-/Fehlerartfilter identisch), unter **Ohne Befund** einen Befund
   erfassen.

Optionale Einstellungen (Django-Settings, Standardwerte in Klammern): `ERP_AUSSCHUSS_STANDARD_TAGE` (30),
`ERP_AUSSCHUSS_MAX_ZEITRAUM_TAGE` (366), `ERP_AUSSCHUSS_MAX_ZEILEN` (200).

Hinweise:

- **Keine Doppelführung:** Mengen und Ausschussgrund bleiben in der Rückmeldung; Korrekturen erfolgen dort. 8D-Reports
  und Lieferantenreklamationen werden nur verknüpft.
- **Datenschutz/Betriebsrat:** Der Mitarbeiter der Rückmeldung wird weder angezeigt noch ausgewertet; es gibt keine
  Auswertungen, Filter oder Exporte je Person. Benutzer an Befunden dienen nur der Nachvollziehbarkeit.
- **Grenzen:** ein Befund je Rückmeldung, reine Nacharbeit bis zum Befund „ungeklärt", Linie nur über die
  Arbeitsplatz-Zuordnung (Mehrfachzuordnung → Mehrfachanzeige), keine Kostenbewertung, keine Diagramme, keine
  REST-API; Trigger nur für PostgreSQL.
- **Rückbau:** `migrate ausschuss zero` entfernt Tabellen und Trigger (nur vor Produktivnutzung, Befunde sind
  Qualitätsnachweise; vorher mit 8D-Reports verknüpfte Befunde prüfen) – danach erwartet `erp_pruefen` mit dem alten
  Stand wieder 104 Trigger.

## 61. Werkzeug- und Vorrichtungsverwaltung (P6 / Feature D2)

Die neue App **Werkzeugverwaltung** (`apps/werkzeuge`, Menü **Werkzeugverwaltung**, `/werkzeuge/`) verwaltet einzeln
identifizierbare Werkzeuge, Vorrichtungen und Formen: Bestand, Stammplatz und aktueller **Einsatzort** (Lager,
Arbeitsplatz, extern), **Zustand**, Status (aktiv/gesperrt/ausgemustert), **Verfügbarkeit** je Zeitraum und
**Reservierungen für Fertigungsaufträge** (ohne Überschneidung). Jede Ortsänderung, Reservierung, Sperre und Nutzung
steht im unveränderlichen **Werkzeugprotokoll**. **Prüffristen, Wartung und Standzeitzähler bleiben in der
Instandhaltung maßgeblich**: Das Werkzeug ist dort ein zusätzliches Wartungsobjekt (neben Arbeitsplatz und Anlage);
die Werkzeugverwaltung liest Fristen und Zählerstände nur und sperrt bei überschrittener Frist oder erreichter
Standmenge die Ausgabe. Messende Prüfmittel bleiben im Modul Prüfmittel, Verbrauchswerkzeuge mit Mengenbestand im
Lager. Entwicklerdoku: `docs/Werkzeugverwaltung.md`, Anwenderhilfe: `hilfe/werkzeuge.md`.

**Migrationen:** `werkzeuge.0001_initial` (Tabellen `werkzeuge_werkzeug`, `werkzeuge_reservierung`,
`werkzeuge_werkzeugprotokoll`), `werkzeuge.0002_trigger` (PostgreSQL-Trigger `wz_werkzeug_schutz`,
`wz_reservierung_schutz`, `wz_protokoll_unveraenderlich` – Werkzeuge und Reservierungen nicht löschbar, Nummer fest,
ausgemusterte Werkzeuge sowie erledigte/stornierte Reservierungen unveränderlich, keine Überschneidung aktiver
Reservierungen, Protokoll nur fortschreibbar), `werkzeuge.0003_grunddaten` (neuer Nummernkreis **`WERKZEUG`**,
Präfix `WZ-`, 5 Stellen, nicht jahresbezogen; vorhandener Kreis bleibt unverändert) und
`instandhaltung.0004_werkzeug_als_objekt` (Feld `werkzeug` an Zähler, Wartungsplan, Wartungsauftrag und Störmeldung,
Constraint „mindestens ein Objekt" um Werkzeug erweitert, neue Zählerstand-Quelle „Werkzeugrückgabe"; bestehende
Wartungsdaten bleiben unverändert). `erp_pruefen` prüft die drei Trigger als Pflicht-Trigger, danach **110
Pflicht-Trigger**. **Keine neuen Pakete**, keine neuen `.env`-Variablen. `docs/schema.yml` wurde neu erzeugt: die
Instandhaltungs-API kennt Feld und Filter `werkzeug` (keine eigenen REST-Endpunkte für Werkzeuge). Das Rechte-Modul
**Werkzeugverwaltung** (`werkzeuge`) legt der Modulabgleich beim `migrate` an; `erp_grunddaten` (bzw. `erp_profile`)
ergänzt die Profile:

| Profil | Rechte *Werkzeugverwaltung* |
|---|---|
| Administrator | alle |
| Fertigungsleitung, Instandhaltung | lesen, anlegen, ändern, freigeben |
| Produktion, Lagerist | lesen, anlegen, ändern |
| Arbeitsvorbereitung | lesen, anlegen |
| Leitung | lesen, freigeben |
| Qualitätsbeauftragter, *Nur Lesen* | lesen |
| Terminal, Hallenmonitor, Betriebsrat | keine |

Bedeutung: *lesen* = Liste, Verfügbarkeit, Reservierungen, Details mit Prüffristen, Protokoll sowie **Störung
melden**, *anlegen* = Werkzeuge anlegen und reservieren, *ändern* = Stammdaten, Ausgabe, Umsetzung, Übergabe extern,
Rückgabe, Zustand, Reservierungen ändern/stornieren, *freigeben* = sperren, entsperren, ausmustern, *löschen* = nicht
verwendet. Wartungspläne und Zähler für Werkzeuge pflegt weiterhin die Instandhaltung (Rechte des Moduls
*Instandhaltung*).

```bash
# Native Installation
cd /opt/erp/app && sudo -u erp git pull
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py migrate          # werkzeuge 0001–0003, instandhaltung 0004
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py erp_grunddaten   # Profilrechte
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py collectstatic --noinput
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py erp_pruefen --ohne-pdf   # erwartet „Trigger: 110/110"
sudo systemctl restart erp erp-worker

# Docker Compose
git pull
docker compose -f deploy/docker-compose.prod.yml up -d --build                # migrate läuft beim Start
docker compose -f deploy/docker-compose.prod.yml exec app python manage.py erp_grunddaten
docker compose -f deploy/docker-compose.prod.yml exec app python manage.py erp_pruefen --ohne-pdf
```

### Einrichtung nach dem Update

1. **Stammplätze** prüfen: Lagerorte/-plätze für Werkzeuge (z. B. Werkzeugregal) im Lager anlegen – sie dienen nur
   als Anzeige, es werden keine Lagerbewegungen gebucht.
2. **Werkzeuge anlegen** (Werkzeugverwaltung → Neu): Nummer leer lassen (Vergabe `WZ-00001` …) oder eigene
   Nummer (z. B. Kundenwerkzeugnummer) eintragen; Art, Stammplatz, optional Werkzeugtyp (Artikel der Art „Werkzeug"),
   Erzeugnis, Eigentümer, Anlage (Inventarnummer) und Standmenge.
3. **Prüffristen und Standzeit** in der **Instandhaltung** einrichten: im Werkzeugdetail die Schaltflächen „Wartungsplan" bzw.
   „Zähler" (Objekt ist vorbelegt), z. B. Zähler „Hübe" und Wartungsplan „Überholung alle 50 000 Hübe" oder
   „Sichtprüfung alle 6 Monate". Erst dann erscheinen Ampel und Fristen in der Werkzeugverwaltung.
4. Probe: ein Werkzeug für einen Fertigungsauftrag reservieren (Fertigungsauftrag → „Werkzeug reservieren"), ausgeben,
   mit Nutzung zurückgeben und im Werkzeugprotokoll sowie am Zählerstand der Instandhaltung kontrollieren.

Hinweise:

- **Keine Doppelführung:** Fristen, Intervalle, Zählerstände, Wartungsaufträge und Nachweise bleiben in der
  Instandhaltung; die Nutzung bei der Rückgabe wird als Zählerstand dort gebucht, Störungen als Störmeldung.
  Ausmustern deaktiviert Wartungspläne **nicht** automatisch.
- **Standardwerte:** Hinweis „Frist bald fällig" 14 Tage vorher bzw. im Zählervorlauf; Verfügbarkeitsübersicht
  14 Tage (höchstens 92); Reservierung trotz Frist/Zustand mit Hinweis erlaubt, Ausgabe gesperrt; Nutzung auf den
  ersten aktiven Zähler des Werkzeugs.
- **Grenzen:** Reservierung tagesgenau, keine automatische Reservierung aus Arbeitsplan oder Kapazitätsplanung, keine
  Mengenführung, kein Etikettendruck, Nutzung nur manuell bei der Rückgabe, keine Kosten, keine eigene REST-API/MCP;
  Trigger nur für PostgreSQL.
- **Rückbau:** zuerst Wartungsdaten mit Objekt Werkzeug in der Instandhaltung entfernen bzw. umhängen, dann
  `migrate instandhaltung 0003` und `migrate werkzeuge zero` (nur vor Produktivnutzung – Werkzeugprotokoll und
  Reservierungen sind Nachweise) – danach erwartet `erp_pruefen` mit dem alten Stand wieder 107 Trigger.

## 62. Benachrichtigungszentrale (P6 / Feature D3)

Die neue App **Benachrichtigungszentrale** (`apps/benachrichtigungen`, Menü **Benachrichtigungen**,
`/benachrichtigungen/`, **Glocke** in der Kopfzeile, Dashboard-Widget *Benachrichtigungen*) bündelt je Benutzer die
Hinweise zu **Fehlteilen** (Fertigungsaufträge, Bereitstelllisten, Mindestbestand), **Freigaben** (Workflow-Engine
inkl. Vertretung/Eskalation), **Wartungen** und **Störungen** (Instandhaltung), **Werkzeug- und Prüfmittelfristen**,
**Qualifikationen**, **Vertragsfristen** und zugewiesenen **Schichtbuch**-Einträgen. Jeder Hinweis zeigt die
**Zuständigkeit** aus dem Fachmodul; ist der Vorgang dort abgeschlossen, wird der Hinweis beim nächsten Abgleich
automatisch als **erledigt** gekennzeichnet. Wer welche Hinweise erhält, bestimmen ausschließlich die Rechte in den
Quellmodulen – die Zentrale führt keine eigenen Fachdaten und ändert die angebundenen Module nicht. Entwicklerdoku:
`docs/Benachrichtigungen.md`, Anwenderhilfe: `hilfe/benachrichtigungen.md`.

**Migrationen:** `benachrichtigungen.0001_initial` (Tabellen `benachrichtigungen_benachrichtigung`,
`benachrichtigungen_einstellung`, `benachrichtigungen_protokoll`), `benachrichtigungen.0002_trigger`
(PostgreSQL-Trigger `bn_protokoll_unveraenderlich` – Protokoll nur fortschreibbar – und `bn_benachrichtigung_schutz`
– Empfänger, Vorgang und erste Meldung unveränderlich). `erp_pruefen` prüft beide als Pflicht-Trigger, danach **112
Pflicht-Trigger**. **Kein Nummernkreis**, **keine neuen Pakete**. Neue optionale `.env`-Variablen:
`ERP_BENACHRICHTIGUNG_MAIL` (Standard `1`) und `ERP_BENACHRICHTIGUNG_AKTUALISIEREN_MINUTEN` (Standard `5`);
für absolute Links in E-Mails wird das vorhandene `ERP_BASIS_URL` genutzt. Neuer Standard-Zeitplan
**„Benachrichtigungen abgleichen“** (Jobtyp `benachrichtigungen.abgleich`, alle 15 Minuten, aktiv), neues Ereignis
`benachrichtigungen.neu` für Webhooks. Das Rechte-Modul **Benachrichtigungen** (`benachrichtigungen`) legt der
Modulabgleich beim `migrate` an; `erp_grunddaten` (bzw. `erp_profile`) ergänzt Profile, Zeitplan und
Dashboard-Vorschläge:

| Profil | Rechte *Benachrichtigungen* |
|---|---|
| Administrator | alle |
| Leitung | lesen, ändern, freigeben |
| Sachbearbeiter Einkauf, Vertrieb, Produktion, Fertigungsleitung, Instandhaltung, Gefahrgutbeauftragter, Preisverantwortlicher, Qualitätsbeauftragter, Arbeitsvorbereitung, Portalverwaltung, Vertragsverwaltung, Personalverwaltung, Lagerist, Buchhaltung | lesen, ändern |
| *Nur Lesen* | lesen |
| Terminal, Hallenmonitor, Betriebsrat | keine |

Bedeutung: *lesen* = eigene Zentrale, Glocke, Widget, Einstellungen ansehen, eigenes Protokoll; *ändern* = als
gelesen markieren, ausblenden/wieder einblenden, Einstellungen ändern (Quellen abbestellen, nur zugewiesene,
E-Mail), sofort abgleichen; *freigeben* = „Alle abgleichen“ als Hintergrundauftrag und Gesamtläufe im Protokoll
(nur Summen); *anlegen*, *löschen* = nicht verwendet. Inhalte je Quelle erfordern zusätzlich das Recht im
Quellmodul (z. B. *Instandhaltung – lesen* für Wartungsaufträge, *Instandhaltung – ändern* für neue Störmeldungen,
*Qualifikationen – lesen* für Qualifikationsfristen); Freigaben und eigene Qualifikationen sind persönlich.

```bash
# Native Installation
cd /opt/erp/app && sudo -u erp git pull
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py migrate          # benachrichtigungen 0001–0002
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py erp_grunddaten   # Profilrechte, Zeitplan, Dashboard
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py collectstatic --noinput
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py erp_pruefen --ohne-pdf   # erwartet „Trigger: 112/112"
sudo systemctl restart erp erp-worker

# Docker Compose
git pull
docker compose -f deploy/docker-compose.prod.yml up -d --build                # migrate läuft beim Start
docker compose -f deploy/docker-compose.prod.yml exec app python manage.py erp_grunddaten
docker compose -f deploy/docker-compose.prod.yml exec app python manage.py erp_pruefen --ohne-pdf
```

### Einrichtung nach dem Update

1. **Worker** muss laufen (`erp-worker` bzw. Compose-Dienst `worker`), sonst wird nur beim Öffnen der Zentrale
   abgeglichen. Unter *Hintergrundaufträge → Zeitpläne* prüfen, dass „Benachrichtigungen abgleichen“ aktiv ist.
2. Bestehende, selbst angelegte Gruppen erhalten das Recht nicht automatisch – unter *Verwaltung → Benutzer &
   Rechte* das Modul *Benachrichtigungen* (lesen, ändern) ergänzen.
3. Optional **E-Mail**: Standard-Versandpostfach im Postfach einrichten (falls noch nicht für Workflows/Verträge
   geschehen) und `ERP_BASIS_URL` setzen; jeder Benutzer schaltet die Zusammenfassung selbst unter
   *Benachrichtigungen → Einstellungen* ein (Standard aus).
4. Probe: als Leitung *Benachrichtigungen → Alle abgleichen* starten, danach z. B. einen Wartungsauftrag
   zuweisen – er erscheint beim Zuständigen mit „Ihnen zugewiesen“; nach Abschluss des Auftrags steht der Hinweis
   unter *erledigt*.

Hinweise:

- **Datenschutz:** Lesezeitpunkte werden nicht ausgewertet oder anderen angezeigt, das Markieren als gelesen wird
  nicht protokolliert, Gesamtläufe zeigen nur Summen. Personenbezogene Qualifikationshinweise erhalten nur
  Benutzer mit Recht *Qualifikationen*; der Betriebsrat erhält keinen Zugriff. Eine Information des Betriebsrats
  wird empfohlen, wenn die E-Mail-Zusammenfassung genutzt wird.
- **Standardwerte:** Abgleich beim Öffnen nach 5 Minuten, Zeitplan 15 Minuten, Vorlauf Fehlteile 14 Tage und
  Wartung 7 Tage, höchstens 100 Hinweise je Quelle und 100 Fertigungsaufträge je Fehlteilprüfung, E-Mail nur für
  neue dringende, zugewiesene Hinweise.
- **Grenzen:** kein Echtzeit-Push (WebSocket/Browser), keine frei formulierten Nachrichten oder Gruppenzustellung,
  Zuständigkeit bei Fehlteilen = Ersteller des Auftrags bzw. der Liste, keine eigene REST-API/MCP; Trigger nur für
  PostgreSQL.
- **Rückbau:** `migrate benachrichtigungen zero` (Hinweise werden aus den Quellmodulen jederzeit neu erzeugt; das
  Protokoll geht dabei verloren), Zeitplan „Benachrichtigungen abgleichen“ deaktivieren – danach erwartet
  `erp_pruefen` mit dem alten Stand wieder 110 Trigger.

## 63. Audit- und Datenqualitäts-Cockpit (P6 / Feature D4)

Die neue App **Datenqualität** (`apps/datenqualitaet`, Menü **Datenqualität**, `/datenqualitaet/`) zeigt
**fehlende oder widersprüchliche Stammdaten und Einstellungen** (z. B. Artikel ohne Einkaufs-/Verkaufspreis,
doppelte EAN, Partner ohne Adresse, EU-Kunde ohne USt-IdNr., unvollständige Firmendaten, fehlende Nummernkreise,
kein Versandpostfach, kein aktiver Worker) und **bündelt die Ergebnisse der bestehenden Prüfkommandos**
(`erp_pruefen`: GoBD-Pflicht-Trigger, Hash-Ketten, Prüfsummen der Module). Jeder Hinweis ist ein *Befund* mit
**Ursache** und **Verweis auf die betroffene Stelle**; **Zuständigkeit** und **Bearbeitungsstatus** (offen, in
Bearbeitung, akzeptiert, behoben) werden im Cockpit geführt. Das Cockpit liest die Fachmodule nur und korrigiert
nichts – GoBD-geschützte Daten, Trigger und Hash-Ketten bleiben unverändert. Entwicklerdoku:
`docs/Datenqualitaet.md`, Anwenderhilfe: `hilfe/datenqualitaet.md`.

**Migrationen:** `datenqualitaet.0001_initial` (Tabellen `datenqualitaet_befund`, `datenqualitaet_lauf`,
`datenqualitaet_protokoll`), `datenqualitaet.0002_trigger` (PostgreSQL-Trigger `dq_protokoll_unveraenderlich` und
`dq_lauf_unveraenderlich` – nur fortschreibbar – sowie `dq_befund_schutz` – Regel, Schlüssel und erste Meldung
unveränderlich, kein Löschen). `erp_pruefen` prüft alle drei als Pflicht-Trigger, danach **115 Pflicht-Trigger**.
**Kein Nummernkreis**, **keine neuen Pakete**. Neue optionale `.env`-Variablen: `ERP_DQ_INTEGRITAET` (Standard `1`,
Hash-Ketten und Prüfsummen im Prüflauf) und `ERP_DQ_WORKER_MINUTEN` (Standard `10`, ab wann ein Worker-Lebenszeichen
als veraltet gilt). Neuer Standard-Zeitplan **„Datenqualität prüfen“** (Jobtyp `datenqualitaet.pruefung`, täglich,
aktiv), neues Ereignis `datenqualitaet.pruefung_abgeschlossen` für Webhooks. Das Rechte-Modul **Datenqualität**
(`datenqualitaet`) legt der Modulabgleich beim `migrate` an; `erp_grunddaten` (bzw. `erp_profile`) ergänzt Profile
und Zeitplan:

| Profil | Rechte *Datenqualität* |
|---|---|
| Administrator | alle |
| Leitung | lesen, ändern, freigeben |
| Sachbearbeiter Einkauf, Vertrieb, Fertigungsleitung, Qualitätsbeauftragter, Arbeitsvorbereitung, Lagerist, Buchhaltung, Personalverwaltung | lesen, ändern |
| *Nur Lesen* | lesen |
| Produktion, Instandhaltung, Terminal, Hallenmonitor, Betriebsrat, übrige Spezialprofile | keine (gezielt vergebbar) |

Bedeutung: *lesen* = Cockpit, Befunde, Prüfregeln, Prüfläufe und Verlauf ansehen; *ändern* = Befund übernehmen,
zuweisen, Status offen/in Bearbeitung, Notiz, „Jetzt prüfen“ und „Erneut prüfen“; *freigeben* = Befund als Ausnahme
**akzeptieren** (mit Begründung) und Integritätsbefunde sehen; *anlegen*, *löschen* = nicht verwendet. Befunde
erscheinen nur, wenn zusätzlich das Recht im Quellmodul besteht (z. B. *Stammdaten – lesen* für Artikel und
Partner, *Verwaltung – lesen* für Firmendaten, Nummernkreise und Integrität, *Hintergrundaufträge – lesen* für den
Worker). *Behoben* setzt ausschließlich der Prüflauf.

```bash
# Native Installation
cd /opt/erp/app && sudo -u erp git pull
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py migrate          # datenqualitaet 0001–0002
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py erp_grunddaten   # Profilrechte, Zeitplan
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py collectstatic --noinput
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py erp_pruefen --ohne-pdf   # erwartet „Trigger: 115/115"
sudo systemctl restart erp erp-worker

# Docker Compose
git pull
docker compose -f deploy/docker-compose.prod.yml up -d --build                # migrate läuft beim Start
docker compose -f deploy/docker-compose.prod.yml exec app python manage.py erp_grunddaten
docker compose -f deploy/docker-compose.prod.yml exec app python manage.py erp_pruefen --ohne-pdf
```

### Einrichtung nach dem Update

1. **Worker** muss laufen (`erp-worker` bzw. Compose-Dienst `worker`); unter *Hintergrundaufträge → Zeitpläne*
   prüfen, dass „Datenqualität prüfen“ aktiv ist. Ohne Worker läuft „Jetzt prüfen“ direkt im Browser-Request.
2. Bestehende, selbst angelegte Gruppen erhalten das Recht nicht automatisch – unter *Verwaltung → Benutzer &
   Rechte* das Modul *Datenqualität* (lesen, ändern; für Verantwortliche zusätzlich freigeben) ergänzen.
3. Erste Prüfung: als Leitung *Datenqualität → Jetzt prüfen*; Befunde nach Stufe *kritisch* zuerst bearbeiten,
   Zuständige zuweisen. Bewusste Ausnahmen (z. B. Lieferant ohne IBAN bei Lastschrift) mit Begründung akzeptieren.

Hinweise:

- **Laufzeit:** Der Prüflauf liest Stammdaten und – mit `ERP_DQ_INTEGRITAET=1` – alle Hash-Ketten; bei großen
  Datenbeständen kann das einige Minuten dauern. Dann `ERP_DQ_INTEGRITAET=0` setzen und die Ketten weiter über
  `erp_pruefen` prüfen; die GoBD-Trigger-Prüfung läuft immer.
- **Datenschutz:** Befunde nennen keine Personendaten außer Partnernamen; Zuständigkeit und Bearbeitung werden im
  unveränderlichen Verlauf protokolliert. Der Betriebsrat erhält keinen Zugriff.
- **Grenzen:** keine automatische Korrektur, keine Prüfung von Archiv-PDFs, DMS- und Lohn-Exportdateien (bleibt bei
  `erp_pruefen` ohne `--ohne-pdf` bzw. `dms_worm_pruefen`), Dubletten nur bei exakt gleichem Namen, USt-IdNr. nur
  auf Vorhandensein, keine E-Mail zu neuen Befunden; Trigger nur für PostgreSQL.
- **Rückbau:** Zeitplan „Datenqualität prüfen“ deaktivieren, `migrate datenqualitaet zero` (Befunde werden bei der
  nächsten Prüfung neu erzeugt; Verlauf, Zuständigkeiten und Akzeptanzen gehen verloren) – danach erwartet
  `erp_pruefen` mit dem alten Stand wieder 112 Trigger.

## 64. Szenarioplanung (P6 / Feature D5)

Die neue App **Szenarioplanung** (`apps/szenarioplanung`, Menü **Szenarioplanung**, `/szenarioplanung/`) simuliert
die Auswirkungen **verspäteter Materialien**, **zusätzlicher Schichten** und **Maschinenausfälle** auf die offenen
Fertigungsaufträge. Ein *Szenario* bündelt Annahmen; ein *Simulationslauf* rechnet alle offenen Aufträge mit dem
Planer der Kapazitätsplanung zweimal – als **Basis** (Ist-Stand) und als **Szenario** (mit Annahmen) – und
vergleicht Fertigstellung, gefährdete Endtermine und Auslastung je Arbeitsplatz. Jede Seite ist mit dem Banner
**„SIMULATION“** gekennzeichnet. Die Simulation rechnet nur im Speicher: **produktive Planungsdaten** (Termine,
Belegungen, Ausfallzeiten, Betriebskalender, Schichtmodelle), Bestellungen und Buchungen werden **nie geändert**.
Entwicklerdoku: `docs/Szenarioplanung.md`, Anwenderhilfe: `hilfe/szenarioplanung.md`.

**Migrationen:** `szenarioplanung.0001_initial` (Tabellen `szenarioplanung_szenario`, `szenarioplanung_annahme`,
`szenarioplanung_lauf`, `szenarioplanung_protokoll`), `szenarioplanung.0002_trigger` (PostgreSQL-Trigger
`sz_protokoll_unveraenderlich` und `sz_lauf_unveraenderlich` – nur fortschreibbar –, `sz_szenario_schutz` – kein
Löschen, Nummer fest, abgeschlossene Szenarien unveränderlich – und `sz_annahme_schutz` – Annahmen nur im Entwurf
änderbar), `szenarioplanung.0003_grunddaten` (Nummernkreis **`SZENARIO`**, Format `SZ-JJJJ-NNNN`, auch in
`erp_grunddaten`). `erp_pruefen` prüft alle vier als Pflicht-Trigger, danach **119 Pflicht-Trigger**. **Keine neuen
Pakete**, **kein Zeitplan**, **kein Worker nötig** (Rechnen synchron im Request). Neue optionale `.env`-Variablen:
`ERP_SZENARIO_MAX_AUFTRAEGE` (Standard `2000`, Höchstzahl offener Aufträge je Lauf), `ERP_SZENARIO_MAX_TAGE`
(Standard `366`, längster Betrachtungs-/Annahmezeitraum) und `ERP_SZENARIO_MAX_ANNAHMEN` (Standard `50` je
Szenario). Neues Ereignis `szenarioplanung.gerechnet` für Webhooks. Das Rechte-Modul **Szenarioplanung**
(`szenarioplanung`) legt der Modulabgleich beim `migrate` an; `erp_grunddaten` (bzw. `erp_profile`) ergänzt die
Profile:

| Profil | Rechte *Szenarioplanung* |
|---|---|
| Administrator | alle |
| Leitung | lesen, ändern, freigeben |
| Fertigungsleitung, Arbeitsvorbereitung | lesen, ändern |
| Sachbearbeiter Einkauf, Vertrieb, Qualitätsbeauftragter, Lagerist, Buchhaltung | lesen |
| *Nur Lesen* | lesen |
| Produktion, Instandhaltung, Terminal, Hallenmonitor, Betriebsrat, übrige Spezialprofile | keine (gezielt vergebbar) |

Bedeutung: *lesen* = Szenarien, Annahmen, Simulationsergebnisse und Protokoll ansehen; *ändern* = Szenarien
anlegen, kopieren und bearbeiten, Annahmen pflegen, Simulation rechnen; *freigeben* = Szenario **abschließen**
(Entscheidung festhalten, aktueller Lauf wird Entscheidungsgrundlage), verwerfen und wieder öffnen; *anlegen*,
*löschen* = nicht verwendet (Szenarien werden verworfen, nicht gelöscht).

```bash
# Native Installation
cd /opt/erp/app && sudo -u erp git pull
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py migrate          # szenarioplanung 0001–0003
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py erp_grunddaten   # Profilrechte, Nummernkreis
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py collectstatic --noinput
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py erp_pruefen --ohne-pdf   # erwartet „Trigger: 119/119"
sudo systemctl restart erp erp-worker

# Docker Compose
git pull
docker compose -f deploy/docker-compose.prod.yml up -d --build                # migrate läuft beim Start
docker compose -f deploy/docker-compose.prod.yml exec app python manage.py erp_grunddaten
docker compose -f deploy/docker-compose.prod.yml exec app python manage.py erp_pruefen --ohne-pdf
```

### Einrichtung nach dem Update

1. Bestehende, selbst angelegte Gruppen erhalten das Recht nicht automatisch – unter *Verwaltung → Benutzer &
   Rechte* das Modul *Szenarioplanung* ergänzen (Planer: lesen, ändern; Entscheider zusätzlich freigeben).
   Standardprofile, die das Modul schon kannten (z. B. nach einem Test-Deployment des Branches), lassen sich mit
   `erp_profile --zuruecksetzen` auf den Auslieferungsstand bringen – Achtung: setzt **alle** Standardprofile zurück.
2. Aussagekraft prüfen: Die Simulation nutzt Arbeitspläne, Arbeitsplätze, Schichtmodelle, Betriebskalender,
   Endtermine, Materialbedarf und Liefertermine der offenen Bestellungen. Die **Datenhinweise** jedes Laufs nennen
   Lücken (z. B. Aufträge ohne Endtermin oder Arbeitsplatz, Bestellungen ohne Liefertermin) – diese zuerst
   schließen (siehe auch Engpassradar und Datenqualität).
3. Erstes Szenario: als Leitung oder Fertigungsleitung *Szenarioplanung → Neues Szenario*, z. B. Maschinenausfall
   eines Engpass-Arbeitsplatzes für eine Woche, und *Simulation rechnen*.

Hinweise:

- **Laufzeit:** Ein Lauf liest mit konstant wenigen Abfragen und plant alle offenen Aufträge im Speicher; bei
  einigen hundert Aufträgen dauert das typischerweise Sekunden (Dauer steht am Lauf). Über
  `ERP_SZENARIO_MAX_AUFTRAEGE` wird ein Lauf mit zu vielen offenen Aufträgen mit Meldung abgelehnt, statt den
  Webserver-Timeout zu riskieren.
- **Datenschutz:** Szenarien enthalten keine Personendaten außer dem anlegenden bzw. rechnenden Benutzer im
  Protokoll. Der Betriebsrat erhält keinen Zugriff; Zusatzschichten werden nur als Kapazität (Stunden) simuliert,
  nicht personenbezogen.
- **Grenzen:** nur Vorwärtsplanung mit begrenzter Kapazität in der Reihenfolge der Neuplanung; Material nur über
  freien Bestand und offene Bestellungen (keine Unteraufträge/Reservierungen, Bestellungen ohne Liefertermin ohne
  Startgrenze); Zusatzschicht ohne Uhrzeitlage und ohne Personal-/Qualifikationsprüfung; keine Übernahme in
  produktive Daten (bewusst); keine Kostenbewertung; abgeschlossene Szenarien nur kopierbar; Trigger nur für
  PostgreSQL.
- **Rückbau:** `migrate szenarioplanung zero` (Szenarien, Läufe und Protokoll gehen verloren; produktive Daten sind
  nicht betroffen), App aus `ERP_APPS` entfernen – danach erwartet `erp_pruefen` mit dem alten Stand wieder 115
  Trigger.


## 65. Energie- und Medienverbrauch (P6 / Feature D6)

Die neue App **Energie & Medien** (`apps/energie`, Menü **Energie & Medien**, `/energie/`) erfasst den Verbrauch
von Strom, Erdgas, Wasser, Druckluft, Wärme und weiteren Medien **manuell je Fertigungsauftrag, Arbeitsplatz oder
Anlage**. Jede Erfassung dokumentiert **Einheit**, **Datenquelle** (Zählerablesung, mobiles Messgerät,
Versorgerrechnung, Berechnung aus Nennleistung, Schätzung) und **Zuordnungsmethode** (direkt, pauschal, Aufteilung
nach Vorgabezeit, Gutmenge oder manuell). **Schätzungen** – Datenquelle *Schätzung* oder *Berechnung* sowie jede
als geschätzt markierte Messung/Rechnung – sind gekennzeichnet und tragen ihre Grundlage. Erfassungen an Arbeitsplatz
oder Anlage lassen sich auf Fertigungsaufträge **aufteilen** (Vorschlag aus den Rückmeldungen im Zeitraum); die
Auswertung zeigt Verbrauch je Medium, Arbeitsplatz, Anlage und Auftrag mit Schätzanteil und Verbrauch je Gutstück.
Erfassungen sind unveränderlich, Korrekturen laufen über **Storno mit Grund** und Neuerfassung. Es entstehen
**keine Buchungen**. Automatische Messwerte (MES/OPC UA) sind als spätere Ergänzung vorgesehen (Datenquelle
*Automatische Messung*, *externe Kennung* je Messstelle), aber noch nicht angebunden. Entwicklerdoku:
`docs/Energieverbrauch.md`, Anwenderhilfe: `hilfe/energie.md`.

**Migrationen:** `energie.0001_initial` (Tabellen `energie_medium`, `energie_messstelle`, `energie_erfassung`,
`energie_protokoll`), `energie.0002_trigger` (PostgreSQL-Trigger `en_protokoll_unveraenderlich` – nur
fortschreibbar –, `en_erfassung_schutz` – kein Löschen, erfasste Werte unveränderlich, einzig erlaubt ist das
einmalige Storno mit Grund – und `en_medium_schutz` – Code und Einheit eines Mediums nach der ersten Erfassung fest),
`energie.0003_grunddaten` (Nummernkreis **`ENERGIE`**, Format `EN-JJJJ-NNNNN`, auch in `erp_grunddaten`, sowie die
Standardmedien Strom kWh, Erdgas m³, Wasser m³, Druckluft Nm³ und Wärme kWh ohne Verrechnungspreis). `erp_pruefen`
prüft alle drei als Pflicht-Trigger, danach **122 Pflicht-Trigger**. **Keine neuen Pakete**, **kein Zeitplan**,
**kein Worker nötig**. Neue optionale `.env`-Variablen: `ERP_ENERGIE_MAX_TAGE` (Standard `366`, längster
Verbrauchszeitraum einer Erfassung) und `ERP_ENERGIE_MAX_AUFTEILUNG` (Standard `200` Aufträge je Aufteilung). Neues
Ereignis `energie.erfasst` für Webhooks. Das Rechte-Modul **Energie & Medien** (`energie`) legt der Modulabgleich
beim `migrate` an; `erp_grunddaten` (bzw. `erp_profile`) ergänzt die Profile:

| Profil | Rechte *Energie & Medien* |
|---|---|
| Administrator | alle |
| Leitung, Fertigungsleitung | lesen, anlegen, ändern, löschen |
| Instandhaltung | lesen, anlegen, ändern |
| Produktion | lesen, anlegen |
| Arbeitsvorbereitung, Qualitätsbeauftragter, Buchhaltung | lesen |
| *Nur Lesen* | lesen |
| Sachbearbeiter Einkauf, Vertrieb, Lagerist, Terminal, Hallenmonitor, Betriebsrat, übrige Spezialprofile | keine (gezielt vergebbar) |

Bedeutung: *lesen* = Erfassungen, Auswertung, Medien, Messstellen und Protokoll ansehen; *anlegen* = Verbrauch
erfassen (Menge, Zählerablesung, Berechnung) und auf Fertigungsaufträge aufteilen; *ändern* = Medien und
Messstellen anlegen und pflegen; *löschen* = Erfassungen **stornieren** (mit Grund, nie physisch löschen);
*freigeben* = nicht verwendet.

```bash
# Native Installation
cd /opt/erp/app && sudo -u erp git pull
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py migrate          # energie 0001–0003
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py erp_grunddaten   # Profilrechte, Nummernkreis
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py collectstatic --noinput
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py erp_pruefen --ohne-pdf   # erwartet „Trigger: 122/122"
sudo systemctl restart erp erp-worker

# Docker Compose
git pull
docker compose -f deploy/docker-compose.prod.yml up -d --build                # migrate läuft beim Start
docker compose -f deploy/docker-compose.prod.yml exec app python manage.py erp_grunddaten
docker compose -f deploy/docker-compose.prod.yml exec app python manage.py erp_pruefen --ohne-pdf
```

### Einrichtung nach dem Update

1. Bestehende, selbst angelegte Gruppen erhalten das Recht nicht automatisch – unter *Verwaltung → Benutzer &
   Rechte* das Modul *Energie & Medien* ergänzen (Erfasser: lesen, anlegen; Verantwortliche zusätzlich ändern und
   löschen). Standardprofile lassen sich mit `erp_profile --zuruecksetzen` auf den Auslieferungsstand bringen –
   Achtung: setzt **alle** Standardprofile zurück.
2. **Mess- und Zuordnungsregeln festlegen** (Abhängigkeit laut Agenda): Die ausgelieferten Standardwerte sind in
   `docs/Energieverbrauch.md` Abschnitt „Mess- und Zuordnungsregeln“ beschrieben (Zeitraumzuordnung nach Ende
   „bis“, Schätzkennzeichnung, Aufteilung nach Vorgabezeit/Gutmenge). Betriebliche Abweichungen (z. B. welche
   Zähler monatlich abgelesen werden, wer Verrechnungspreise pflegt) als Arbeitsanweisung festhalten.
3. Unter *Energie & Medien → Medien* Medien prüfen, nicht benötigte deaktivieren, optional **Verrechnungspreise**
   (Richtwert für die Kostenbewertung) eintragen; unter *Messstellen* die Zähler mit Zählernummer, Bezug
   (Arbeitsplatz/Anlage) und **Umrechnungsfaktor** anlegen (z. B. Wandlerfaktor; Gas in kWh: Brennwert ×
   Zustandszahl). Medium und Faktor sind nach der ersten Ablesung fest – bei Zählertausch neue Messstelle anlegen.
4. Erste Ablesung je Messstelle mit **altem und neuem Stand** erfassen; danach übernimmt das ERP den Vorstand.

Hinweise:

- **Datenschutz:** Erfassungen enthalten keine Personendaten außer dem erfassenden bzw. stornierenden Benutzer.
  Verbräuche werden nur je Auftrag, Arbeitsplatz und Anlage ausgewertet, nicht je Person; Terminal und Betriebsrat
  erhalten keinen Zugriff.
- **Audit-Log:** Medien, Messstellen, Erfassungen und Protokoll sind vom allgemeinen Audit-Log ausgenommen – alle
  Vorgänge stehen im eigenen, per Trigger unveränderlichen Energieprotokoll.
- **Grenzen:** keine automatische Messwertübernahme (vorgesehen über Datenquelle *Automatische Messung* und
  *externe Kennung*); keine Buchung in Fibu/Kostenrechnung und keine Übernahme in die Nachkalkulation; keine
  zeitanteilige Aufteilung von Zeiträumen über Monatsgrenzen (Zuordnung nach Ende „bis“); keine Kennzahl in der
  Kennzahlenbibliothek (Erweiterung in der Entwicklerdoku beschrieben); Trigger nur für PostgreSQL.
- **Rückbau:** `migrate energie zero` (Erfassungen, Messstellen und Protokoll gehen verloren; Fertigung, Stammdaten
  und Anlagen sind nicht betroffen), App aus `ERP_APPS` und `path("energie/", …)` aus `config/urls.py` entfernen –
  danach erwartet `erp_pruefen` mit dem alten Stand wieder 119 Trigger.

## 66. KI-gestützte Entwürfe und freigabepflichtige Aktionen (P6 / Feature B4)

Die neue App **KI-Entwürfe & Aktionen** (`apps/ki_aktionen`, Menü **KI-Entwürfe & Aktionen**, `/ki-aktionen/`)
lässt einen unter **KI-Anbindung** (B1) freigegebenen KI-Dienst Vorschläge für wiederkehrende Aufgaben erstellen:
**E-Mail-Entwurf**, **Zusammenfassung einer Schichtübergabe**, **Schichtbuch-Eintrag** und **vorbereiteter
Änderungsantrag (ECO)**. Die KI schreibt **nie** selbst ins ERP: Der Ersteller prüft und bearbeitet den Vorschlag
und reicht ihn ein (Inhalt danach per Prüfsumme eingefroren); eine berechtigte Person sieht vor der Freigabe die
**vollständigen Auswirkungen** und gibt **ausdrücklich** frei (Bestätigungshäkchen, **Vier-Augen-Prinzip**). Erst
dann ruft das ERP den bestehenden Fachservice auf – mit den Rechten der freigebenden Person, die dabei erneut geprüft
werden – und legt im Zielmodul **nur einen Entwurf** an (Schichtbuch-Entwurf ohne Nummer bzw. Änderungsantrag im
Status *Entwurf*). E-Mail-Entwürfe werden **nie versendet** (nur Text bzw. `mailto:`-Link). Buchungen, Zahlungen,
Bestellungen, Personalentscheidungen und Löschungen sind ausgeschlossen (feste Allowlist). Eingefügte E-Mails und
Dokumenttexte gelten als nicht vertrauenswürdig und können keine Rechte erweitern. Jeder Schritt steht im
hash-verketteten, unveränderlichen **KI-Aktionsprotokoll**. Ist im Workflow-Modul eine aktive Freigabekette für den
Prozess **„KI-Vorschlag freigeben“** (`ki_aktionen.vorschlag`) angelegt, läuft die Freigabe über diese Kette.
Entwicklerdoku: `docs/KI_Aktionen.md`, Anwenderhilfe: `hilfe/ki_aktionen.md`.

**Standardmäßig abgeschaltet** (`ERP_KI_AKTIONEN_AKTIV=0`). Voraussetzung für KI-Vorschläge ist außerdem ein
aktiver, getesteter Anbieter unter *KI-Anbindung* mit den nötigen Datenkategorien (E-Mail: *Dokumente*,
Schichtbuch: *Produktion*, Änderungsantrag: *Artikel*) und `ERP_KI_AKTIV=1`. Ohne KI-Dienst entsteht ein leerer
Entwurf zum manuellen Ausfüllen.

**Migrationen:** `ki_aktionen.0001_initial` (Tabellen `ki_aktionen_kivorschlag`, `ki_aktionen_kiaktionsprotokoll`),
`ki_aktionen.0002_trigger` (PostgreSQL-Trigger `kia_unveraenderlich` – Protokoll nur fortschreibbar – und
`kia_vorschlag_schutz` – kein Löschen, nur erlaubte Statusübergänge, Inhalt ab Einreichung eingefroren,
abgeschlossene Vorschläge unveränderlich), `ki_aktionen.0003_grunddaten` (Nummernkreis **`KIVORSCHLAG`**, Format
`KV-JJJJ-NNNNN`, auch in `erp_grunddaten`). `erp_pruefen` prüft beide Trigger als Pflicht-Trigger, danach
**124 Pflicht-Trigger**, und meldet zusätzlich „Hash-Kette KI-Aktionsprotokoll: N geprüft, M Fehler“. **Keine
neuen Pakete**, **kein Zeitplan**, **kein Worker nötig**. Neue optionale `.env`-Variablen:

| Variable | Standard | Bedeutung |
|---|---|---|
| `ERP_KI_AKTIONEN_AKTIV` | `0` | Modul einschalten (`1`); aus = keine neuen Vorschläge und keine Freigaben, Bestand bleibt lesbar |
| `ERP_KI_AKTIONEN_VIER_AUGEN` | `1` | Ersteller darf den eigenen Vorschlag nicht freigeben |
| `ERP_KI_AKTIONEN_LIMIT_STUNDE` | `20` | Vorschläge je Benutzer und Stunde |
| `ERP_KI_AKTIONEN_LIMIT_TAG` | `100` | Vorschläge je Benutzer und Tag |
| `ERP_KI_AKTIONEN_MAX_EINGABE` | `8000` | Höchstlänge der Stichpunkte/eingefügten Texte (Zeichen) |

Neue Ereignisse `ki_aktionen.freigegeben` und `ki_aktionen.ausgefuehrt` für Webhooks. Das Rechte-Modul
**KI-Entwürfe & Aktionen** (`ki_aktionen`) legt der Modulabgleich beim `migrate` an; `erp_grunddaten` (bzw.
`erp_profile`) ergänzt die Profile:

| Profil | Rechte *KI-Entwürfe & Aktionen* |
|---|---|
| Administrator | alle |
| Leitung, Fertigungsleitung | lesen, anlegen, freigeben |
| Produktion, Arbeitsvorbereitung, Qualitätsbeauftragter, Instandhaltung | lesen, anlegen |
| *Nur Lesen*, Terminal, Hallenmonitor, Betriebsrat, übrige Profile | keine (gezielt vergebbar) |

Bedeutung: *lesen* = Modul öffnen, eigene Vorschläge und eigenes Protokoll sehen; *anlegen* = Vorschläge erzeugen,
bearbeiten, einreichen und verwerfen (zusätzlich Leserechte auf die Bezugsdaten, z. B. Schichtbuch, Änderungswesen,
Stammdaten); *freigeben* = alle Vorschläge sehen, freigeben oder ablehnen – **zusätzlich** ist das Fachrecht im
Zielmodul nötig (`schichtbuch.anlegen`, `aenderungswesen.anlegen`, für E-Mail-Texte `postfach.anlegen`) –, gesamtes
Protokoll und Integritätsprüfung; *ändern*, *löschen* = nicht verwendet.

```bash
# Native Installation
cd /opt/erp/app && sudo -u erp git pull
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py migrate          # ki_aktionen 0001–0003
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py erp_grunddaten   # Profilrechte, Nummernkreis
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py collectstatic --noinput
sudo -u erp /opt/erp/venv/bin/python /opt/erp/app/manage.py erp_pruefen --ohne-pdf   # erwartet „Trigger: 124/124“
sudo systemctl restart erp erp-worker

# Docker Compose
git pull
docker compose -f deploy/docker-compose.prod.yml up -d --build                # migrate läuft beim Start
docker compose -f deploy/docker-compose.prod.yml exec app python manage.py erp_grunddaten
docker compose -f deploy/docker-compose.prod.yml exec app python manage.py erp_pruefen --ohne-pdf
```

### Einrichtung nach dem Update

1. Bestehende, selbst angelegte Gruppen erhalten das Recht nicht automatisch – unter *Verwaltung → Benutzer &
   Rechte* das Modul *KI-Entwürfe & Aktionen* ergänzen (Ersteller: lesen, anlegen; Freigebende zusätzlich
   freigeben). Standardprofile lassen sich mit `erp_profile --zuruecksetzen` auf den Auslieferungsstand bringen –
   Achtung: setzt **alle** Standardprofile zurück.
2. Unter *KI-Anbindung* prüfen, welcher Anbieter welche Datenkategorien erhalten darf (personenbezogene Daten nur an
   lokale Anbieter, siehe Abschnitt 52).
3. Freigaberegeln festlegen: Vier-Augen-Prinzip beibehalten (Standard). Wer mehrstufige Freigaben, Gruppen oder
   Fristen braucht, legt unter *Workflows → Freigabeketten* eine Kette für den Prozess **„KI-Vorschlag freigeben“**
   an.
4. In `.env` `ERP_KI_AKTIONEN_AKTIV=1` setzen und den Dienst neu starten.

Hinweise:

- **Datenschutz:** An den KI-Dienst gehen nur die Stichpunkte des Erstellers und die von ihm gewählten, für ihn
  lesbaren Bezugsdaten in den freigegebenen Datenkategorien. Vorschlagsinhalte werden in der Datenbank gespeichert
  (Nachvollziehbarkeit der Freigabe); das Aktionsprotokoll enthält nur Metadaten und SHA-256-Prüfsummen. Hinweis an
  Ersteller: keine unnötigen Personendaten in Stichpunkte oder eingefügte E-Mails übernehmen.
- **Audit-Log:** Das Aktionsprotokoll ist vom allgemeinen Audit-Log ausgenommen (eigene, per Trigger unveränderliche
  Hash-Kette); die Integrität prüfen `erp_pruefen` und *KI-Entwürfe & Aktionen → Protokoll → Integrität prüfen*.
- **Grenzen:** vier Vorschlagsarten; kein E-Mail-Versand und kein Postfach-Entwurf; keine Schreibwerkzeuge über
  MCP; im Zielmodul entstehen nur Entwürfe, deren fachliche Freigabe manuell bleibt; Limit über den Django-Cache;
  Trigger nur für PostgreSQL.
- **Rückbau:** `ERP_KI_AKTIONEN_AKTIV=0` genügt zum Abschalten. Vollständig: `migrate ki_aktionen zero`
  (Vorschläge und Protokoll gehen verloren; im Zielmodul angelegte Entwürfe bleiben), App aus `ERP_APPS` und
  `path("ki-aktionen/", …)` aus `config/urls.py` entfernen – danach erwartet `erp_pruefen` mit dem alten Stand
  wieder 122 Trigger.
- **Modell prüfen (optional, vor dem Einschalten):** `python manage.py ki_aktionen_pruefmodell --modell llama3.1:8b
  --bericht pruefmodell.md` testet das lokale Ollama-Modell mit erfundenen Beispielen (Textqualität,
  Prompt-Injection), ohne Geschäftsdaten zu schreiben – Details in `docs/KI_Aktionen.md`, Abschnitt „Modell prüfen“.

## 67. Oberflächenmodernisierung – Überblick und Update (Branch `feature/ui-modernisierung`)

Seitennavigation nach Fachbereichen, überarbeitetes CSS mit eigenem CSS, Live-Signale per WebSocket, Browser-
Schnittstellen, Fotos zu Aufträgen und Schutz vor Mehrfachabsendung. **Eine bestehende Installation läuft nach dem
Update ohne Infrastrukturänderung weiter**; der WebSocket-Dienst ist optional (ohne ihn fragt der Browser wie
bisher regelmäßig ab).

Nach dem Update (update.sh erledigt das automatisch, manuell sonst):
```bash
pip install -r requirements.txt      # neu: uvicorn, websockets (nur für den optionalen WebSocket-Dienst)
python manage.py migrate             # neue Tabellen: core_oberflaechenstil, core_einmaltoken, core_auftragsfoto
python manage.py collectstatic --noinput
```

## 68. Live-Signale per WebSocket (optional)

* Zusatzprozess `uvicorn config.asgi_ws:application --port 8001` (Compose-Dienst `ws`, systemd `erp-ws.service`).
  gunicorn/WSGI bleibt unverändert. Verteilung prozessübergreifend über PostgreSQL `LISTEN/NOTIFY` (Kanal
  `erp_live`) – kein Redis nötig. Es werden nur Signale ohne Inhalte gesendet (Typ, ggf. ID); die Seite lädt die
  Daten danach über die normalen, rechtegeprüften Ansichten.
* Anmeldung über das Session-Cookie, Prüfung von Origin (gleicher Host bzw. `CSRF_TRUSTED_ORIGINS`) und Modulrechten.
* Proxy: Die Caddy-Vorlagen leiten `/ws/*` an Port 8001 weiter. **Native Installation:** update.sh schreibt das
  Caddyfile nicht neu – den Block `handle /ws/* { reverse_proxy 127.0.0.1:8001 }` aus `deploy/caddy/Caddyfile.nativ`
  übernehmen. **Eigener nginx:**
  ```nginx
  location /ws/ {
      proxy_pass http://127.0.0.1:8001;
      proxy_http_version 1.1;
      proxy_set_header Upgrade $http_upgrade;
      proxy_set_header Connection "upgrade";
      proxy_set_header Host $host;
      proxy_set_header X-Forwarded-Proto $scheme;
      proxy_read_timeout 3600s;
  }
  ```
* Ohne Dienst oder Proxy-Block: Glocke (60 s), Hallenmonitor und Job-Fortschritt fragen wie bisher ab.
* Einstellungen: `ERP_LIVE_AKTIV` (Standard an), `ERP_WS_URL` (`/ws/live/`), `ERP_WS_MAX_VERBINDUNGEN`,
  `ERP_WS_PRUEFINTERVALL`. Zustand: `GET /ws/status`.

## 69. Fotos zu Aufträgen

* Auf Vertriebsaufträgen und Fertigungsaufträgen: Drag & Drop, Mehrfachauswahl, Kamera (Mobilgeräte), Galerie mit
  Großansicht. Rechte im jeweiligen Modul: ansehen = lesen, hochladen = ändern, löschen = löschen (eigene Fotos
  auch mit ändern).
* **Nicht im DMS:** Das DMS ist GoBD/WORM (nicht löschbar); Fotos können Personen zeigen und müssen löschbar sein
  (DSGVO). Daher eigenes Modell `Auftragsfoto`, Protokollierung im Audit-Log.
* Jedes Bild wird mit Pillow geprüft (nur JPEG/PNG/WebP) und neu gespeichert – EXIF/GPS und andere Metadaten
  werden entfernt, lange Kante max. 3000 px. Limits: `ERP_FOTO_MAX_MB` (15), `ERP_FOTO_MAX_DATEIEN` (20),
  `ERP_FOTO_MAX_KANTE` (3000), `ERP_FOTO_MAX_PIXEL` (50 Mio.).
* Ablage unter `MEDIA_ROOT/auftragsfotos/` – wird von `backup.sh`/`restore.sh` (ganzes Media-Verzeichnis) erfasst.
  Auslieferung nur über die rechtegeprüfte Ansicht `/fotos/<id>/datei/`, nie direkt über `/media/`.
* Proxy-Limit: Caddy-Vorlage 50 MB. **nginx:** `client_max_body_size 50m;` setzen (Standard 1 MB würde Fotos mit
  „413" ablehnen).

## 70. Eigenes CSS, Browser-Schnittstellen, Mehrfachabsendung

* **Eigenes CSS:** Verwaltung → Oberfläche (nur Recht `verwaltung`). Keine `url()`/`@import`/HTML-Zeichen.
  Notabschaltung: `python manage.py erp_eigenes_css --aus` oder Umgebungsvariable `ERP_EIGENES_CSS=0`.
* **Browser-Schnittstellen:** Kopierknöpfe für Beleg-/Auftragsnummern und IBAN, Browserdruck mit Druckansicht,
  Teilen (wo verfügbar), Desktop-Hinweise nur nach Einschalten auf der Benachrichtigungsseite (nur über HTTPS),
  Hallenmonitor hält den Bildschirm wach (Wake Lock) und hat einen Vollbildknopf.
* **Mehrfachabsendung:** Schaltflächen werden beim Absenden gesperrt, nach kurzer Zeit erscheint ein Warte-Hinweis;
  serverseitig verhindert ein Einmal-Token (Middleware `EinmalTokenMiddleware`, Tabelle `core_einmaltoken`) die
  doppelte Ausführung. Ausgenommen: `ERP_EINMAL_AUSNAHMEN` (Standard `/api/`, `/admin/`, `/portal/`,
  `/produktion/terminal/`, `/mcp/`, `/anmelden/`, `/abmelden/`); Formulare mit `data-erp-wiederholbar` bzw.
  `data-erp-ohne-sperre`. Abschalten: `ERP_EINMAL_AKTIV=0`.
