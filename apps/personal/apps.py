"""Personalstammdaten und Vertragsverläufe (P6 Feature C1).

Rechte-Modul „Personal" (Code ``personal``) – Personaldaten sind besonders schutzbedürftig:

* **lesen**     – Personalakten (persönliche Stammdaten), Beschäftigungszeiträume und Vertragsverlauf ohne Entgelt,
                  Stichtagsabfrage, Fristen (Befristung, Probezeit)
* **anlegen**   – Personalakten anlegen, Vertragsänderungen als Entwurf erfassen
* **aendern**   – persönliche Stammdaten ändern, eigene/fremde Entwürfe bearbeiten, Teams und Arbeitszeitmodelle pflegen
* **freigeben** – Vertragsstände freigeben (danach unveränderlich), Änderungsprotokoll einsehen, Abgleich mit dem
                  Mitarbeiterstamm auslösen
* **loeschen**  – Entwürfe löschen (freigegebene Vertragsstände sind nie löschbar)

Entgeltdaten (Lohngruppe, Stundenlohn, Monatsgehalt) zusätzlich über das Rechte-Modul ``personal_entgelt``,
Personalunterlagen über ``personal_unterlagen`` – beide ohne eigene Oberfläche (Views liegen in dieser App).
Personaldaten werden nie an externe KI-Anbieter übermittelt (Kategorie PERSONAL ist ``nur_lokal``; der
KI-Assistent hat keine Quelle für dieses Modul).
"""
from django.apps import AppConfig


class PersonalConfig(AppConfig):
    name = "apps.personal"
    label = "personal"
    verbose_name = "Personal"
    default_auto_field = "django.db.models.BigAutoField"
    erp_modul = {
        "code": "personal",
        "name": "Personal",
        "beschreibung": "Personalakten mit historisierten Vertragsständen (Beschäftigungszeitraum, Arbeitszeit, Team, "
                        "Kostenstelle, Arbeitszeitmodell, Befristung) inkl. Stichtagsabfrage, Freigabe und "
                        "unveränderlichem Änderungsprotokoll",
        "icon": "bi-person-vcard",
        "reihenfolge": 55,
        "url_name": "personal:index",
        "dashboard": "apps.personal.views.dashboard_hinweise",
        "geplant": [],
    }
