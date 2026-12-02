"""Auswertungen: Anlagenspiegel (gebuchter Stand) und Investitionsbudget je Kostenstelle."""
from datetime import date

from django.db.models import Count, Q, Sum

from . import afa
from .models import NULL, Anlage, Investition, Methode

SPIEGEL_SPALTEN = ("ak_anfang", "zugang", "abgang", "ak_ende", "kum_anfang", "afa_jahr", "afa_abgang", "kum_ende",
                   "bw_anfang", "bw_ende")


def _gebuchte_afa_je_jahr(a):
    """Gebuchte AfA je Kalenderjahr (Plan-Raten bis ``afa_bis``, ohne übernommene Alt-AfA)."""
    werte = {}
    if a.afa_bis:
        grenze = afa.mi(a.afa_bis)
        for r in afa.plan(a):
            if r.index <= grenze:
                werte[r.jahr] = werte.get(r.jahr, NULL) + r.betrag
    return werte


def anlagenspiegel(jahr, klasse=None, kostenstelle=None):
    """Anlagenspiegel nach § 284 Abs. 3 HGB je Anlagenklasse (Anschaffungskosten, kumulierte AfA, Buchwerte).

    Grundlage ist die *gebuchte* AfA – noch nicht gelaufene Monate fehlen bewusst (Abgleich mit der Fibu)."""
    start, ende = date(jahr, 1, 1), date(jahr, 12, 31)
    qs = (Anlage.objects.filter(anschaffungsdatum__lte=ende)
          .exclude(status=Anlage.Status.ABGEGANGEN, abgangsdatum__lt=start).select_related("klasse"))
    if klasse:
        qs = qs.filter(klasse=klasse)
    if kostenstelle:
        qs = qs.filter(kostenstelle=kostenstelle)
    gruppen = {}
    for a in qs.order_by("klasse__code", "inventarnummer"):
        werte = _gebuchte_afa_je_jahr(a)
        zugang = a.anschaffungsdatum.year == jahr
        abgang = a.status == Anlage.Status.ABGEGANGEN and a.abgangsdatum and a.abgangsdatum.year == jahr
        # übernommene Alt-AfA gilt als Anfangsbestand (wurde im Altsystem gebucht)
        kum_anfang = sum((v for j, v in werte.items() if j < jahr), NULL)
        if a.uebernahme_bis and a.uebernahme_bis.year <= jahr:
            kum_anfang += afa.q(a.afa_uebernahme)
        afa_jahr = werte.get(jahr, NULL)
        ak = a.anschaffungskosten
        z = {"ak_anfang": NULL if zugang else ak, "zugang": ak if zugang else NULL, "abgang": ak if abgang else NULL,
             "kum_anfang": kum_anfang, "afa_jahr": afa_jahr}
        z["afa_abgang"] = (kum_anfang + afa_jahr) if abgang else NULL
        z["ak_ende"] = z["ak_anfang"] + z["zugang"] - z["abgang"]
        z["kum_ende"] = kum_anfang + afa_jahr - z["afa_abgang"]
        z["bw_anfang"] = z["ak_anfang"] - kum_anfang
        z["bw_ende"] = z["ak_ende"] - z["kum_ende"]
        g = gruppen.setdefault(a.klasse_id, {"klasse": a.klasse, "anzahl": 0, **{s: NULL for s in SPIEGEL_SPALTEN}})
        g["anzahl"] += 1
        for s in SPIEGEL_SPALTEN:
            g[s] += z[s]
    zeilen = list(gruppen.values())
    summe = {s: sum((g[s] for g in zeilen), NULL) for s in SPIEGEL_SPALTEN}
    summe["anzahl"] = sum(g["anzahl"] for g in zeilen)
    return zeilen, summe


def budget_je_kostenstelle(jahr):
    """Plan (ohne verworfene), genehmigt (genehmigt/bestellt/aktiviert) und Ist je Kostenstelle eines Planjahrs."""
    qs = Investition.objects.filter(jahr=jahr)
    zeilen = {z["kostenstelle"]: {"kostenstelle": z["kostenstelle"], "anzahl": z["n"], "plan": z["plan"] or NULL,
                                  "genehmigt": z["genehmigt"] or NULL, "ist": NULL}
              for z in qs.values("kostenstelle").annotate(
                  n=Count("pk", filter=~Q(status=Investition.Status.VERWORFEN)),
                  plan=Sum("planbetrag", filter=~Q(status=Investition.Status.VERWORFEN)),
                  genehmigt=Sum("planbetrag", filter=Q(status__in=Investition.BUDGET_STATI)))
              .order_by("kostenstelle")}
    for z in (Anlage.objects.filter(investition__jahr=jahr).values("investition__kostenstelle")
              .annotate(s=Sum("anschaffungskosten"))):
        ks = z["investition__kostenstelle"]
        zeilen.setdefault(ks, {"kostenstelle": ks, "anzahl": 0, "plan": NULL, "genehmigt": NULL, "ist": NULL})
        zeilen[ks]["ist"] = z["s"] or NULL
    for z in zeilen.values():
        z["rest"] = z["genehmigt"] - z["ist"]
        z["ueberschritten"] = z["ist"] > z["genehmigt"] and z["ist"] > 0
    return list(zeilen.values())


def plan_afa(jahr, jahre=5):
    """Plan-AfA der noch nicht aktivierten Investitionen (geplant/genehmigt/bestellt) für ``jahre`` ab ``jahr``."""
    from .services import investition_afa_vorschau

    summen = {j: NULL for j in range(jahr, jahr + jahre)}
    for inv in Investition.objects.filter(status__in=Investition.OFFENE_STATI, klasse__isnull=False,
                                          jahr__lte=jahr + jahre - 1).select_related("klasse"):
        for j, betrag in investition_afa_vorschau(inv).items():
            if j in summen:
                summen[j] += betrag
    return [{"jahr": j, "betrag": b} for j, b in summen.items()]


def kennzahlen():
    """Kopfzahlen der Anlagenliste (aktive Anlagen)."""
    z = Anlage.objects.filter(status=Anlage.Status.AKTIV).aggregate(
        n=Count("pk"), ak=Sum("anschaffungskosten"), kum=Sum("afa_kumuliert"),
        gwg=Count("pk", filter=Q(methode=Methode.GWG)))
    ak, kum = z["ak"] or NULL, z["kum"] or NULL
    return {"anzahl": z["n"], "ak": ak, "kum": kum, "buchwert": ak - kum, "gwg": z["gwg"]}
