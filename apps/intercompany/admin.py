"""Admin: Gesellschaften pflegbar, Verrechnungen, Abstimmungen und Protokoll nur lesend (Ablauf nur über Services)."""
from django.contrib import admin

from .models import Gesellschaft, ICAbstimmung, ICProtokoll, ICVerrechnung


class _NurLesen(admin.ModelAdmin):
    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Gesellschaft)
class GesellschaftAdmin(admin.ModelAdmin):
    list_display = ["kuerzel", "name", "ist_eigene", "land", "konsolidierung", "beteiligung_prozent", "organschaft",
                    "aktiv"]
    list_filter = ["konsolidierung", "organschaft", "aktiv"]
    search_fields = ["kuerzel", "name"]
    raw_id_fields = ["partner", "forderungskonto", "verbindlichkeitskonto", "erloeskonto", "aufwandskonto"]

    def has_delete_permission(self, request, obj=None):
        return super().has_delete_permission(request, obj) and not (obj and obj.verrechnungen.exists())


@admin.register(ICVerrechnung)
class ICVerrechnungAdmin(_NurLesen):
    list_display = ["nummer", "gesellschaft", "richtung", "art", "datum", "betrag_brutto", "status", "herkunft"]
    list_filter = ["status", "richtung", "art", "herkunft"]
    search_fields = ["nummer", "fremdreferenz", "text"]


@admin.register(ICAbstimmung)
class ICAbstimmungAdmin(_NurLesen):
    list_display = ["nummer", "gesellschaft", "stichtag", "saldo_eigen", "saldo_partner", "status", "ergebnis"]
    list_filter = ["status", "ergebnis"]
    search_fields = ["nummer"]


@admin.register(ICProtokoll)
class ICProtokollAdmin(_NurLesen):
    list_display = ["zeitpunkt", "aktion", "objekt", "benutzer", "text"]
    list_filter = ["aktion"]
    search_fields = ["objekt", "text"]
