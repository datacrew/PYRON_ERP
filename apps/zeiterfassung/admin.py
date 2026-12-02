"""Admin: alles nur lesend – Betriebsvereinbarungen, Prüfläufe und Protokolle werden ausschließlich über die
Oberfläche bzw. die Services gepflegt (Zweckbindung, Zugriffsprotokoll, Unveränderlichkeit)."""
from django.contrib import admin

from .models import Betriebsvereinbarung, Loeschlauf, Pruefungslauf, Zeitkorrektur, Zugriff


class _NurLesen(admin.ModelAdmin):
    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Betriebsvereinbarung)
class BetriebsvereinbarungAdmin(_NurLesen):
    list_display = ["bezeichnung", "aktenzeichen", "status", "gueltig_ab", "gueltig_bis", "mindestgruppe"]
    list_filter = ["status"]


@admin.register(Pruefungslauf)
class PruefungslaufAdmin(_NurLesen):
    list_display = ["gestartet_am", "von", "bis", "tage", "neu", "entfallen"]


@admin.register(Zeitkorrektur)
class ZeitkorrekturAdmin(_NurLesen):
    list_display = ["zeitpunkt", "objekt", "aktion", "benutzername", "grund"]
    list_filter = ["objekt", "aktion"]


@admin.register(Zugriff)
class ZugriffAdmin(_NurLesen):
    list_display = ["zeitpunkt", "benutzername", "bereich", "zweck", "mitarbeiter"]
    list_filter = ["bereich", "zweck"]


@admin.register(Loeschlauf)
class LoeschlaufAdmin(_NurLesen):
    list_display = ["zeitpunkt", "benutzername", "betriebsvereinbarung"]
