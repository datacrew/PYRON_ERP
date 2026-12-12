"""Dashboard-Widget Gefahrgut: veraltete/fehlende Sicherheitsdatenblätter und offene Beförderungspapiere."""
from apps.core.dashboard_widgets import _kachel, _url
from apps.core.widgets import widget


@widget(code="gefahrgut_sdb", titel="Gefahrgut / SDB", modul="gefahrgut", typ="kpi", groesse="mittel",
        icon="bi-exclamation-diamond", live=True, link="gefahrgut:index",
        beschreibung="Gefahrgutartikel mit veraltetem oder fehlendem Sicherheitsdatenblatt (ADR/REACH) und bald "
                     "zu prüfende SDB.")
def gefahrgut_sdb(k):
    from . import services

    stati = services.sdb_status()
    veraltet = sum(1 for s in stati if s.warnung)
    bald = sum(1 for s in stati if s.status == "BALD")
    return {"stand": None, "kacheln": [
        _kachel("SDB veraltet/fehlt", str(veraltet), "bi-file-earmark-x", "Gefahrgutartikel",
                "danger" if veraltet else "", _url("gefahrgut:sdb", query="status=WARNUNG")),
        _kachel("Bald zu prüfen", str(bald), "bi-hourglass-split", "innerhalb 30 Tagen",
                "warning" if bald else "", _url("gefahrgut:sdb", query="status=BALD")),
        _kachel("Gefahrgutartikel", str(len(stati)), "bi-exclamation-diamond", "aktiv", "",
                _url("gefahrgut:artikel")),
    ]}
