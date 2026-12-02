"""Admin: Definitionen und Vertretungen pflegbar, Vorgänge und Protokoll nur lesend (Ablauf nur über Services)."""
from django.contrib import admin

from .models import (Definitionsschritt, Instanzschritt, Vertretung, Workflowdefinition, Workflowinstanz,
                     Workflowprotokoll)


class _NurLesen(admin.ModelAdmin):
    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


class DefinitionsschrittInline(admin.TabularInline):
    model = Definitionsschritt
    extra = 1
    fields = ["reihenfolge", "name", "art", "benutzer", "gruppe", "betrag_ab", "frist_stunden",
              "eskalation_benutzer", "eskalation_gruppe"]


@admin.register(Workflowdefinition)
class WorkflowdefinitionAdmin(admin.ModelAdmin):
    list_display = ["name", "prozess", "betrag_ab", "kostenstelle", "aktiv", "selbstfreigabe_verboten",
                    "automatisch_ausfuehren"]
    list_filter = ["prozess", "aktiv"]
    search_fields = ["name", "beschreibung"]
    inlines = [DefinitionsschrittInline]
    readonly_fields = ["erstellt_von", "erstellt_am", "geaendert_am"]

    def has_delete_permission(self, request, obj=None):
        # Benutzte Definitionen bleiben erhalten (Vorgänge verweisen per PROTECT) – stattdessen deaktivieren.
        return super().has_delete_permission(request, obj) and not (obj and obj.instanzen.exists())


@admin.register(Vertretung)
class VertretungAdmin(admin.ModelAdmin):
    list_display = ["benutzer", "vertreter", "von", "bis", "grund", "aktiv"]
    list_filter = ["aktiv"]
    autocomplete_fields = []


class InstanzschrittInline(admin.TabularInline):
    model = Instanzschritt
    extra = 0
    can_delete = False
    fields = ["reihenfolge", "name", "art", "status", "faellig_am", "eskaliert_am", "erledigt_von",
              "vertretung_fuer", "erledigt_am", "kommentar"]
    readonly_fields = fields

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(Workflowinstanz)
class WorkflowinstanzAdmin(_NurLesen):
    list_display = ["nummer", "prozess", "objekt_text", "betrag", "status", "gestartet_von", "gestartet_am"]
    list_filter = ["status", "prozess"]
    search_fields = ["nummer", "objekt_text"]
    inlines = [InstanzschrittInline]


@admin.register(Workflowprotokoll)
class WorkflowprotokollAdmin(_NurLesen):
    list_display = ["zeitpunkt", "instanz", "aktion", "benutzer", "text"]
    list_filter = ["aktion"]
    search_fields = ["instanz__nummer", "text"]
