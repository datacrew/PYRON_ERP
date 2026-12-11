from django.contrib import admin

from .models import (ArtikelLager, Bestand, Charge, ChargenProtokoll, Inventur, InventurPosition, InventurProtokoll,
                     Lagerbewegung, Lagerort, Lagerplatz)


class LagerplatzInline(admin.TabularInline):
    model = Lagerplatz
    extra = 0


@admin.register(Lagerort)
class LagerortAdmin(admin.ModelAdmin):
    list_display = ["code", "bezeichnung", "ist_wareneingang", "aktiv"]
    inlines = [LagerplatzInline]


@admin.register(Charge)
class ChargeAdmin(admin.ModelAdmin):
    list_display = ["chargennummer", "art", "artikel", "lieferant", "lieferantencharge", "mhd", "gesperrt"]
    list_filter = ["art", "gesperrt"]
    search_fields = ["chargennummer", "lieferantencharge", "artikel__artikelnummer"]
    # Sperren/Entsperren nur über die Chargen-Detailseite bzw. API (mit Protokoll)
    readonly_fields = ["gesperrt", "sperrgrund", "gesperrt_am", "gesperrt_von"]


@admin.register(ArtikelLager)
class ArtikelLagerAdmin(admin.ModelAdmin):
    list_display = ["artikel", "meldebestand", "mindestbestand", "bestand_gesamt", "durchschnittspreis", "qs_pflicht"]
    readonly_fields = ["bestand_gesamt", "durchschnittspreis"]


class NurLesenAdmin(admin.ModelAdmin):
    """Bestände und Journal werden nur über die Buchungslogik verändert."""

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Bestand)
class BestandAdmin(NurLesenAdmin):
    list_display = ["artikel", "lagerort", "lagerplatz", "charge", "bestandsart", "menge"]
    list_filter = ["lagerort", "bestandsart"]


@admin.register(Lagerbewegung)
class LagerbewegungAdmin(NurLesenAdmin):
    list_display = ["pk", "buchungsdatum", "art", "artikel", "charge", "menge", "wert", "beleg_nummer", "benutzer"]
    list_filter = ["art"]
    search_fields = ["artikel__artikelnummer", "beleg_nummer", "charge__chargennummer"]


class InventurPositionInline(admin.TabularInline):
    """Zählungen nur über die Inventur-Oberfläche/API (Protokoll, Zweitzählung, Freigabe)."""
    model = InventurPosition
    extra = 0
    fields = ["lagerplatz", "artikel", "charge", "bestandsart", "sollmenge", "zaehlung1", "zaehlung2", "istmenge",
              "differenz", "wert_differenz"]
    readonly_fields = fields

    def has_add_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Inventur)
class InventurAdmin(NurLesenAdmin):
    list_display = ["nummer", "art", "lagerort", "zone", "stichtag", "verfahren", "status"]
    list_filter = ["status", "art", "verfahren", "lagerort"]
    search_fields = ["nummer", "bezeichnung"]
    inlines = [InventurPositionInline]


@admin.register(InventurProtokoll)
class InventurProtokollAdmin(NurLesenAdmin):
    list_display = ["zeitpunkt", "inventur", "aktion", "position", "zaehlung", "menge", "benutzer"]
    list_filter = ["aktion"]
    search_fields = ["inventur__nummer", "text"]


@admin.register(ChargenProtokoll)
class ChargenProtokollAdmin(NurLesenAdmin):
    list_display = ["zeitpunkt", "charge", "aktion", "grund", "benutzer"]
    list_filter = ["aktion"]
    search_fields = ["charge__chargennummer", "grund"]
