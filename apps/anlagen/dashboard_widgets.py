"""Dashboard-Widget Anlagen & Investitionen: Bestand, offener AfA-Lauf, Investitionsbudget des laufenden Jahres."""
from apps.core.dashboard_widgets import _url
from apps.core.widgets import cached, widget


@widget(code="anlagen", titel="Anlagen & Investitionen", modul="anlagen", typ="liste", groesse="mittel",
        icon="bi-building-gear", nachladen=True, abhaengig=("anlagen", "fibu"), link="anlagen:index",
        template="anlagen/widgets/anlagen.html",
        beschreibung="Aktive Anlagen mit Buchwert, offener AfA-Lauf des Vormonats, Investitionen zur Genehmigung "
                     "sowie Plan/Genehmigt/Ist des Investitionsbudgets im laufenden Jahr.")
def anlagen(k):
    from django.db.models import Count, Q, Sum
    from django.utils import timezone

    from .auswertung import kennzahlen
    from .models import NULL, Anlage, Investition
    from .services import faelliger_monat

    def berechnen():
        heute = timezone.localdate()
        kz = kennzahlen()
        f = faelliger_monat(heute)
        faellig = ""
        if f and Anlage.objects.filter(status=Anlage.Status.AKTIV).exists():
            faellig = f"{f[1]:02d}/{f[0]}"
        inv = Investition.objects.filter(jahr=heute.year).aggregate(
            plan=Sum("planbetrag", filter=~Q(status=Investition.Status.VERWORFEN)),
            genehmigt=Sum("planbetrag", filter=Q(status__in=Investition.BUDGET_STATI)))
        ist = Anlage.objects.filter(investition__jahr=heute.year).aggregate(s=Sum("anschaffungskosten"))["s"]
        genehmigung = Investition.objects.filter(status=Investition.Status.GEPLANT).aggregate(n=Count("pk"))["n"]
        return {"anzahl": kz["anzahl"], "buchwert": kz["buchwert"], "faellig": faellig, "jahr": heute.year,
                "plan": inv["plan"] or NULL, "genehmigt": inv["genehmigt"] or NULL, "ist": ist or NULL,
                "genehmigung": genehmigung}

    wert, stand = cached(k, "anlagen", berechnen)
    inv_url = _url("anlagen:investitionen")
    return {**wert, "stand": stand, "anlagen_url": _url("anlagen:index"), "afa_url": _url("anlagen:afa"),
            "investitionen_url": inv_url, "genehmigung_url": f"{inv_url}?status=GEPLANT" if inv_url else ""}
