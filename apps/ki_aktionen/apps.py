"""KI-gestützte Entwürfe und freigabepflichtige Aktionen (P6 Feature B4).

Die KI erzeugt ausschließlich **Vorschläge** (E-Mail-Entwurf, Zusammenfassung einer Schichtübergabe,
Schichtbuch-Eintrag, vorbereiteter Änderungsantrag). Sie schreibt nie selbst in Fachdaten: Ein Vorschlag zeigt vor
der Ausführung seine vollständigen Auswirkungen, eine berechtigte Person (Recht „freigeben" hier **und** das Fachrecht
im Zielmodul) muss ihn ausdrücklich freigeben, und erst dann legt der bestehende Fachservice einen **Entwurf** im
Zielmodul an – mit den Rechten der freigebenden Person, die bei der Ausführung erneut geprüft werden. Buchungen,
Zahlungen, Bestellungen, Personalentscheidungen, Löschungen und das Versenden von Nachrichten sind ausgeschlossen
(``aktionen.AUSGESCHLOSSENE_MODULE``). Jeder Schritt steht im unveränderlichen, hash-verketteten Aktionsprotokoll.
Standardmäßig aus (``ERP_KI_AKTIONEN_AKTIV=0``).

Rechte-Modul „KI-Entwürfe & Aktionen" (Code ``ki_aktionen``):

* **lesen**     – eigene Vorschläge und das eigene Aktionsprotokoll sehen
* **anlegen**   – Vorschläge erzeugen (lässt die KI für Daten arbeiten, die man selbst lesen darf), eigene Entwürfe
  bearbeiten, zur Freigabe einreichen und verwerfen
* **freigeben** – alle Vorschläge und das gesamte Protokoll sehen, Vorschläge freigeben (und damit ausführen) oder
  ablehnen – zusätzlich ist das Fachrecht im Zielmodul nötig (z. B. Schichtbuch „anlegen")
"""
from django.apps import AppConfig


class KiAktionenConfig(AppConfig):
    name = "apps.ki_aktionen"
    label = "ki_aktionen"
    verbose_name = "KI-Entwürfe & Aktionen"
    default_auto_field = "django.db.models.BigAutoField"
    erp_modul = {
        "code": "ki_aktionen",
        "name": "KI-Entwürfe & Aktionen",
        "beschreibung": "KI-Vorschläge für wiederkehrende Aufgaben (E-Mail-Entwurf, Schichtzusammenfassung, "
                        "Schichtbuch-Eintrag, Änderungsantrag) mit Vorschau der Auswirkungen, ausdrücklicher "
                        "Freigabe (Vier-Augen-Prinzip) und unveränderlichem Aktionsprotokoll",
        "icon": "bi-magic",
        "reihenfolge": 91,
        "url_name": "ki_aktionen:index",
        "geplant": [],
    }

    def ready(self):
        from . import aktionen

        aktionen.workflow_registrieren()
