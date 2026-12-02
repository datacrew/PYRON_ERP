from django.contrib import admin

from .models import (
    Bestellanforderung, Bestellung, BestellPosition, Bestellvorschlag, BestellvorschlagProtokoll, Lieferantenartikel,
    Lieferantenpreisstaffel, Prognose, Prognoseeinstellung, Prognoselauf,
)


class PositionInline(admin.TabularInline):
    model = BestellPosition
    extra = 0
    readonly_fields = ["geliefert_menge", "erledigt"]


@admin.register(Bestellung)
class BestellungAdmin(admin.ModelAdmin):
    list_display = ["nummer", "typ", "status", "lieferant", "datum", "liefertermin", "summe_netto"]
    list_filter = ["typ", "status"]
    search_fields = ["nummer", "lieferant__name"]
    readonly_fields = ["nummer", "status", "partner_daten", "summe_netto", "summe_steuer", "summe_brutto",
                       "freigegeben_von", "freigegeben_am", "storniert_am", "storno_grund"]
    inlines = [PositionInline]


@admin.register(Bestellanforderung)
class BestellanforderungAdmin(admin.ModelAdmin):
    list_display = ["nummer", "artikel", "menge", "bedarfstermin", "status"]
    list_filter = ["status"]


class StaffelInline(admin.TabularInline):
    model = Lieferantenpreisstaffel
    extra = 0


@admin.register(Lieferantenartikel)
class LieferantenartikelAdmin(admin.ModelAdmin):
    list_display = ["artikel", "lieferant", "lieferanten_artikelnummer", "einkaufspreis", "waehrung", "gueltig_ab",
                    "gueltig_bis", "hauptlieferant", "aktiv"]
    list_filter = ["hauptlieferant", "aktiv", "waehrung"]
    search_fields = ["artikel__artikelnummer", "artikel__bezeichnung", "lieferant__name", "lieferanten_artikelnummer"]
    raw_id_fields = ["artikel", "lieferant"]
    inlines = [StaffelInline]


# ---------------------------------------------------------------- Forecasting (Feature 12)

@admin.register(Prognoseeinstellung)
class PrognoseeinstellungAdmin(admin.ModelAdmin):
    list_display = ["artikel", "methode", "perioden", "alpha", "aktiv", "geaendert_am"]
    list_filter = ["methode", "aktiv"]
    search_fields = ["artikel__artikelnummer", "artikel__bezeichnung"]
    raw_id_fields = ["artikel"]


@admin.register(Prognoselauf)
class PrognoselaufAdmin(admin.ModelAdmin):
    list_display = ["gestartet_am", "quelle", "gestartet_von", "artikel_anzahl", "vorschlaege_anzahl", "dauer_sekunden"]
    readonly_fields = [f.name for f in Prognoselauf._meta.fields]


@admin.register(Prognose)
class PrognoseAdmin(admin.ModelAdmin):
    list_display = ["artikel", "methode", "mape", "monatsbedarf", "tagesbedarf", "berechnet_am"]
    search_fields = ["artikel__artikelnummer", "artikel__bezeichnung"]
    readonly_fields = [f.name for f in Prognose._meta.fields]


@admin.register(Bestellvorschlag)
class BestellvorschlagAdmin(admin.ModelAdmin):
    list_display = ["artikel", "lieferant", "menge", "einzelpreis", "liefertermin", "kritisch", "status"]
    list_filter = ["status", "kritisch"]
    search_fields = ["artikel__artikelnummer", "artikel__bezeichnung"]
    readonly_fields = [f.name for f in Bestellvorschlag._meta.fields]


@admin.register(BestellvorschlagProtokoll)
class BestellvorschlagProtokollAdmin(admin.ModelAdmin):
    list_display = ["zeitpunkt", "vorschlag", "aktion", "benutzer", "text"]
    readonly_fields = [f.name for f in BestellvorschlagProtokoll._meta.fields]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
