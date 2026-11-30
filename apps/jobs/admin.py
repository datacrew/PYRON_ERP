from django.contrib import admin

from .models import Job, Worker, Zeitplan


@admin.register(Job)
class JobAdmin(admin.ModelAdmin):
    list_display = ("id", "titel", "typ", "status", "versuche", "erstellt_von", "erstellt_am", "beendet_am")
    list_filter = ("status", "typ")
    search_fields = ("titel", "typ", "eindeutig")
    raw_id_fields = ("erstellt_von", "zeitplan", "erneut_von")


@admin.register(Zeitplan)
class ZeitplanAdmin(admin.ModelAdmin):
    list_display = ("name", "typ", "intervall_minuten", "aktiv", "naechster_lauf", "letzter_lauf")
    list_filter = ("aktiv",)


@admin.register(Worker)
class WorkerAdmin(admin.ModelAdmin):
    list_display = ("name", "rechner", "pid", "heartbeat_am", "verarbeitet", "beendet")
