"""Szenarioplanung (P6 Feature D5).

Simuliert die Auswirkungen verspäteter Materialien, zusätzlicher Schichten oder Maschinenausfälle auf die offenen
Fertigungsaufträge. Jedes Szenario ist ausdrücklich eine **Simulation**: Es wird mit einer Kopie des Planungsbilds
im Speicher gerechnet (gleicher Planungsalgorithmus wie die Neuplanung der Kapazitätsplanung), produktive
Planungsdaten (Termine, Belegungen, Ausfallzeiten, Betriebskalender, Bestellungen) werden nie verändert, und es
entstehen keine Buchungen.

Rechte-Modul „Szenarioplanung" (Code ``szenarioplanung``):

* **lesen**     – Szenarien, Annahmen, Simulationsergebnisse und Protokoll ansehen
* **aendern**   – Szenarien anlegen, kopieren und bearbeiten, Annahmen pflegen, Simulation rechnen
* **freigeben** – Szenario abschließen (Ergebnis als Entscheidungsgrundlage festhalten), verwerfen oder wieder
                  öffnen
* **anlegen**, **loeschen** – nicht verwendet: Anlegen gehört zu „aendern"; Szenarien werden nicht gelöscht,
                  sondern verworfen (Läufe und Protokoll sind unveränderlich)
"""
from django.apps import AppConfig


class SzenarioplanungConfig(AppConfig):
    name = "apps.szenarioplanung"
    label = "szenarioplanung"
    verbose_name = "Szenarioplanung"
    default_auto_field = "django.db.models.BigAutoField"
    erp_modul = {
        "code": "szenarioplanung",
        "name": "Szenarioplanung",
        "beschreibung": "Was-wäre-wenn-Simulation für die Fertigung: verspätete Materialien, Zusatzschichten und "
                        "Maschinenausfälle gegen die offenen Fertigungsaufträge rechnen – Terminverschiebungen, "
                        "gefährdete Endtermine und Auslastung im Vergleich zur Basis (nur Simulation, keine "
                        "Änderung produktiver Planungsdaten)",
        "icon": "bi-signpost-split",
        "reihenfolge": 31,
        "url_name": "szenarioplanung:index",
        "geplant": [],
    }
