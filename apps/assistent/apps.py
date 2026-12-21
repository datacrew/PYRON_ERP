"""Lesender ERP-KI-Assistent (P6 Feature B2).

Beantwortet Fragen in natürlicher Sprache zur ERP-Hilfe und zu ERP-Daten, die der angemeldete Benutzer ohnehin
lesen darf. Der Assistent ist ausschließlich lesend: Er führt keine Buchungen, Statuswechsel oder sonstige
Schreiboperationen aus und kennt keine freie SQL-Ausführung. Die Antwort stützt sich nur auf die vorab
rechtegeprüft gesammelten Quellen (Hilfeartikel, Datensätze, Engpassradar, Kennzahlen, Soll/Ist-Kalkulation), nennt
sie mit Verweis und Datenstand und kennzeichnet nicht belegte Aussagen als unsicher. Die Übermittlung an einen
KI-Dienst läuft über die KI-Anbindung (B1) – nur an freigegebene Anbieter und nur für freigegebene
Datenkategorien. Ohne KI zeigt der Assistent die gefundenen Quellen.

Rechte-Modul „KI-Assistent" (Code ``assistent``):

* **lesen**     – Assistent nutzen und die eigenen Anfragen im Anfrageprotokoll sehen
* **freigeben** – Anfrageprotokoll aller Benutzer einsehen (Kontrolle/Datenschutz)
"""
from django.apps import AppConfig


class AssistentConfig(AppConfig):
    name = "apps.assistent"
    label = "assistent"
    verbose_name = "KI-Assistent"
    default_auto_field = "django.db.models.BigAutoField"
    erp_modul = {
        "code": "assistent",
        "name": "KI-Assistent",
        "beschreibung": "Lesender Assistent: Fragen zur Hilfe und zu berechtigten ERP-Daten mit Quellen, Datenstand "
                        "und Kennzeichnung unsicherer Aussagen; keine Schreibzugriffe; unveränderliches "
                        "Anfrageprotokoll",
        "icon": "bi-chat-dots",
        "reihenfolge": 90,
        "url_name": "assistent:index",
        "geplant": [],
    }
