"""Rechte-Modul „Anlagen & Investitionen" (P3 Feature 2).

* lesen     = Anlagen, AfA-Plan, AfA-Läufe, Anlagenspiegel und Investitionsplan ansehen
* anlegen   = Anlagen aktivieren, Investitionen planen
* aendern   = Anlagen und geplante Investitionen bearbeiten, Investitionen als bestellt/aktiviert markieren
* freigeben = AfA-Läufe buchen, Abgänge buchen, Investitionen genehmigen/zurückstellen/verwerfen
* loeschen  = AfA-Läufe und Abgänge stornieren (es wird nie physisch gelöscht – Storno per Gegenbuchung)
"""
from django.apps import AppConfig


class AnlagenConfig(AppConfig):
    name = "apps.anlagen"
    label = "anlagen"
    verbose_name = "Anlagen & Investitionen"
    default_auto_field = "django.db.models.BigAutoField"
    erp_modul = {
        "code": "anlagen",
        "name": "Anlagen & Investitionen",
        "beschreibung": "Anlagenbuchhaltung mit AfA (linear, degressiv, GWG, Sammelposten), monatlichem AfA-Lauf in "
                        "die Fibu, Abgängen, Anlagenspiegel sowie Investitionsplanung mit Genehmigung und Plan/Ist",
        "icon": "bi-building-gear",
        "reihenfolge": 84,
        "url_name": "anlagen:index",
        "geplant": [],
    }
