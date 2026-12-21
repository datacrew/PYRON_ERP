"""Schichtübergabebuch (P6 Feature A3).

Rechte-Modul „Schichtübergabebuch" (Code ``schichtbuch``):

* **lesen**     – Schichtbuch und Übergaben der eigenen Linien lesen, Lesebestätigung und Übernahme bestätigen
* **anlegen**   – Einträge erfassen und freigeben, Schichtübergaben erstellen und abschließen
* **aendern**   – Bearbeitungsstatus und Zuständigkeit ändern, kommentieren, Korrekturversionen anlegen
* **freigeben** – Schichtleitung: alle Produktionslinien sehen, Schichten und Linienzuordnungen pflegen
* **loeschen**  – fremde Entwürfe und Schichten löschen (freigegebene Einträge sind nie löschbar)

Sichtbarkeit: Einträge und Übergaben der Linien, denen der Benutzer zugeordnet ist (``Linienzuordnung``), Einträge
ohne Linien-/Arbeitsplatzbezug sowie eigene und zugewiesene Einträge. Keine Auswertungen je Person.
"""
from django.apps import AppConfig


class SchichtbuchConfig(AppConfig):
    name = "apps.schichtbuch"
    label = "schichtbuch"
    verbose_name = "Schichtübergabebuch"
    default_auto_field = "django.db.models.BigAutoField"
    erp_modul = {
        "code": "schichtbuch",
        "name": "Schichtübergabebuch",
        "beschreibung": "Schichtbuch je Produktionslinie, Arbeitsplatz und Schicht: Störungen, Material, Qualität, "
                        "offene Aufgaben und Informationen mit Zuständigkeit, Bearbeitungsstatus und optionaler "
                        "Lesebestätigung; unveränderliche Einträge mit Korrekturversionen und Schichtübergaben",
        "icon": "bi-journal-check",
        "reihenfolge": 29,
        "url_name": "schichtbuch:index",
        "geplant": [],
    }
