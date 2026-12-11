from django.contrib import admin

from .models import Einfuhrkalkulation, Zollsatz


@admin.register(Zollsatz)
class ZollsatzAdmin(admin.ModelAdmin):
    """Nur lesend – Pflege ausschließlich über die Zollmaske (Regeln gegen Rückwirkung)."""
    list_display = ("warennummer", "ursprungsland", "drittlandszollsatz", "praeferenzzollsatz", "eust_satz",
                    "gueltig_ab", "gueltig_bis")
    search_fields = ("warennummer", "quelle")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Einfuhrkalkulation)
class EinfuhrkalkulationAdmin(ZollsatzAdmin):
    list_display = ("id", "bezeichnung", "stichtag", "zollwert", "zoll", "eust", "einstandswert", "erstellt_am")
    search_fields = ("bezeichnung",)
