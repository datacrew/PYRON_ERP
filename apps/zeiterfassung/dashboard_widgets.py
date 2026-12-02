"""Dashboard-Widget „ArbZG-Befunde“: offene Warnungen/Verstöße und letzter Prüflauf – nur Anzahlen, ohne
Personenbezug (Modulrecht „zeiterfassung“, daher auch für den Betriebsrat geeignet). Live, nie gecacht."""
from apps.core.dashboard_widgets import _url
from apps.core.widgets import widget


@widget(code="arbzg_befunde", titel="ArbZG-Befunde", modul="zeiterfassung", typ="kpi", groesse="mittel",
        icon="bi-shield-check", live=True, link="zeiterfassung:index",
        template="zeiterfassung/widgets/arbzg_befunde.html",
        beschreibung="Offene Verstöße und Warnungen nach dem Arbeitszeitgesetz (Höchstarbeitszeit, Ruhezeit, Pausen, "
                     "Sonn-/Feiertage) und Stand der letzten Prüfung – nur Anzahlen, keine Namen.")
def arbzg_befunde(k):
    from . import services

    kz = services.kennzahlen()
    bv = services.aktive_bv()
    return {**kz, "bv": str(bv) if bv else "", "liste_url": _url("zeiterfassung:index")}
