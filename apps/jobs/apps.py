"""Hintergrundaufträge (Feature 18): schlanke Job-Queue auf PostgreSQL-Basis ohne Redis/Celery.

Jobs werden in der Tabelle ``jobs_job`` eingereiht und vom Worker (``manage.py erp_worker``) mit
``SELECT … FOR UPDATE SKIP LOCKED`` abgeholt – mehrere Worker können parallel laufen, ohne dass ein Job doppelt
ausgeführt wird. Wiederkehrende Abläufe (Mailabruf, Versand-Wiederholungen, DMS-Eingang, Aufräumen) stehen als
Zeitpläne in der Datenbank.

Rechte (Modul „jobs“):
* lesen = Übersicht und Details aller Hintergrundaufträge
* aendern = Aufträge abbrechen und erneut ausführen
* freigeben = Zeitpläne pflegen und sofort starten, Ergebnisdateien anderer Benutzer herunterladen
* anlegen, loeschen = derzeit ohne eigene Funktion
Die eigenen Aufträge („Meine Aufträge“) sieht jeder angemeldete Benutzer ohne Modulrecht.
"""
from django.apps import AppConfig


class JobsConfig(AppConfig):
    name = "apps.jobs"
    label = "jobs"
    verbose_name = "Hintergrundaufträge"
    default_auto_field = "django.db.models.BigAutoField"
    erp_modul = {
        "code": "jobs",
        "name": "Hintergrundaufträge",
        "beschreibung": "Job-Queue: Status aller Hintergrundaufträge, Zeitpläne für Mailabruf, DMS und Aufräumen",
        "icon": "bi-cpu",
        "reihenfolge": 95,
        "url_name": "jobs:liste",
        "geplant": [],
    }
