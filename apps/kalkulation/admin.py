"""Admin nur lesend – Pflege ausschließlich über die Oberfläche (Statuslogik, Gültigkeitszeiträume, GoBD)."""
from django.contrib import admin

from .models import BABPeriode, Kalkulation, Kostenart, Kostenstelle, Stundensatz, Zuschlagssatz


class _NurLesen(admin.ModelAdmin):
    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Kostenstelle)
class KostenstelleAdmin(_NurLesen):
    list_display = ("nummer", "bezeichnung", "bereich", "reihenfolge", "aktiv")
    list_filter = ("bereich", "aktiv")


@admin.register(Kostenart)
class KostenartAdmin(_NurLesen):
    list_display = ("nummer", "bezeichnung", "art", "konto_von", "konto_bis", "aktiv")
    list_filter = ("art", "aktiv")


@admin.register(BABPeriode)
class BABPeriodeAdmin(_NurLesen):
    list_display = ("__str__", "verfahren", "status", "berechnet_am", "abgeschlossen_am")
    list_filter = ("status", "verfahren", "jahr")


@admin.register(Zuschlagssatz)
class ZuschlagssatzAdmin(_NurLesen):
    list_display = ("art", "satz", "gueltig_ab", "gueltig_bis", "quelle")
    list_filter = ("art",)


@admin.register(Stundensatz)
class StundensatzAdmin(_NurLesen):
    list_display = ("arbeitsplatz", "maschinensatz", "lohnsatz", "gueltig_ab", "gueltig_bis")
    list_select_related = ("arbeitsplatz",)


@admin.register(Kalkulation)
class KalkulationAdmin(_NurLesen):
    list_display = ("nummer", "art", "status", "artikel", "menge", "stichtag", "selbstkosten", "angebotspreis")
    list_filter = ("art", "status")
    list_select_related = ("artikel",)
    search_fields = ("nummer", "artikel__artikelnummer")
