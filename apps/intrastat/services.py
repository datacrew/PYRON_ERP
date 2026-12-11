"""Fachlogik Intrastat (P5 C2): Erfassung, Aggregation, Schwellenprüfung, Plausibilität, Export, Abschluss.

Datenquellen
* Eingang: Wareneingangspositionen des Bezugsmonats (Eingangsdatum), Lieferant mit Sitz in einem anderen
  EU-Mitgliedstaat (Hauptadresse, sonst Rechnungs-/Lieferadresse). Wert = Menge × Bestellpreis netto, Eigenmasse =
  Menge × Nettogewicht (ersatzweise Bruttogewicht mit Warnung). An den Lieferanten zurückgesandte Positionen zählen
  nicht. Lieferbedingung aus der Bestellung (nur Information, wird von Destatis nicht mehr erhoben).
* Versendung: Lieferscheinpositionen mit gebuchtem Warenausgang (gebucht, verladen, zugestellt), Lieferdatum im
  Bezugsmonat, Lieferland EU ≠ DE. Wert = anteiliger Nettobetrag der Auftragsposition (nach Positionsrabatt),
  USt-IdNr. des Kunden aus dem Auftragspartner. Bundesland 99 bei Waren ausländischen Ursprungs.
* Retouren, Gutschriften und Lohnveredelung werden nicht automatisch erfasst (bei Bedarf Position korrigieren).

Exportformate: INSTAT/XML 6.2 (Destatis, ein Envelope mit genau einer Declaration) und Semikolon-CSV für eine
einmalig in IDEV anzulegende Importdefinition. Werte werden auf volle kg bzw. € kaufmännisch gerundet.
"""
import csv
import io
import xml.etree.ElementTree as ET
from collections import OrderedDict
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

from django.db import transaction
from django.db.models import Case, DecimalField, ExpressionWrapper, F, IntegerField, OuterRef, Subquery, Sum, Value, When
from django.db.models.functions import Coalesce, ExtractMonth, ExtractYear
from django.utils import timezone

from apps.core.models import Mandant
from apps.core.nummernkreise import naechste_nummer
from apps.stammdaten.models import Adresse, zolltarifnummer_normalisieren
from apps.vertrieb.models import LieferPosition
from apps.wareneingang.models import WEPosition

from .models import (PARTNERLAENDER, UST_PRAEFIX, IntrastatEinstellung, IntrastatFehler, Intrastatmeldung,
                     Intrastatposition, Intrastatquelle, sha256)

EINGANG, VERSENDUNG = Intrastatmeldung.Richtung.EINGANG, Intrastatmeldung.Richtung.VERSENDUNG
VERSAND_STATUS = ("GEBUCHT", "VERLADEN", "ZUGESTELLT")
ZWEI, DREI = Decimal("0.01"), Decimal("0.001")
SOFTWARE = "PYRON ERP"
FEHLER, WARNUNG = "FEHLER", "WARNUNG"
CSV_SPALTEN = ["Verkehrsrichtung", "Bezugsmonat", "Warennummer", "Warenbezeichnung", "Partnerland", "Ursprungsland",
               "Art des Geschäfts", "Verkehrszweig", "Bundesland", "Eigenmasse kg", "Besondere Maßeinheit",
               "Menge besondere Maßeinheit", "Rechnungsbetrag EUR", "Statistischer Wert EUR", "USt-IdNr. Partner"]
MONATSNAMEN = ["Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September", "Oktober",
               "November", "Dezember"]


def heute():
    return timezone.localdate()


def monat_vorbei(jahr, monat, stichtag=None):
    t = stichtag or heute()
    return (jahr, monat) < (t.year, t.month)


def abgabefrist(jahr, monat):
    """10. Arbeitstag (Mo–Fr) nach Ablauf des Bezugsmonats; Feiertage bleiben unberücksichtigt."""
    tag = date(jahr + (monat == 12), monat % 12 + 1, 1) - timedelta(days=1)
    n = 0
    while n < 10:
        tag += timedelta(days=1)
        if tag.weekday() < 5:
            n += 1
    return tag


def kn8(nummer):
    return zolltarifnummer_normalisieren(nummer)[:8]


def ust_id_normal(wert):
    return (wert or "").replace(" ", "").upper()


def partner_land(partner):
    """Sitzland des Partners: Haupt-, sonst Rechnungs-, sonst Lieferadresse (nutzt vorab geladene Adressen)."""
    adressen = list(partner.adressen.all())
    for typ in ("HAUPT", "RECHNUNG", "LIEFER"):
        for a in adressen:
            if a.typ == typ:
                return (a.land or "").upper()
    return ""


def _land_subquery(pfad):
    rang = Case(When(typ="HAUPT", then=0), When(typ="RECHNUNG", then=1), default=2, output_field=IntegerField())
    return Subquery(Adresse.objects.filter(partner=OuterRef(pfad)).annotate(_rang=rang)
                    .order_by("_rang", "pk").values("land")[:1])


def _eingang_qs():
    return (WEPosition.objects.filter(zuruckgesendet=False)
            .annotate(partnerland=_land_subquery("wareneingang__lieferant"))
            .filter(partnerland__in=PARTNERLAENDER))


def _versendung_qs():
    return LieferPosition.objects.filter(lieferung__status__in=VERSAND_STATUS, lieferung__land__in=PARTNERLAENDER)


_BETRAG = DecimalField(max_digits=24, decimal_places=6)
WERT_EINGANG = ExpressionWrapper(F("menge") * F("bestellpreis"), output_field=_BETRAG)
WERT_VERSENDUNG = ExpressionWrapper(
    F("menge") * Coalesce(F("auftrag_position__einzelpreis"), Value(Decimal(0)))
    * (Value(Decimal(100)) - Coalesce(F("auftrag_position__rabatt_prozent"), Value(Decimal(0)))) / Value(Decimal(100)),
    output_field=_BETRAG)


def _masse(artikel, menge):
    if artikel.nettogewicht_kg:
        return (menge * artikel.nettogewicht_kg).quantize(DREI, ROUND_HALF_UP), ""
    if artikel.gewicht_kg:
        return ((menge * artikel.gewicht_kg).quantize(DREI, ROUND_HALF_UP),
                "Eigenmasse aus Bruttogewicht (Nettogewicht am Artikel fehlt)")
    return Decimal(0), "Kein Gewicht am Artikel hinterlegt"


# ================================================================== Erfassung und Aggregation

def vorgaenge(richtung, jahr, monat, einst=None):
    """Einzelvorgänge des Bezugsmonats als Dicts (Basis der Positionen)."""
    einst = einst or IntrastatEinstellung.laden()
    ergebnis = []
    if richtung == EINGANG:
        qs = (_eingang_qs().filter(wareneingang__datum__year=jahr, wareneingang__datum__month=monat)
              .select_related("wareneingang__lieferant", "wareneingang__bestellung", "artikel")
              .order_by("wareneingang__datum", "pk"))
        for p in qs:
            we = p.wareneingang
            masse, hinweis = _masse(p.artikel, p.menge)
            ergebnis.append({
                "we_position": p, "liefer_position": None, "datum": we.datum, "beleg": we.nummer,
                "partner": we.lieferant, "artikel": p.artikel, "menge": p.menge, "masse_kg": masse,
                "betrag": (p.menge * p.bestellpreis).quantize(ZWEI, ROUND_HALF_UP), "hinweis": hinweis,
                "partnerland": (p.partnerland or "").upper(), "ursprungsland": (p.artikel.ursprungsland or "").upper(),
                "partner_ust_id": "", "region": einst.region,
                "lieferbedingung": (we.bestellung.lieferbedingung or "")[:100]})
    else:
        qs = (_versendung_qs().filter(lieferung__lieferdatum__year=jahr, lieferung__lieferdatum__month=monat)
              .select_related("lieferung__auftrag__partner", "lieferung__beleg", "auftrag_position__artikel")
              .order_by("lieferung__lieferdatum", "pk"))
        for p in qs:
            ap, lief = p.auftrag_position, p.lieferung
            faktor = (Decimal(100) - (ap.rabatt_prozent or 0)) / 100
            masse, hinweis = _masse(ap.artikel, p.menge)
            ursprung = (ap.artikel.ursprungsland or "").upper()
            ergebnis.append({
                "we_position": None, "liefer_position": p, "datum": lief.lieferdatum, "beleg": str(lief.nummer),
                "partner": lief.auftrag.partner, "artikel": ap.artikel, "menge": p.menge, "masse_kg": masse,
                "betrag": (p.menge * (ap.einzelpreis or 0) * faktor).quantize(ZWEI, ROUND_HALF_UP),
                "hinweis": hinweis, "partnerland": lief.land.upper(), "ursprungsland": ursprung,
                "partner_ust_id": ust_id_normal(lief.auftrag.partner.ust_id),
                "region": einst.region if ursprung in ("", "DE") else "99", "lieferbedingung": ""})
    return ergebnis


def aggregieren(liste, einst=None):
    """Fasst Vorgänge mit identischen Merkmalen zusammen → sortierte Liste von Gruppen-Dicts."""
    einst = einst or IntrastatEinstellung.laden()
    gruppen = OrderedDict()
    for v in liste:
        schluessel = (kn8(v["artikel"].zolltarifnummer), v["partnerland"], v["ursprungsland"],
                      einst.art_des_geschaefts, einst.verkehrszweig, v["region"], v["partner_ust_id"])
        g = gruppen.setdefault(schluessel, {
            "warennummer": schluessel[0], "partnerland": schluessel[1], "ursprungsland": schluessel[2],
            "art_des_geschaefts": schluessel[3], "verkehrszweig": schluessel[4], "region": schluessel[5],
            "partner_ust_id": schluessel[6], "warenbezeichnung": v["artikel"].bezeichnung[:105],
            "lieferbedingung": v["lieferbedingung"], "masse_kg": Decimal(0), "rechnungsbetrag": Decimal(0),
            "vorgaenge": []})
        g["masse_kg"] += v["masse_kg"]
        g["rechnungsbetrag"] += v["betrag"]
        g["vorgaenge"].append(v)
    return [gruppen[k] for k in sorted(gruppen)]


def _summen(m):
    werte = m.positionen.aggregate(masse=Sum("masse_kg"), betrag=Sum("rechnungsbetrag"))
    m.anzahl_positionen = m.positionen.count()
    m.summe_masse_kg = werte["masse"] or 0
    m.summe_rechnungsbetrag = werte["betrag"] or 0


def _erfassen(m):
    """Positionen und Vorgänge des Entwurfs aus den Quelldaten neu aufbauen (manuelle Korrekturen gehen verloren)."""
    einst = IntrastatEinstellung.laden()
    m.quellen.all().delete()
    m.positionen.all().delete()
    gruppen = aggregieren(vorgaenge(m.richtung, m.jahr, m.monat, einst), einst)
    positionen = Intrastatposition.objects.bulk_create([
        Intrastatposition(meldung=m, nr=nr, anzahl_quellen=len(g["vorgaenge"]),
                          **{k: v for k, v in g.items() if k != "vorgaenge"})
        for nr, g in enumerate(gruppen, 1)])
    Intrastatquelle.objects.bulk_create([
        Intrastatquelle(meldung=m, position=pos, we_position=v["we_position"], liefer_position=v["liefer_position"],
                        datum=v["datum"], beleg=v["beleg"][:60], partner=v["partner"], artikel=v["artikel"],
                        menge=v["menge"], masse_kg=v["masse_kg"], betrag=v["betrag"], hinweis=v["hinweis"])
        for pos, g in zip(positionen, gruppen) for v in g["vorgaenge"]])
    _summen(m)
    m.erfasst_am = timezone.now()
    m.save()


def _zeitraum_pruefen(jahr, monat):
    if not 1 <= monat <= 12:
        raise IntrastatFehler("Monat muss zwischen 1 und 12 liegen.")
    t = heute()
    if (jahr, monat) > (t.year, t.month):
        raise IntrastatFehler("Für zukünftige Monate kann keine Meldung erzeugt werden.")
    if jahr < 2000:
        raise IntrastatFehler("Ungültiges Jahr.")


@transaction.atomic
def meldung_erzeugen(richtung, jahr, monat, benutzer=None):
    """Originalmeldung anlegen bzw. den vorhandenen Entwurf mit aktuellen Daten neu erfassen."""
    if richtung not in (EINGANG, VERSENDUNG):
        raise IntrastatFehler("Unbekannte Verkehrsrichtung.")
    _zeitraum_pruefen(jahr, monat)
    m = (Intrastatmeldung.objects.select_for_update()
         .filter(richtung=richtung, jahr=jahr, monat=monat, art=Intrastatmeldung.Art.ORIGINAL).first())
    if m and not m.ist_entwurf:
        raise IntrastatFehler(f"Die Meldung {m.nummer} für {m.bezugsmonat} ist bereits abgeschlossen – "
                              "Korrekturen nur als Berichtigungsmeldung.")
    if not m:
        m = Intrastatmeldung.objects.create(nummer=naechste_nummer("INTRA"), richtung=richtung, jahr=jahr,
                                            monat=monat, erstellt_von=benutzer)
    _erfassen(m)
    return m


@transaction.atomic
def aktualisieren(m):
    m = Intrastatmeldung.objects.select_for_update().get(pk=m.pk)
    if not m.ist_entwurf:
        raise IntrastatFehler("Nur Entwürfe können neu erfasst werden.")
    _erfassen(m)
    return m


@transaction.atomic
def berichtigung_anlegen(original, grund, benutzer=None):
    """Berichtigungsmeldung zu einer abgeschlossenen Meldung: neuer Entwurf mit den aktuellen (korrigierten) Daten
    des Monats und Verweis auf die berichtigte Meldung. Die Originalmeldung bleibt unverändert archiviert."""
    original = Intrastatmeldung.objects.select_for_update().get(pk=original.pk)
    if original.ist_entwurf:
        raise IntrastatFehler("Nur abgeschlossene Meldungen können berichtigt werden – Entwürfe direkt korrigieren.")
    if not (grund or "").strip():
        raise IntrastatFehler("Bitte den Grund der Berichtigung angeben.")
    offen = Intrastatmeldung.objects.filter(richtung=original.richtung, jahr=original.jahr, monat=original.monat,
                                            status=Intrastatmeldung.Status.ENTWURF).first()
    if offen:
        raise IntrastatFehler(f"Für {original.bezugsmonat} gibt es bereits den Entwurf {offen.nummer}.")
    m = Intrastatmeldung.objects.create(
        nummer=naechste_nummer("INTRA"), richtung=original.richtung, jahr=original.jahr, monat=original.monat,
        art=Intrastatmeldung.Art.BERICHTIGUNG, berichtigt=original, berichtigungsgrund=grund.strip()[:300],
        erstellt_von=benutzer)
    _erfassen(m)
    return m


POSITION_FELDER = ("warennummer", "warenbezeichnung", "partnerland", "ursprungsland", "art_des_geschaefts",
                   "verkehrszweig", "region", "partner_ust_id", "masse_kg", "besondere_einheit",
                   "menge_besondere_einheit", "rechnungsbetrag", "statistischer_wert")


@transaction.atomic
def position_aendern(pos, daten):
    m = Intrastatmeldung.objects.select_for_update().get(pk=pos.meldung_id)
    if not m.ist_entwurf:
        raise IntrastatFehler("Positionen abgeschlossener Meldungen sind unveränderbar – Berichtigung anlegen.")
    for feld in POSITION_FELDER:
        if feld in daten:
            setattr(pos, feld, daten[feld])
    pos.warennummer = kn8(pos.warennummer)
    pos.partner_ust_id = ust_id_normal(pos.partner_ust_id)
    pos.partnerland, pos.ursprungsland = pos.partnerland.upper(), (pos.ursprungsland or "").upper()
    pos.manuell_geaendert = True
    pos.save()
    _summen(m)
    m.save()
    return pos


@transaction.atomic
def position_entfernen(pos):
    m = Intrastatmeldung.objects.select_for_update().get(pk=pos.meldung_id)
    if not m.ist_entwurf:
        raise IntrastatFehler("Positionen abgeschlossener Meldungen sind unveränderbar – Berichtigung anlegen.")
    pos.delete()
    for nr, p in enumerate(m.positionen.order_by("nr"), 1):
        if p.nr != nr:
            p.nr = nr
            p.save(update_fields=["nr"])
    _summen(m)
    m.save()


@transaction.atomic
def verwerfen(m):
    m = Intrastatmeldung.objects.select_for_update().get(pk=m.pk)
    if not m.ist_entwurf:
        raise IntrastatFehler("Abgeschlossene Meldungen können nicht gelöscht werden (GoBD).")
    m.delete()


# ================================================================== Schwellenprüfung

def _monatswerte(richtung, jahre):
    if richtung == EINGANG:
        qs, feld, wert = _eingang_qs(), "wareneingang__datum", WERT_EINGANG
    else:
        qs, feld, wert = _versendung_qs(), "lieferung__lieferdatum", WERT_VERSENDUNG
    zeilen = (qs.filter(**{f"{feld}__year__in": jahre})
              .annotate(j=ExtractYear(feld), mo=ExtractMonth(feld)).values("j", "mo")
              .annotate(summe=Sum(wert)).order_by())
    return {(z["j"], z["mo"]): Decimal(z["summe"] or 0).quantize(ZWEI, ROUND_HALF_UP) for z in zeilen}


def schwellenpruefung(jahr, einst=None):
    """Je Richtung: Vorjahres- und laufende Summe, Monatswerte kumuliert, Meldepflicht ab Monat.

    Meldepflichtig ist das ganze Jahr, wenn die Schwelle im Vorjahr überschritten wurde (oder manuell erzwungen);
    sonst ab dem Monat, in dem die kumulierte Summe des laufenden Jahres die Schwelle überschreitet."""
    einst = einst or IntrastatEinstellung.laden()
    ergebnis = []
    for richtung, schwelle, erzwungen in ((EINGANG, einst.schwelle_eingang, einst.pflicht_eingang),
                                         (VERSENDUNG, einst.schwelle_versendung, einst.pflicht_versendung)):
        werte = _monatswerte(richtung, [jahr - 1, jahr])
        vorjahr = sum((w for (j, _), w in werte.items() if j == jahr - 1), Decimal(0))
        monate, kumuliert, ab_monat = [], Decimal(0), None
        for mo in range(1, 13):
            kumuliert += werte.get((jahr, mo), Decimal(0))
            if ab_monat is None and kumuliert > schwelle:
                ab_monat = mo
            monate.append({"monat": mo, "name": MONATSNAMEN[mo - 1], "summe": werte.get((jahr, mo), Decimal(0)),
                           "kumuliert": kumuliert})
        if erzwungen:
            pflicht_ab, grund = 1, "manuell als meldepflichtig gekennzeichnet"
        elif vorjahr > schwelle:
            pflicht_ab, grund = 1, f"Schwelle im Vorjahr {jahr - 1} überschritten"
        elif ab_monat:
            pflicht_ab, grund = ab_monat, f"Schwelle im {MONATSNAMEN[ab_monat - 1]} {jahr} überschritten"
        else:
            pflicht_ab, grund = None, "Schwelle nicht überschritten"
        ergebnis.append({"richtung": richtung, "label": Intrastatmeldung.Richtung(richtung).label,
                         "schwelle": schwelle, "vorjahr": vorjahr, "laufend": kumuliert, "monate": monate,
                         "pflicht_ab": pflicht_ab, "grund": grund,
                         "anteil": min(100, int(kumuliert * 100 / schwelle)) if schwelle else 100})
    return ergebnis


def meldepflichtig(richtung, jahr, monat, schwellen=None):
    for s in schwellen or schwellenpruefung(jahr):
        if s["richtung"] == richtung:
            return bool(s["pflicht_ab"] and monat >= s["pflicht_ab"])
    return False


# ================================================================== Plausibilitätsprüfung

def pruefen(m, einst=None, positionen=None):
    """Plausibilitätsprüfung → Liste von {stufe, nr, text}; Fehler verhindern den Abschluss."""
    einst = einst or IntrastatEinstellung.laden()
    positionen = list(m.positionen.order_by("nr")) if positionen is None else positionen
    ergebnis = []

    def melden(stufe, text, nr=None):
        ergebnis.append({"stufe": stufe, "nr": nr, "text": text})

    if not einst.melder_id_gueltig:
        melden(FEHLER, "Melder-ID ist nicht 16-stellig – Bundesland des Finanzamts, Steuernummer und "
                       "Unterscheidungsnummer in den Einstellungen pflegen.")
    mandant = Mandant.aktuell()
    if not mandant or not (mandant.name and mandant.strasse and mandant.plz and mandant.ort):
        melden(FEHLER, "Firmenname und Anschrift (Straße, PLZ, Ort) im Mandanten fehlen.")
    if not positionen:
        melden(FEHLER, "Die Meldung enthält keine Positionen (im Monat ohne Warenverkehr ggf. Nullmeldung in IDEV).")
    if not monat_vorbei(m.jahr, m.monat):
        melden(WARNUNG, "Der Bezugsmonat ist noch nicht abgelaufen – Abschluss erst nach Monatsende möglich.")
    elif m.ist_entwurf and not meldepflichtig(m.richtung, m.jahr, m.monat):
        melden(WARNUNG, "Laut Schwellenprüfung besteht für diesen Monat keine Meldepflicht.")
    for p in positionen:
        nr = p.nr
        if not (len(p.warennummer) == 8 and p.warennummer.isdigit()):
            melden(FEHLER, "Warennummer fehlt oder ist nicht 8-stellig (Zolltarifnummer am Artikel pflegen).", nr)
        if p.partnerland not in PARTNERLAENDER:
            melden(FEHLER, f"Partnerland „{p.partnerland}“ ist kein anderer EU-Mitgliedstaat.", nr)
        if not p.ursprungsland:
            melden(FEHLER, "Ursprungsland fehlt (am Artikel pflegen).", nr)
        elif len(p.ursprungsland) != 2 or not p.ursprungsland.isalpha():
            melden(FEHLER, "Ursprungsland ist kein ISO-Code.", nr)
        if not (p.art_des_geschaefts.isdigit() and len(p.art_des_geschaefts) == 2):
            melden(FEHLER, "Art des Geschäfts muss zweistellig sein.", nr)
        if not (p.verkehrszweig.isdigit() and len(p.verkehrszweig) == 1):
            melden(FEHLER, "Verkehrszweig muss einstellig sein.", nr)
        if p.region == "99" and m.richtung == EINGANG:
            melden(FEHLER, "Bundesland 99 ist nur bei der Versendung zulässig.", nr)
        if p.masse_kg <= 0 and not p.menge_besondere_einheit:
            melden(FEHLER, "Eigenmasse fehlt (Nettogewicht am Artikel pflegen oder besondere Maßeinheit angeben).", nr)
        if p.rechnungsbetrag <= 0:
            melden(FEHLER, "Rechnungsbetrag muss größer als 0 sein.", nr)
        elif p.masse_kg > 0 and not Decimal("0.01") <= p.rechnungsbetrag / p.masse_kg <= Decimal("100000"):
            melden(WARNUNG, f"Ungewöhnlicher Wert je kg ({(p.rechnungsbetrag / p.masse_kg):.2f} €/kg).", nr)
        if p.besondere_einheit and p.menge_besondere_einheit is None:
            melden(FEHLER, "Menge in besonderer Maßeinheit fehlt.", nr)
        if m.richtung == VERSENDUNG:
            if not p.partner_ust_id:
                melden(FEHLER, "USt-IdNr. des Empfängers fehlt (bei Versendung Pflicht; ggf. QV999999999999).", nr)
            elif not p.partner_ust_id.startswith(("QV", UST_PRAEFIX.get(p.partnerland, p.partnerland))):
                melden(WARNUNG, f"USt-IdNr. {p.partner_ust_id} passt nicht zum Partnerland {p.partnerland}.", nr)
    if positionen and m.pk:
        hinweise = (Intrastatquelle.objects.filter(meldung=m).exclude(hinweis="")
                    .values_list("position__nr", "beleg", "hinweis").order_by("position__nr", "pk"))
        for nr, beleg, hinweis in hinweise:
            melden(WARNUNG, f"{beleg}: {hinweis}.", nr)
    return ergebnis


def hat_fehler(ergebnis):
    return any(e["stufe"] == FEHLER for e in ergebnis)


# ================================================================== Export

def dateiname(m, zeitpunkt):
    return f"INTRA-{m.jahr}{m.monat:02d}-{zeitpunkt:%Y%m%d-%H%M}"


def _el(parent, tag, text=None, attrib=None):
    e = ET.SubElement(parent, tag, attrib or {})
    if text is not None:
        e.text = str(text)
    return e


def _adresse(parent, strasse, plz, ort, land=None, telefon=None, email=None):
    a = _el(parent, "Address")
    _el(a, "streetName", (strasse or "")[:30])
    _el(a, "postalCode", (plz or "")[:30])
    _el(a, "cityName", (ort or "")[:30])
    if land:
        _el(a, "countryName", land[:30])
    if telefon:
        _el(a, "phoneNumber", telefon[:30])
    if email:
        _el(a, "e-mail", email[:30])


def xml_export(m, zeitpunkt, positionen=None, einst=None, mandant=None):
    """INSTAT/XML 6.2: Envelope (Empfänger Destatis, Melder) mit genau einer Declaration der Meldung."""
    einst = einst or IntrastatEinstellung.laden()
    mandant = mandant or Mandant.aktuell() or Mandant(name="")
    positionen = list(m.positionen.order_by("nr")) if positionen is None else positionen
    zeitpunkt = timezone.localtime(zeitpunkt) if timezone.is_aware(zeitpunkt) else zeitpunkt
    datum, zeit = zeitpunkt.strftime("%Y-%m-%d"), zeitpunkt.strftime("%H:%M:%S")
    root = ET.Element("INSTAT")
    env = _el(root, "Envelope")
    _el(env, "envelopeId", dateiname(m, zeitpunkt))
    dt = _el(env, "DateTime")
    _el(dt, "date", datum)
    _el(dt, "time", zeit)
    cc = _el(env, "Party", attrib={"partyType": "CC", "partyRole": "receiver"})
    _el(cc, "partyId", "00")
    _el(cc, "partyName", "Statistisches Bundesamt")
    _adresse(cc, "Gustav-Stresemann-Ring 11", "65189", "Wiesbaden")
    psi = _el(env, "Party", attrib={"partyType": "PSI", "partyRole": "sender"})
    _el(psi, "partyId", einst.melder_id)
    _el(psi, "partyName", mandant.name[:70])
    _adresse(psi, mandant.strasse, mandant.plz, mandant.ort, "Deutschland",
             einst.telefon or mandant.telefon, einst.email or mandant.email)
    if einst.ansprechpartner:
        kontakt = _el(psi, "ContactPerson")
        _el(kontakt, "contactPersonName", einst.ansprechpartner[:30])
    _el(env, "testIndicator", "true" if einst.testmeldung else "false")
    _el(env, "softwareUsed", SOFTWARE)
    dec = _el(env, "Declaration")
    _el(dec, "declarationId", "1")
    dt = _el(dec, "DateTime")
    _el(dt, "date", datum)
    _el(dt, "time", zeit)
    _el(dec, "referencePeriod", m.bezugsmonat)
    _el(dec, "PSIId", einst.melder_id)
    fn = _el(dec, "Function")
    _el(fn, "functionCode", "O")
    _el(fn, "previousDeclarationId")
    _el(dec, "declarationTypeCode")
    _el(dec, "flowCode", m.flow_code)
    _el(dec, "currencyCode", "EUR")
    _el(dec, "totalNetMass", sum(p.masse_gerundet for p in positionen))
    _el(dec, "totalInvoicedAmount", sum(p.betrag_gerundet for p in positionen))
    for i, p in enumerate(positionen, 1):
        item = _el(dec, "Item")
        _el(item, "itemNumber", i)
        cn8 = _el(item, "CN8")
        _el(cn8, "CN8Code", p.warennummer)
        _el(cn8, "SUCode", p.besondere_einheit or None)
        _el(item, "goodsDescription", p.warenbezeichnung[:105])
        _el(item, "MSConsDestCode", p.partnerland)
        _el(item, "countryOfOriginCode", p.ursprungsland)
        if p.masse_kg > 0:
            _el(item, "netMass", p.masse_gerundet)
        if p.menge_besondere_einheit is not None:
            _el(item, "quantityInSU", p.menge_su_gerundet)
        _el(item, "invoicedAmount", p.betrag_gerundet)
        if p.statistischer_wert is not None:
            _el(item, "statisticalValue", p.stat_wert_gerundet)
        if m.richtung == VERSENDUNG:
            _el(item, "partnerId", p.partner_ust_id)
        nat = _el(item, "NatureOfTransaction")
        _el(nat, "natureOfTransactionACode", p.art_des_geschaefts[0])
        _el(nat, "natureOfTransactionBCode", p.art_des_geschaefts[1:])
        _el(item, "modeOfTransportCode", p.verkehrszweig)
        _el(item, "regionCode", p.region)
    ET.indent(root, "  ")
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="unicode") + "\n"


def csv_export(m, positionen=None):
    """Semikolon-CSV mit Kopfzeile (Spalten siehe ``CSV_SPALTEN``), ganzzahlige Werte, UTF-8, CRLF."""
    positionen = list(m.positionen.order_by("nr")) if positionen is None else positionen
    puffer = io.StringIO()
    w = csv.writer(puffer, delimiter=";", lineterminator="\r\n")
    w.writerow(CSV_SPALTEN)
    for p in positionen:
        w.writerow([m.flow_code, m.bezugsmonat, p.warennummer, p.warenbezeichnung, p.partnerland, p.ursprungsland,
                    p.art_des_geschaefts, p.verkehrszweig, p.region, p.masse_gerundet if p.masse_kg > 0 else "",
                    p.besondere_einheit, "" if p.menge_besondere_einheit is None else p.menge_su_gerundet,
                    p.betrag_gerundet, "" if p.statistischer_wert is None else p.stat_wert_gerundet,
                    p.partner_ust_id if m.richtung == VERSENDUNG else ""])
    return puffer.getvalue()


@transaction.atomic
def abschliessen(m, benutzer=None, zeitpunkt=None):
    """Plausibilitätsprüfung, Exportdateien erzeugen, mit SHA-256 archivieren und festschreiben (GoBD-Trigger)."""
    m = Intrastatmeldung.objects.select_for_update().get(pk=m.pk)
    if not m.ist_entwurf:
        raise IntrastatFehler(f"Die Meldung {m.nummer} ist bereits abgeschlossen.")
    if not monat_vorbei(m.jahr, m.monat):
        raise IntrastatFehler("Der Bezugsmonat ist noch nicht abgelaufen.")
    einst = IntrastatEinstellung.laden()
    positionen = list(m.positionen.order_by("nr"))
    fehler = [e for e in pruefen(m, einst, positionen) if e["stufe"] == FEHLER]
    if fehler:
        erster = fehler[0]
        ort = f"Position {erster['nr']}: " if erster["nr"] else ""
        raise IntrastatFehler(f"Plausibilitätsprüfung mit {len(fehler)} Fehler(n) – {ort}{erster['text']}")
    zeitpunkt = timezone.localtime(zeitpunkt or timezone.now())
    m.xml_datei = xml_export(m, zeitpunkt, positionen, einst)
    m.csv_datei = csv_export(m, positionen)
    m.pruefsumme_xml, m.pruefsumme_csv = sha256(m.xml_datei), sha256(m.csv_datei)
    m.dateiname = dateiname(m, zeitpunkt)
    _summen(m)
    m.status = Intrastatmeldung.Status.ABGESCHLOSSEN
    m.abgeschlossen_von, m.abgeschlossen_am = benutzer, zeitpunkt
    m.save()
    return m


def export_inhalt(m, format_):
    """Archivierte Datei (abgeschlossen) bzw. Vorschau (Entwurf) → (Inhalt, Dateiname, Content-Type)."""
    if format_ not in ("xml", "csv"):
        raise IntrastatFehler("Format muss xml oder csv sein.")
    if m.ist_entwurf:
        zeitpunkt = timezone.localtime()
        inhalt = xml_export(m, zeitpunkt) if format_ == "xml" else csv_export(m)
        name = f"ENTWURF-{dateiname(m, zeitpunkt)}"
    else:
        inhalt, name = (m.xml_datei if format_ == "xml" else m.csv_datei), m.dateiname
    typ = "application/xml" if format_ == "xml" else "text/csv"
    return inhalt, f"{name}.{format_}", f"{typ}; charset=utf-8"
