"""Admin Paketversand: nur Ansicht. Sendungen, Packstücke, Ereignisse und Protokoll sind über Trigger geschützt;
Dienstleister und Zugangsdaten werden in der Oberfläche (mit Protokoll, ohne Klartext) gepflegt."""
from django.contrib import admin

from .models import Packstueck, Sendung, Trackingereignis, Versanddienstleister, Versandprotokoll


class NurLesen(admin.ModelAdmin):
    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Versanddienstleister)
class VersanddienstleisterAdmin(NurLesen):
    list_display = ("code", "name", "adapter", "sandbox", "etikett_format", "aktiv")
    exclude = ("passwort", "api_schluessel", "api_geheimnis")


class PackstueckInline(admin.TabularInline):
    model = Packstueck
    extra = 0
    can_delete = False
    readonly_fields = ("lfd_nr", "gewicht_kg", "laenge_cm", "breite_cm", "hoehe_cm", "inhalt", "paketnummer")

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(Sendung)
class SendungAdmin(NurLesen):
    list_display = ("nummer", "lieferung", "dienstleister", "sendungsnummer", "status", "erstellt_am")
    list_filter = ("status", "dienstleister")
    search_fields = ("nummer", "sendungsnummer", "referenz", "empfaenger_name")
    inlines = [PackstueckInline]


@admin.register(Trackingereignis)
class TrackingereignisAdmin(NurLesen):
    list_display = ("sendung", "zeitpunkt", "status", "text")


@admin.register(Versandprotokoll)
class VersandprotokollAdmin(NurLesen):
    list_display = ("zeitpunkt", "aktion", "sendung", "sendungsnummer", "benutzer", "text")
    list_filter = ("aktion",)
