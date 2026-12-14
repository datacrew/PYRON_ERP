"""Rechte-Modul „Verträge" (P5 Feature E9) – Vertragsverwaltung mit Fristenüberwachung.

* lesen     = Übersicht, Vertragsliste, Detail (Fristen, Dokumente, Versionen), Fristenkalender, Protokoll, PDF
* anlegen   = Vertrag anlegen, Freigabe anfordern (Workflow), Dokumente hochladen bzw. verknüpfen
* aendern   = Vertrag bearbeiten (jede Änderung erzeugt eine neue Version), Fristen ergänzen/erledigen,
              kündigen, manuell verlängern, Vertragsarten pflegen, Fristenprüfung manuell starten
* freigeben = Vertrag freigeben (Entwurf → aktiv); mit aktiver Workflow-Definition „vertraege.freigabe“ erst nach
              genehmigter Freigabe
* loeschen  = Vertragsentwurf stornieren (Verträge werden nie gelöscht)

Standardprofile: Vertragsverwaltung (alle Rechte), Leitung (lesen, freigeben), Einkauf und Vertrieb (lesen,
anlegen, ändern), Buchhaltung und Controlling (lesen); „Nur Lesen" liest.
"""
from django.apps import AppConfig
from django.conf import settings


class VertraegeConfig(AppConfig):
    name = "apps.vertraege"
    label = "vertraege"
    verbose_name = "Verträge"
    default_auto_field = "django.db.models.BigAutoField"
    erp_modul = {
        "code": "vertraege",
        "name": "Verträge",
        "beschreibung": "Kunden-, Lieferanten- und sonstige Verträge mit Laufzeit, Kündigungsfrist und "
                        "Verlängerungsautomatik, Fristenkalender mit Erinnerung, Freigabe über Workflows, "
                        "DMS-Dokumente und unveränderbarer Versionshistorie",
        "icon": "bi-file-earmark-text",
        "reihenfolge": 87,
        "url_name": "vertraege:index",
        "dashboard": "apps.vertraege.views.dashboard_hinweise",
        "geplant": [],
    }

    def ready(self):
        if "apps.workflows" in settings.INSTALLED_APPS:
            from . import prozesse

            prozesse.registrieren()
