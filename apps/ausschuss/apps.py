"""Ausschuss- und Nacharbeitsanalyse (P6 Feature D1).

Auswertung von Ausschuss und Nacharbeit nach Artikel, Produktionslinie, Arbeitsplatz, Auftrag, Grund, Fehlerart und
Zeitraum. Einzige Mengenquelle sind die Rückmeldungen der Fertigung (``produktion.Rueckmeldung``) – das Modul
speichert keine eigenen Mengen (keine Doppelführung). Ergänzt werden ein Fehlerkatalog (Fehlerarten unterhalb der
festen Ausschussgründe der Rückmeldung) und Befunde je Rückmeldung (Fehlerart, Ursache, Maßnahme, Verknüpfung mit
8D-Report bzw. Lieferantenreklamation). Keine Auswertungen je Person.

Rechte-Modul „Ausschussanalyse" (Code ``ausschuss``):

* **lesen**     – Analyse, Rückmeldungen mit Ausschuss/Nacharbeit, Befunde, Protokoll, Fehlerkatalog, CSV-Export
* **anlegen**   – Befunde zu Rückmeldungen erfassen, Fehlerarten anlegen
* **aendern**   – offene Befunde bearbeiten, Fehlerarten ändern
* **freigeben** – Befunde abschließen und wiedereröffnen, internen 8D-Report aus dem Befund anlegen (zusätzlich
  „Prüfmittel & QS-Dokumentation – anlegen")
* **loeschen**  – Fehlerarten löschen (nur solange kein Befund darauf verweist); Befunde werden nie gelöscht
"""
from django.apps import AppConfig


class AusschussConfig(AppConfig):
    name = "apps.ausschuss"
    label = "ausschuss"
    verbose_name = "Ausschuss- und Nacharbeitsanalyse"
    default_auto_field = "django.db.models.BigAutoField"
    erp_modul = {
        "code": "ausschuss",
        "name": "Ausschussanalyse",
        "beschreibung": "Ausschuss- und Nacharbeitsanalyse aus den Rückmeldungen nach Artikel, Linie, Arbeitsplatz, "
                        "Auftrag, Grund, Fehlerart und Zeitraum mit Pareto und CSV-Export; Befunde mit Fehlerart, "
                        "Ursache und Maßnahme, Verknüpfung mit 8D-Report und Lieferantenreklamation",
        "icon": "bi-graph-down-arrow",
        "reihenfolge": 32,
        "url_name": "ausschuss:index",
        "geplant": [],
    }
