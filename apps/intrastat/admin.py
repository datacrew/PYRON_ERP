"""Admin nur lesend – Pflege ausschließlich über die Oberfläche (Statuslogik, GoBD)."""
from django.contrib import admin

from .models import IntrastatEinstellung, Intrastatmeldung, Intrastatposition, Intrastatquelle


class _NurLesen(admin.ModelAdmin):
    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Intrastatmeldung)
class MeldungAdmin(_NurLesen):
    list_display = ("nummer", "richtung", "jahr", "monat", "art", "status", "anzahl_positionen",
                    "summe_rechnungsbetrag", "abgeschlossen_am")
    list_filter = ("richtung", "status", "art", "jahr")
    search_fields = ("nummer",)


@admin.register(Intrastatposition)
class PositionAdmin(_NurLesen):
    list_display = ("meldung", "nr", "warennummer", "partnerland", "ursprungsland", "masse_kg", "rechnungsbetrag")
    list_select_related = ("meldung",)


@admin.register(Intrastatquelle)
class QuelleAdmin(_NurLesen):
    list_display = ("meldung", "beleg", "datum", "artikel", "menge", "betrag")
    list_select_related = ("meldung", "artikel")


@admin.register(IntrastatEinstellung)
class EinstellungAdmin(_NurLesen):
    list_display = ("__str__", "region", "testmeldung", "geaendert_am")
