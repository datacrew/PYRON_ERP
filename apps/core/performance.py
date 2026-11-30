"""Performance-Messbasis (Feature 17): Messpunkte, Budgets und Messfunktion.

Die Messung läuft prozessintern über den Django-Test-Client gegen die aktuell konfigurierte Datenbank
(z. B. eine Lastdaten-DB). Gemessen wird die reine Serverzeit inkl. Datenbank und Template-Rendering –
ohne Netzwerk, TLS und Reverse Proxy. Die Werte sind daher eine Untergrenze für die Antwortzeit im Browser.
"""
import statistics
import time

from django.db import connection
from django.test.utils import CaptureQueriesContext

# Abnahmekriterien laut Feature-Agenda Abschnitt 4.5 – jedes neue Feature muss sie einhalten.
BUDGET_QUERIES_LISTE = 15
BUDGET_P95_LISTE_MS = 300
BUDGET_P95_BERICHT_MS = 2000
SEITENGROESSE = 50

# (Bezeichnung, URL, Art) – Art „liste“/„detail“ → 300-ms-Budget, „bericht“ → 2-s-Budget.
# „{beleg}“ wird durch die ID eines vorhandenen Belegs ersetzt (bevorzugt ein Lastdaten-Beleg).
MESSPUNKTE = [
    ("Dashboard", "/", "detail"),
    ("Artikel-Liste", "/stammdaten/artikel/", "liste"),
    ("Partner-Liste", "/stammdaten/partner/", "liste"),
    ("Belege-Liste", "/belege/", "liste"),
    ("Belege-Liste gefiltert (Rechnung, festgeschrieben)", "/belege/?belegart=RECHNUNG&status=FESTGESCHRIEBEN",
     "liste"),
    ("Belege-Suche (Partnername)", "/belege/?q=Weber", "liste"),
    ("Beleg-Detail", "/belege/{beleg}/", "detail"),
    ("Lagerjournal", "/lager/journal/", "liste"),
    ("Buchungsjournal", "/fibu/buchungen/", "liste"),
    ("Offene Posten", "/fibu/op/", "liste"),
    ("Vertrieb – Rechnungen", "/vertrieb/rechnungen/", "liste"),
    ("Globale Suche", "/suche/?q=Flansch", "liste"),
    ("API Artikel", "/api/v1/artikel/", "liste"),
    ("API Belege", "/api/v1/belege/", "liste"),
    ("API Lagerbewegungen", "/api/v1/lagerbewegungen/", "liste"),
    ("Bericht Umsatz nach Kunde", "/reporting/bericht/vertrieb.umsatz_kunde/", "bericht"),
    ("Management-Cockpit", "/reporting/cockpit/", "bericht"),
]


def _perzentil(werte, p):
    werte = sorted(werte)
    if len(werte) == 1:
        return werte[0]
    k = (len(werte) - 1) * p / 100
    unten, oben = int(k), min(int(k) + 1, len(werte) - 1)
    return werte[unten] + (werte[oben] - werte[unten]) * (k - unten)


def messen(client, url, wiederholungen=20, aufwaermen=2):
    """Misst eine URL: Rückgabe {status, queries, p50, p95, max} (Zeiten in ms)."""
    for _ in range(aufwaermen):
        client.get(url)
    zeiten, status, queries = [], None, 0
    for i in range(wiederholungen):
        with CaptureQueriesContext(connection) as ctx:
            start = time.perf_counter()
            antwort = client.get(url)
            zeiten.append((time.perf_counter() - start) * 1000)
        status = antwort.status_code
        if i == 0:
            queries = len(ctx.captured_queries)
    return {"status": status, "queries": queries, "p50": statistics.median(zeiten),
            "p95": _perzentil(zeiten, 95), "max": max(zeiten)}


def budget_ok(art, ergebnis):
    grenze = BUDGET_P95_BERICHT_MS if art == "bericht" else BUDGET_P95_LISTE_MS
    zeit_ok = ergebnis["p95"] < grenze
    query_ok = art != "liste" or ergebnis["queries"] <= BUDGET_QUERIES_LISTE
    return zeit_ok and query_ok and ergebnis["status"] == 200
