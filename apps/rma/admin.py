"""Pflege des Gründe-Katalogs im Admin; Retouren selbst nur lesend (Ablauf ausschließlich über die Services)."""
from django.contrib import admin

from .models import Rueckgabe, Rueckgabegrund


@admin.register(Rueckgabegrund)
class RueckgabegrundAdmin(admin.ModelAdmin):
    list_display = ("code", "bezeichnung", "lieferantenbezug", "aktiv", "reihenfolge")
    list_editable = ("aktiv", "reihenfolge")


@admin.register(Rueckgabe)
class RueckgabeAdmin(admin.ModelAdmin):
    list_display = ("nummer", "datum", "kunde", "status", "erledigungsart")
    list_filter = ("status", "erledigungsart")
    search_fields = ("nummer", "kunde__name", "kunde_referenz")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
