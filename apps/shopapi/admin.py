from django.contrib import admin

from .models import Klaerfall, KanalArtikel, KanalBestellung, SyncLauf, Verkaufskanal, Versandmeldung


@admin.register(Verkaufskanal)
class VerkaufskanalAdmin(admin.ModelAdmin):
    list_display = ("name", "typ", "aktiv", "letzter_bestellabruf", "letzter_bestandsabgleich")
    list_filter = ("typ", "aktiv")
    exclude = ("zugangstoken", "client_secret", "webhook_geheimnis")  # Geheimnisse nur über die ERP-Oberfläche


@admin.register(KanalArtikel)
class KanalArtikelAdmin(admin.ModelAdmin):
    list_display = ("kanal", "sku", "artikel", "aktiv", "letzter_bestand")
    list_filter = ("kanal",)
    search_fields = ("sku", "artikel__artikelnummer")


@admin.register(KanalBestellung)
class KanalBestellungAdmin(admin.ModelAdmin):
    list_display = ("kanal", "externe_nummer", "status", "auftrag", "importiert_am")
    list_filter = ("kanal", "status")
    search_fields = ("externe_id", "externe_nummer")


admin.site.register([Versandmeldung, SyncLauf, Klaerfall])
