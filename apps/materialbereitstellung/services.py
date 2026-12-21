"""Geschäftslogik der Materialbereitstellung (P6 Feature A5).

Ablauf: Bereitstellliste zu einem freigegebenen Fertigungsauftrag anlegen (offene Auftragsmaterialien abzüglich
dessen, was andere Listen bereits abdecken) → kommissionieren (Umbuchung Lager → Bereitstellort über
``apps.lager.services.buchen``) → Bereitstellung abschließen → Quittierung durch die Produktion (Menge je Position,
Abweichungen werden festgeschrieben, Prüfsumme). Am Bereitstellort liegendes Material wird über die Materialentnahme
der Produktion verbraucht (``apps.produktion.services.material_entnehmen``) oder ins Lager zurückgebucht.

Mengen je Position (immer aus dem Bereitstelljournal berechnet):

* ``bereitgestellt`` = Σ Bereitstellungen − Σ Rücklagerungen (netto an die Linie geliefert)
* ``verbraucht``     = Σ Verbrauchsbuchungen (Materialentnahmen zum Auftrag)
* ``an_linie``       = bereitgestellt − verbraucht (liegt noch am Bereitstellort)
* ``fehlmenge``      = max(Bedarf − bereitgestellt, 0)

Das Modul verändert Bestände nie direkt; Lagerjournal-, Chargen- und Inventurregeln des Lagers gelten unverändert.
Gesperrte und abgelaufene Chargen werden zusätzlich nicht bereitgestellt. Es gibt keine Auswertungen je Person.
"""
from collections import defaultdict
from decimal import Decimal

from django.db import transaction
from django.db.models import Q, Sum
from django.utils import timezone

from apps.core.nummernkreise import naechste_nummer
from apps.lager import services as lager
from apps.lager.models import Bestand, Bestandsart, Lagerbewegung, LagerFehler
from apps.produktion import services as produktion
from apps.produktion.models import Fertigungsauftrag, ProduktionFehler

from .models import (
    Bereitstellbuchung, Bereitstellliste, Bereitstellort, Bereitstellposition, BereitstellungFehler,
)

MODUL = "materialbereitstellung"
NULL = Decimal(0)
S = Bereitstellliste.Status
A = Bereitstellbuchung.Art
QUELLE = "bereitstellung"


def _d(wert):
    try:
        return Decimal(str(wert)) if wert not in (None, "") else None
    except Exception as exc:  # noqa: BLE001 – ungültige Eingabe
        raise BereitstellungFehler(f"Ungültige Menge: {wert}") from exc


def _benutzer(benutzer):
    return benutzer if getattr(benutzer, "pk", None) else None


def _text(menge):
    return f"{(menge or NULL).normalize():f}"


# ---------------------------------------------------------------- Vorschläge

def bereitstell_lagerort_ids():
    """Lagerorte, die als Bereitstellfläche dienen – sie sind keine Quelle für die Kommissionierung."""
    return set(Bereitstellort.objects.values_list("lagerort_id", flat=True))


def bereitstellort_vorschlag(fa):
    """Bereitstellort am Arbeitsplatz des ersten Arbeitsgangs, sonst an dessen Linie, sonst der Standard."""
    orte = list(Bereitstellort.objects.filter(aktiv=True).select_related("lagerort", "lagerplatz"))
    ag = fa.arbeitsgaenge.order_by("position").first() if fa.pk else None
    if ag and ag.arbeitsplatz_id:
        for o in orte:
            if o.arbeitsplatz_id == ag.arbeitsplatz_id:
                return o
        linien = set(ag.arbeitsplatz.produktionslinien.values_list("pk", flat=True))
        for o in orte:
            if o.linie_id and o.linie_id in linien:
                return o
    return next((o for o in orte if o.standard), orte[0] if len(orte) == 1 else None)


def bedarfstermin_vorschlag(fa):
    """Wie im Engpassradar: geplanter Start (Feinplanung) → Starttermin → Liefertermin → heute."""
    heute = timezone.localdate()
    if fa.plan_start:
        return timezone.localtime(fa.plan_start).date()
    return fa.starttermin or fa.termin or heute


# ---------------------------------------------------------------- Mengen

def _summen(positionen_ids):
    """{position_id: {art: menge}} aus dem Bereitstelljournal (eine Abfrage)."""
    werte = defaultdict(lambda: defaultdict(lambda: NULL))
    for z in (Bereitstellbuchung.objects.filter(position_id__in=list(positionen_ids))
              .values("position_id", "art").annotate(s=Sum("menge"))):
        werte[z["position_id"]][z["art"]] = z["s"] or NULL
    return werte


def _mengen(bedarf, summe):
    bereit = summe[A.BEREITSTELLUNG] - summe[A.RUECKLAGERUNG]
    verbraucht = summe[A.VERBRAUCH]
    return {"bereitgestellt": bereit, "verbraucht": verbraucht, "an_linie": bereit - verbraucht,
            "fehlmenge": max(bedarf - bereit, NULL), "mehrmenge": max(bereit - bedarf, NULL)}


def mengen(position):
    return _mengen(position.bedarf_menge, _summen([position.pk])[position.pk])


def positionen_mit_mengen(liste):
    """Positionen der Liste mit berechneten Mengen (Attribut ``m``) und Abweichung zur Quittierung."""
    positionen = list(liste.positionen.select_related("artikel", "artikel__einheit", "fa_material"))
    summen = _summen(p.pk for p in positionen)
    for p in positionen:
        p.m = _mengen(p.bedarf_menge, summen[p.pk])
        p.abweichung_quittung = (p.quittiert_menge - p.m["bereitgestellt"]) if p.quittiert_menge is not None \
            else None
    return positionen


def chargen_an_linie(position):
    """[(Charge|None, Menge)] des noch am Bereitstellort liegenden Materials der Position (aus dem Journal)."""
    werte = defaultdict(lambda: NULL)
    charge_obj = {}
    for b in position.buchungen.select_related("charge"):
        werte[b.charge_id] += -b.menge if b.art in (A.RUECKLAGERUNG, A.VERBRAUCH) else b.menge
        charge_obj[b.charge_id] = b.charge
    return [(charge_obj[k], v) for k, v in werte.items() if v > 0]


def _abgedeckt(fa_material_ids):
    """{fa_material_id: Menge}, die bestehende Listen bereits abdecken: aktive Listen mit Bedarf − Verbrauch,
    quittierte Listen mit dem noch an der Linie liegenden Material."""
    positionen = list(Bereitstellposition.objects.filter(
        fa_material_id__in=list(fa_material_ids),
        liste__status__in=[*Bereitstellliste.AKTIVE_STATI, S.QUITTIERT]).values(
        "pk", "fa_material_id", "bedarf_menge", "liste__status"))
    summen = _summen(p["pk"] for p in positionen)
    ergebnis = defaultdict(lambda: NULL)
    for p in positionen:
        m = _mengen(p["bedarf_menge"], summen[p["pk"]])
        if p["liste__status"] == S.QUITTIERT:
            ergebnis[p["fa_material_id"]] += max(m["an_linie"], NULL)
        else:
            ergebnis[p["fa_material_id"]] += max(p["bedarf_menge"] - m["verbraucht"], m["an_linie"], NULL)
    return ergebnis


def offener_bedarf(fa):
    """[(FAMaterial, Menge)] – offene Auftragsmaterialien, die noch keine Bereitstellliste abdeckt."""
    materialien = list(fa.materialien.select_related("artikel", "artikel__einheit").order_by("position"))
    abgedeckt = _abgedeckt(m.pk for m in materialien)
    return [(m, m.offen_menge - abgedeckt[m.pk]) for m in materialien if m.offen_menge - abgedeckt[m.pk] > 0]


def frei_im_lager(artikel_ids):
    """{artikel_id: frei verfügbarer Bestand außerhalb der Bereitstellorte, ohne gesperrte und abgelaufene Chargen}
    – also die Menge, die tatsächlich bereitgestellt werden kann."""
    return dict(Bestand.objects.filter(artikel_id__in=list(artikel_ids), bestandsart=Bestandsart.FREI, menge__gt=0)
                .exclude(lagerort_id__in=bereitstell_lagerort_ids()).exclude(charge__gesperrt=True)
                .exclude(charge__mhd__lt=timezone.localdate())
                .values("artikel_id").annotate(s=Sum("menge")).values_list("artikel_id", "s"))


# ---------------------------------------------------------------- Listen

def _sperren(liste):
    # nur die Liste sperren (ziel_lagerplatz ist ein nullable Outer Join – FOR UPDATE dort nicht erlaubt)
    return Bereitstellliste.objects.select_for_update(of=("self",)).select_related(
        "fertigungsauftrag", "ziel_lagerort", "ziel_lagerplatz").get(pk=liste.pk)


@transaction.atomic
def liste_anlegen(fa, bereitstellort=None, bedarfstermin=None, benutzer=None, bemerkung=""):
    """Legt eine Bereitstellliste mit dem noch nicht abgedeckten offenen Material des Auftrags an."""
    fa = Fertigungsauftrag.objects.select_for_update().get(pk=fa.pk)
    if fa.status not in Fertigungsauftrag.OFFENE_STATI:
        raise BereitstellungFehler(f"{fa.nummer} ist {fa.get_status_display().lower()} – Bereitstellung nur für "
                                   "freigegebene, noch offene Aufträge.")
    bereitstellort = bereitstellort or bereitstellort_vorschlag(fa)
    if bereitstellort is None:
        raise BereitstellungFehler("Kein Bereitstellort vorhanden – bitte zuerst einen Bereitstellort anlegen.")
    if not bereitstellort.aktiv:
        raise BereitstellungFehler(f"Bereitstellort {bereitstellort.code} ist nicht aktiv.")
    bedarf = offener_bedarf(fa)
    if not bedarf:
        raise BereitstellungFehler(f"Für {fa.nummer} ist kein offenes Material mehr bereitzustellen (alles "
                                   "entnommen oder bereits auf Bereitstelllisten).")
    liste = Bereitstellliste.objects.create(
        nummer=naechste_nummer("BEREITSTELLUNG"), fertigungsauftrag=fa, bereitstellort=bereitstellort,
        ziel_lagerort=bereitstellort.lagerort, ziel_lagerplatz=bereitstellort.lagerplatz,
        bedarfstermin=bedarfstermin or bedarfstermin_vorschlag(fa), bemerkung=(bemerkung or "")[:300],
        erstellt_von=_benutzer(benutzer))
    for i, (material, menge) in enumerate(bedarf, start=1):
        Bereitstellposition.objects.create(liste=liste, position=i * 10, fa_material=material,
                                           artikel=material.artikel, bedarf_menge=menge)
    return liste


def quell_bestaende(position):
    """Frei verfügbare Bestandszeilen für die Kommissionierung: FEFO, ohne gesperrte Chargen und ohne Bestände an
    Bereitstellorten. Abgelaufene Chargen werden angezeigt, aber nicht bereitgestellt."""
    return produktion.entnahme_bestaende(position.artikel).exclude(lagerort_id__in=bereitstell_lagerort_ids())


def bestand_per_charge(position, chargennummer):
    """Barcode-Unterstützung: Quellbestand zur gescannten Chargen-/Seriennummer (größte Menge zuerst)."""
    nummer = (chargennummer or "").strip()
    zeile = quell_bestaende(position).filter(charge__chargennummer=nummer).order_by("-menge").first()
    if zeile is None:
        raise BereitstellungFehler(f"Charge „{nummer}“ von {position.artikel.artikelnummer} ist außerhalb der "
                                   "Bereitstellorte nicht frei verfügbar.")
    return zeile


@transaction.atomic
def kommissionieren(position, menge, bestand, benutzer=None, gescannt=False):
    """Bucht Material vom gewählten Quellbestand an den Bereitstellort (Lager-Umbuchung FREI → FREI)."""
    liste = _sperren(position.liste)
    if liste.status not in Bereitstellliste.AKTIVE_STATI:
        raise BereitstellungFehler(f"Liste {liste.nummer} ist {liste.get_status_display().lower()} – keine "
                                   "Bereitstellung mehr möglich.")
    fa = liste.fertigungsauftrag
    if fa.status not in Fertigungsauftrag.OFFENE_STATI:
        raise BereitstellungFehler(f"{fa.nummer} ist {fa.get_status_display().lower()} – keine Bereitstellung "
                                   "mehr möglich.")
    menge = _d(menge)
    if menge is None or menge <= 0:
        raise BereitstellungFehler("Die Menge muss größer als 0 sein.")
    bestand = Bestand.objects.select_related("lagerort", "lagerplatz", "charge").get(pk=bestand.pk)
    if bestand.artikel_id != position.artikel_id or bestand.bestandsart != Bestandsart.FREI:
        raise BereitstellungFehler("Der gewählte Bestand passt nicht (Material/frei verfügbar).")
    if bestand.lagerort_id in bereitstell_lagerort_ids():
        raise BereitstellungFehler("Bestände an Bereitstellorten können nicht erneut bereitgestellt werden.")
    if bestand.charge_id and bestand.charge.gesperrt:
        raise BereitstellungFehler(f"Charge {bestand.charge.chargennummer} ist gesperrt "
                                   f"({bestand.charge.sperrgrund or 'Qualität'}) und wird nicht bereitgestellt.")
    if bestand.charge_id and bestand.charge.abgelaufen:
        raise BereitstellungFehler(f"Charge {bestand.charge.chargennummer} ist abgelaufen (MHD) und wird nicht "
                                   "bereitgestellt.")
    try:
        bewegung = lager.buchen(
            Lagerbewegung.Art.UMBUCHUNG, position.artikel, menge,
            von=(bestand.lagerort, bestand.lagerplatz, Bestandsart.FREI),
            nach=(liste.ziel_lagerort, liste.ziel_lagerplatz, Bestandsart.FREI), charge=bestand.charge,
            benutzer=benutzer, quelle=QUELLE, quelle_id=liste.pk, beleg_nummer=liste.nummer,
            grund=f"Bereitstellung {liste.nummer} für {fa.nummer}")
    except LagerFehler as exc:
        raise BereitstellungFehler(str(exc)) from exc
    buchung = Bereitstellbuchung.objects.create(
        position=position, art=A.BEREITSTELLUNG, menge=menge, charge=bestand.charge,
        von_lagerort=bestand.lagerort, von_lagerplatz=bestand.lagerplatz, nach_lagerort=liste.ziel_lagerort,
        nach_lagerplatz=liste.ziel_lagerplatz, lagerbewegung=bewegung, gescannt=gescannt,
        benutzer=_benutzer(benutzer))
    if liste.status != S.KOMMISSIONIERUNG:  # auch Nachlieferung nach „Bereitgestellt“
        liste.status = S.KOMMISSIONIERUNG
        liste.save(update_fields=["status"])
    return buchung


@transaction.atomic
def bereitstellung_abschliessen(liste, benutzer=None):
    """Meldet die Liste als bereitgestellt (Fehlmengen bleiben sichtbar und werden bei der Quittierung
    festgeschrieben)."""
    liste = _sperren(liste)
    if liste.status not in Bereitstellliste.KOMMISSIONIERBAR:
        raise BereitstellungFehler(f"Liste {liste.nummer} ist {liste.get_status_display().lower()}.")
    liste.status, liste.bereitgestellt_am, liste.bereitgestellt_von = S.BEREITGESTELLT, timezone.now(), \
        _benutzer(benutzer)
    liste.save(update_fields=["status", "bereitgestellt_am", "bereitgestellt_von"])
    return liste


def _inhalt(liste, positionen, zeitpunkt, benutzer):
    zeilen = [f"Bereitstellliste {liste.nummer}", f"Fertigungsauftrag {liste.fertigungsauftrag.nummer}",
              f"Ziel {liste.ziel_text}", f"Bedarfstermin {liste.bedarfstermin.isoformat()}",
              f"Quittiert {zeitpunkt.isoformat()} durch {getattr(benutzer, 'username', '') or '-'}"]
    for p in positionen:
        chargen = ",".join(sorted(f"{c.chargennummer}={_text(mg)}" for c, mg in chargen_an_linie(p) if c))
        zeilen.append(f"Pos {p.position}|{p.artikel.artikelnummer}|Bedarf {_text(p.bedarf_menge)}|"
                      f"bereitgestellt {_text(p.m['bereitgestellt'])}|verbraucht {_text(p.m['verbraucht'])}|"
                      f"quittiert {_text(p.quittiert_menge)}|Chargen {chargen or '-'}")
    return "\n".join(zeilen)


@transaction.atomic
def quittieren(liste, mengen_je_position=None, bemerkung="", benutzer=None):
    """Quittierung durch Produktion oder Lager: bestätigte Menge je Position (Standard: bereitgestellte Menge).
    Weicht eine Menge ab, ist eine Bemerkung Pflicht. Danach ist die Liste festgeschrieben (Prüfsumme)."""
    liste = _sperren(liste)
    if liste.status != S.BEREITGESTELLT:
        raise BereitstellungFehler(f"Liste {liste.nummer} ist {liste.get_status_display().lower()} – quittiert "
                                   "werden können nur bereitgestellte Listen.")
    mengen_je_position = mengen_je_position or {}
    positionen = positionen_mit_mengen(liste)
    abweichung = False
    for p in positionen:
        menge = _d(mengen_je_position.get(p.pk))
        menge = p.m["bereitgestellt"] if menge is None else menge
        if menge < 0:
            raise BereitstellungFehler(f"Pos. {p.position}: die quittierte Menge darf nicht negativ sein.")
        p.quittiert_menge = menge
        if menge != p.m["bereitgestellt"] or p.m["bereitgestellt"] != p.bedarf_menge:
            abweichung = True
        mengenabweichung = menge != p.m["bereitgestellt"]
        if mengenabweichung and not (bemerkung or "").strip():
            raise BereitstellungFehler(f"Pos. {p.position}: quittierte Menge weicht von der bereitgestellten Menge "
                                       "ab – bitte eine Bemerkung angeben.")
        p.save(update_fields=["quittiert_menge"])
    jetzt = timezone.now()
    liste.inhalt = _inhalt(liste, positionen, jetzt, benutzer)
    liste.pruefsumme = Bereitstellliste.pruefsumme_berechnen(liste.inhalt)
    liste.status, liste.quittiert_am, liste.quittiert_von = S.QUITTIERT, jetzt, _benutzer(benutzer)
    liste.quittung_bemerkung, liste.mit_abweichung = (bemerkung or "").strip()[:300], abweichung
    liste.save(update_fields=["inhalt", "pruefsumme", "status", "quittiert_am", "quittiert_von",
                              "quittung_bemerkung", "mit_abweichung"])
    return liste


def _an_linie_pruefen(position, charge, menge):
    vorhanden = next((mg for c, mg in chargen_an_linie(position) if (c.pk if c else None) == (charge.pk if charge
                                                                                               else None)), NULL)
    if menge > vorhanden:
        text = f" Charge {charge.chargennummer}" if charge else ""
        raise BereitstellungFehler(f"Am Bereitstellort liegen für Pos. {position.position}{text} nur "
                                   f"{_text(vorhanden)} {position.artikel.einheit.code} aus dieser Liste.")


@transaction.atomic
def ruecklagern(position, menge, charge, nach_lagerort, nach_lagerplatz=None, benutzer=None, grund=""):
    """Bucht nicht benötigtes Material vom Bereitstellort zurück ins Lager (Umbuchung FREI → FREI)."""
    liste = _sperren(position.liste)
    if liste.status not in (S.KOMMISSIONIERUNG, S.BEREITGESTELLT, S.QUITTIERT):
        raise BereitstellungFehler(f"Liste {liste.nummer} ist {liste.get_status_display().lower()} – keine "
                                   "Rücklagerung möglich.")
    menge = _d(menge)
    if menge is None or menge <= 0:
        raise BereitstellungFehler("Die Menge muss größer als 0 sein.")
    if nach_lagerort is None or nach_lagerort.pk in bereitstell_lagerort_ids():
        raise BereitstellungFehler("Bitte einen Lagerort außerhalb der Bereitstellorte wählen.")
    _an_linie_pruefen(position, charge, menge)
    try:
        bewegung = lager.buchen(
            Lagerbewegung.Art.UMBUCHUNG, position.artikel, menge,
            von=(liste.ziel_lagerort, liste.ziel_lagerplatz, Bestandsart.FREI),
            nach=(nach_lagerort, nach_lagerplatz, Bestandsart.FREI), charge=charge, benutzer=benutzer,
            quelle=QUELLE, quelle_id=liste.pk, beleg_nummer=liste.nummer,
            grund=(f"Rücklagerung {liste.nummer}" + (f": {grund}" if grund else "")))
    except LagerFehler as exc:
        raise BereitstellungFehler(str(exc)) from exc
    return Bereitstellbuchung.objects.create(
        position=position, art=A.RUECKLAGERUNG, menge=menge, charge=charge, von_lagerort=liste.ziel_lagerort,
        von_lagerplatz=liste.ziel_lagerplatz, nach_lagerort=nach_lagerort, nach_lagerplatz=nach_lagerplatz,
        lagerbewegung=bewegung, benutzer=_benutzer(benutzer))


@transaction.atomic
def verbrauchen(position, menge, charge=None, benutzer=None, gescannt=False):
    """Materialentnahme zum Auftrag aus dem Bestand am Bereitstellort – über den bestehenden Produktionsablauf
    (Lagerabgang, Materialentnahme mit Charge → Rückverfolgung)."""
    liste = _sperren(position.liste)
    if liste.status not in (S.KOMMISSIONIERUNG, S.BEREITGESTELLT, S.QUITTIERT):
        raise BereitstellungFehler(f"Liste {liste.nummer} ist {liste.get_status_display().lower()} – kein "
                                   "Verbrauch möglich.")
    menge = _d(menge)
    if menge is None or menge <= 0:
        raise BereitstellungFehler("Die Menge muss größer als 0 sein.")
    _an_linie_pruefen(position, charge, menge)
    zeile = Bestand.objects.filter(artikel=position.artikel, lagerort=liste.ziel_lagerort,
                                   lagerplatz=liste.ziel_lagerplatz, charge=charge,
                                   bestandsart=Bestandsart.FREI).first()
    if zeile is None:
        raise BereitstellungFehler("Am Bereitstellort ist kein passender Bestand vorhanden.")
    try:
        entnahmen = produktion.material_entnehmen(liste.fertigungsauftrag, position.fa_material, menge,
                                                  bestand=zeile, benutzer=benutzer)
    except ProduktionFehler as exc:
        raise BereitstellungFehler(str(exc)) from exc
    entnahme = entnahmen[0]
    return Bereitstellbuchung.objects.create(
        position=position, art=A.VERBRAUCH, menge=menge, charge=charge, von_lagerort=liste.ziel_lagerort,
        von_lagerplatz=liste.ziel_lagerplatz, lagerbewegung=entnahme.bewegung, materialentnahme=entnahme,
        gescannt=gescannt, benutzer=_benutzer(benutzer))


@transaction.atomic
def stornieren(liste, grund, benutzer=None):
    """Storniert eine aktive Liste. Material, das noch am Bereitstellort liegt, muss vorher zurückgelagert werden."""
    liste = _sperren(liste)
    if liste.status not in Bereitstellliste.AKTIVE_STATI:
        raise BereitstellungFehler(f"Liste {liste.nummer} ist {liste.get_status_display().lower()}.")
    if not (grund or "").strip():
        raise BereitstellungFehler("Bitte einen Stornogrund angeben.")
    if any(p.m["an_linie"] > 0 for p in positionen_mit_mengen(liste)):
        raise BereitstellungFehler("Es liegt noch Material dieser Liste am Bereitstellort – bitte zuerst "
                                   "zurücklagern oder als Verbrauch buchen.")
    liste.status, liste.storniert_am, liste.storniert_von = S.STORNIERT, timezone.now(), _benutzer(benutzer)
    liste.storno_grund = grund.strip()[:300]
    liste.save(update_fields=["status", "storniert_am", "storniert_von", "storno_grund"])
    return liste


# ---------------------------------------------------------------- Übersichten

def fehlteiluebersicht(listen=None):
    """Fehlteile aller aktiven Listen je Auftrag: noch bereitzustellen, frei im Lager (außerhalb der
    Bereitstellorte) und echter Fehlbestand. Wenige Abfragen unabhängig von der Anzahl der Listen."""
    if listen is None:
        listen = Bereitstellliste.objects.filter(status__in=Bereitstellliste.AKTIVE_STATI)
    positionen = list(Bereitstellposition.objects.filter(liste__in=listen).select_related(
        "liste", "liste__fertigungsauftrag", "liste__fertigungsauftrag__artikel", "artikel", "artikel__einheit")
        .order_by("liste__bedarfstermin", "liste__nummer", "position"))
    summen = _summen(p.pk for p in positionen)
    frei = frei_im_lager({p.artikel_id for p in positionen})
    # Freien Bestand in Bedarfsreihenfolge zuteilen, damit derselbe Bestand nicht mehrfach „verfügbar“ ist
    rest = dict(frei)
    gruppen = {}
    for p in positionen:
        m = _mengen(p.bedarf_menge, summen[p.pk])
        if m["fehlmenge"] <= 0:
            continue
        verfuegbar = min(rest.get(p.artikel_id) or NULL, m["fehlmenge"])
        rest[p.artikel_id] = (rest.get(p.artikel_id) or NULL) - verfuegbar
        zeile = {"position": p, "bedarf": p.bedarf_menge, "bereitgestellt": m["bereitgestellt"],
                 "fehlmenge": m["fehlmenge"], "frei": frei.get(p.artikel_id) or NULL, "zugeteilt": verfuegbar,
                 "fehlbestand": m["fehlmenge"] - verfuegbar}
        g = gruppen.setdefault(p.liste_id, {"liste": p.liste, "zeilen": [], "fehlbestand": False})
        g["zeilen"].append(zeile)
        g["fehlbestand"] = g["fehlbestand"] or zeile["fehlbestand"] > 0
    return list(gruppen.values())


def auftraege_ohne_bereitstellung(limit=50):
    """Offene, freigegebene Aufträge mit Material, das noch keine Bereitstellliste abdeckt (nach Bedarfstermin)."""
    auftraege = list(Fertigungsauftrag.objects.filter(status__in=Fertigungsauftrag.OFFENE_STATI)
                     .select_related("artikel").prefetch_related("materialien"))
    alle = [m for fa in auftraege for m in fa.materialien.all() if m.offen_menge > 0]
    abgedeckt = _abgedeckt(m.pk for m in alle)
    ergebnis = []
    for fa in auftraege:
        offen = [m for m in fa.materialien.all() if m.offen_menge - abgedeckt[m.pk] > 0]
        if offen:
            ergebnis.append({"auftrag": fa, "positionen": len(offen), "bedarfstermin": bedarfstermin_vorschlag(fa)})
    ergebnis.sort(key=lambda z: (z["bedarfstermin"], z["auftrag"].nummer))
    return ergebnis[:limit]


def barcode_finden(code):
    """Barcode-Inhalt „BSP-<id>“ (Position) oder Listennummer → (Liste, Position|None)."""
    code = (code or "").strip()
    if code.upper().startswith("BSP-") and code[4:].isdigit():
        p = Bereitstellposition.objects.select_related("liste").filter(pk=int(code[4:])).first()
        if p:
            return p.liste, p
    liste = Bereitstellliste.objects.filter(nummer__iexact=code).first()
    if liste:
        return liste, None
    raise BereitstellungFehler(f"Kein Bereitstellbeleg zum Code „{code}“ gefunden.")


def integritaet_pruefen():
    """Prüfsummen quittierter Listen und Abgleich Bereitstelljournal ↔ Lagerjournal → (Anzahl, [Fehler])."""
    fehler, n = [], 0
    for liste in Bereitstellliste.objects.filter(status=S.QUITTIERT).only("nummer", "inhalt", "pruefsumme"):
        n += 1
        if not liste.inhalt or liste.pruefsumme != Bereitstellliste.pruefsumme_berechnen(liste.inhalt):
            fehler.append(f"Bereitstellliste {liste.nummer}: Prüfsumme abweichend.")
    for b in Bereitstellbuchung.objects.select_related("lagerbewegung", "position", "position__liste"):
        n += 1
        bew = b.lagerbewegung
        if bew.menge != b.menge or bew.artikel_id != b.position.artikel_id or bew.charge_id != b.charge_id:
            fehler.append(f"Bereitstellliste {b.position.liste.nummer}: Buchung {b.pk} passt nicht zur "
                          f"Lagerbewegung {bew.pk}.")
    return n, fehler


def listen_suche(qs, text):
    return qs.filter(Q(nummer__icontains=text) | Q(fertigungsauftrag__nummer__icontains=text)
                     | Q(fertigungsauftrag__artikel__artikelnummer__icontains=text))
