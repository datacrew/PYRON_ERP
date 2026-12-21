"""Qualifikationsmatrix und Unterweisungen (P6 Feature C2).

Rechte-Modul „Qualifikationen" (Code ``qualifikationen``) – personenbezogen, daher nicht im Profil „Nur Lesen":

* **lesen**     – Qualifikationsmatrix (Mitarbeiter × Anforderungen), Fristen/Verlängerungsplanung, Nachweise und
                  Schulungen einsehen, Nachweisdateien abrufen (protokolliert)
* **anlegen**   – Nachweise als Entwurf erfassen, Schulungen und Unterweisungen planen, Teilnehmer eintragen,
                  Katalogeinträge und Anforderungen anlegen
* **aendern**   – Qualifikationskatalog und Anforderungen je Arbeitsplatz pflegen, Entwürfe und geplante Schulungen
                  bearbeiten, geplante Schulungen absagen
* **freigeben** – Nachweise freigeben/korrigieren/widerrufen (freigegebene Nachweise sind unveränderlich),
                  Schulungen als durchgeführt abschließen (erzeugt die Nachweise), Qualifikationsprotokoll einsehen
* **loeschen**  – Nachweis-Entwürfe sowie unbenutzte Katalogeinträge und Anforderungen löschen (freigegebene
                  Nachweise und abgeschlossene Schulungen nie; geplante Schulungen werden mit Grund abgesagt, Recht „aendern“)

Der Hallenmonitor und das BDE-Terminal zeigen nur das Nötigste: der Monitor die anonyme Abdeckung je Arbeitsplatz
(ohne Namen), das Terminal nach der eigenen Buchung einen kurzen Hinweis an die buchende Person. Qualifikationsdaten
werden nie an externe KI-Anbieter übermittelt (Kategorie PERSONAL ist ``nur_lokal``; der KI-Assistent hat keine
Quelle für dieses Modul).
"""
from django.apps import AppConfig


class QualifikationenConfig(AppConfig):
    name = "apps.qualifikationen"
    label = "qualifikationen"
    verbose_name = "Qualifikationen"
    default_auto_field = "django.db.models.BigAutoField"
    erp_modul = {
        "code": "qualifikationen",
        "name": "Qualifikationen",
        "beschreibung": "Qualifikationsmatrix je Arbeitsplatz, Nachweise mit Gültigkeit und Verlängerungsplanung, "
                        "Planung und Dokumentation von Schulungen und Pflichtunterweisungen",
        "icon": "bi-mortarboard",
        "reihenfolge": 58,
        "url_name": "qualifikationen:index",
        "dashboard": "apps.qualifikationen.views.dashboard_hinweise",
        "geplant": [],
    }
