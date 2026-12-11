"""Rechte-Modul „Etikettenvorlagen pflegen" (P5 Feature A2). Die Oberfläche liegt in apps.etiketten; dieses Modul
existiert nur für die getrennte Rechtevergabe (Vorlagen gestalten ≠ Etiketten drucken).

* lesen     = Versionshistorie und Inhalt (JSON) der Vorlagen ansehen
* anlegen   = neue Formate und Vorlagen anlegen, Standardformate/-vorlagen kopieren
* aendern   = Vorlagen im Designer bearbeiten (jede Speicherung = neue Version), ältere Version wiederherstellen,
              eigene Formate ändern, Vorlagen deaktivieren
* loeschen  = nicht verwendete eigene Formate löschen (Vorlagen werden nur deaktiviert – Versionen bleiben, GoBD)
"""
from django.apps import AppConfig


class EtikettenVorlagenConfig(AppConfig):
    name = "apps.etiketten_vorlagen"
    label = "etiketten_vorlagen"
    verbose_name = "Etikettenvorlagen pflegen"
    default_auto_field = "django.db.models.BigAutoField"
    erp_modul = {
        "code": "etiketten_vorlagen",
        "name": "Etikettenvorlagen pflegen",
        "beschreibung": "Etikettenformate und -vorlagen im Designer gestalten; jede Änderung wird versioniert",
        "icon": "bi-vector-pen",
        "reihenfolge": 94,
        "url_name": "etiketten:vorlagen",
        "geplant": [],
    }
