"""Admin nur lesend – fachliche Änderungen laufen über die Oberfläche/Services (Protokoll, Schreibschutz)."""
from django.contrib import admin

from .models import Abweichung, Lieferantenbewertung, Lieferantenstatus, Qualitaetsprotokoll


class _NurLesen(admin.ModelAdmin):
    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Lieferantenstatus)
class LieferantenstatusAdmin(_NurLesen):
    list_display = ["lieferant", "status", "verschaerfte_pruefung", "naechste_pruefung", "geaendert_am"]
    list_filter = ["status", "verschaerfte_pruefung"]


@admin.register(Abweichung)
class AbweichungAdmin(_NurLesen):
    list_display = ["nummer", "erkannt_am", "lieferant", "art", "schwere", "status", "titel"]
    list_filter = ["status", "art", "schwere"]
    search_fields = ["nummer", "titel", "lieferant__name", "lieferant_referenz"]


@admin.register(Lieferantenbewertung)
class LieferantenbewertungAdmin(_NurLesen):
    list_display = ["lieferant", "von", "bis", "punkte", "klasse", "erstellt_am"]
    list_filter = ["klasse"]


@admin.register(Qualitaetsprotokoll)
class QualitaetsprotokollAdmin(_NurLesen):
    list_display = ["zeitpunkt", "lieferant", "abweichung", "aktion", "benutzer", "text"]
    list_filter = ["aktion"]
