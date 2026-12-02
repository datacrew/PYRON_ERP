"""Admin: alles nur lesend (Änderungen ausschließlich über Oberfläche/Services mit Protokoll)."""
from django.contrib import admin

from .models import Meilenstein, Projekt, Projektbuchung, Projektphase, Projektprotokoll, Projektzuordnung


class _NurLesen(admin.ModelAdmin):
    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Projekt)
class ProjektAdmin(_NurLesen):
    list_display = ["nummer", "titel", "kunde", "start", "ende", "status"]
    list_filter = ["status"]
    search_fields = ["nummer", "titel"]


@admin.register(Projektphase)
class ProjektphaseAdmin(_NurLesen):
    list_display = ["projekt", "reihenfolge", "name", "start", "ende", "fortschritt"]


@admin.register(Meilenstein)
class MeilensteinAdmin(_NurLesen):
    list_display = ["projekt", "name", "termin", "erreicht_am"]


@admin.register(Projektzuordnung)
class ProjektzuordnungAdmin(_NurLesen):
    list_display = ["projekt", "art", "kostenart", "bestellung", "eingangsrechnung", "fertigungsauftrag"]


@admin.register(Projektbuchung)
class ProjektbuchungAdmin(_NurLesen):
    list_display = ["projekt", "datum", "kostenart", "text", "stunden", "betrag", "storno_zu"]


@admin.register(Projektprotokoll)
class ProjektprotokollAdmin(_NurLesen):
    list_display = ["zeitpunkt", "projekt", "aktion", "text", "benutzer"]
    list_filter = ["aktion"]
