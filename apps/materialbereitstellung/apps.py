"""Materialbereitstellung für die Fertigung (P6 Feature A5).

Bereitstelllisten je Fertigungsauftrag aus dem Auftragsmaterial (Stückliste), Kommissionierung vom Lager an die
Linie bzw. den Arbeitsplatz über Umbuchungen des bestehenden Lagers, Fehlteilübersicht, Quittierung durch die
Produktion mit Abweichungsanzeige, Verbrauch über die Materialentnahme der Fertigung und Rücklagerung.
Lagerbewegungen laufen ausschließlich über ``apps.lager.services.buchen`` bzw.
``apps.produktion.services.material_entnehmen``. Keine Auswertungen je Person.

Rechte-Modul „Materialbereitstellung" (Code ``materialbereitstellung``):

* **lesen**     – Bereitstelllisten, Fehlteilübersicht, Bereitstellorte und Journal ansehen, Liste drucken
* **anlegen**   – Bereitstelllisten zu Fertigungsaufträgen anlegen, Bereitstellorte anlegen
* **aendern**   – kommissionieren (auch per Barcode), Bereitstellung abschließen, zurücklagern, Bereitstellorte
  ändern; Verbrauch buchen nur zusätzlich mit „Produktion – ändern" (Materialentnahme zum Auftrag)
* **freigeben** – Erhalt quittieren (Produktion bzw. Lager), Liste wird festgeschrieben
* **loeschen**  – Bereitstelllisten stornieren, Bereitstellorte löschen
"""
from django.apps import AppConfig


class MaterialbereitstellungConfig(AppConfig):
    name = "apps.materialbereitstellung"
    label = "materialbereitstellung"
    verbose_name = "Materialbereitstellung"
    default_auto_field = "django.db.models.BigAutoField"
    erp_modul = {
        "code": "materialbereitstellung",
        "name": "Materialbereitstellung",
        "beschreibung": "Bereitstelllisten je Fertigungsauftrag aus dem Auftragsmaterial, Kommissionierung vom Lager "
                        "an Linie/Arbeitsplatz mit Barcode- und Chargenunterstützung, Fehlteilübersicht, Quittierung "
                        "durch die Produktion mit Abweichungen, Verbrauch über die Materialentnahme und Rücklagerung",
        "icon": "bi-box-arrow-right",
        "reihenfolge": 31,
        "url_name": "materialbereitstellung:index",
        "geplant": [],
    }
