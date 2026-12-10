"""Dashboard-Widget „Intercompany": IC-Salden, offene Abstimmungen mit Differenz und Entwürfe. Live, nie gecacht."""
from apps.core.dashboard_widgets import _url
from apps.core.widgets import widget


@widget(code="intercompany_salden", titel="Intercompany", modul="intercompany", typ="kpi", groesse="mittel",
        icon="bi-buildings", live=True, link="intercompany:index",
        template="intercompany/widgets/salden.html",
        beschreibung="IC-Forderungen und -Verbindlichkeiten gegenüber verbundenen Gesellschaften, offene "
                     "Saldenabstimmungen mit Differenz und nicht gebuchte Verrechnungsentwürfe.")
def intercompany_salden(k):
    from . import services

    kz = services.kennzahlen()
    kz.pop("salden", None)
    return {**kz, "liste_url": _url("intercompany:index"), "abstimmungen_url": _url("intercompany:abstimmungen")}
