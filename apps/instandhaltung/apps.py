"""Rechte-Modul „Instandhaltung" (P5 Feature E3) – Wartungspläne, Wartungsaufträge, Störmeldungen, Zähler.

* lesen     = Übersicht, Pläne, Aufträge, Störmeldungen, Zähler, Protokoll, Wartungsnachweise
* anlegen   = MELDEN: Störmeldung erfassen und Zählerstand ablesen (Werker, auch mobil)
* aendern   = PLANEN: Wartungspläne und Zähler pflegen, Aufträge anlegen/einplanen/beginnen, Störmeldung in einen
              Auftrag überführen oder ablehnen, Ersatzteile entnehmen/zurückgeben, Fälligkeitsprüfung starten
* freigeben = Auftrag als erledigt abschließen (Wartungsnachweis mit SHA-256 festschreiben)
* loeschen  = Auftrag stornieren (nur offen), Wartungsplan deaktivieren

Standardprofile: Instandhaltung (alle), Produktion/Terminal (lesen, melden), Fertigungsleitung (alle),
Leitung (lesen, freigeben), Lagerist (lesen); „Nur Lesen" liest.
"""
from django.apps import AppConfig


class InstandhaltungConfig(AppConfig):
    name = "apps.instandhaltung"
    label = "instandhaltung"
    verbose_name = "Instandhaltung"
    default_auto_field = "django.db.models.BigAutoField"
    erp_modul = {
        "code": "instandhaltung",
        "name": "Instandhaltung",
        "beschreibung": "Wartungspläne je Anlage/Arbeitsplatz (zeit- und zählerbasiert), Wartungsaufträge per Job, "
                        "Störmeldungen vom Werker (mobil), Ausfallzeiten in der Kapazitätsplanung, "
                        "Ersatzteilentnahme aus dem Lager, unveränderbare Wartungsnachweise",
        "icon": "bi-wrench-adjustable",
        "reihenfolge": 55,
        "url_name": "instandhaltung:index",
        "geplant": [],
    }
