from django.contrib import admin

from .models import Drucker, Druckauftrag, DruckProtokoll, Druckregel


@admin.register(Drucker)
class DruckerAdmin(admin.ModelAdmin):
    list_display = ("name", "warteschlange", "papierformat", "raw", "aktiv", "status")
    list_filter = ("aktiv", "raw", "status")


@admin.register(Druckregel)
class DruckregelAdmin(admin.ModelAdmin):
    list_display = ("belegart", "benutzer", "drucker", "kopien", "schacht")


@admin.register(Druckauftrag)
class DruckauftragAdmin(admin.ModelAdmin):
    list_display = ("pk", "titel", "belegart", "drucker", "status", "erstellt_von", "erstellt_am")
    list_filter = ("status", "belegart")
    readonly_fields = [f.name for f in Druckauftrag._meta.fields]

    def has_add_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(DruckProtokoll)
class DruckProtokollAdmin(admin.ModelAdmin):
    list_display = ("zeitpunkt", "aktion", "objekt", "benutzer")

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
