"""Admin: Anlagenklassen pflegbar, alles andere nur lesend (Änderungen über Oberfläche/Services mit Protokoll)."""
from django.contrib import admin

from .models import AfaLauf, Anlage, Anlagenklasse, Anlagenprotokoll, Investition


class _NurLesen(admin.ModelAdmin):
    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Anlagenklasse)
class AnlagenklasseAdmin(admin.ModelAdmin):
    list_display = ["code", "bezeichnung", "bestandskonto", "afa_konto", "methode", "nutzungsdauer_monate", "aktiv"]
    list_filter = ["methode", "aktiv"]

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Anlage)
class AnlageAdmin(_NurLesen):
    list_display = ["inventarnummer", "bezeichnung", "klasse", "anschaffungsdatum", "anschaffungskosten", "methode",
                    "afa_bis", "status"]
    list_filter = ["status", "methode", "klasse"]
    search_fields = ["inventarnummer", "bezeichnung", "seriennummer"]


@admin.register(AfaLauf)
class AfaLaufAdmin(_NurLesen):
    list_display = ["jahr", "monat", "status", "summe", "anzahl", "buchung", "gebucht_am"]
    list_filter = ["status", "jahr"]


@admin.register(Investition)
class InvestitionAdmin(_NurLesen):
    list_display = ["nummer", "titel", "jahr", "kostenstelle", "planbetrag", "status"]
    list_filter = ["status", "jahr"]
    search_fields = ["nummer", "titel"]


@admin.register(Anlagenprotokoll)
class AnlagenprotokollAdmin(_NurLesen):
    list_display = ["zeitpunkt", "aktion", "anlage", "investition", "lauf", "benutzer", "text"]
    list_filter = ["aktion"]
