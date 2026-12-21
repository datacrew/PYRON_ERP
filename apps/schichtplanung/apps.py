"""Schicht- und Personalplanung (P6 Feature C3).

Rechte-Modul „Schichtplanung" (Code ``schichtplanung``) – personenbezogen, daher nicht im Profil „Nur Lesen":

* **lesen**     – Schichtpläne, Besetzung je Tag und Schicht, Besetzungsbedarf und Schichtmodelle einsehen.
                  Abwesenheiten erscheinen nur als „abwesend“ (Art und Grund nur mit dem Recht
                  „Schichtplanung – Abwesenheiten“).
* **anlegen**   – Pläne anlegen, Einsätze erfassen, Pläne aus Schichtmodellen erzeugen, Pläne prüfen,
                  Schichttausch beantragen, Bedarf und Schichtmodelle anlegen
* **aendern**   – Plan-Entwürfe ändern, Bedarf, Schichtmodelle und Zuordnungen pflegen, neue Planversion anlegen
* **freigeben** – Pläne freigeben (danach unveränderlich), Schichttausch genehmigen/ablehnen, Soll/Ist-Vergleich
                  mit der Zeiterfassung und Schichtplanprotokoll einsehen
* **loeschen**  – Plan-Entwürfe und Einsätze in Entwürfen sowie unbenutzte Grunddaten löschen

Die Warnungen (Mindestbesetzung, Qualifikation, Abwesenheit, Arbeitszeitgesetz) sperren nie – sie nennen die Regel
und ersetzen keine rechtliche Prüfung. Schichtplandaten werden nie an externe KI-Anbieter übermittelt (Kategorie
PERSONAL ist ``nur_lokal``; der KI-Assistent hat keine Quelle für dieses Modul).
"""
from django.apps import AppConfig


class SchichtplanungConfig(AppConfig):
    name = "apps.schichtplanung"
    label = "schichtplanung"
    verbose_name = "Schichtplanung"
    default_auto_field = "django.db.models.BigAutoField"
    erp_modul = {
        "code": "schichtplanung",
        "name": "Schichtplanung",
        "beschreibung": "Schichtpläne je Produktionslinie mit Mindestbesetzung, Schichtmodellen, Abwesenheiten, "
                        "Schichttausch, Warnungen zu Qualifikation und Arbeitszeitgesetz sowie Soll/Ist-Vergleich",
        "icon": "bi-calendar-week",
        "reihenfolge": 59,
        "url_name": "schichtplanung:index",
        "dashboard": "apps.schichtplanung.views.dashboard_hinweise",
        "geplant": [],
    }
