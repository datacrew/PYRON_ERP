"""Audit- und Datenqualitäts-Cockpit (P6 Feature D4).

Zeigt fehlende oder widersprüchliche Stammdaten und Einstellungen an und bündelt die Ergebnisse der bestehenden
Prüfkommandos (GoBD-Trigger, Hash-Ketten und Prüfsummen aus ``erp_pruefen``). Jeder Hinweis („Befund“) enthält eine
Ursache und einen Verweis auf die betroffene Stelle; Zuständigkeit und Bearbeitungsstatus werden im Cockpit geführt.
Das Cockpit liest die Fachmodule ausschließlich – es korrigiert nichts selbst, GoBD-geschützte Daten bleiben
unverändert.

Rechte-Modul „Datenqualität“ (Code ``datenqualitaet``):

* **lesen**     – Cockpit, Befunde, Prüfregeln, Läufe und Protokoll ansehen (Befunde nur aus Quellmodulen, für die
                  der Benutzer selbst Leserecht hat)
* **aendern**   – Befunde übernehmen, zuweisen, Status setzen (in Bearbeitung, akzeptiert, wieder öffnen), Notiz;
                  Prüfung sofort starten
* **freigeben** – Integritätsbefunde (Trigger, Hash-Ketten) sehen und Befunde als bewusste Ausnahme akzeptieren
* **anlegen**, **loeschen** – nicht verwendet: Befunde entstehen nur aus den Prüfregeln, Läufe und Protokoll sind
                  unveränderlich
"""
from django.apps import AppConfig


class DatenqualitaetConfig(AppConfig):
    name = "apps.datenqualitaet"
    label = "datenqualitaet"
    verbose_name = "Datenqualität"
    default_auto_field = "django.db.models.BigAutoField"
    erp_modul = {
        "code": "datenqualitaet",
        "name": "Datenqualität",
        "beschreibung": "Audit- und Datenqualitäts-Cockpit: fehlende oder widersprüchliche Stammdaten und "
                        "Einstellungen, gebündelte Ergebnisse der Integritätsprüfungen (GoBD-Trigger, Hash-Ketten) – "
                        "je Befund Ursache, Verweis, Zuständigkeit und Bearbeitungsstatus",
        "icon": "bi-clipboard-check",
        "reihenfolge": 35,
        "url_name": "datenqualitaet:index",
        "geplant": [],
    }
