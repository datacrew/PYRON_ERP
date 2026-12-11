"""Dashboard-Widget Retouren (P5 B1): offene Retouren nach Status, Rückgabequote der letzten 12 Monate."""
from apps.core.dashboard_widgets import _url
from apps.core.widgets import cached, widget

ANZEIGE_MAX = 5


@widget(code="retouren", titel="Retouren (RMA)", modul="rma", typ="liste", groesse="mittel",
        icon="bi-arrow-return-left", nachladen=True, abhaengig=("rma",), link="rma:index",
        template="rma/widgets/retouren.html",
        beschreibung="Offene Retouren je Status (zu genehmigen, Wareneingang erwartet, in Prüfung, zu erledigen) "
                     "sowie Rückgabequote, Gutschriften und Kosten der letzten 12 Monate.")
def retouren(k):
    from . import services
    from .models import Rueckgabe

    def berechnen():
        kz = services.kennzahlen(*services.standard_zeitraum())
        zeilen = [{"pk": r.pk, "nummer": r.nummer, "kunde": r.kunde.name, "status": r.get_status_display(),
                   "farbe": r.farbe}
                  for r in Rueckgabe.objects.filter(status__in=Rueckgabe.OFFENE_STATI).select_related(
                      "kunde").order_by("datum", "pk")[:ANZEIGE_MAX]]
        return {"offen": kz["offen"], "anzahl": sum(kz["offen"].values()), "quote": kz["quote"],
                "rueckgaben": kz["rueckgaben"], "gutschrift": kz["gutschrift"], "kosten": kz["kosten"],
                "zeilen": zeilen}

    wert, stand = cached(k, "retouren", berechnen)
    basis = _url("rma:index")
    for z in wert["zeilen"]:
        z["url"] = f"{basis}{z['pk']}/" if basis else ""
    stati = [(code, text, wert["offen"].get(code, 0), f"{basis}?status={code}" if basis else "")
             for code, text in Rueckgabe.Status.choices if code in Rueckgabe.OFFENE_STATI]
    return {**wert, "stand": stand, "alle_url": basis, "stati": stati, "auswertung_url": _url("rma:auswertung")}
