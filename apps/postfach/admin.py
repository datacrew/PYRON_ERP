from django.contrib import admin

from .models import Postfach


@admin.register(Postfach)
class PostfachAdmin(admin.ModelAdmin):
    """Geheimnisse sind im Admin ausgeblendet – Pflege über die ERP-Oberfläche (Formular ohne Rückanzeige)."""

    list_display = ("name", "anbindung", "absender_adresse", "fuer_versand", "fuer_empfang", "standard", "aktiv")
    exclude = ("passwort", "imap_passwort", "client_secret")
    readonly_fields = ("letzter_test_am", "letzter_test_ok", "letzter_test_meldung", "letzter_abruf_am")
