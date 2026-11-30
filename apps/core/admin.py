from django.contrib import admin
from django.contrib.auth.admin import GroupAdmin
from django.contrib.auth.models import Group

from .models import AuditLog, GruppenProfil, Mandant, Modul, Nummernkreis


class GruppenProfilInline(admin.StackedInline):
    model = GruppenProfil
    can_delete = False
    readonly_fields = ["bekannte_module"]


# Gruppen = Berechtigungsprofile; die Modulrechte sind Permissions „core | Modul | <Modul>: <Aktion>“.
# Komfortabler ist die ERP-Oberfläche unter Verwaltung → Gruppen & Rechte.
admin.site.unregister(Group)


@admin.register(Group)
class ErpGroupAdmin(GroupAdmin):
    inlines = [GruppenProfilInline]


@admin.register(Modul)
class ModulAdmin(admin.ModelAdmin):
    list_display = ["name", "code", "aktiv", "pflicht", "reihenfolge"]
    list_editable = ["aktiv"]
    readonly_fields = ["code", "pflicht", "geplant"]


@admin.register(Nummernkreis)
class NummernkreisAdmin(admin.ModelAdmin):
    list_display = ["code", "bezeichnung", "praefix", "jahresbezogen", "naechste_nummer", "aktuelles_jahr"]
    readonly_fields = ["naechste_nummer", "aktuelles_jahr"]


admin.site.register(Mandant)


@admin.register(AuditLog)
class AuditLogAdmin(admin.ModelAdmin):
    list_display = ["zeitpunkt", "benutzername", "aktion", "app_label", "modell", "objekt_text"]
    list_filter = ["aktion", "app_label"]
    search_fields = ["objekt_text", "benutzername"]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
