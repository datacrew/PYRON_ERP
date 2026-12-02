"""Rechte-Modul „Projekte" (P3 Feature 3: Projektplanung mit Meilensteinen, Gantt und Budget).

* lesen     = Projekte, Phasen, Meilensteine, Gantt-Ansicht, Budget vs. Ist und Protokoll ansehen
* anlegen   = Projekte anlegen
* aendern   = Projekte, Phasen und Meilensteine bearbeiten, Belege zuordnen, Kosten/Stunden buchen,
              Projekte starten/pausieren/fortsetzen, Meilensteine als erreicht melden
* freigeben = Budget nach Projektstart ändern, Projekte abschließen (Kennzahlen festschreiben), abbrechen,
              wiederaufnehmen
* loeschen  = Kostenbuchungen stornieren (Gegenbuchung), Zuordnungen lösen, Phasen/Meilensteine entfernen
              (alles protokolliert – Buchungen und Protokoll werden nie physisch gelöscht)
"""
from django.apps import AppConfig


class ProjekteConfig(AppConfig):
    name = "apps.projekte"
    label = "projekte"
    verbose_name = "Projekte"
    default_auto_field = "django.db.models.BigAutoField"
    erp_modul = {
        "code": "projekte",
        "name": "Projekte",
        "beschreibung": "Projektplanung mit Phasen, Meilensteinen und Gantt-Ansicht sowie Budget vs. Ist aus "
                        "Bestellungen, Eingangsrechnungen, Fertigungsaufträgen (Material/Zeiten) und "
                        "Projektbuchungen",
        "icon": "bi-kanban",
        "reihenfolge": 86,
        "url_name": "projekte:index",
        "geplant": [],
    }
