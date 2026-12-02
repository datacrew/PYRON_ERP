"""Kennzahlen der Projektplanung: Budget vs. Ist (gesammelt für viele Projekte mit konstanter Query-Zahl),
Termin-/Fortschrittskennzahlen und Kostenaufstellung je Quelle.

Ist-Quellen (netto, ohne Umsatzsteuer):

* **Bestellungen** (zugeordnet): Ist = nicht stornierte Eingangsrechnungen zur Bestellung; Obligo = Bestellwert
  abzüglich dieser Rechnungen (nur bestellte/teilgelieferte/gelieferte Bestellungen, nie negativ).
* **Eingangsrechnungen** (direkt zugeordnet, ohne Bestellbezug zu einem Projekt): Rechnungsbetrag netto.
* **Fertigungsaufträge** (zugeordnet oder aus den Positionen des Kundenauftrags des Projekts): Material =
  Entnahmewerte → Kostenart Material; Lohn + Arbeitsplatzkosten der abgeschlossenen Stempelzeiten → Personal
  (gleiche Bewertung wie ``apps.produktion.services.ist_kosten``).
* **Projektbuchungen**: manuelle Kosten und Stunden (Stunden × Stundensatz), inkl. Stornos (negativ).
"""
from collections import defaultdict
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

from django.conf import settings
from django.db.models import Count, IntegerField, Min, OuterRef, Q, Subquery, Sum, Value
from django.db.models.expressions import RawSQL
from django.db.models.functions import Coalesce
from django.utils import timezone

from .models import KOSTENARTEN, NULL, Kostenart, Meilenstein, Projektbuchung, Projektzuordnung

ZWEI = Decimal("0.01")
OBLIGO_STATI = ("BESTELLT", "TEILGELIEFERT", "GELIEFERT")


def _g(wert):
    return Decimal(wert or 0).quantize(ZWEI, ROUND_HALF_UP)


@dataclass
class Kennzahl:
    budget: dict
    ist: dict = field(default_factory=lambda: {k: NULL for k in KOSTENARTEN})
    obligo: dict = field(default_factory=lambda: {k: NULL for k in KOSTENARTEN})
    stunden: Decimal = NULL
    auftragswert: Decimal | None = None

    @property
    def budget_summe(self):
        return sum(self.budget.values(), NULL)

    @property
    def ist_summe(self):
        return sum(self.ist.values(), NULL)

    @property
    def obligo_summe(self):
        return sum(self.obligo.values(), NULL)

    @property
    def prognose(self):
        """Ist + Obligo (bestellt, noch nicht berechnet)."""
        return self.ist_summe + self.obligo_summe

    @property
    def rest(self):
        return self.budget_summe - self.prognose

    @property
    def verbrauch(self):
        """Ist + Obligo in Prozent des Budgets (None ohne Budget)."""
        if self.budget_summe <= 0:
            return None
        return int((self.prognose * 100 / self.budget_summe).quantize(Decimal("1"), ROUND_HALF_UP))

    @property
    def ampel(self):
        """gruen / gelb / rot / leer (ohne Budget und ohne Kosten)."""
        if self.budget_summe <= 0:
            return "rot" if self.prognose > 0 else ""
        v = self.verbrauch
        if v >= 100:
            return "rot"
        return "gelb" if v >= settings.ERP_PROJEKTE_BUDGET_WARNUNG_PROZENT else "gruen"

    @property
    def deckungsbeitrag(self):
        return None if self.auftragswert is None else self.auftragswert - self.ist_summe

    def zeilen(self):
        """Je Kostenart: (Code, Bezeichnung, Budget, Ist, Obligo, Rest, Verbrauch %)."""
        aus = []
        for code, text in Kostenart.choices:
            b, i, o = self.budget[code], self.ist[code], self.obligo[code]
            v = int(((i + o) * 100 / b).quantize(Decimal("1"), ROUND_HALF_UP)) if b > 0 else None
            aus.append({"code": code, "text": text, "budget": b, "ist": i, "obligo": o, "rest": b - i - o,
                        "verbrauch": v})
        return aus

    def als_dict(self):
        return {"budget": str(self.budget_summe), "ist": str(self.ist_summe), "obligo": str(self.obligo_summe),
                "rest": str(self.rest), "verbrauch": self.verbrauch, "stunden": str(self.stunden),
                "auftragswert": None if self.auftragswert is None else str(self.auftragswert),
                "je_kostenart": {z["code"]: {"budget": str(z["budget"]), "ist": str(z["ist"]),
                                             "obligo": str(z["obligo"])} for z in self.zeilen()}}


def kennzahlen(projekte, details=False):
    """{projekt_pk: Kennzahl} für eine Liste von Projekten mit höchstens sechs Queries (unabhängig von der Anzahl).
    Mit ``details=True`` zusätzlich {projekt_pk: [Kostenzeilen je Quelle]} für die Detailansicht."""
    from apps.fibu.models import Eingangsrechnung
    from apps.produktion.models import Materialentnahme, Stempelung
    from apps.produktion.services import lohnsatz_ist
    from apps.vertrieb.models import AuftragPosition

    projekte = list(projekte)
    erg = {p.pk: Kennzahl(budget=p.budget_je_art()) for p in projekte}
    quellen = defaultdict(list)
    if not projekte:
        return (erg, quellen) if details else erg
    ids = list(erg)

    # 1) Kundenaufträge: Auftragswert und Fertigungsaufträge aus den Positionen
    auftrag_projekt = {p.auftrag_id: p.pk for p in projekte if p.auftrag_id}
    fa_projekt, fa_kostenart = {}, {}
    if auftrag_projekt:
        for pos in AuftragPosition.objects.filter(auftrag_id__in=list(auftrag_projekt)).exclude(
                auftrag__status="STORNIERT").only("auftrag_id", "menge", "einzelpreis", "rabatt_prozent",
                                                  "fertigungsauftrag_id"):
            k = erg[auftrag_projekt[pos.auftrag_id]]
            k.auftragswert = (k.auftragswert or NULL) + pos.betrag_netto
            if pos.fertigungsauftrag_id:
                fa_projekt[pos.fertigungsauftrag_id] = auftrag_projekt[pos.auftrag_id]
                fa_kostenart[pos.fertigungsauftrag_id] = None
        for p in projekte:
            if p.auftrag_id and erg[p.pk].auftragswert is None:
                erg[p.pk].auftragswert = NULL

    # 2) Zuordnungen (inkl. Prüfung, ob ein Fertigungsauftrag aus dem Kundenauftrag explizit anders zugeordnet ist)
    bestellungen = {}
    bedingung = Q(projekt_id__in=ids)
    if fa_projekt:
        bedingung |= Q(fertigungsauftrag_id__in=list(fa_projekt))
    for z in Projektzuordnung.objects.filter(bedingung).select_related(
            "bestellung__lieferant", "eingangsrechnung__lieferant", "fertigungsauftrag__artikel"):
        if z.fertigungsauftrag_id:
            if z.projekt_id in erg:
                fa_projekt[z.fertigungsauftrag_id] = z.projekt_id
                fa_kostenart[z.fertigungsauftrag_id] = z
            else:
                fa_projekt.pop(z.fertigungsauftrag_id, None)  # explizit einem anderen Projekt zugeordnet
            continue
        k = erg[z.projekt_id]
        if z.bestellung_id:
            bestellungen[z.bestellung_id] = z
        elif z.eingangsrechnung_id and z.eingangsrechnung.status != Eingangsrechnung.Status.STORNIERT:
            er = z.eingangsrechnung
            k.ist[z.kostenart] += er.summe_netto
            quellen[z.projekt_id].append({"art": "Eingangsrechnung", "zuordnung": z, "beleg": er,
                                          "text": f"{er.nummer} {er.lieferant.name}", "kostenart": z.kostenart,
                                          "ist": er.summe_netto, "obligo": NULL})

    # 3) Rechnungen zu zugeordneten Bestellungen → Ist; Rest des Bestellwerts → Obligo
    if bestellungen:
        berechnet = defaultdict(lambda: NULL)
        for b_id, summe in Eingangsrechnung.objects.filter(bestellung_id__in=list(bestellungen)).exclude(
                status=Eingangsrechnung.Status.STORNIERT).values("bestellung_id").annotate(
                s=Sum("summe_netto")).values_list("bestellung_id", "s"):
            berechnet[b_id] = summe or NULL
        for b_id, z in bestellungen.items():
            b, k = z.bestellung, erg[z.projekt_id]
            ist = berechnet[b_id]
            obligo = max(b.summe_netto - ist, NULL) if b.status in OBLIGO_STATI and b.typ == "BESTELLUNG" else NULL
            k.ist[z.kostenart] += ist
            k.obligo[z.kostenart] += obligo
            quellen[z.projekt_id].append({"art": "Bestellung", "zuordnung": z, "beleg": b,
                                          "text": f"{b.nummer} {b.lieferant.name}", "kostenart": z.kostenart,
                                          "ist": ist, "obligo": obligo})

    # 4) Fertigungsaufträge: Material (Entnahmen) und Zeiten (Stempelungen)
    if fa_projekt:
        fa_ids = list(fa_projekt)
        fa_kosten = defaultdict(lambda: {"material": NULL, "lohn": NULL, "platz": NULL, "stunden": NULL})
        for fa_id, wert in Materialentnahme.objects.filter(auftrag_id__in=fa_ids).values("auftrag_id").annotate(
                s=Sum("wert")).values_list("auftrag_id", "s"):
            fa_kosten[fa_id]["material"] = wert or NULL
        fa_info = {}
        for st in Stempelung.objects.filter(arbeitsgang__auftrag_id__in=fa_ids, ende__isnull=False).select_related(
                "mitarbeiter", "arbeitsgang__arbeitsplatz", "arbeitsgang__auftrag__artikel"):
            fa = st.arbeitsgang.auftrag
            fa_info[fa.pk] = fa
            stunden = st.dauer_min / 60
            c = fa_kosten[fa.pk]
            c["lohn"] += stunden * lohnsatz_ist(st)
            c["stunden"] += stunden
            if st.arbeitsgang.arbeitsplatz:
                c["platz"] += stunden * st.arbeitsgang.arbeitsplatz.stundensatz
        for fa_id, p_id in fa_projekt.items():
            c, k = fa_kosten[fa_id], erg[p_id]
            material, personal = _g(c["material"]), _g(c["lohn"]) + _g(c["platz"])
            k.ist[Kostenart.MATERIAL] += material
            k.ist[Kostenart.PERSONAL] += personal
            k.stunden += _g(c["stunden"])
            z = fa_kostenart.get(fa_id)
            fa = z.fertigungsauftrag if z else fa_info.get(fa_id)
            quellen[p_id].append({"art": "Fertigungsauftrag", "zuordnung": z, "beleg": fa, "fa_id": fa_id,
                                  "text": f"{fa.nummer} {fa.artikel.bezeichnung}" if fa else f"FA #{fa_id}",
                                  "kostenart": "MATERIAL/PERSONAL", "ist": material + personal, "obligo": NULL,
                                  "aus_auftrag": z is None, "stunden": _g(c["stunden"])})

    # 5) Manuelle Projektbuchungen
    for p_id, art, summe, stunden in Projektbuchung.objects.filter(projekt_id__in=ids).values(
            "projekt_id", "kostenart").annotate(s=Sum("betrag"), h=Sum("stunden")).values_list(
            "projekt_id", "kostenart", "s", "h"):
        erg[p_id].ist[art] += summe or NULL
        erg[p_id].stunden += stunden or NULL
    return (erg, quellen) if details else erg


# ---------------------------------------------------------------- Termine / Fortschritt

FORTSCHRITT_SQL = (
    "SELECT CASE WHEN SUM(ph.ende - ph.start + 1) > 0 THEN ROUND(SUM(ph.fortschritt * (ph.ende - ph.start + 1))"
    "::numeric / SUM(ph.ende - ph.start + 1)) END FROM projekte_projektphase ph "
    "WHERE ph.projekt_id = projekte_projekt.id")


def mit_terminen(qs):
    """Annotiert ``fortschritt_ist`` (Phasenfortschritt gewichtet nach Dauer), ``ms_offen``, ``ms_ueberfaellig``
    und ``ms_naechster`` – ohne zusätzliche Queries je Projekt."""
    heute = timezone.localdate()
    offen = Meilenstein.objects.filter(projekt=OuterRef("pk"), erreicht_am__isnull=True).values("projekt")
    return qs.annotate(
        fortschritt_ist=RawSQL(FORTSCHRITT_SQL, (), output_field=IntegerField()),
        ms_offen=Coalesce(Subquery(offen.annotate(n=Count("pk")).values("n"), output_field=IntegerField()),
                          Value(0)),
        ms_ueberfaellig=Coalesce(Subquery(offen.filter(termin__lt=heute).annotate(n=Count("pk")).values("n"),
                                          output_field=IntegerField()), Value(0)),
        ms_naechster=Subquery(offen.annotate(t=Min("termin")).values("t")))


def fortschritt(phasen):
    """Gewichteter Fortschritt (Dauer der Phasen) in Prozent oder None ohne Phasen."""
    summe = sum(p.tage for p in phasen)
    if not summe:
        return None
    return int((Decimal(sum(p.fortschritt * p.tage for p in phasen)) / summe).quantize(Decimal("1"), ROUND_HALF_UP))


def plan_fortschritt(projekt, stichtag=None):
    """Zeitlicher Soll-Fortschritt in Prozent (Anteil der verstrichenen Laufzeit)."""
    stichtag = stichtag or timezone.localdate()
    if stichtag < projekt.start:
        return 0
    if stichtag >= projekt.ende:
        return 100
    return round((stichtag - projekt.start).days * 100 / ((projekt.ende - projekt.start).days + 1))


def termin_ampel(projekt, fortschritt_ist, ueberfaellig, stichtag=None):
    """rot = Meilenstein überfällig oder Endtermin überschritten; gelb = Fortschritt > 15 Punkte hinter Plan."""
    stichtag = stichtag or timezone.localdate()
    if not projekt.ist_offen:
        return ""
    if ueberfaellig or (projekt.ende < stichtag and (fortschritt_ist or 0) < 100):
        return "rot"
    if projekt.status != "GEPLANT" and fortschritt_ist is not None and \
            plan_fortschritt(projekt, stichtag) - fortschritt_ist > 15:
        return "gelb"
    return "gruen"
