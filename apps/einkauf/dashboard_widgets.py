"""Dashboard-Widget Forecasting (Feature 12): offene und kritische Bestellvorschläge aus der Disposition."""
from apps.core.dashboard_widgets import _url
from apps.core.widgets import cached, widget

ANZEIGE_MAX = 6


@widget(code="bestellvorschlaege", titel="Bestellvorschläge", modul="einkauf", typ="liste", groesse="mittel",
        icon="bi-graph-up-arrow", nachladen=True, abhaengig=("einkauf", "lager"), link="einkauf:disposition",
        template="einkauf/widgets/bestellvorschlaege.html",
        beschreibung="Offene Bestellvorschläge aus dem Prognoselauf; kritische Artikel (Sicherheitsbestand "
                     "unterschritten) stehen oben und sind rot markiert.")
def bestellvorschlaege(k):
    from django.db.models import Count, Q

    from .models import Bestellvorschlag, Prognoselauf

    def berechnen():
        offen = Bestellvorschlag.objects.filter(status__in=Bestellvorschlag.BEARBEITBAR)
        z = offen.aggregate(n=Count("pk"), kritisch=Count("pk", filter=Q(kritisch=True)))
        zeilen = [{"pk": v.pk, "nummer": v.artikel.artikelnummer, "bezeichnung": v.artikel.bezeichnung,
                   "menge": str(v.menge), "einheit": v.artikel.einheit.code, "kritisch": v.kritisch,
                   "lieferant": v.lieferant.name if v.lieferant else "",
                   "termin": v.bedarfstermin.isoformat() if v.bedarfstermin else ""}
                  for v in offen.select_related("artikel", "artikel__einheit", "lieferant")[:ANZEIGE_MAX]]
        lauf = Prognoselauf.objects.first()
        return {"anzahl": z["n"], "kritisch": z["kritisch"], "zeilen": zeilen,
                "lauf": lauf.gestartet_am.isoformat() if lauf else ""}

    wert, stand = cached(k, "bestellvorschlaege", berechnen)
    basis = _url("einkauf:disposition")
    for z in wert["zeilen"]:
        z["url"] = f"{basis}{z['pk']}/" if basis else ""
    return {**wert, "stand": stand, "alle_url": basis, "kritisch_url": f"{basis}?kritisch=1" if basis else ""}
