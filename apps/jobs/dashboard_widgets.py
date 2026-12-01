"""Dashboard-Widget der Hintergrundaufträge: fehlgeschlagene Aufträge, Warteschlange, Worker-Zustand."""
from datetime import timedelta

from django.db.models import Count, Q
from django.utils import timezone

from apps.core.dashboard_widgets import _kachel, _url
from apps.core.widgets import widget


@widget(code="jobs_fehler", titel="Hintergrundaufträge", modul="jobs", typ="kpi", groesse="mittel", icon="bi-cpu",
        live=True, link="jobs:liste",
        beschreibung="Fehlgeschlagene Aufträge der letzten 7 Tage, Warteschlange und Zustand des Workers.")
def jobs_fehler(k):
    from . import queue
    from .models import Job

    z = Job.objects.aggregate(
        fehler=Count("pk", filter=Q(status=Job.Status.FEHLER, beendet_am__gte=timezone.now() - timedelta(days=7))),
        wartend=Count("pk", filter=Q(status=Job.Status.WARTEND, geplant_fuer__lte=timezone.now())))
    w = queue.worker_status()
    return {"stand": None, "kacheln": [
        _kachel("Fehlgeschlagen (7 Tage)", str(z["fehler"]), "bi-x-octagon", "Aufträge",
                "danger" if z["fehler"] else "", _url("jobs:liste", query="status=FEHLER")),
        _kachel("Wartend", str(z["wartend"]), "bi-hourglass-split", "fällige Aufträge",
                "warning" if z["wartend"] and not w["ok"] else "", _url("jobs:liste", query="status=WARTEND")),
        _kachel("Worker", f"{w['aktiv']} aktiv" if w["ok"] else "keiner aktiv", "bi-heart-pulse",
                "" if w["ok"] else "Dienst erp-worker prüfen", "" if w["ok"] else "warning", _url("jobs:liste")),
    ]}
