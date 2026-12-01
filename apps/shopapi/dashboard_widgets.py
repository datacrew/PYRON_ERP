"""Dashboard-Widget „Shop-Sync-Status": fehlgeschlagene Läufe, offene Klärfälle, wartende Versandmeldungen."""
from datetime import timedelta

from django.db.models import Count, Q
from django.utils import timezone

from apps.core.dashboard_widgets import _kachel, _url
from apps.core.widgets import widget


@widget(code="shop_sync_status", titel="Shop-Sync-Status", modul="shopapi", typ="kpi", groesse="mittel",
        icon="bi-shop", live=True, link="shopapi:index",
        beschreibung="Fehlgeschlagene Synchronisationen der letzten 24 Stunden, offene Klärfälle und "
                     "Versandmeldungen ohne Trackingnummer.")
def shop_sync_status(k):
    from .models import Klaerfall, SyncLauf, Verkaufskanal, Versandmeldung

    seit = timezone.now() - timedelta(hours=24)
    laeufe = SyncLauf.objects.filter(gestartet_am__gte=seit).exclude(art=SyncLauf.Art.TEST).aggregate(
        fehler=Count("pk", filter=Q(status=SyncLauf.Status.FEHLER)), gesamt=Count("pk"))
    n_kf = Klaerfall.objects.filter(status=Klaerfall.Status.OFFEN).count()
    n_vm = Versandmeldung.objects.filter(status__in=[Versandmeldung.Status.WARTET, Versandmeldung.Status.FEHLER]).count()
    n_kanaele = Verkaufskanal.objects.filter(aktiv=True).count()
    return {"stand": None, "kacheln": [
        _kachel("Fehlgeschlagen (24 h)", str(laeufe["fehler"]), "bi-x-octagon",
                f"von {laeufe['gesamt']} Läufen · {n_kanaele} aktive Kanäle", "danger" if laeufe["fehler"] else "",
                _url("shopapi:laeufe", query="status=FEHLER")),
        _kachel("Klärfälle", str(n_kf), "bi-question-diamond", "offen", "warning" if n_kf else "",
                _url("shopapi:klaerfaelle")),
        _kachel("Versand offen", str(n_vm), "bi-truck", "ohne Tracking bzw. mit Fehler", "warning" if n_vm else "",
                _url("shopapi:versandmeldungen")),
    ]}
