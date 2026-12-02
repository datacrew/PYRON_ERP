"""Rechte-Modul „Workflows" (P3 Feature 10: Workflows / Freigabeketten).

* lesen     = alle Freigabevorgänge, Definitionen und Protokolle ansehen
* anlegen   = Workflow-Definitionen anlegen
* aendern   = Definitionen bearbeiten, aktivieren/deaktivieren, Vertretungen für andere Benutzer pflegen
* freigeben = fremde Vorgänge abbrechen, Ausführung nach Genehmigung erneut anstoßen
* loeschen  = unbenutzte Definitionen löschen (benutzte werden nur deaktiviert)

Unabhängig von diesen Rechten sieht jeder angemeldete Benutzer unter „Meine Freigaben" die Schritte, für die er als
Genehmiger (Benutzer, Profil/Gruppe, Modulrecht, Vertretung oder Eskalation) eingetragen ist, und kann dort
entscheiden. Einen Vorgang starten darf, wer im Fachmodul das in der Prozessbeschreibung genannte Recht hat.
"""
from django.apps import AppConfig


class WorkflowsConfig(AppConfig):
    name = "apps.workflows"
    label = "workflows"
    verbose_name = "Workflows"
    default_auto_field = "django.db.models.BigAutoField"
    erp_modul = {
        "code": "workflows",
        "name": "Workflows",
        "beschreibung": "Konfigurierbare mehrstufige Freigabeketten (Genehmiger je Benutzer, Profil oder Modulrecht, "
                        "Betragsschwellen, Fristen mit Eskalation, Vertretungen) für Bestellungen, "
                        "Eingangsrechnungen, DMS-Rechnungen und Investitionen mit lückenlosem Protokoll",
        "icon": "bi-diagram-3",
        "reihenfolge": 88,
        "url_name": "workflows:index",
        "geplant": [],
    }
