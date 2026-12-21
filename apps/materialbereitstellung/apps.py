"""Materialbereitstellung für die Fertigung (P6 Feature A5).

Bereitstelllisten je Fertigungsauftrag aus dem Auftragsmaterial (Stückliste), Kommissionierung vom Lager an die
Linie bzw. den Arbeitsplatz über Umbuchungen des bestehenden Lagers, Fehlteilübersicht, Quittierung durch die
Produktion mit Abweichungsanzeige, Verbrauch über die Materialentnahme der Fertigung und Rücklagerung.
Lagerbewegungen laufen ausschließlich über ``apps.lager.services.buchen`` bzw.
``apps.produktion.services.material_entnehmen``. Keine Auswertungen je Person.
"""
from django.apps import AppConfig


class MaterialbereitstellungConfig(AppConfig):
    name = "apps.materialbereitstellung"
    label = "materialbereitstellung"
    verbose_name = "Materialbereitstellung"
    default_auto_field = "django.db.models.BigAutoField"
