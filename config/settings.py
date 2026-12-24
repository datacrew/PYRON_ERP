"""Zentrale Einstellungen des ERP-Systems.

Alle umgebungsabhängigen Werte kommen aus Umgebungsvariablen (siehe .env.example).
"""
import os
import sys
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def _env_liste(name, standard=""):
    return [x.strip() for x in os.environ.get(name, standard).split(",") if x.strip()]


def _env_bool(name, standard=False):
    wert = os.environ.get(name)
    if wert is None or wert.strip() == "":
        return standard
    return wert.strip().lower() in ("1", "true", "ja", "yes", "on")


# DEBUG ist nur für die Entwicklung voreingestellt; im Produktivbetrieb DJANGO_DEBUG=0 setzen.
DEBUG = _env_bool("DJANGO_DEBUG", True)
_ENTWICKLUNGS_SCHLUESSEL = "nur-fuer-entwicklung-bitte-aendern"
SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "" if not DEBUG else _ENTWICKLUNGS_SCHLUESSEL)
if not DEBUG and (not SECRET_KEY or SECRET_KEY == _ENTWICKLUNGS_SCHLUESSEL or len(SECRET_KEY) < 40):
    from django.core.exceptions import ImproperlyConfigured

    raise ImproperlyConfigured(
        "Produktivbetrieb (DJANGO_DEBUG=0): DJANGO_SECRET_KEY muss gesetzt sein (zufällig, mindestens 40 Zeichen). "
        "Erzeugen z. B. mit: python3 -c \"import secrets; print(secrets.token_urlsafe(50))\""
    )

ALLOWED_HOSTS = _env_liste("DJANGO_ALLOWED_HOSTS", "*" if DEBUG else "")
if not DEBUG:
    if not ALLOWED_HOSTS or "*" in ALLOWED_HOSTS:
        from django.core.exceptions import ImproperlyConfigured

        raise ImproperlyConfigured("Produktivbetrieb: DJANGO_ALLOWED_HOSTS muss die Domain(s) enthalten (kein „*“).")
    # interne Namen für Healthchecks (Container/Systemd) – ändern nichts an der öffentlichen Erreichbarkeit
    ALLOWED_HOSTS += [h for h in _env_liste("ERP_INTERNE_HOSTS", "localhost,127.0.0.1,app") if h not in ALLOWED_HOSTS]
CSRF_TRUSTED_ORIGINS = _env_liste(
    "DJANGO_CSRF_TRUSTED_ORIGINS",
    "http://localhost:8000,http://127.0.0.1:8000,http://localhost:3000,http://127.0.0.1:3000,"
    "https://*.abacusai.app,https://*.preview.abacusai.app" if DEBUG else "",
)

# ---------------------------------------------------------------- Sicherheit (Produktivbetrieb)
# ERP_HTTPS=1: Anwendung läuft hinter einem Reverse Proxy mit HTTPS (Caddy). Standard: an, wenn DEBUG aus.
ERP_HTTPS = _env_bool("ERP_HTTPS", not DEBUG)
if ERP_HTTPS:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_SSL_REDIRECT = _env_bool("DJANGO_SSL_REDIRECT", True)
    # Healthcheck wird intern per HTTP aufgerufen
    SECURE_REDIRECT_EXEMPT = [r"^gesundheit/$"]
    SECURE_HSTS_SECONDS = int(os.environ.get("DJANGO_HSTS_SEKUNDEN") or 0)
    SECURE_HSTS_INCLUDE_SUBDOMAINS = _env_bool("DJANGO_HSTS_SUBDOMAINS", False)
    SECURE_HSTS_PRELOAD = _env_bool("DJANGO_HSTS_PRELOAD", False)
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_AGE = int(os.environ.get("ERP_SITZUNG_SEKUNDEN") or 10 * 3600)  # ein Arbeitstag
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
X_FRAME_OPTIONS = "DENY"

# ERP-Fachmodule (Reihenfolge = Ladereihenfolge)
ERP_APPS = [
    "apps.core",
    "apps.stammdaten",
    "apps.belege",
    "apps.lager",
    "apps.einkauf",
    "apps.wareneingang",
    "apps.qualitaet",
    "apps.anlagen",
    "apps.projekte",
    "apps.workflows",
    "apps.produktion",
    "apps.bde",
    "apps.akkord",
    "apps.zeiterfassung",
    "apps.intercompany",
    "apps.zeitdaten",
    "apps.vertrieb",
    "apps.versand",
    "apps.edi",
    "apps.shopapi",
    "apps.fibu",
    "apps.fibu_bank",
    "apps.fibu_mahnwesen",
    "apps.fibu_sepa",
    "apps.fibu_abschluss",
    "apps.reporting",
    "apps.dms",
    "apps.postfach",
    "apps.jobs",
    "apps.druck",
    "apps.etiketten",
    "apps.etiketten_vorlagen",
    "apps.rma",
    "apps.zoll",
    "apps.intrastat",
    "apps.ustva",
    "apps.paketversand",
    "apps.instandhaltung",
    "apps.gefahrgut",
    "apps.preise",
    "apps.pruefmittel",
    "apps.aenderungswesen",
    "apps.portale",
    "apps.vertraege",
    "apps.kalkulation",
    "apps.kennzahlen",
    "apps.hallenmonitor",
    "apps.schichtbuch",
    "apps.engpassradar",
    "apps.materialbereitstellung",
    "apps.ausschuss",
    "apps.werkzeuge",
    "apps.benachrichtigungen",
    "apps.datenqualitaet",
    "apps.szenarioplanung",
    "apps.energie",
    "apps.ki",
    "apps.assistent",
    "apps.personal",
    "apps.personal_entgelt",
    "apps.personal_unterlagen",
    "apps.qualifikationen",
    "apps.schichtplanung",
    "apps.schichtplanung_abwesenheit",
    "apps.lohnvorbereitung",
    "apps.mcp",
    "apps.ki_aktionen",
]

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.humanize",
    "django.contrib.postgres",
    "rest_framework",
    "rest_framework.authtoken",
    "drf_spectacular",
    *ERP_APPS,
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.locale.LocaleMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    # Portal (P5 E8): eigene Sitzung unter /portal/, request.user dort immer anonym
    "apps.portale.sitzung.PortalSitzungMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "apps.core.middleware.AktuellerBenutzerMiddleware",
    # P5 E10: erzwungener Passwortwechsel bzw. 2FA-Einrichtung nach Ablauf der Übergangsfrist
    "apps.core.middleware.SicherheitMiddleware",
    # UI-Modernisierung Punkt 6: serverseitiger Schutz vor Mehrfachabsendung (nur Requests mit Einmal-Token)
    "apps.core.einmal.EinmalTokenMiddleware",
]

# Entwicklung: django-debug-toolbar nur bei DEBUG=1 UND ERP_DEBUG_TOOLBAR=1 und nur, wenn das Paket aus
# requirements-dev.txt installiert ist. Produktiv (requirements.txt) wird es weder benötigt noch geladen.
ERP_DEBUG_TOOLBAR = DEBUG and _env_bool("ERP_DEBUG_TOOLBAR", False)
if ERP_DEBUG_TOOLBAR:
    try:
        import debug_toolbar  # noqa: F401
    except ImportError:
        ERP_DEBUG_TOOLBAR = False
    else:
        INSTALLED_APPS.append("debug_toolbar")
        MIDDLEWARE.insert(0, "debug_toolbar.middleware.DebugToolbarMiddleware")
        INTERNAL_IPS = _env_liste("ERP_DEBUG_TOOLBAR_IPS", "127.0.0.1,::1")

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "apps.core.context_processors.erp_kontext",
                "apps.core.context_processors.oberflaeche",
            ],
            # ERP-Filter (euro, zahl, attr ...) in allen Vorlagen inkl. DB-Belegvorlagen verfügbar
            "builtins": ["apps.core.templatetags.erp"],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.environ.get("POSTGRES_DB", "erp"),
        "USER": os.environ.get("POSTGRES_USER", "erp"),
        "PASSWORD": os.environ.get("POSTGRES_PASSWORD", "erp"),
        "HOST": os.environ.get("POSTGRES_HOST", "localhost"),
        "PORT": os.environ.get("POSTGRES_PORT", "5432"),
        "CONN_MAX_AGE": int(os.environ.get("POSTGRES_CONN_MAX_AGE") or 60),
    }
}

# Cache (Feature 17): keine zusätzliche Pflicht-Abhängigkeit. ERP_CACHE_BACKEND:
#   "lokal" – Arbeitsspeicher je Prozess (Standard bei DEBUG/Tests),
#   "datei" – Dateicache, von allen Gunicorn-Workern geteilt (Standard im Betrieb),
#   "redis" – nur wenn ERP_REDIS_URL gesetzt ist (Paket „redis“ separat installieren),
#   "aus"   – Cache deaktiviert.
# Gecacht werden nur Rechte/Menü, Oberflächen-Stammdaten und Dashboard-Kennzahlen – nie GoBD-relevante Daten
# (siehe apps/core/cache.py und docs/PERFORMANCE.md).
ERP_REDIS_URL = os.environ.get("ERP_REDIS_URL", "").strip()
ERP_CACHE_BACKEND = (os.environ.get("ERP_CACHE_BACKEND", "").strip().lower()
                     or ("redis" if ERP_REDIS_URL else "lokal" if DEBUG else "datei"))
if sys.argv[1:2] == ["test"]:  # Tests immer mit prozesslokalem Cache (kein geteilter Datei-/Redis-Cache)
    ERP_CACHE_BACKEND = "lokal"
ERP_CACHE_RECHTE_SEKUNDEN = int(os.environ.get("ERP_CACHE_RECHTE_SEKUNDEN") or 300)
ERP_CACHE_KENNZAHLEN_SEKUNDEN = int(os.environ.get("ERP_CACHE_KENNZAHLEN_SEKUNDEN") or 600)
if ERP_CACHE_BACKEND == "redis" and ERP_REDIS_URL:
    _cache = {"BACKEND": "django.core.cache.backends.redis.RedisCache", "LOCATION": ERP_REDIS_URL}
elif ERP_CACHE_BACKEND == "datei":
    import tempfile as _tempfile

    _cache = {"BACKEND": "django.core.cache.backends.filebased.FileBasedCache",
              "LOCATION": os.environ.get("ERP_CACHE_PFAD") or str(Path(_tempfile.gettempdir()) / "pyron_erp_cache"),
              "OPTIONS": {"MAX_ENTRIES": 5000}}
elif ERP_CACHE_BACKEND == "aus":
    _cache = {"BACKEND": "django.core.cache.backends.dummy.DummyCache"}
else:
    ERP_CACHE_BACKEND = "lokal"
    _cache = {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "pyron-erp",
              "OPTIONS": {"MAX_ENTRIES": 5000}}
CACHES = {"default": {**_cache, "KEY_PREFIX": "pyron"}}

# Testläufer leert den Cache vor jedem Test (Rollbacks lösen keine Invalidierungs-Signale aus)
TEST_RUNNER = "apps.core.testrunner.ErpTestRunner"

# Anmeldung: lokal (ModelBackend) und optional LDAP/Active Directory (Feature 4, config/ldap_konfig.py).
# Ohne ERP_LDAP_AKTIV=1 bleibt es bei der reinen lokalen Anmeldung.
from config.ldap_konfig import ldap_einstellungen as _ldap_einstellungen  # noqa: E402

globals().update(_ldap_einstellungen(os.environ))

# Sperre nach Fehlversuchen (P5 E10): das Sperr-Backend steht vor allen anderen und lehnt gesperrte Konten ab –
# für Browser-Anmeldung, API-Basic-Auth und Token-Abruf, lokal wie LDAP. Es liefert selbst nie einen Benutzer.
AUTHENTICATION_BACKENDS = ["apps.core.sicherheit_backend.SperrBackend", *AUTHENTICATION_BACKENDS]

# Passwortrichtlinie (P5 E10): Mindestlänge, Zeichenklassen und Historie kommen aus der Sicherheitsrichtlinie
# (Verwaltung → Sicherheit); die Startwerte unten gelten bis zur ersten Änderung in der Oberfläche.
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "apps.core.passwort_validatoren.MindestlaengeValidator"},
    {"NAME": "apps.core.passwort_validatoren.ZeichenklassenValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "apps.core.passwort_validatoren.HistorieValidator"},
]
ERP_PASSWORT_MIN_LAENGE = int(os.environ.get("ERP_PASSWORT_MIN_LAENGE") or 12)
ERP_PASSWORT_ZEICHENKLASSEN = int(os.environ.get("ERP_PASSWORT_ZEICHENKLASSEN") or 3)
ERP_PASSWORT_HISTORIE = int(os.environ.get("ERP_PASSWORT_HISTORIE") or 5)
ERP_PASSWORT_MAX_ALTER_TAGE = int(os.environ.get("ERP_PASSWORT_MAX_ALTER_TAGE") or 0)
ERP_ANMELDUNG_SPERRE_VERSUCHE = int(os.environ.get("ERP_ANMELDUNG_SPERRE_VERSUCHE") or 5)
ERP_ANMELDUNG_SPERRE_MINUTEN = int(os.environ.get("ERP_ANMELDUNG_SPERRE_MINUTEN") or 15)
# Zwei-Faktor-Anmeldung (TOTP): Pflicht für Systemadministratoren und diese Berechtigungsprofile, Übergangsfrist
ERP_2FA_SUPERUSER = _env_bool("ERP_2FA_SUPERUSER", True)
ERP_2FA_GRUPPEN = _env_liste("ERP_2FA_GRUPPEN", "Administrator,Buchhaltung,Leitung")
ERP_2FA_FRIST_TAGE = int(os.environ.get("ERP_2FA_FRIST_TAGE") or 14)
ERP_2FA_AUSSTELLER = os.environ.get("ERP_2FA_AUSSTELLER", "PYRON ERP").strip() or "PYRON ERP"

# Lokalisierung Deutschland
# Gesetzlicher Mindestlohn (€/h) als Untergrenze der Akkord-/Zeitlohngarantie.
# Stand 01.01.2026: 13,90 € (ab 01.01.2027 voraussichtlich 14,60 €) – vor Produktivbetrieb prüfen.
from decimal import Decimal as _Decimal  # noqa: E402

ERP_MINDESTLOHN = _Decimal(os.environ.get("ERP_MINDESTLOHN", "13.90"))
# Lohnsatz für die Soll-Kalkulation, falls zur Lohngruppe kein Mitarbeiter mit Akkordrichtsatz existiert
ERP_STANDARD_LOHNSATZ = _Decimal(os.environ.get("ERP_STANDARD_LOHNSATZ", "18.00"))

LANGUAGE_CODE = "de"
LANGUAGES = [("de", "Deutsch")]
TIME_ZONE = "Europe/Berlin"
USE_I18N = True
USE_TZ = True
USE_THOUSAND_SEPARATOR = True
DECIMAL_SEPARATOR = ","
THOUSAND_SEPARATOR = "."

STATIC_URL = "static/"
STATIC_ROOT = Path(os.environ.get("ERP_STATIC_ROOT", BASE_DIR / "staticfiles"))
# Produktiv: komprimierte, versionierte Dateien (WhiteNoise); Caddy liefert /static/ zusätzlich direkt aus.
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage" if DEBUG
                    else "whitenoise.storage.CompressedManifestStaticFilesStorage"},
}
STATICFILES_DIRS = [BASE_DIR / "static"]
# Belegarchiv – wird NICHT öffentlich ausgeliefert, sondern nur über rechtegeprüfte Views
MEDIA_ROOT = Path(os.environ.get("ERP_MEDIA_ROOT", BASE_DIR / "media"))
MEDIA_URL = "/media/"

# Dokumentenmanagement (DMS): OCR-Sprache(n) für Tesseract und Zeitlimit je Seite (Sekunden)
ERP_DMS_OCR_SPRACHE = os.environ.get("ERP_DMS_OCR_SPRACHE", "deu")
ERP_DMS_OCR_TIMEOUT = int(os.environ.get("ERP_DMS_OCR_TIMEOUT", "180"))
# Eingangsordner (Hotfolder) für Scanner/E-Mail-Ablage – eingelesen von „manage.py dms_eingang“
ERP_DMS_EINGANG = Path(os.environ.get("ERP_DMS_EINGANG", BASE_DIR / "eingang"))


def _env_oder_datei(name, standard=""):
    """Wert aus NAME oder – für Docker-/systemd-Secrets – aus der Datei in NAME_FILE."""
    datei = os.environ.get(f"{name}_FILE")
    if datei and Path(datei).is_file():
        return Path(datei).read_text(encoding="utf-8").strip()
    return os.environ.get(name, standard)


# Rechnungseingang per E-Mail („manage.py dms_mailabruf", IMAP über SSL/TLS). Ohne Host ist der Abruf deaktiviert.
# Zugangsdaten nur über Umgebung/.env bzw. ERP_DMS_IMAP_PASSWORD_FILE – nie im Code.
# WORM-Speicher: aus | logisch (Standard) | os (chattr +i, nur Produktion); optional S3 Object Lock
ERP_DMS_WORM_MODUS = os.environ.get("ERP_DMS_WORM_MODUS", "logisch")
ERP_DMS_WORM_PFAD = os.environ.get("ERP_DMS_WORM_PFAD", "")
ERP_DMS_WORM_S3_BUCKET = os.environ.get("ERP_DMS_WORM_S3_BUCKET", "")
ERP_DMS_WORM_S3_PRAEFIX = os.environ.get("ERP_DMS_WORM_S3_PRAEFIX", "worm/")
ERP_DMS_WORM_S3_ENDPOINT = os.environ.get("ERP_DMS_WORM_S3_ENDPOINT", "")
ERP_DMS_WORM_S3_REGION = os.environ.get("ERP_DMS_WORM_S3_REGION", "")
ERP_DMS_IMAP_HOST = os.environ.get("ERP_DMS_IMAP_HOST", "")
ERP_DMS_IMAP_PORT = int(os.environ.get("ERP_DMS_IMAP_PORT", "993"))
ERP_DMS_IMAP_USER = os.environ.get("ERP_DMS_IMAP_USER", "")
ERP_DMS_IMAP_PASSWORD = _env_oder_datei("ERP_DMS_IMAP_PASSWORD")
ERP_DMS_IMAP_ORDNER = os.environ.get("ERP_DMS_IMAP_ORDNER", "INBOX")
# Zielordner für verarbeitete Mails (leer = nur als gelesen markieren) und für Mails ohne verwertbaren Anhang/Fehler
ERP_DMS_IMAP_ZIELORDNER = os.environ.get("ERP_DMS_IMAP_ZIELORDNER", "")
ERP_DMS_IMAP_FEHLERORDNER = os.environ.get("ERP_DMS_IMAP_FEHLERORDNER", "")
# Optional: nur Absender (Adressen oder @domain, kommagetrennt) übernehmen
ERP_DMS_IMAP_ABSENDER = [a.strip().lower() for a in os.environ.get("ERP_DMS_IMAP_ABSENDER", "").split(",")
                         if a.strip()]
ERP_DMS_IMAP_ART = os.environ.get("ERP_DMS_IMAP_ART", "ER")
ERP_DMS_IMAP_MAX_MAILS = int(os.environ.get("ERP_DMS_IMAP_MAX_MAILS", "50"))
ERP_DMS_IMAP_TIMEOUT = int(os.environ.get("ERP_DMS_IMAP_TIMEOUT", "60"))
ERP_DMS_IMAP_SICHERHEIT = os.environ.get("ERP_DMS_IMAP_SICHERHEIT", "SSL").upper()  # SSL oder STARTTLS

# E-Mail-Anbindung (Modul „postfach"): Postfächer werden in der Oberfläche gepflegt. Gespeicherte Passwörter und
# Client-Secrets werden mit ERP_MAIL_SCHLUESSEL (Fernet-Schlüssel, mehrere kommagetrennt = Rotation) verschlüsselt;
# ohne eigenen Schlüssel wird einer aus DJANGO_SECRET_KEY abgeleitet.
ERP_MAIL_SCHLUESSEL = _env_oder_datei("ERP_MAIL_SCHLUESSEL")
# Microsoft Graph (für nationale Clouds anpassbar)
ERP_MAIL_GRAPH_BASIS = os.environ.get("ERP_MAIL_GRAPH_BASIS", "https://graph.microsoft.com/v1.0")
ERP_MAIL_GRAPH_LOGIN = os.environ.get("ERP_MAIL_GRAPH_LOGIN", "https://login.microsoftonline.com")

# KI-Anbieteranbindung (P6 Feature B1, Modul „ki"): Anbieter werden unter KI-Anbindung gepflegt.
# ERP_KI_AKTIV=0 schaltet jede Übermittlung an KI-Dienste systemweit ab (Notschalter; ERP läuft unverändert).
# API-Schlüssel werden mit ERP_KI_SCHLUESSEL (Fernet-Schlüssel, kommagetrennt = Rotation; auch als
# ERP_KI_SCHLUESSEL_FILE) verschlüsselt, ohne eigenen Schlüssel aus DJANGO_SECRET_KEY abgeleitet.
# ERP_KI_SPERRE_SEKUNDEN: so lange wird ein Anbieter nach Zeitüberschreitung/Netzwerk-/Serverfehler übersprungen
# (0 = aus). ERP_KI_MAX_ZEICHEN: Obergrenze je Anfrage (0 = ohne Grenze).
ERP_KI_AKTIV = _env_bool("ERP_KI_AKTIV", True)
ERP_KI_SCHLUESSEL = _env_oder_datei("ERP_KI_SCHLUESSEL")
ERP_KI_SPERRE_SEKUNDEN = int(os.environ.get("ERP_KI_SPERRE_SEKUNDEN") or 60)
ERP_KI_MAX_ZEICHEN = int(os.environ.get("ERP_KI_MAX_ZEICHEN") or 50000)

# Lesender KI-Assistent (P6 Feature B2, Modul „assistent"): nutzt nur freigegebene KI-Anbieter (siehe oben).
# ERP_ASSISTENT_LIMIT_MINUTE / _TAG: Anfragen je Benutzer (0 = ohne Grenze). ERP_ASSISTENT_MAX_FRAGE: Zeichen je
# Frage. ERP_ASSISTENT_MAX_QUELLEN: höchstens so viele Quellen je Antwort. ERP_ASSISTENT_FRAGEN_SPEICHERN=1 legt den
# Fragetext im Anfrageprotokoll ab (Standard: nur SHA-256-Prüfsumme und Länge).
ERP_ASSISTENT_LIMIT_MINUTE = int(os.environ.get("ERP_ASSISTENT_LIMIT_MINUTE") or 10)
ERP_ASSISTENT_LIMIT_TAG = int(os.environ.get("ERP_ASSISTENT_LIMIT_TAG") or 200)
ERP_ASSISTENT_MAX_FRAGE = int(os.environ.get("ERP_ASSISTENT_MAX_FRAGE") or 1000)
ERP_ASSISTENT_MAX_QUELLEN = int(os.environ.get("ERP_ASSISTENT_MAX_QUELLEN") or 12)
ERP_ASSISTENT_FRAGEN_SPEICHERN = _env_bool("ERP_ASSISTENT_FRAGEN_SPEICHERN", False)

# MCP-Schnittstelle (P6 Feature B3, Modul „mcp"): lesender Zugang für externe KI-Clients (Model Context Protocol).
# ERP_MCP_AKTIV=1 schaltet den Endpunkt /mcp/api/ ein (Standard 0 = Notschalter aus, jede Anfrage → 503).
# ERP_MCP_LIMIT_MINUTE / _TAG: Anfragen je Benutzer (0 = ohne Grenze). ERP_MCP_FEHLVERSUCHE: Fehlanmeldungen je
# IP-Adresse und 15 Minuten bis zur Sperre (0 = aus). ERP_MCP_MAX_BYTES: maximale Anfragegröße.
# ERP_MCP_GUELTIG_TAGE: Vorschlag für das Ablaufdatum neuer Zugänge, ERP_MCP_MAX_GUELTIG_TAGE: Höchstdauer.
# ERP_MCP_ORIGINS: kommagetrennte erlaubte Origin-Köpfe (Browser-Clients); leer = Anfragen mit Origin abweisen.
ERP_MCP_AKTIV = _env_bool("ERP_MCP_AKTIV", False)
ERP_MCP_LIMIT_MINUTE = int(os.environ.get("ERP_MCP_LIMIT_MINUTE") or 60)
ERP_MCP_LIMIT_TAG = int(os.environ.get("ERP_MCP_LIMIT_TAG") or 2000)
ERP_MCP_FEHLVERSUCHE = int(os.environ.get("ERP_MCP_FEHLVERSUCHE") or 10)
ERP_MCP_MAX_BYTES = int(os.environ.get("ERP_MCP_MAX_BYTES") or 65536)
ERP_MCP_GUELTIG_TAGE = int(os.environ.get("ERP_MCP_GUELTIG_TAGE") or 90)
ERP_MCP_MAX_GUELTIG_TAGE = int(os.environ.get("ERP_MCP_MAX_GUELTIG_TAGE") or 365)
# ERP_MCP_PROXY_IP: Client-IP aus dem letzten Eintrag von X-Forwarded-For (nur hinter dem Reverse Proxy, Standard
# = ERP_HTTPS) – wichtig für erlaubte Netze und die Fehlanmelde-Sperre, sonst gilt die IP des Proxys.
ERP_MCP_PROXY_IP = _env_bool("ERP_MCP_PROXY_IP", ERP_HTTPS)
ERP_MCP_ORIGINS = [o.strip() for o in os.environ.get("ERP_MCP_ORIGINS", "").split(",") if o.strip()]

# KI-Entwürfe & freigabepflichtige Aktionen (P6 B4, Modul „ki_aktionen"): Die KI erzeugt nur Entwürfe; ausgeführt wird
# erst nach ausdrücklicher Freigabe durch eine berechtigte Person über die bestehenden Fachservices (legen nur
# Entwürfe an). Standard aus. ERP_KI_AKTIONEN_VIER_AUGEN: Ersteller darf den eigenen Vorschlag nicht freigeben.
ERP_KI_AKTIONEN_AKTIV = _env_bool("ERP_KI_AKTIONEN_AKTIV", False)
ERP_KI_AKTIONEN_VIER_AUGEN = _env_bool("ERP_KI_AKTIONEN_VIER_AUGEN", True)
ERP_KI_AKTIONEN_LIMIT_STUNDE = int(os.environ.get("ERP_KI_AKTIONEN_LIMIT_STUNDE") or 20)
ERP_KI_AKTIONEN_LIMIT_TAG = int(os.environ.get("ERP_KI_AKTIONEN_LIMIT_TAG") or 100)
ERP_KI_AKTIONEN_MAX_EINGABE = int(os.environ.get("ERP_KI_AKTIONEN_MAX_EINGABE") or 8000)

# Hintergrundaufträge (Modul „jobs“): Warteschlange in PostgreSQL, abgearbeitet von „manage.py erp_worker“.
# Ein laufender Auftrag ohne Lebenszeichen gilt nach ERP_JOBS_VERWAIST_MINUTEN als verwaist und wird erneut
# eingereiht; ein Worker gilt als aktiv, solange sein Herzschlag jünger als ERP_JOBS_WORKER_TOLERANZ_SEKUNDEN ist.
ERP_JOBS_VERWAIST_MINUTEN = int(os.environ.get("ERP_JOBS_VERWAIST_MINUTEN") or 15)
ERP_JOBS_WORKER_TOLERANZ_SEKUNDEN = int(os.environ.get("ERP_JOBS_WORKER_TOLERANZ_SEKUNDEN") or 120)
# Aufbewahrung: erledigte Aufträge samt Exportdateien nach N Tagen löschen, fehlgeschlagene nach M Tagen.
ERP_JOBS_AUFBEWAHRUNG_TAGE = int(os.environ.get("ERP_JOBS_AUFBEWAHRUNG_TAGE") or 30)
ERP_JOBS_AUFBEWAHRUNG_FEHLER_TAGE = int(os.environ.get("ERP_JOBS_AUFBEWAHRUNG_FEHLER_TAGE") or 90)
# Berichtsexporte, deren letzter Lauf länger als N Sekunden dauerte, laufen automatisch im Hintergrund.
ERP_REPORTING_ASYNC_SEKUNDEN = float(os.environ.get("ERP_REPORTING_ASYNC_SEKUNDEN") or 2)

# Kapazitäts- und Ressourcenplanung (Feature 8): Bundesland für die Feiertagsvorlage (BW, BY, BY-EV = Bayern ohne
# Mariä Himmelfahrt, BY-A = Augsburg mit Friedensfest, BE, BB, HB, HH, HE, MV, NI, NW, RP, SL, SN, ST, SH, TH),
# Planungshorizont in Tagen und ab wie vielen Aufträgen eine Neuplanung als Hintergrundauftrag läuft.
# ERP_KAPAZITAET_STUNDEN_TAG bleibt als Vorgabe für das Standard-Schichtmodell (Migration) erhalten.
ERP_KAPAZITAET_STUNDEN_TAG = float(os.environ.get("ERP_KAPAZITAET_STUNDEN_TAG") or 8)
ERP_FEIERTAGE_LAND = os.environ.get("ERP_FEIERTAGE_LAND", "BY")
ERP_KAPAZITAET_HORIZONT_TAGE = int(os.environ.get("ERP_KAPAZITAET_HORIZONT_TAGE") or 730)
ERP_KAPAZITAET_JOB_AB = int(os.environ.get("ERP_KAPAZITAET_JOB_AB") or 30)

# Forecasting & Bestellvorschläge (Feature 12): ausgewertete Verbrauchshistorie und Prognosehorizont in Monaten,
# Bestellreichweite (Überdeckung über die Wiederbeschaffungszeit hinaus) in Tagen, Sperrfrist nach dem Verwerfen
# eines Vorschlags in Tagen und ab wie vielen Artikeln ein Prognoselauf aus der Oberfläche im Hintergrund läuft.
ERP_FORECAST_HISTORIE_MONATE = int(os.environ.get("ERP_FORECAST_HISTORIE_MONATE") or 24)
ERP_FORECAST_HORIZONT_MONATE = int(os.environ.get("ERP_FORECAST_HORIZONT_MONATE") or 6)
ERP_FORECAST_REICHWEITE_TAGE = int(os.environ.get("ERP_FORECAST_REICHWEITE_TAGE") or 30)
ERP_FORECAST_VERWERFEN_TAGE = int(os.environ.get("ERP_FORECAST_VERWERFEN_TAGE") or 7)
ERP_FORECAST_JOB_AB = int(os.environ.get("ERP_FORECAST_JOB_AB") or 200)

# Lieferantenqualität & Abweichungsmanagement (Feature 9): Gewichte der Teilnoten Termin, Menge, Qualität, Preis
# (Komma-getrennt, Summe beliebig – es wird normiert), Termintoleranz in Tagen (zu früh / zu spät), Mengentoleranz in
# Prozent der offenen Menge, Klassengrenzen A/B in Punkten (0–100), Antwortfrist des Lieferanten in Tagen, ob eine
# QS-Sperre im Wareneingang automatisch eine Abweichung anlegt und ob C-Lieferanten beim Festschreiben einer
# Bewertung automatisch „bedingt freigegeben" mit verschärfter Eingangsprüfung werden.
def _lq_gewichte(roh):
    teile = [t.strip() for t in (roh or "").split(",") if t.strip()]
    werte = [max(float(t), 0.0) for t in teile] if len(teile) == 4 else [30.0, 20.0, 40.0, 10.0]
    return dict(zip(("termin", "menge", "qualitaet", "preis"), werte if sum(werte) else [30.0, 20.0, 40.0, 10.0]))


ERP_LQ_GEWICHTE = _lq_gewichte(os.environ.get("ERP_LQ_GEWICHTE"))
ERP_LQ_TERMIN_FRUEH_TAGE = int(os.environ.get("ERP_LQ_TERMIN_FRUEH_TAGE") or 5)
ERP_LQ_TERMIN_SPAET_TAGE = int(os.environ.get("ERP_LQ_TERMIN_SPAET_TAGE") or 2)
ERP_LQ_MENGE_TOLERANZ_PROZENT = float(os.environ.get("ERP_LQ_MENGE_TOLERANZ_PROZENT") or 5)
ERP_LQ_KLASSE_A = float(os.environ.get("ERP_LQ_KLASSE_A") or 90)
ERP_LQ_KLASSE_B = float(os.environ.get("ERP_LQ_KLASSE_B") or 75)
ERP_LQ_ANTWORTFRIST_TAGE = int(os.environ.get("ERP_LQ_ANTWORTFRIST_TAGE") or 14)
ERP_LQ_AUTO_ABWEICHUNG = os.environ.get("ERP_LQ_AUTO_ABWEICHUNG", "1").lower() in ("1", "true", "ja", "yes")
ERP_LQ_C_VERSCHAERFT = os.environ.get("ERP_LQ_C_VERSCHAERFT", "1").lower() in ("1", "true", "ja", "yes")

# Anlagen & Investitionsplanung (P3 Feature 2): GWG-Grenze für die Sofortabschreibung (§ 6 Abs. 2 EStG, netto),
# Grenzen des Sammelpostens (§ 6 Abs. 2a EStG), Erinnerungswert am Ende der linearen/degressiven AfA (0 = auf 0 €),
# ob die degressive AfA auch außerhalb der steuerlichen Zeitfenster bzw. über dem Höchstsatz erlaubt ist (z. B.
# rein handelsrechtliche Bewertung) und ob Investitionen nach dem Vier-Augen-Prinzip genehmigt werden müssen.
ERP_ANLAGEN_GWG_GRENZE = float(os.environ.get("ERP_ANLAGEN_GWG_GRENZE") or 800)
ERP_ANLAGEN_SAMMELPOSTEN_UNTERGRENZE = float(os.environ.get("ERP_ANLAGEN_SAMMELPOSTEN_UNTERGRENZE") or 250)
ERP_ANLAGEN_SAMMELPOSTEN_OBERGRENZE = float(os.environ.get("ERP_ANLAGEN_SAMMELPOSTEN_OBERGRENZE") or 1000)
ERP_ANLAGEN_ERINNERUNGSWERT = float(os.environ.get("ERP_ANLAGEN_ERINNERUNGSWERT") or 0)
ERP_ANLAGEN_DEGRESSIV_FREI = os.environ.get("ERP_ANLAGEN_DEGRESSIV_FREI", "0").lower() in ("1", "true", "ja", "yes")
ERP_ANLAGEN_VIER_AUGEN = os.environ.get("ERP_ANLAGEN_VIER_AUGEN", "1").lower() in ("1", "true", "ja", "yes")
# Änderungswesen (P5 E7): Antragsteller/Ersteller dürfen den eigenen Änderungsantrag nicht freigeben
ERP_ECO_VIER_AUGEN = os.environ.get("ERP_ECO_VIER_AUGEN", "1").lower() in ("1", "true", "ja", "yes")

# Kunden-/Lieferantenportal (P5 E8): eigener Pfad, eigenes Sitzungscookie, Leerlauf-Timeout und Höchstdauer der
# Portalsitzung, Kontosperre nach Fehlversuchen, Rate-Limit je IP-Adresse, Gültigkeit von Einladungs- und
# Rücksetz-Links, Basis-URL für Links in E-Mails (z. B. eigene Portal-Subdomain) und ob die Client-IP aus
# X-Forwarded-For (Reverse Proxy) gelesen wird.
ERP_PORTAL_PFAD = "/portal/"
ERP_PORTAL_COOKIE = os.environ.get("ERP_PORTAL_COOKIE", "pyron_portal")
ERP_PORTAL_SITZUNG_MINUTEN = int(os.environ.get("ERP_PORTAL_SITZUNG_MINUTEN") or 30)
ERP_PORTAL_SITZUNG_MAX_STUNDEN = float(os.environ.get("ERP_PORTAL_SITZUNG_MAX_STUNDEN") or 8)
ERP_PORTAL_MAX_FEHLVERSUCHE = int(os.environ.get("ERP_PORTAL_MAX_FEHLVERSUCHE") or 5)
ERP_PORTAL_SPERRE_MINUTEN = int(os.environ.get("ERP_PORTAL_SPERRE_MINUTEN") or 15)
ERP_PORTAL_MAX_FEHLVERSUCHE_IP = int(os.environ.get("ERP_PORTAL_MAX_FEHLVERSUCHE_IP") or 20)
ERP_PORTAL_IP_FENSTER_MINUTEN = int(os.environ.get("ERP_PORTAL_IP_FENSTER_MINUTEN") or 15)
ERP_PORTAL_EINLADUNG_TAGE = int(os.environ.get("ERP_PORTAL_EINLADUNG_TAGE") or 7)
ERP_PORTAL_RESET_STUNDEN = int(os.environ.get("ERP_PORTAL_RESET_STUNDEN") or 2)
ERP_PORTAL_BASIS_URL = os.environ.get("ERP_PORTAL_BASIS_URL", "")
ERP_PORTAL_PROXY_IP = _env_bool("ERP_PORTAL_PROXY_IP", ERP_HTTPS)

# Projektplanung (P3 Feature 3): Budgetverbrauch in Prozent, ab dem ein Projekt gelb markiert wird (ab 100 % rot),
# und Standard-Stundensatz (netto) für manuell gebuchte Projektstunden, wenn am Projekt keiner hinterlegt ist.
ERP_PROJEKTE_BUDGET_WARNUNG_PROZENT = float(os.environ.get("ERP_PROJEKTE_BUDGET_WARNUNG_PROZENT") or 90)
ERP_PROJEKTE_STUNDENSATZ = float(os.environ.get("ERP_PROJEKTE_STUNDENSATZ") or 65)

# Workflows / Freigabeketten (P3 Feature 10): Standardfrist je Freigabestufe in Kalenderstunden (danach Eskalation
# bzw. Erinnerung) und E-Mail-Benachrichtigung über das Standard-Versandpostfach (0 = nur Dashboard/Freigabeliste).
# ERP_BASIS_URL (optional) ergänzt Links in den E-Mails zu absoluten Adressen, z. B. https://erp.example.de
ERP_WORKFLOW_FRIST_STUNDEN = int(os.environ.get("ERP_WORKFLOW_FRIST_STUNDEN") or 48)
ERP_WORKFLOW_MAIL = os.environ.get("ERP_WORKFLOW_MAIL", "1").lower() in ("1", "true", "ja", "yes")
ERP_BASIS_URL = os.environ.get("ERP_BASIS_URL", "")

# Verträge (P5 Feature E9): E-Mail-Erinnerung an den Verantwortlichen bei fälligen Vertragsfristen über das
# Standard-Versandpostfach (0 = nur Dashboard-Hinweise und Fristenkalender).
ERP_VERTRAEGE_MAIL = os.environ.get("ERP_VERTRAEGE_MAIL", "1").lower() in ("1", "true", "ja", "yes")
# Benachrichtigungszentrale (P6 D3): E-Mail-Zusammenfassung grundsätzlich erlauben (jeder Benutzer schaltet sie
# zusätzlich selbst ein) und Alter des persönlichen Abgleichs, ab dem die Zentrale beim Öffnen neu abgleicht.
ERP_BENACHRICHTIGUNG_MAIL = os.environ.get("ERP_BENACHRICHTIGUNG_MAIL", "1").lower() in ("1", "true", "ja", "yes")
ERP_BENACHRICHTIGUNG_AKTUALISIEREN_MINUTEN = int(os.environ.get("ERP_BENACHRICHTIGUNG_AKTUALISIEREN_MINUTEN") or 5)
# Datenqualitäts-Cockpit (P6 D4): Hash-Ketten und Prüfsummen im Prüflauf mitprüfen (0 = nur Stammdaten,
# Einstellungen und GoBD-Trigger, z. B. bei sehr großen Ketten) und Alter des Worker-Lebenszeichens in Minuten, ab dem
# das Cockpit „kein aktiver Worker“ meldet.
ERP_DQ_INTEGRITAET = os.environ.get("ERP_DQ_INTEGRITAET", "1").lower() in ("1", "true", "ja", "yes")
ERP_DQ_WORKER_MINUTEN = max(int(os.environ.get("ERP_DQ_WORKER_MINUTEN") or 10), 1)
# Szenarioplanung (P6 D5): Höchstzahl offener Fertigungsaufträge je Simulation (Schutz vor überlangen Requests),
# längster Betrachtungs-/Annahmezeitraum in Tagen und Höchstzahl Annahmen je Szenario.
ERP_SZENARIO_MAX_AUFTRAEGE = max(int(os.environ.get("ERP_SZENARIO_MAX_AUFTRAEGE") or 2000), 1)
ERP_SZENARIO_MAX_TAGE = max(int(os.environ.get("ERP_SZENARIO_MAX_TAGE") or 366), 1)
ERP_SZENARIO_MAX_ANNAHMEN = max(int(os.environ.get("ERP_SZENARIO_MAX_ANNAHMEN") or 50), 1)
# Energie- und Medienverbrauch (P6 D6): längster Verbrauchszeitraum einer Erfassung (Tage) und Höchstzahl
# Fertigungsaufträge je Aufteilung
ERP_ENERGIE_MAX_TAGE = max(int(os.environ.get("ERP_ENERGIE_MAX_TAGE") or 366), 1)
ERP_ENERGIE_MAX_AUFTEILUNG = max(int(os.environ.get("ERP_ENERGIE_MAX_AUFTEILUNG") or 200), 1)

# Zeiterfassungs-Compliance (P4 Feature 11): Mindestgruppengröße anonymisierter Auswertungen, solange keine
# Betriebsvereinbarung in Kraft ist (die Vereinbarung überschreibt den Wert), und Rückschau des täglichen
# ArbZG-Prüflaufs in Tagen (nachträgliche Korrekturen werden so erneut bewertet).
ERP_ZEIT_MINDESTGRUPPE = max(int(os.environ.get("ERP_ZEIT_MINDESTGRUPPE") or 5), 2)
ERP_ZEIT_PRUEFUNG_TAGE = max(int(os.environ.get("ERP_ZEIT_PRUEFUNG_TAGE") or 14), 1)

# Druckerverwaltung (P5 Feature A1): Adapter zum CUPS-Server – auto (pycups, sonst lp/lpstat, sonst aus), pycups,
# lp oder aus (nur PDF-Download). ERP_DRUCK_CUPS_SERVER: host, host:port oder Socket-Pfad (leer = lokaler Standard
# bzw. CUPS_SERVER). ERP_DRUCK_SOFORT: auto (über den Worker, falls einer läuft, sonst sofort im Request), ja, nein.
ERP_DRUCK_ADAPTER = os.environ.get("ERP_DRUCK_ADAPTER", "auto")
ERP_DRUCK_CUPS_SERVER = os.environ.get("ERP_DRUCK_CUPS_SERVER", "")
ERP_DRUCK_SOFORT = os.environ.get("ERP_DRUCK_SOFORT", "auto")
ERP_DRUCK_TIMEOUT = int(os.environ.get("ERP_DRUCK_TIMEOUT") or 30)

# Paketversand (P5 E1): ERP_VERSAND_ADAPTER = auto (Adapter je Dienstleister, Standard „Mock“) oder mock (erzwingt
# global den Mock, z. B. Test-/Schulungssystem). ERP_VERSAND_TIMEOUT: Sekunden je Aufruf der Dienstleister-API.
# Zugangsdaten je Dienstleister optional per Umgebung: ERP_VERSAND_<CODE>_<FELD>, FELD = BENUTZERNAME, PASSWORT,
# API_SCHLUESSEL, API_GEHEIMNIS, KUNDENNUMMER, ABRECHNUNGSNUMMER (Vorrang vor den verschlüsselt gespeicherten Werten).
ERP_VERSAND_ADAPTER = os.environ.get("ERP_VERSAND_ADAPTER", "auto")
ERP_VERSAND_TIMEOUT = float(os.environ.get("ERP_VERSAND_TIMEOUT") or 15)

# Gefahrgut (P5 E4): Standard-Überprüfungsintervall für Sicherheitsdatenblätter in Monaten (gilt, wenn am SDB weder
# „Gültig bis" noch ein eigenes Intervall gepflegt ist) und Verhalten beim Paketversand an Dienstleister ohne
# Gefahrgut-Freigabe: 1 = Sperre (Standard), 0 = nur Warnung.
ERP_GEFAHRGUT_SDB_MONATE = int(os.environ.get("ERP_GEFAHRGUT_SDB_MONATE") or 36)
ERP_GEFAHRGUT_VERSAND_SPERRE = os.environ.get("ERP_GEFAHRGUT_VERSAND_SPERRE", "1") not in ("0", "false", "nein")

# Etiketten (P5 Feature A2): Auflösung der ZPL-Ausgabe in dpi (203 oder 300) und maximale Etiketten je Druck.
ERP_ETIKETTEN_ZPL_DPI = int(os.environ.get("ERP_ETIKETTEN_ZPL_DPI") or 203)
ERP_ETIKETTEN_MAX = int(os.environ.get("ERP_ETIKETTEN_MAX") or 1000)

# Retouren/RMA (P5 Feature B1): Gewährleistungsfrist in Monaten ab Lieferdatum (außerhalb = Kulanzfall, kein
# Hartfehler) und Lagerort für den Retouren-Wareneingang (leer = Versandlager, Zugang immer in den Sperrbestand).
ERP_RMA_GEWAEHRLEISTUNG_MONATE = int(os.environ.get("ERP_RMA_GEWAEHRLEISTUNG_MONATE") or 24)
ERP_RMA_LAGERORT = os.environ.get("ERP_RMA_LAGERORT", "")

# Dreifach-Abgleich Bestellung/Wareneingang/Rechnung: Toleranzen je Position. Eine Preisabweichung gilt erst als
# Abweichung, wenn sie die Prozent- UND die Betragsgrenze überschreitet (Kleinstbeträge/Rundung).
ERP_DMS_TOLERANZ_MENGE_PROZENT = os.environ.get("ERP_DMS_TOLERANZ_MENGE_PROZENT", "0")
ERP_DMS_TOLERANZ_PREIS_PROZENT = os.environ.get("ERP_DMS_TOLERANZ_PREIS_PROZENT", "1")
ERP_DMS_TOLERANZ_BETRAG = os.environ.get("ERP_DMS_TOLERANZ_BETRAG", "0.50")
# Wer Abweichungen (mit Begründung) freigeben darf – eines der Rechte (Modul, Aktion) genügt
ERP_DMS_ABWEICHUNG_RECHTE = [tuple(r.split(".", 1)) for r in _env_liste(
    "ERP_DMS_ABWEICHUNG_RECHTE", "einkauf.freigeben,fibu.freigeben") if "." in r]

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Schlüssel für die TOTP-Geheimnisse (P5 E10, beliebig lange Zufallszeichenkette, kommagetrennt für Rotation:
# der erste verschlüsselt, alle entschlüsseln). Ohne Angabe wird er per HKDF aus SECRET_KEY abgeleitet.
ERP_2FA_SCHLUESSEL = _env_oder_datei("ERP_2FA_SCHLUESSEL", "").strip()

LOGIN_URL = "login"
LOGIN_REDIRECT_URL = "core:dashboard"
LOGOUT_REDIRECT_URL = "login"

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework.authentication.SessionAuthentication",
        "rest_framework.authentication.TokenAuthentication",
        # Basic-Auth mit Sperre/2FA-Regeln (P5 E10): Benutzer mit Zwei-Faktor-Anmeldung nutzen API-Token
        "apps.core.api_auth.ErpBasicAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    # Standard für alle Listen: ?seite, ?seitengroesse (max. 500), Filter, ?q, ?sortierung – apps/core/api_standard.py
    "DEFAULT_PAGINATION_CLASS": "apps.core.api_standard.StandardPagination",
    "DEFAULT_FILTER_BACKENDS": ["apps.core.api_standard.StandardFilterBackend"],
    "PAGE_SIZE": 50,
    "COERCE_DECIMAL_TO_STRING": True,
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
}

SPECTACULAR_SETTINGS = {
    "TITLE": "ERP Mittelstand – REST-API",
    "DESCRIPTION": "Interne API (Token/Session, Rechte je Modul) und Onlineshop-API (/api/v1/shop/, "
                   "Header „Authorization: Shop <token>“).",
    "VERSION": "1.1",
    "SERVE_INCLUDE_SCHEMA": False,
    # Stabile Enum-Namen: der bestehende Name der Terminal-Stempelaktion bleibt erhalten, auch wenn weitere Module
    # (z. B. Projekte) Felder namens „aktion“ mit anderen Auswahlwerten mitbringen.
    "ENUM_NAME_OVERRIDES": {"AktionEnum": "apps.produktion.services.AKTIONEN",
                            "GrundEnum": "apps.produktion.models.Ausfallzeit.Grund",
                            "ECOGrundEnum": "apps.aenderungswesen.models.Aenderungsantrag.Grund",
                            "ECOPrioritaetEnum": "apps.aenderungswesen.models.Aenderungsantrag.Prioritaet",
                            "ECORevisionsartEnum": "apps.aenderungswesen.api.REVISIONSARTEN",
                            "InventurStatusEnum": "apps.lager.models.Inventur.Status",
                            "InventurArtEnum": "apps.lager.models.Inventur.Art",
                            "InventurVerfahrenEnum": "apps.lager.models.Inventur.Verfahren",
                            "InventurProtokollAktionEnum": "apps.lager.models.InventurProtokoll.Aktion",
                            "BetriebsvereinbarungStatusEnum": "apps.zeiterfassung.models.BV_STATUS",
                            "ArbzgBefundStatusEnum": "apps.zeiterfassung.models.BEFUND_STATUS",
                            "ICVerrechnungStatusEnum": "apps.intercompany.models.ICVerrechnung.Status",
                            "ICVerrechnungRichtungEnum": "apps.intercompany.models.ICVerrechnung.Richtung",
                            "ICVerrechnungArtEnum": "apps.intercompany.models.ICVerrechnung.Art",
                            "ICAbstimmungStatusEnum": "apps.intercompany.models.ICAbstimmung.Status",
                            "ICProtokollAktionEnum": "apps.intercompany.models.ICProtokoll.Aktion",
                            "BelegartEnum": "apps.belege.models.Beleg.Belegart",
                            "DruckBelegartEnum": "apps.druck.models.Belegart",
                            "DruckPapierformatEnum": "apps.druck.models.Papierformat",
                            "DruckerStatusEnum": "apps.druck.models.Drucker.Status",
                            "DruckauftragStatusEnum": "apps.druck.models.Druckauftrag.Status",
                            "DruckProtokollAktionEnum": "apps.druck.models.DruckProtokoll.Aktion",
                            "EtikettenKontextEnum": "apps.etiketten.models.Kontext",
                            "EtikettenformatArtEnum": "apps.etiketten.models.Etikettenformat.Art",
                            "EtikettenAusgabeEnum": "apps.etiketten.models.Etikettendruck.Ausgabe",
                            "RueckgabeStatusEnum": "apps.rma.models.Rueckgabe.Status",
                            "RueckgabeErledigungsartEnum": "apps.rma.models.Rueckgabe.Erledigungsart",
                            "RueckgabeEntscheidungEnum": "apps.rma.models.Rueckgabeposition.Entscheidung",
                            "RueckgabeprotokollAktionEnum": "apps.rma.models.Rueckgabeprotokoll.Aktion",
                            "SendungStatusEnum": "apps.paketversand.models.Sendung.Status",
                            "VersanddienstleisterAdapterEnum": "apps.paketversand.models.Versanddienstleister.Adapter",
                            "PaketEtikettformatEnum": "apps.paketversand.models.Etikettformat",
                            "TrackingereignisStatusEnum": "apps.paketversand.models.Trackingereignis.Status",
                            "VersandprotokollAktionEnum": "apps.paketversand.models.Versandprotokoll.Aktion",
                            "UStMeldungArtEnum": "apps.ustva.models.UStMeldung.Art",
                            "UStZeitraumtypEnum": "apps.ustva.models.UStMeldung.Zeitraumtyp",
                            "UStMeldungStatusEnum": "apps.ustva.models.UStMeldung.Status",
                            "UStProtokollAktionEnum": "apps.ustva.models.UStProtokoll.Aktion",
                            "UStZMArtEnum": "apps.ustva.models.Steuerzuordnung.ZMArt",
                            "PrioritaetEnum": "apps.anlagen.models.Investition.Prioritaet",
                            "IHPrioritaetEnum": "apps.instandhaltung.models.Prioritaet",
                            "WartungsauftragStatusEnum": "apps.instandhaltung.models.Wartungsauftrag.Status",
                            "WartungsauftragArtEnum": "apps.instandhaltung.models.Wartungsauftrag.Art",
                            "StoermeldungStatusEnum": "apps.instandhaltung.models.Stoermeldung.Status",
                            "IHProtokollAktionEnum": "apps.instandhaltung.models.IHProtokoll.Aktion",
                            "ZaehlerEinheitEnum": "apps.instandhaltung.models.Zaehler.Einheit",
                            "WartungsintervallEinheitEnum": "apps.instandhaltung.models.Wartungsplan.Einheit",
                            "ErsatzteilentnahmeArtEnum": "apps.instandhaltung.models.Ersatzteilentnahme.Art",
                            "ZaehlerstandQuelleEnum": "apps.instandhaltung.models.Zaehlerstand.Quelle",
                            "GGVerpackungsgruppeEnum": "apps.gefahrgut.models.Verpackungsgruppe",
                            "GGTunnelcodeEnum": "apps.gefahrgut.models.Tunnelcode",
                            "GGBefoerderungskategorieEnum": "apps.gefahrgut.models.Befoerderungskategorie",
                            "GGMengeneinheitEnum": "apps.gefahrgut.models.Mengeneinheit",
                            "GGEQCodeEnum": "apps.gefahrgut.models.EQCode",
                            "GGSpracheEnum": "apps.gefahrgut.models.Sprache",
                            "BefoerderungspapierStatusEnum": "apps.gefahrgut.models.Befoerderungspapier.Status",
                            "GGProtokollAktionEnum": "apps.gefahrgut.models.GGProtokoll.Aktion",
                            "PreisprotokollAktionEnum": "apps.preise.models.Preisprotokoll.Aktion",
                            "ErgebnisEnum": "apps.intercompany.models.ICAbstimmung.Ergebnis",
                            "PruefmittelArtEnum": "apps.pruefmittel.models.Pruefmittel.Art",
                            "PruefmittelStatusEnum": "apps.pruefmittel.models.Pruefmittel.Status",
                            "KalibrierErgebnisEnum": "apps.pruefmittel.models.Kalibrierung.Ergebnis",
                            "AchtDArtEnum": "apps.pruefmittel.models.AchtDReport.Art",
                            "AchtDStatusEnum": "apps.pruefmittel.models.AchtDReport.Status",
                            "EmpbRichtungEnum": "apps.pruefmittel.models.Erstmusterbericht.Richtung",
                            "EmpbAnlassEnum": "apps.pruefmittel.models.Erstmusterbericht.Anlass",
                            "EmpbStatusEnum": "apps.pruefmittel.models.Erstmusterbericht.Status",
                            "EmpbEntscheidungEnum": "apps.pruefmittel.models.Erstmusterbericht.Entscheidung",
                            "EmpbMerkmalArtEnum": "apps.pruefmittel.models.EmpbMerkmal.Art",
                            "EmpbMerkmalErgebnisEnum": "apps.pruefmittel.models.EmpbMerkmal.Ergebnis",
                            "PMProtokollAktionEnum": "apps.pruefmittel.models.PMProtokoll.Aktion",
                            "PortalRolleEnum": "apps.portale.models.PortalBenutzer.Rolle",
                            "PortalBestaetigungArtEnum": "apps.portale.models.Lieferantenbestaetigung.Art",
                            "PortalBestaetigungStatusEnum": "apps.portale.models.Lieferantenbestaetigung.Status",
                            "PortalProtokollAktionEnum": "apps.portale.models.PortalProtokoll.Aktion",
                            "VertragStatusEnum": "apps.vertraege.models.Vertrag.Status",
                            "VertragstypEnum": "apps.vertraege.models.Vertragstyp",
                            "VertragAusrichtungEnum": "apps.vertraege.models.Vertrag.Ausrichtung",
                            "VertragRhythmusEnum": "apps.vertraege.models.Vertrag.Rhythmus",
                            "VertragKuendigerEnum": "apps.vertraege.models.Vertrag.Kuendiger",
                            "VertragsfristArtEnum": "apps.vertraege.models.Vertragsfrist.Art",
                            "VertragProtokollAktionEnum": "apps.vertraege.models.VertragProtokoll.Aktion",
                            "KostenstelleBereichEnum": "apps.kalkulation.models.Bereich",
                            "KostenartArtEnum": "apps.kalkulation.models.Kostenart.Art",
                            "SatzartEnum": "apps.kalkulation.models.Satzart",
                            "BABPeriodeVerfahrenEnum": "apps.kalkulation.models.BABPeriode.Verfahren",
                            # gleiche Auswahl wie Intrastatmeldung.Status -> bestehenden Namen behalten
                            "IntrastatmeldungStatusEnum": "apps.intrastat.models.Intrastatmeldung.Status",
                            "BereichEnum": "apps.zeiterfassung.models.Zugriff.Bereich",
                            "KalkulationArtEnum": "apps.kalkulation.models.Kalkulation.Art",
                            "KalkulationStatusEnum": "apps.kalkulation.models.Kalkulation.Status"},
}

# EDI/EDIFACT: eigene GLN/ILN (Absender in UNB/NAD SU)
ERP_EIGENE_GLN = os.environ.get("ERP_EIGENE_GLN", "4012345000016")

_LOG_LEVEL = os.environ.get("ERP_LOG_LEVEL", "INFO")
_LOG_DATEI = os.environ.get("ERP_LOG_DATEI", "")  # z. B. /var/log/erp/erp.log (leer = nur stdout)
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"standard": {"format": "%(asctime)s %(levelname)s %(name)s: %(message)s"}},
    "handlers": {"console": {"class": "logging.StreamHandler", "formatter": "standard"}},
    "root": {"handlers": ["console"], "level": "WARNING"},
    "loggers": {
        "apps": {"handlers": ["console"], "level": _LOG_LEVEL, "propagate": False},
        "django.request": {"handlers": ["console"], "level": "ERROR", "propagate": False},
        "django.security": {"handlers": ["console"], "level": "WARNING", "propagate": False},
        # LDAP: eigene Anmelde-/Fehlerprotokollierung läuft über „apps.core.ldap" (nie mit Passwort)
        "django_auth_ldap": {"handlers": ["console"], "level": "WARNING", "propagate": False},
    },
}
if _LOG_DATEI:
    LOGGING["handlers"]["datei"] = {
        "class": "logging.handlers.RotatingFileHandler", "filename": _LOG_DATEI,
        "maxBytes": 10 * 1024 * 1024, "backupCount": 10, "encoding": "utf-8", "formatter": "standard",
    }
    for _logger in [LOGGING["root"], *LOGGING["loggers"].values()]:
        _logger["handlers"].append("datei")


# ---------------------------------------------------------------- Phase 4: Finanzbuchhaltung
# Verzugszinsen § 288 BGB: Basiszinssatz wird in der Fibu gepflegt (Tabelle Basiszinssätze);
# Aufschlag in Prozentpunkten: Unternehmer 9 (§ 288 Abs. 2), Verbraucher 5 (§ 288 Abs. 1).
ERP_VERZUGSZINS_AUFSCHLAG_B2B = 9
ERP_VERZUGSZINS_AUFSCHLAG_B2C = 5
# Rechnungsprüfung: zulässige Preisabweichung gegenüber Bestellung/Wareneingang in Prozent
ERP_RECHNUNGSPRUEFUNG_TOLERANZ_PROZENT = 1
# DATEV-Export (EXTF-Kopf): Berater- und Mandantennummer laut Steuerberater
ERP_DATEV_BERATERNUMMER = os.environ.get("ERP_DATEV_BERATERNUMMER", "1001")
ERP_DATEV_MANDANTENNUMMER = os.environ.get("ERP_DATEV_MANDANTENNUMMER", "1")

# ---------------------------------------------------------------- UI-Modernisierung (Oberfläche)
# Eigenes CSS des Betreibers (Verwaltung → Oberfläche). ERP_EIGENES_CSS=0 schaltet die Funktion vollständig ab
# (Notfall, falls ein eigenes CSS die Oberfläche unbedienbar macht).
ERP_EIGENES_CSS = _env_bool("ERP_EIGENES_CSS", True)

# Schutz vor Mehrfachabsendung (apps/core/einmal.py). Requests ohne Token (API, EDI, Tests, Terminal) sind nie betroffen.
ERP_EINMAL_AKTIV = _env_bool("ERP_EINMAL_AKTIV", True)
ERP_EINMAL_GUELTIG = int(os.environ.get("ERP_EINMAL_GUELTIG") or 3600)   # Sperre nach erfolgreicher Umleitung (s)
ERP_EINMAL_KURZ = int(os.environ.get("ERP_EINMAL_KURZ") or 10)           # Wiederholung anderer Antworten (s)
ERP_EINMAL_WARTEN = int(os.environ.get("ERP_EINMAL_WARTEN") or 25)       # Doppel-Request wartet auf den ersten (s)
ERP_EINMAL_VERWAIST = int(os.environ.get("ERP_EINMAL_VERWAIST") or 300)  # „läuft" ohne Abschluss gilt danach als frei
ERP_EINMAL_MAX_ANTWORT = 1024 * 1024
# Pfade ohne serverseitigen Schutz: Maschinen-Schnittstellen und bewusst wiederholbare Abläufe
ERP_EINMAL_AUSNAHMEN = tuple(_env_liste(
    "ERP_EINMAL_AUSNAHMEN", "/api/,/admin/,/portal/,/produktion/terminal/,/mcp/,/anmelden/,/abmelden/"))

# Live-Signale / WebSockets (apps/core/live.py, apps/core/ws.py). Prozessübergreifend über PostgreSQL LISTEN/NOTIFY.
# Der WebSocket-Prozess (uvicorn config.asgi_ws:application, Standard 127.0.0.1:8001) ist OPTIONAL: Ohne ihn
# fragt der Browser wie bisher regelmäßig ab. ERP_LIVE=0 schaltet das Senden der Signale ab,
# ERP_WS_URL="" verhindert Verbindungsversuche des Browsers.
ERP_LIVE_AKTIV = _env_bool("ERP_LIVE", True) and sys.argv[1:2] != ["test"]  # Tests: aus (Query-Budgets)
ERP_WS_URL = os.environ.get("ERP_WS_URL", "/ws/live/").strip()
ERP_WS_MAX_VERBINDUNGEN = int(os.environ.get("ERP_WS_MAX_VERBINDUNGEN") or 2000)
ERP_WS_PRUEFINTERVALL = int(os.environ.get("ERP_WS_PRUEFINTERVALL") or 300)  # Sitzung/Rechte erneut prüfen (s)

# ------------------------------------------------------------------ UI-Modernisierung: Fotos zu Aufträgen (Punkt 5)
# Je Bild höchstens ERP_FOTO_MAX_MB (die Oberfläche lädt jedes Bild einzeln hoch; ein vorgeschalteter Proxy muss
# mindestens diese Größe durchlassen – Caddy-Vorlage: 50 MB, nginx: client_max_body_size 50m setzen).
ERP_FOTO_MAX_MB = int(os.environ.get("ERP_FOTO_MAX_MB", "15"))
ERP_FOTO_MAX_DATEIEN = int(os.environ.get("ERP_FOTO_MAX_DATEIEN", "20"))   # je Anfrage (Formular ohne JavaScript)
ERP_FOTO_MAX_KANTE = int(os.environ.get("ERP_FOTO_MAX_KANTE", "3000"))     # längere Kante in Pixel nach Verkleinern
ERP_FOTO_MAX_PIXEL = int(os.environ.get("ERP_FOTO_MAX_PIXEL", "50000000"))  # Schutz vor Dekompressionsbomben
