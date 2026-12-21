"""Lohnvorbereitung und externe Übergabe (P6 Feature C4).

Rechte-Modul „Lohnvorbereitung“ (Code ``lohnvorbereitung``) – Entgelt- und Personaldaten, daher nicht im Profil
„Nur Lesen“ und nicht im Klartext des Audit-Logs:

* **lesen**     – Lohnperioden, Bewegungen und Prüfergebnisse je Person, Mindestlohn-Regelstände, Lohnarten,
                  manuelle Bewegungen und Exportprofile einsehen
* **anlegen**   – Lohnperioden anlegen und ermitteln, manuelle Bewegungen (Prämien, Zulagen) und
                  Mindestlohn-Entwürfe erfassen
* **aendern**   – Klärungsvermerke erfassen, Prüfung abschließen, Korrekturversionen anlegen, Lohnarten,
                  Exportprofile und Entwürfe pflegen
* **freigeben** – Lohnperioden freigeben (Vier-Augen-Prinzip), Mindestlohn-Regelstände und Lohnart-Regeln
                  freigeben, Übergabe freigeben und Exportdateien abrufen, Abgleich mit aktuellen Quelldaten,
                  Lohnprotokoll einsehen
* **loeschen**  – offene Lohnperioden, Mindestlohn-Entwürfe und manuelle Bewegungen löschen

Die Lohnvorbereitung erstellt **keine Lohnabrechnung** (keine Lohnsteuer, keine Sozialversicherung). Lohndaten werden
nie an externe KI-Anbieter übermittelt (Kategorie PERSONAL ist ``nur_lokal``; der KI-Assistent hat keine Quelle für
dieses Modul).
"""
from django.apps import AppConfig


class LohnvorbereitungConfig(AppConfig):
    name = "apps.lohnvorbereitung"
    label = "lohnvorbereitung"
    verbose_name = "Lohnvorbereitung"
    default_auto_field = "django.db.models.BigAutoField"
    erp_modul = {
        "code": "lohnvorbereitung",
        "name": "Lohnvorbereitung",
        "beschreibung": "Monatliche Lohnvorbereitung: Stunden, Zuschläge, Akkord, Fehlzeiten und Prämien je Person, "
                        "Mindestlohnprüfung mit zeitlich gültigen Regelständen, Freigabe im Vier-Augen-Prinzip und "
                        "archivierte Übergabe an das Lohnbüro (CSV, DATEV-LODAS-ähnlich)",
        "icon": "bi-cash-coin",
        "reihenfolge": 61,
        "url_name": "lohnvorbereitung:index",
        "dashboard": "apps.lohnvorbereitung.views.dashboard_hinweise",
        "geplant": [],
    }
