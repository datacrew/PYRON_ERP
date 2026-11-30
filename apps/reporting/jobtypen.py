"""Asynchroner Berichtsexport (Feature 18): Excel/CSV/PDF im Hintergrund erstellen.

Die Rechte werden bei der Ausführung erneut geprüft – wer zwischen Einreihen und Ausführung sein Leserecht verliert,
erhält keine Datei. Die Ergebnisdatei ist nur für den Ersteller (und Administratoren mit Recht „freigeben“ im Modul
Hintergrundaufträge) abrufbar.
"""
import time

from django.core.cache import cache

from apps.jobs.registry import JobFehler, jobtyp

from . import export, registry
from .filter import bereinigen

FORMATE = {"xlsx": "Excel", "csv": "CSV", "pdf": "PDF"}


def dauer_schluessel(code):
    return f"reporting:dauer:{code}"


def dauer_merken(code, sekunden):
    """Geglättete Laufzeit eines Berichts (Mittel aus bisherigem Wert und neuer Messung) – entscheidet über den
    automatischen Hintergrundexport. Die Glättung verhindert, dass ein einzelner schneller Aufruf (z. B. mit
    engem Filter) einen langsamen Bericht sofort wieder synchron macht."""
    alt = cache.get(dauer_schluessel(code))
    wert = sekunden if alt is None else (alt + sekunden) / 2
    cache.set(dauer_schluessel(code), round(wert, 3), 7 * 24 * 3600)


def letzte_dauer(code):
    return cache.get(dauer_schluessel(code))


@jobtyp("reporting.export", "Berichtsexport", max_versuche=1,
        beschreibung="Erstellt einen Bericht als Excel-, CSV- oder PDF-Datei im Hintergrund.")
def bericht_exportieren(k):
    code, fmt = k.parameter.get("bericht", ""), k.parameter.get("format", "")
    b = registry.holen(code)
    if b is None:
        raise JobFehler(f"Unbekannter Bericht „{code}“.")
    if fmt not in FORMATE:
        raise JobFehler(f"Unbekanntes Exportformat „{fmt}“.")
    if k.benutzer is None or not k.benutzer.is_active or not registry.darf(k.benutzer, b):
        raise JobFehler("Keine Berechtigung (mehr) für diesen Bericht.")
    werte, fehler = bereinigen(b, k.parameter.get("filter") or {})
    if fehler:
        raise JobFehler("Ungültige Filter: " + "; ".join(f"{f}: {', '.join(t)}" for f, t in fehler.items()))
    start = time.monotonic()
    k.fortschritt(10, "Daten werden ausgewertet")
    ergebnis = b.ausfuehren(werte)
    k.fortschritt(60, f"{len(ergebnis['zeilen'])} Zeilen – Datei wird erstellt")
    inhalt = {"xlsx": export.als_xlsx, "csv": export.als_csv, "pdf": export.als_pdf}[fmt](b, ergebnis, werte)
    k.datei_speichern(export.dateiname(b, fmt), inhalt)
    dauer = time.monotonic() - start
    dauer_merken(code, dauer)
    return {"bericht": b.name, "format": FORMATE[fmt], "zeilen": len(ergebnis["zeilen"]),
            "dauer_sekunden": round(dauer, 2)}
