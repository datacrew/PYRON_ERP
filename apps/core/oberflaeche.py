"""Eigenes CSS (UI-Modernisierung, Punkt 3): Prüfung, Cache und Notabschaltung.

Sicherheitskonzept
==================
* Pflege nur mit Recht ``verwaltung``/``aendern`` (Administrator-Profil).
* Auslieferung als eigene Datei mit ``text/css`` und ``nosniff`` – es gibt keinen ``<style>``-Kontext, aus dem
  ausgebrochen werden könnte. ``<`` ist trotzdem verboten (auch kein ``</style>`` oder ``<!--``).
* Keine externen Ressourcen: ``@import``, ``image-set()`` und ``url()`` sind verboten; einzige Ausnahme sind
  ``url(data:image/png|jpeg|gif|webp;…)`` und Pfade unter ``/static/``. CSS-Escapes werden vor der Prüfung
  aufgelöst, damit ``\\75 rl(`` nicht durchrutscht. Veraltete Skript-Mechanismen (``expression()``,
  ``behavior``, ``-moz-binding``, ``javascript:``) sind ebenfalls verboten.
* Notabschaltung, falls die Oberfläche unbedienbar wird:
    1. Seite „Oberfläche" in der Verwaltung lädt das eigene CSS nie – dort lässt es sich immer abschalten,
    2. ``?ohne_eigenes_css=1`` an einer beliebigen Adresse schaltet es für die eigene Sitzung ab (``=0`` wieder an),
    3. ``python manage.py erp_eigenes_css --aus`` auf dem Server,
    4. Umgebungsvariable ``ERP_EIGENES_CSS=0`` schaltet die Funktion vollständig ab.
"""
import re

from django.conf import settings

from .cache import stamm, stamm_invalidieren

MAX_LAENGE = 100_000
SITZUNG_AUS = "erp_ohne_eigenes_css"

_ESCAPE_HEX = re.compile(r"\\([0-9a-fA-F]{1,6})[ \t\r\n\f]?")
_ESCAPE_ZEICHEN = re.compile(r"\\(.)", re.S)
_URL = re.compile(r"url\(\s*(['\"]?)(.*?)\1\s*\)", re.S)
_ERLAUBTE_URL = re.compile(r"^(data:image/(png|jpeg|gif|webp)[;,]|/static/[\w./-]+$)", re.I)
_VERBOTEN = [
    ("@import", "@import ist nicht erlaubt (keine externen Stylesheets)."),
    ("image-set(", "image-set() ist nicht erlaubt (lädt externe Bilder)."),
    ("expression(", "expression() ist nicht erlaubt."),
    ("javascript:", "javascript: ist nicht erlaubt."),
    ("behavior", "behavior ist nicht erlaubt."),
    ("-moz-binding", "-moz-binding ist nicht erlaubt."),
    ("<", "Das Zeichen „<“ ist nicht erlaubt (kein HTML, kein </style>)."),
]


def _entschluesseln(css):
    """CSS-Escapes auflösen (\\75 → u, \\@ → @), damit Verbote nicht per Escape umgangen werden."""
    def hex_ersetzen(m):
        try:
            return chr(int(m.group(1), 16))
        except (ValueError, OverflowError):
            return "\ufffd"

    return _ESCAPE_ZEICHEN.sub(lambda m: m.group(1), _ESCAPE_HEX.sub(hex_ersetzen, css))


def css_pruefen(css):
    """Liste der Fehler (leer = in Ordnung)."""
    fehler = []
    if len(css) > MAX_LAENGE:
        fehler.append(f"Das CSS ist zu lang (höchstens {MAX_LAENGE:,} Zeichen).".replace(",", "."))
    klar = _entschluesseln(css).lower()
    kompakt = re.sub(r"\s+", "", klar)
    for muster, text in _VERBOTEN:
        if muster in kompakt and text not in fehler:
            fehler.append(text)
    for m in _URL.finditer(klar):
        if not _ERLAUBTE_URL.match(m.group(2).strip()):
            fehler.append(f"Nicht erlaubte Adresse in url(): „{m.group(2).strip()[:60]}“ – erlaubt sind nur "
                          "data:image/png|jpeg|gif|webp und Pfade unter /static/.")
    # „url (" mit Leerraum oder ohne schließende Klammer: lieber ablehnen als falsch durchlassen
    if re.search(r"url\s+\(", klar) or kompakt.count("url(") != len(_URL.findall(klar)):
        fehler.append("url() konnte nicht eindeutig geprüft werden – bitte die Schreibweise url(…) verwenden.")
    return fehler


def funktion_aktiv():
    return getattr(settings, "ERP_EIGENES_CSS", True)


def eigenes_css_version():
    """Version des aktiven eigenen CSS oder "" (aus dem Stammdaten-Cache, keine Abfrage je Seite)."""
    if not funktion_aktiv():
        return ""

    def laden():
        from .models import OberflaechenStil

        obj = OberflaechenStil.objects.filter(pk=1, aktiv=True).only("css").first()
        return (obj.version if obj and obj.css.strip() else "",)

    return stamm("eigenes_css", laden)[0]


def cache_leeren():
    stamm_invalidieren("eigenes_css")


def fuer_anfrage(request):
    """Version für die Kopfzeile dieser Anfrage oder "" (Sitzungsschalter und Verwaltungsseite beachten)."""
    schalter = request.GET.get("ohne_eigenes_css")
    if schalter in ("0", "1") and hasattr(request, "session"):
        if schalter == "1":
            request.session[SITZUNG_AUS] = True
        else:
            request.session.pop(SITZUNG_AUS, None)
    if hasattr(request, "session") and request.session.get(SITZUNG_AUS):
        return ""
    match = getattr(request, "resolver_match", None)
    if match is not None and match.view_name == "core:oberflaeche":
        return ""
    return eigenes_css_version()
