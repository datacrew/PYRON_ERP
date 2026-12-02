"""Dashboard-Widget Projekte: offene Projekte mit Budget- und Terminampel, überfällige Meilensteine."""
from apps.core.dashboard_widgets import _url
from apps.core.widgets import cached, widget

RANG = {"rot": 0, "gelb": 1, "gruen": 2, "": 3}


@widget(code="projekte", titel="Projekte", modul="projekte", typ="liste", groesse="mittel", icon="bi-kanban",
        nachladen=True, abhaengig=("projekte", "einkauf", "fibu", "produktion"), link="projekte:index",
        template="projekte/widgets/projekte.html",
        beschreibung="Offene Projekte mit Budgetverbrauch (Ist + Obligo) und Terminampel, kritische Projekte "
                     "zuerst, sowie die Zahl überfälliger Meilensteine.")
def projekte(k):
    from django.utils import timezone

    from . import auswertung
    from .models import Projekt

    def berechnen():
        heute = timezone.localdate()
        offen = list(auswertung.mit_terminen(Projekt.objects.filter(status__in=Projekt.OFFENE_STATI)))
        kz = auswertung.kennzahlen(offen)
        zeilen = []
        for p in offen:
            termin = auswertung.termin_ampel(p, p.fortschritt_ist, p.ms_ueberfaellig, heute)
            zeilen.append({"pk": p.pk, "nummer": p.nummer, "titel": p.titel, "verbrauch": kz[p.pk].verbrauch,
                           "budget": kz[p.pk].ampel, "termin": termin, "naechster": p.ms_naechster})
        zeilen.sort(key=lambda z: (min(RANG[z["budget"]], RANG[z["termin"]]), -(z["verbrauch"] or 0), z["nummer"]))
        return {"anzahl": len(zeilen), "aktiv": sum(1 for p in offen if p.status == Projekt.Status.AKTIV),
                "kritisch": sum(1 for z in zeilen if "rot" in (z["budget"], z["termin"])),
                "ueberfaellig": sum(p.ms_ueberfaellig for p in offen), "zeilen": zeilen[:5]}

    wert, stand = cached(k, "projekte", berechnen)
    zeilen = [{**z, "url": _url("projekte:projekt", z["pk"])} for z in wert["zeilen"]]
    return {**wert, "zeilen": zeilen, "stand": stand, "liste_url": _url("projekte:index"),
            "gantt_url": _url("projekte:gantt")}
