"""Benachrichtigungszentrale (P6 Feature D3).

Bündelt Hinweise zu Fehlteilen, Freigaben, Wartungen, Störungen, Werkzeugen, Prüfmitteln, Qualifikationen,
Vertragsfristen und zugewiesenen Schichtbuch-Einträgen je Benutzer – jeweils nur aus Quellmodulen, für die der
Benutzer das nötige Recht hat. Inhalte werden live aus den Quellmodulen abgeleitet (keine Doppelführung); erledigte
Vorgänge werden automatisch erkannt, die Zuständigkeit (zuständig/verantwortlich/Genehmiger) wird angezeigt.

Rechte-Modul „Benachrichtigungen“ (Code ``benachrichtigungen``):

* **lesen**     – eigene Benachrichtigungszentrale (Hinweise, Filter, Einstellungen ansehen, eigenes Protokoll),
                  Glocke in der Kopfzeile, Dashboard-Widget
* **aendern**   – eigene Hinweise als gelesen markieren, ausblenden/wieder einblenden, Einstellungen ändern
                  (Quellen abbestellen, nur zugewiesene, E-Mail), eigenen Abgleich sofort starten
* **freigeben** – Abgleich aller berechtigten Benutzer als Hintergrundauftrag starten, Gesamtläufe im Protokoll
                  sehen (nur Summen, keine Hinweise oder Lesezeiten anderer Personen)
* **anlegen**, **loeschen** – nicht verwendet: Hinweise entstehen nur aus den Quellmodulen, das Protokoll ist
                  unveränderlich

Welche Hinweise jemand erhält, bestimmen ausschließlich die Rechte in den Quellmodulen (siehe ``quellen.py``).
"""
from django.apps import AppConfig


class BenachrichtigungenConfig(AppConfig):
    name = "apps.benachrichtigungen"
    label = "benachrichtigungen"
    verbose_name = "Benachrichtigungszentrale"
    default_auto_field = "django.db.models.BigAutoField"
    erp_modul = {
        "code": "benachrichtigungen",
        "name": "Benachrichtigungen",
        "beschreibung": "Benachrichtigungszentrale: Fehlteile, Freigaben, Wartungen, Störungen, Werkzeuge, Prüfmittel, "
                        "Qualifikationen, Vertragsfristen und Schichtbuch nach Berechtigung gebündelt – mit "
                        "Zuständigkeit, automatischer Erledigt-Erkennung und optionaler E-Mail-Zusammenfassung",
        "icon": "bi-bell",
        "reihenfolge": 34,
        "url_name": "benachrichtigungen:index",
        "geplant": [],
    }
