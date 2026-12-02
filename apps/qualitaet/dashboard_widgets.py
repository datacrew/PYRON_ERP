"""Dashboard-Widget Lieferantenqualität (Feature 9): offene/überfällige Abweichungen, C-Lieferanten, Sperren."""
from apps.core.dashboard_widgets import _url
from apps.core.widgets import cached, widget

ANZEIGE_MAX = 5


@widget(code="lieferantenqualitaet", titel="Lieferantenqualität", modul="qualitaet", typ="liste", groesse="mittel",
        icon="bi-award", nachladen=True, abhaengig=("qualitaet", "wareneingang"), link="qualitaet:index",
        template="qualitaet/widgets/lieferantenqualitaet.html",
        beschreibung="Offene und überfällige Abweichungen (Lieferantenreklamationen), C-Lieferanten der letzten "
                     "12 Monate sowie gesperrte bzw. bedingt freigegebene Lieferanten.")
def lieferantenqualitaet(k):
    from django.db.models import Count, Q
    from django.utils import timezone

    from . import bewertung
    from .models import Abweichung, Lieferantenstatus

    def berechnen():
        heute = timezone.localdate()
        offen = Abweichung.objects.filter(status__in=Abweichung.OFFENE_STATI)
        z = offen.aggregate(n=Count("pk"), ueberfaellig=Count("pk", filter=Q(frist_antwort__lt=heute)),
                            kritisch=Count("pk", filter=Q(schwere=Abweichung.Schwere.KRITISCH)))
        zeilen = [{"pk": a.pk, "nummer": a.nummer, "titel": a.titel, "lieferant": a.lieferant.name,
                   "ueberfaellig": bool(a.frist_antwort and a.frist_antwort < heute),
                   "kritisch": a.schwere == Abweichung.Schwere.KRITISCH}
                  for a in offen.select_related("lieferant").order_by("frist_antwort", "-schwere", "pk")[:ANZEIGE_MAX]]
        stati = Lieferantenstatus.objects.aggregate(
            gesperrt=Count("pk", filter=Q(status=Lieferantenstatus.Status.GESPERRT)),
            bedingt=Count("pk", filter=Q(status=Lieferantenstatus.Status.BEDINGT)))
        c = sum(1 for s in bewertung.scorecard(*bewertung.standard_zeitraum(heute)) if s.klasse == "C")
        return {"anzahl": z["n"], "ueberfaellig": z["ueberfaellig"], "kritisch": z["kritisch"], "zeilen": zeilen,
                "c_lieferanten": c, **stati}

    wert, stand = cached(k, "lieferantenqualitaet", berechnen)
    basis = _url("qualitaet:abweichungen")
    for z in wert["zeilen"]:
        z["url"] = f"{basis}{z['pk']}/" if basis else ""
    return {**wert, "stand": stand, "alle_url": basis, "ueberfaellig_url": f"{basis}?ueberfaellig=1" if basis else "",
            "scorecard_url": _url("qualitaet:index"), "c_url": f"{_url('qualitaet:index')}?klasse=C"}
