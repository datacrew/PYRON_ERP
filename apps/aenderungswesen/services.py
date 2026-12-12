"""Fachlogik Stücklistenrevisionen & Änderungswesen (P5 Feature E7) – einzige Stelle, an der Änderungsanträge (ECO)
und Revisionsentwürfe ihren Zustand ändern.

Ablauf:

1. ``antrag_anlegen`` – Ausgangsrevision ist die heute gültige Stückliste bzw. der heute gültige Arbeitsplan des
   Erzeugnisses. Revisionen „ohne Änderungswesen“ (FREI) des Erzeugnisses werden dabei eingefroren (FREIGEGEBEN),
   damit die Historie ab jetzt vollständig und unveränderbar ist. Die neue Revision entsteht als Kopie
   (Version = höchste + 1, Status ENTWURF) und wird nur im Antrag bearbeitet (jede Änderung im Protokoll).
2. ``beantragen`` (Recht „anlegen“) – der Entwurf muss Inhalt haben und sich von der Ausgangsrevision unterscheiden.
3. ``freigeben`` (Recht „freigeben“, Vier-Augen-Prinzip ``ERP_ECO_VIER_AUGEN``) – die neuen Revisionen werden mit
   „gültig ab“ (Datum, frühestens heute) bzw. „gültig ab Charge“ freigegeben und sind ab dann per Trigger
   unveränderbar. Der Freigabe-Nachweis wird mit SHA-256 festgeschrieben. Fertigungsaufträge im Status „Entwurf“,
   für die die neue Revision zum Starttermin gilt, werden (abschaltbar je Antrag) umgestellt. Freigegebene und
   laufende Aufträge bleiben unverändert – sie arbeiten mit ihren kopierten Material- und Arbeitsgangdaten.
4. ``zurueckweisen`` (zur Überarbeitung), ``ablehnen`` bzw. ``zurueckziehen`` – Entwürfe werden VERWORFEN.

Je Erzeugnis ist höchstens ein offener Änderungsantrag zulässig (eindeutige Revisionsfolge).
"""
from datetime import timedelta
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.db import transaction
from django.db.models import Count, Max, Q
from django.utils import timezone

from apps.core.events import veroeffentlichen
from apps.core.nummernkreise import naechste_nummer
from apps.stammdaten.models import (
    Arbeitsgang, Arbeitsplan, Arbeitsplatz, Artikel, Lohnart, Revisionsstatus, Stueckliste, StuecklistenFehler,
    StuecklistenPosition, gueltige_revision,
)

from .models import Aenderungsantrag, AenderungsProtokoll, ECOFehler, sha256

Aktion = AenderungsProtokoll.Aktion
AS = Aenderungsantrag.Status
RS = Revisionsstatus
NULL = Decimal(0)


def vier_augen_aktiv():
    return bool(getattr(settings, "ERP_ECO_VIER_AUGEN", True))


def _benutzer(benutzer):
    return benutzer if getattr(benutzer, "pk", None) else None


def _name(benutzer):
    b = _benutzer(benutzer)
    return (b.get_full_name() or b.username) if b else "System"


def _d(wert, feld="Wert", positiv=False):
    if wert is None or wert == "":
        if positiv:
            raise ECOFehler(f"{feld}: bitte eine Zahl größer 0 angeben.")
        return NULL
    try:
        zahl = Decimal(str(wert).replace(",", "."))
    except (InvalidOperation, ValueError):
        raise ECOFehler(f"{feld}: „{wert}“ ist keine gültige Zahl.") from None
    if zahl < 0 or (positiv and zahl <= 0):
        raise ECOFehler(f"{feld}: bitte eine Zahl größer {'0' if positiv else 'oder gleich 0'} angeben.")
    return zahl


def _fmt(wert):
    if isinstance(wert, Decimal):
        return f"{wert.normalize():f}" if wert == wert.to_integral_value() else f"{wert:f}".rstrip("0")
    return "" if wert is None else str(wert)


def protokollieren(aktion, text="", *, antrag=None, artikel=None, bezug="", benutzer=None):
    return AenderungsProtokoll.objects.create(
        aktion=aktion, antrag=antrag, artikel=artikel or (antrag.artikel if antrag else None),
        bezug=(bezug or (antrag.nummer if antrag else ""))[:60], text=(text or "")[:500],
        benutzer=_benutzer(benutzer))


def _sperren(antrag):
    return Aenderungsantrag.objects.select_for_update().get(pk=antrag.pk)


def _status_pruefen(antrag, *erlaubt):
    if antrag.status not in erlaubt:
        raise ECOFehler(f"{antrag.nummer} ist {antrag.get_status_display().lower()} – Aktion nicht möglich.")


# ------------------------------------------------------------------ Revisionen

def revisionen(artikel):
    """Alle Revisionen eines Erzeugnisses mit Kennzeichen „heute gültig“ (für Revisionsübersicht und API)."""
    st_gueltig = gueltige_revision(artikel.stuecklisten.all())
    ap_gueltig = gueltige_revision(artikel.arbeitsplaene.all())
    stl = list(artikel.stuecklisten.annotate(anzahl=Count("positionen")).select_related("freigegeben_von")
               .order_by("-version"))
    aps = list(artikel.arbeitsplaene.annotate(anzahl=Count("arbeitsgaenge")).select_related("freigegeben_von")
               .order_by("-version"))
    for rev in stl:
        rev.heute_gueltig = st_gueltig is not None and rev.pk == st_gueltig.pk
    for rev in aps:
        rev.heute_gueltig = ap_gueltig is not None and rev.pk == ap_gueltig.pk
    antraege = {}
    for a in Aenderungsantrag.objects.filter(artikel=artikel).only("pk", "nummer", "status", "stueckliste_neu_id",
                                                                    "arbeitsplan_neu_id"):
        if a.stueckliste_neu_id:
            antraege[("S", a.stueckliste_neu_id)] = a
        if a.arbeitsplan_neu_id:
            antraege[("A", a.arbeitsplan_neu_id)] = a
    for rev in stl:
        rev.antrag = antraege.get(("S", rev.pk))
    for rev in aps:
        rev.antrag = antraege.get(("A", rev.pk))
    return {"stuecklisten": stl, "arbeitsplaene": aps, "stueckliste_gueltig": st_gueltig,
            "arbeitsplan_gueltig": ap_gueltig}


def _einfrieren(modell, artikel, benutzer, antrag):
    """Setzt alle FREI-Revisionen des Erzeugnisses auf FREIGEGEBEN (Beginn des Änderungswesens)."""
    frei = list(modell.objects.filter(artikel=artikel, status=RS.FREI).order_by("version"))
    jetzt = timezone.now()
    for rev in frei:
        rev.status, rev.freigegeben_am, rev.freigegeben_von = RS.FREIGEGEBEN, jetzt, _benutzer(benutzer)
        rev.save(update_fields=["status", "freigegeben_am", "freigegeben_von"])
        protokollieren(Aktion.EINGEFROREN, f"{modell._meta.verbose_name} V{rev.version} unter Änderungswesen "
                                           f"gestellt (bisher ohne Änderungswesen)", antrag=antrag,
                       bezug=antrag.nummer, benutzer=benutzer)
    return frei


def _naechste_version(modell, artikel):
    return (modell.objects.filter(artikel=artikel).aggregate(m=Max("version"))["m"] or 0) + 1


def _stueckliste_kopieren(alt, artikel, antrag):
    neu = Stueckliste.objects.create(
        artikel=artikel, version=_naechste_version(Stueckliste, artikel), status=RS.ENTWURF, aktiv=True,
        bezeichnung=(alt.bezeichnung if alt else "") or f"Revision zu {antrag.nummer}",
        basismenge=alt.basismenge if alt else Decimal(1))
    if alt:
        StuecklistenPosition.objects.bulk_create([
            StuecklistenPosition(stueckliste=neu, position=p.position, komponente_id=p.komponente_id, menge=p.menge,
                                 bemerkung=p.bemerkung) for p in alt.positionen.order_by("position", "pk")])
    return neu


def _arbeitsplan_kopieren(alt, artikel, antrag):
    neu = Arbeitsplan.objects.create(
        artikel=artikel, version=_naechste_version(Arbeitsplan, artikel), status=RS.ENTWURF, aktiv=True,
        bezeichnung=(alt.bezeichnung if alt else "") or f"Revision zu {antrag.nummer}")
    if alt:
        Arbeitsgang.objects.bulk_create([
            Arbeitsgang(arbeitsplan=neu, position=g.position, bezeichnung=g.bezeichnung,
                        arbeitsplatz_id=g.arbeitsplatz_id, ruestzeit_min=g.ruestzeit_min,
                        stueckzeit_min=g.stueckzeit_min, lohngruppe=g.lohngruppe, lohnart=g.lohnart)
            for g in alt.arbeitsgaenge.order_by("position", "pk")])
    return neu


# ------------------------------------------------------------------ Antrag anlegen / bearbeiten

KOPF_FELDER = ("titel", "grund", "prioritaet", "beschreibung", "referenz", "gueltig_ab", "gueltig_ab_charge",
               "entwuerfe_umstellen")


def _kopf_pruefen(felder):
    if "titel" in felder and not (felder["titel"] or "").strip():
        raise ECOFehler("Bitte einen Titel angeben.")
    if felder.get("grund") and felder["grund"] not in Aenderungsantrag.Grund.values:
        raise ECOFehler(f"Unbekannter Änderungsgrund „{felder['grund']}“.")
    if felder.get("prioritaet") and felder["prioritaet"] not in Aenderungsantrag.Prioritaet.values:
        raise ECOFehler(f"Unbekannte Priorität „{felder['prioritaet']}“.")
    if "gueltig_ab_charge" in felder:
        felder["gueltig_ab_charge"] = (felder["gueltig_ab_charge"] or "").strip()


def antrag_anlegen(artikel, titel, *, stueckliste=True, arbeitsplan=False, benutzer=None, **felder):
    """Legt einen Änderungsantrag mit Revisionsentwürfen (Kopie der heute gültigen Revision) an."""
    if not (stueckliste or arbeitsplan):
        raise ECOFehler("Bitte mindestens Stückliste oder Arbeitsplan zur Änderung auswählen.")
    if artikel.art not in (Artikel.Art.FERTIGARTIKEL, Artikel.Art.HALBZEUG, Artikel.Art.WERKZEUG):
        raise ECOFehler(f"{artikel.artikelnummer} ist kein Eigenfertigungsteil – Revisionen nur für Fertigartikel, "
                        f"Halbzeuge und Werkzeuge.")
    unbekannt = set(felder) - set(KOPF_FELDER)
    if unbekannt:
        raise ECOFehler(f"Unbekannte Felder: {', '.join(sorted(unbekannt))}")
    felder["titel"] = titel
    _kopf_pruefen(felder)
    with transaction.atomic():
        Artikel.objects.select_for_update().get(pk=artikel.pk)
        offen = Aenderungsantrag.objects.filter(artikel=artikel, status__in=Aenderungsantrag.OFFENE_STATI).first()
        if offen:
            raise ECOFehler(f"Für {artikel.artikelnummer} ist bereits der Änderungsantrag {offen.nummer} offen – "
                            f"bitte diesen bearbeiten oder abschließen.")
        antrag = Aenderungsantrag(nummer=naechste_nummer("AENDERUNGSANTRAG", timezone.localdate()), artikel=artikel,
                                  erstellt_von=_benutzer(benutzer), **{k: v for k, v in felder.items()
                                                                       if v is not None})
        antrag.titel = antrag.titel.strip()[:200]
        if stueckliste:
            antrag.stueckliste_alt = gueltige_revision(artikel.stuecklisten.all())
        if arbeitsplan:
            antrag.arbeitsplan_alt = gueltige_revision(artikel.arbeitsplaene.all())
        # Revisionsentwürfe vor dem Antrag anlegen (CheckConstraint „mindestens eine neue Revision“)
        if stueckliste:
            antrag.stueckliste_neu = _stueckliste_kopieren(antrag.stueckliste_alt, artikel, antrag)
        if arbeitsplan:
            antrag.arbeitsplan_neu = _arbeitsplan_kopieren(antrag.arbeitsplan_alt, artikel, antrag)
        antrag.save()
        teile = []
        if stueckliste:
            teile.append(f"Stückliste V{antrag.stueckliste_neu.version}"
                         + (f" aus V{antrag.stueckliste_alt.version}" if antrag.stueckliste_alt else " (neu)"))
        if arbeitsplan:
            teile.append(f"Arbeitsplan V{antrag.arbeitsplan_neu.version}"
                         + (f" aus V{antrag.arbeitsplan_alt.version}" if antrag.arbeitsplan_alt else " (neu)"))
        protokollieren(Aktion.ANGELEGT, f"{antrag.titel} – Entwurf {', '.join(teile)}", antrag=antrag,
                       benutzer=benutzer)
        if stueckliste:
            _einfrieren(Stueckliste, artikel, benutzer, antrag)
        if arbeitsplan:
            _einfrieren(Arbeitsplan, artikel, benutzer, antrag)
    return antrag


def revision_ergaenzen(antrag, art, benutzer=None):
    """Nimmt nachträglich Stückliste (``art="stueckliste"``) oder Arbeitsplan in einen Entwurf auf."""
    with transaction.atomic():
        antrag = _sperren(antrag)
        _status_pruefen(antrag, AS.ENTWURF)
        if art == "stueckliste":
            if antrag.stueckliste_neu_id:
                raise ECOFehler("Die Stückliste ist bereits Teil des Antrags.")
            antrag.stueckliste_alt = gueltige_revision(antrag.artikel.stuecklisten.all())
            antrag.stueckliste_neu = _stueckliste_kopieren(antrag.stueckliste_alt, antrag.artikel, antrag)
            rev, modell = antrag.stueckliste_neu, Stueckliste
        elif art == "arbeitsplan":
            if antrag.arbeitsplan_neu_id:
                raise ECOFehler("Der Arbeitsplan ist bereits Teil des Antrags.")
            antrag.arbeitsplan_alt = gueltige_revision(antrag.artikel.arbeitsplaene.all())
            antrag.arbeitsplan_neu = _arbeitsplan_kopieren(antrag.arbeitsplan_alt, antrag.artikel, antrag)
            rev, modell = antrag.arbeitsplan_neu, Arbeitsplan
        else:
            raise ECOFehler("Art muss „stueckliste“ oder „arbeitsplan“ sein.")
        antrag.save()
        protokollieren(Aktion.GEAENDERT, f"{modell._meta.verbose_name} V{rev.version} in den Antrag aufgenommen",
                       antrag=antrag, benutzer=benutzer)
        _einfrieren(modell, antrag.artikel, benutzer, antrag)
    return antrag


def revision_entfernen(antrag, art, benutzer=None):
    """Entfernt den Stücklisten- bzw. Arbeitsplanentwurf aus einem Antrag im Entwurf (der Entwurf wird gelöscht,
    er war nie gültig). Mindestens eine Revisionsart muss im Antrag bleiben."""
    with transaction.atomic():
        antrag, rev = _entwurf(antrag, art)
        andere = antrag.arbeitsplan_neu_id if art == "stueckliste" else antrag.stueckliste_neu_id
        if not andere:
            raise ECOFehler("Mindestens Stückliste oder Arbeitsplan muss Teil des Antrags bleiben – sonst den Antrag "
                            "zurückziehen.")
        if art == "stueckliste":
            antrag.stueckliste_neu = antrag.stueckliste_alt = None
        else:
            antrag.arbeitsplan_neu = antrag.arbeitsplan_alt = None
        antrag.save()
        text = f"{'Stücklistenentwurf' if art == 'stueckliste' else 'Arbeitsplanentwurf'} V{rev.version} aus dem " \
               f"Antrag entfernt"
        rev.delete()
        protokollieren(Aktion.GEAENDERT, text, antrag=antrag, benutzer=benutzer)
    return antrag


def antrag_bearbeiten(antrag, benutzer=None, **felder):
    """Ändert Kopfdaten (nur im Entwurf); optional ``basismenge`` und ``stueckliste_bezeichnung`` bzw.
    ``arbeitsplan_bezeichnung`` der Revisionsentwürfe."""
    rev_felder = {k: felder.pop(k) for k in ("basismenge", "stueckliste_bezeichnung", "arbeitsplan_bezeichnung")
                  if k in felder}
    unbekannt = set(felder) - set(KOPF_FELDER)
    if unbekannt:
        raise ECOFehler(f"Unbekannte Felder: {', '.join(sorted(unbekannt))}")
    _kopf_pruefen(felder)
    with transaction.atomic():
        antrag = _sperren(antrag)
        _status_pruefen(antrag, AS.ENTWURF)
        geaendert = []
        for k, v in felder.items():
            if k == "titel":
                v = v.strip()[:200]
            if getattr(antrag, k) != v:
                setattr(antrag, k, v)
                geaendert.append(Aenderungsantrag._meta.get_field(k).verbose_name)
        if geaendert:
            antrag.save()
        stl, ap = antrag.stueckliste_neu, antrag.arbeitsplan_neu
        if "basismenge" in rev_felder and stl:
            menge = _d(rev_felder["basismenge"], "Basismenge", positiv=True)
            if stl.basismenge != menge:
                geaendert.append(f"Basismenge {_fmt(stl.basismenge)} → {_fmt(menge)}")
                stl.basismenge = menge
                stl.save(update_fields=["basismenge"])
        for schluessel, rev in (("stueckliste_bezeichnung", stl), ("arbeitsplan_bezeichnung", ap)):
            if schluessel in rev_felder and rev and rev.bezeichnung != (rev_felder[schluessel] or "").strip():
                rev.bezeichnung = (rev_felder[schluessel] or "").strip()[:200]
                rev.save(update_fields=["bezeichnung"])
                geaendert.append(f"Bezeichnung {rev._meta.verbose_name}")
        if geaendert:
            protokollieren(Aktion.GEAENDERT, "Geändert: " + ", ".join(geaendert), antrag=antrag, benutzer=benutzer)
    return antrag


# ------------------------------------------------------------------ Revisionsentwurf bearbeiten

def _entwurf(antrag, art):
    antrag = _sperren(antrag)
    _status_pruefen(antrag, AS.ENTWURF)
    rev = antrag.stueckliste_neu if art == "stueckliste" else antrag.arbeitsplan_neu
    if rev is None:
        raise ECOFehler(f"Der Antrag enthält keine{'n Arbeitsplan' if art == 'arbeitsplan' else ' Stückliste'} – "
                        f"bitte zuerst aufnehmen.")
    if rev.status != RS.ENTWURF:
        raise ECOFehler(f"{rev} ist kein Entwurf mehr.")
    return antrag, rev


def position_speichern(antrag, *, komponente, menge, position=None, bemerkung="", pos_id=None, benutzer=None):
    """Legt eine Komponente im Stücklistenentwurf an bzw. ändert sie (``pos_id``)."""
    menge = _d(menge, "Menge", positiv=True)
    with transaction.atomic():
        antrag, stl = _entwurf(antrag, "stueckliste")
        if komponente.pk == antrag.artikel_id:
            raise ECOFehler("Ein Artikel kann nicht Bestandteil seiner eigenen Stückliste sein.")
        if pos_id:
            pos = stl.positionen.filter(pk=pos_id).first()
            if pos is None:
                raise ECOFehler("Position nicht gefunden.")
            vorher = f"{_fmt(pos.menge)} × {pos.komponente.artikelnummer}"
        else:
            pos, vorher = StuecklistenPosition(stueckliste=stl), ""
        if position in (None, ""):
            position = pos.position if pos.pk else (stl.positionen.aggregate(m=Max("position"))["m"] or 0) + 10
        pos.position, pos.komponente, pos.menge = int(position), komponente, menge
        pos.bemerkung = (bemerkung or "").strip()[:200]
        pos.save()
        try:
            stl.aufloesen()
        except StuecklistenFehler as exc:
            raise ECOFehler(str(exc)) from None
        text = f"Stückliste V{stl.version} Pos. {pos.position}: " + (
            f"{vorher} → {_fmt(menge)} × {komponente.artikelnummer}" if vorher
            else f"neu {_fmt(menge)} × {komponente.artikelnummer}")
        protokollieren(Aktion.POSITION, text, antrag=antrag, benutzer=benutzer)
    return pos


def position_entfernen(antrag, pos_id, benutzer=None):
    with transaction.atomic():
        antrag, stl = _entwurf(antrag, "stueckliste")
        pos = stl.positionen.select_related("komponente").filter(pk=pos_id).first()
        if pos is None:
            raise ECOFehler("Position nicht gefunden.")
        text = f"Stückliste V{stl.version} Pos. {pos.position}: {_fmt(pos.menge)} × {pos.komponente.artikelnummer} " \
               f"entfernt"
        pos.delete()
        protokollieren(Aktion.POSITION, text, antrag=antrag, benutzer=benutzer)


def arbeitsgang_speichern(antrag, *, bezeichnung, position=None, arbeitsplatz=None, ruestzeit_min=0,
                          stueckzeit_min=0, lohngruppe="", lohnart=Lohnart.AKKORD, ag_id=None, benutzer=None):
    if not (bezeichnung or "").strip():
        raise ECOFehler("Bitte die Bezeichnung des Arbeitsgangs angeben.")
    if lohnart not in Lohnart.values:
        raise ECOFehler(f"Unbekannte Lohnart „{lohnart}“.")
    if arbeitsplatz is not None and not isinstance(arbeitsplatz, Arbeitsplatz):
        raise ECOFehler("Ungültiger Arbeitsplatz.")
    ruest, stueck = _d(ruestzeit_min, "Rüstzeit"), _d(stueckzeit_min, "Vorgabezeit je Stück")
    with transaction.atomic():
        antrag, ap = _entwurf(antrag, "arbeitsplan")
        if ag_id:
            ag = ap.arbeitsgaenge.filter(pk=ag_id).first()
            if ag is None:
                raise ECOFehler("Arbeitsgang nicht gefunden.")
            vorher = f"{ag.bezeichnung} ({_fmt(ag.ruestzeit_min)}/{_fmt(ag.stueckzeit_min)} min)"
        else:
            ag, vorher = Arbeitsgang(arbeitsplan=ap), ""
        if position in (None, ""):
            position = ag.position if ag.pk else (ap.arbeitsgaenge.aggregate(m=Max("position"))["m"] or 0) + 10
        if ap.arbeitsgaenge.filter(position=int(position)).exclude(pk=ag.pk).exists():
            raise ECOFehler(f"AG-Nr. {position} ist im Entwurf bereits vergeben.")
        ag.position, ag.bezeichnung, ag.arbeitsplatz = int(position), bezeichnung.strip()[:200], arbeitsplatz
        ag.ruestzeit_min, ag.stueckzeit_min, ag.lohngruppe, ag.lohnart = ruest, stueck, (lohngruppe or "")[:20], lohnart
        ag.save()
        neu = f"{ag.bezeichnung} ({_fmt(ruest)}/{_fmt(stueck)} min)"
        protokollieren(Aktion.POSITION, f"Arbeitsplan V{ap.version} AG {ag.position}: "
                                        + (f"{vorher} → {neu}" if vorher else f"neu {neu}"),
                       antrag=antrag, benutzer=benutzer)
    return ag


def arbeitsgang_entfernen(antrag, ag_id, benutzer=None):
    with transaction.atomic():
        antrag, ap = _entwurf(antrag, "arbeitsplan")
        ag = ap.arbeitsgaenge.filter(pk=ag_id).first()
        if ag is None:
            raise ECOFehler("Arbeitsgang nicht gefunden.")
        text = f"Arbeitsplan V{ap.version} AG {ag.position} {ag.bezeichnung} entfernt"
        ag.delete()
        protokollieren(Aktion.POSITION, text, antrag=antrag, benutzer=benutzer)


# ------------------------------------------------------------------ Vergleich

def _stl_zeilen(rev):
    if rev is None:
        return {}, {}
    zeilen, zaehler = {}, {}
    for p in rev.positionen.select_related("komponente__einheit").order_by("position", "pk"):
        n = zaehler[p.komponente_id] = zaehler.get(p.komponente_id, 0) + 1
        zeilen[(p.komponente_id, n)] = p
    return zeilen, {"basismenge": rev.basismenge, "bezeichnung": rev.bezeichnung}


def _ap_zeilen(rev):
    if rev is None:
        return {}, {}
    return ({g.position: g for g in rev.arbeitsgaenge.select_related("arbeitsplatz").order_by("position", "pk")},
            {"bezeichnung": rev.bezeichnung})


STL_FELDER = (("position", "Pos."), ("menge", "Menge"), ("bemerkung", "Bemerkung"))
AP_FELDER = (("bezeichnung", "Arbeitsgang"), ("arbeitsplatz", "Arbeitsplatz"), ("ruestzeit_min", "Rüstzeit"),
             ("stueckzeit_min", "Vorgabezeit te"), ("lohngruppe", "Lohngruppe"), ("lohnart", "Lohnart"))


def vergleich(rev_a, rev_b):
    """Vergleicht zwei Revisionen (beide Stücklisten oder beide Arbeitspläne desselben Erzeugnisses; eine darf
    fehlen). Liefert Kopfabweichungen und Zeilen mit Status ``neu``/``entfallen``/``geaendert``/``gleich``."""
    probe = rev_a or rev_b
    if probe is None:
        raise ECOFehler("Bitte mindestens eine Revision angeben.")
    ist_stl = isinstance(probe, Stueckliste)
    for rev in (rev_a, rev_b):
        if rev is not None and isinstance(rev, Stueckliste) != ist_stl:
            raise ECOFehler("Es können nur zwei Stücklisten oder zwei Arbeitspläne verglichen werden.")
    if rev_a is not None and rev_b is not None and rev_a.artikel_id != rev_b.artikel_id:
        raise ECOFehler("Die Revisionen gehören zu unterschiedlichen Erzeugnissen.")
    lesen, felder = (_stl_zeilen, STL_FELDER) if ist_stl else (_ap_zeilen, AP_FELDER)
    za, kopf_a = lesen(rev_a)
    zb, kopf_b = lesen(rev_b)
    kopf = [{"feld": k, "alt": _fmt(kopf_a.get(k)), "neu": _fmt(kopf_b.get(k))}
            for k in (kopf_a.keys() | kopf_b.keys()) if rev_a and rev_b and kopf_a.get(k) != kopf_b.get(k)]
    kopf.sort(key=lambda z: z["feld"])

    def werte(obj):
        if obj is None:
            return {}
        w = {f: getattr(obj, f) for f, _ in felder}
        if ist_stl:
            w["komponente"] = obj.komponente
        else:
            w["arbeitsplatz"] = obj.arbeitsplatz
            w["lohnart"] = obj.get_lohnart_display()
        return w

    zeilen, anzahl = [], {"neu": 0, "entfallen": 0, "geaendert": 0, "gleich": 0}
    schluessel = list(dict.fromkeys(list(za) + list(zb)))
    for s in schluessel:
        a, b = za.get(s), zb.get(s)
        wa, wb = werte(a), werte(b)
        if a is None:
            status, diff = "neu", []
        elif b is None:
            status, diff = "entfallen", []
        else:
            diff = [label for f, label in felder if wa[f] != wb[f]]
            status = "geaendert" if diff else "gleich"
        anzahl[status] += 1
        obj = b or a
        zeilen.append({
            "status": status, "aenderungen": diff,
            "sortierung": (obj.position, s if not ist_stl else s[1]),
            "komponente": obj.komponente if ist_stl else None,
            "position": obj.position,
            "alt": {f: _fmt(v) if not hasattr(v, "pk") else str(v) for f, v in wa.items()},
            "neu": {f: _fmt(v) if not hasattr(v, "pk") else str(v) for f, v in wb.items()},
        })
    zeilen.sort(key=lambda z: z["sortierung"])
    return {"art": "stueckliste" if ist_stl else "arbeitsplan", "a": rev_a, "b": rev_b, "kopf": kopf,
            "zeilen": zeilen, "anzahl": anzahl,
            "unterschiede": anzahl["neu"] + anzahl["entfallen"] + anzahl["geaendert"] + len(kopf)}


def antrag_vergleiche(antrag):
    """Vergleich alt ↔ neu je Revisionsart des Antrags."""
    erg = {}
    if antrag.stueckliste_neu_id:
        erg["stueckliste"] = vergleich(antrag.stueckliste_alt, antrag.stueckliste_neu)
    if antrag.arbeitsplan_neu_id:
        erg["arbeitsplan"] = vergleich(antrag.arbeitsplan_alt, antrag.arbeitsplan_neu)
    return erg


# ------------------------------------------------------------------ Workflow

def beantragen(antrag, benutzer=None, text=""):
    with transaction.atomic():
        antrag = _sperren(antrag)
        _status_pruefen(antrag, AS.ENTWURF)
        if antrag.stueckliste_neu and not antrag.stueckliste_neu.positionen.exists():
            raise ECOFehler("Die neue Stücklistenrevision hat keine Komponenten.")
        if antrag.arbeitsplan_neu and not antrag.arbeitsplan_neu.arbeitsgaenge.exists():
            raise ECOFehler("Die neue Arbeitsplanrevision hat keine Arbeitsgänge.")
        vergleiche = antrag_vergleiche(antrag)
        for art, v in vergleiche.items():
            if v["a"] is not None and not v["unterschiede"]:
                name = "Die Stückliste" if art == "stueckliste" else "Der Arbeitsplan"
                raise ECOFehler(f"{name} unterscheidet sich nicht von der Ausgangsrevision – bitte ändern oder aus "
                                f"dem Antrag entfernen.")
        antrag.status, antrag.beantragt_am, antrag.beantragt_von = AS.BEANTRAGT, timezone.now(), _benutzer(benutzer)
        antrag.save()
        zusammenfassung = "; ".join(
            f"{'Stückliste' if k == 'stueckliste' else 'Arbeitsplan'}: {v['anzahl']['neu']} neu, "
            f"{v['anzahl']['entfallen']} entfallen, {v['anzahl']['geaendert']} geändert"
            for k, v in vergleiche.items())
        protokollieren(Aktion.BEANTRAGT, (text.strip() + " – " if text and text.strip() else "") + zusammenfassung,
                       antrag=antrag, benutzer=benutzer)
        veroeffentlichen("aenderungswesen.beantragt", antrag=antrag, benutzer=benutzer)
    return antrag


def zurueckweisen(antrag, benutzer=None, grund=""):
    if not (grund or "").strip():
        raise ECOFehler("Bitte angeben, was überarbeitet werden soll.")
    with transaction.atomic():
        antrag = _sperren(antrag)
        _status_pruefen(antrag, AS.BEANTRAGT)
        antrag.status, antrag.entscheidung_text = AS.ENTWURF, grund.strip()[:500]
        antrag.save()
        protokollieren(Aktion.ZURUECKGEWIESEN, grund.strip(), antrag=antrag, benutzer=benutzer)
    return antrag


def _nachweis(antrag, benutzer, jetzt, vergleiche):
    zeilen = [
        f"Änderungsantrag {antrag.nummer}: {antrag.titel}",
        f"Erzeugnis: {antrag.artikel.artikelnummer} {antrag.artikel.bezeichnung}",
        f"Grund: {antrag.get_grund_display()} | Priorität: {antrag.get_prioritaet_display()}"
        + (f" | Referenz: {antrag.referenz}" if antrag.referenz else ""),
        f"Gültig ab: {antrag.gueltig_ab:%d.%m.%Y}" + (f" ab Charge {antrag.gueltig_ab_charge}"
                                                       if antrag.gueltig_ab_charge else ""),
        f"Beantragt: {timezone.localtime(antrag.beantragt_am):%d.%m.%Y %H:%M} von {_name(antrag.beantragt_von)}",
        f"Freigegeben: {timezone.localtime(jetzt):%d.%m.%Y %H:%M} von {_name(benutzer)}",
    ]
    for art, v in vergleiche.items():
        name = "Stückliste" if art == "stueckliste" else "Arbeitsplan"
        zeilen.append(f"{name}: V{v['a'].version if v['a'] else '–'} → V{v['b'].version} "
                      f"({v['anzahl']['neu']} neu, {v['anzahl']['entfallen']} entfallen, "
                      f"{v['anzahl']['geaendert']} geändert)")
        for z in v["zeilen"]:
            if z["status"] == "gleich":
                continue
            bez = z["komponente"].artikelnummer if z["komponente"] else z["neu"].get("bezeichnung") or \
                z["alt"].get("bezeichnung")
            if art == "stueckliste":
                detail = f"{z['alt'].get('menge', '–')} → {z['neu'].get('menge', '–')}"
            else:
                detail = (f"{z['alt'].get('ruestzeit_min', '–')}/{z['alt'].get('stueckzeit_min', '–')} → "
                          f"{z['neu'].get('ruestzeit_min', '–')}/{z['neu'].get('stueckzeit_min', '–')} min")
            zeilen.append(f"  {z['status']}: Pos. {z['position']} {bez} {detail}")
        for k in v["kopf"]:
            zeilen.append(f"  Kopf {k['feld']}: {k['alt']} → {k['neu']}")
    return "\n".join(zeilen)


def fa_entwuerfe_umstellen(antrag, benutzer=None):
    """Stellt Fertigungsaufträge im Status „Entwurf“ auf die zu ihrem Starttermin (bzw. Endtermin, sonst heute)
    und ihrer geplanten Charge gültige Revision um, sofern das die neue Revision des Antrags ist. Freigegebene,
    laufende und abgeschlossene Aufträge werden nie verändert."""
    from apps.produktion.models import Fertigungsauftrag

    umgestellt = []
    heute = timezone.localdate()
    qs = Fertigungsauftrag.objects.select_for_update().filter(artikel=antrag.artikel,
                                                              status=Fertigungsauftrag.Status.ENTWURF)
    for fa in qs.order_by("pk"):
        stichtag = fa.starttermin or fa.termin or heute
        felder, texte = [], []
        for feld, neu, sammlung in (("stueckliste", antrag.stueckliste_neu, antrag.artikel.stuecklisten),
                                    ("arbeitsplan", antrag.arbeitsplan_neu, antrag.artikel.arbeitsplaene)):
            if neu is None or getattr(fa, f"{feld}_id") == neu.pk:
                continue
            gueltig = gueltige_revision(sammlung.all(), stichtag, getattr(fa, "charge", ""))
            if gueltig is not None and gueltig.pk == neu.pk:
                alt = getattr(fa, feld)
                setattr(fa, feld, neu)
                felder.append(feld)
                texte.append(f"{neu._meta.verbose_name} V{alt.version if alt else '–'} → V{neu.version}")
        if felder:
            fa.save(update_fields=felder)
            protokollieren(Aktion.FA_UMGESTELLT, f"{fa.nummer}: " + ", ".join(texte), antrag=antrag,
                           benutzer=benutzer)
            umgestellt.append(fa)
    return umgestellt


def freigeben(antrag, benutzer=None, text=""):
    """Gibt den Antrag frei (Vier-Augen-Prinzip) und setzt die neuen Revisionen in Kraft."""
    with transaction.atomic():
        antrag = _sperren(antrag)
        _status_pruefen(antrag, AS.BEANTRAGT)
        b = _benutzer(benutzer)
        if vier_augen_aktiv() and b is not None and b.pk in {antrag.beantragt_von_id, antrag.erstellt_von_id}:
            raise ECOFehler("Vier-Augen-Prinzip: Antragsteller bzw. Ersteller dürfen den Änderungsantrag nicht "
                            "selbst freigeben.")
        heute, jetzt = timezone.localdate(), timezone.now()
        hinweis = ""
        if antrag.gueltig_ab is None or antrag.gueltig_ab < heute:
            if antrag.gueltig_ab is not None:
                hinweis = f" (Gültigkeit {antrag.gueltig_ab:%d.%m.%Y} lag in der Vergangenheit – ab Freigabedatum)"
            antrag.gueltig_ab = heute
        vergleiche = antrag_vergleiche(antrag)
        for rev in (antrag.stueckliste_neu, antrag.arbeitsplan_neu):
            if rev is None:
                continue
            if rev.status != RS.ENTWURF:
                raise ECOFehler(f"{rev} ist kein Entwurf mehr.")
            rev.status, rev.gueltig_ab, rev.gueltig_ab_charge = RS.FREIGEGEBEN, antrag.gueltig_ab, \
                antrag.gueltig_ab_charge
            rev.freigegeben_am, rev.freigegeben_von, rev.aktiv = jetzt, b, True
            rev.save(update_fields=["status", "gueltig_ab", "gueltig_ab_charge", "freigegeben_am",
                                    "freigegeben_von", "aktiv"])
        antrag.nachweis = _nachweis(antrag, benutzer, jetzt, vergleiche)
        antrag.nachweis_pruefsumme = sha256(antrag.nachweis)
        antrag.status, antrag.entschieden_am, antrag.entschieden_von = AS.FREIGEGEBEN, jetzt, b
        antrag.entscheidung_text = (text or "").strip()[:500]
        umgestellt = fa_entwuerfe_umstellen(antrag, benutzer) if antrag.entwuerfe_umstellen else []
        antrag.save()
        protokollieren(Aktion.FREIGEGEBEN,
                       f"Gültig ab {antrag.gueltig_ab:%d.%m.%Y}"
                       + (f", ab Charge {antrag.gueltig_ab_charge}" if antrag.gueltig_ab_charge else "") + hinweis
                       + f"; {len(umgestellt)} FA-Entwurf/-Entwürfe umgestellt; SHA-256 "
                         f"{antrag.nachweis_pruefsumme[:16]}…", antrag=antrag, benutzer=benutzer)
        veroeffentlichen("aenderungswesen.freigegeben", antrag=antrag, umgestellt=umgestellt, benutzer=benutzer)
    return antrag, umgestellt


def _verwerfen(antrag, jetzt):
    for rev in (antrag.stueckliste_neu, antrag.arbeitsplan_neu):
        if rev is not None and rev.status == RS.ENTWURF:
            rev.status, rev.aktiv, rev.freigegeben_am = RS.VERWORFEN, False, None
            rev.save(update_fields=["status", "aktiv", "freigegeben_am"])


def ablehnen(antrag, benutzer=None, grund=""):
    if not (grund or "").strip():
        raise ECOFehler("Bitte einen Ablehnungsgrund angeben.")
    with transaction.atomic():
        antrag = _sperren(antrag)
        _status_pruefen(antrag, AS.BEANTRAGT)
        jetzt = timezone.now()
        _verwerfen(antrag, jetzt)
        antrag.status, antrag.entschieden_am, antrag.entschieden_von = AS.ABGELEHNT, jetzt, _benutzer(benutzer)
        antrag.entscheidung_text = grund.strip()[:500]
        antrag.save()
        protokollieren(Aktion.ABGELEHNT, grund.strip(), antrag=antrag, benutzer=benutzer)
        veroeffentlichen("aenderungswesen.abgelehnt", antrag=antrag, benutzer=benutzer)
    return antrag


def zurueckziehen(antrag, benutzer=None, grund=""):
    with transaction.atomic():
        antrag = _sperren(antrag)
        _status_pruefen(antrag, *Aenderungsantrag.OFFENE_STATI)
        jetzt = timezone.now()
        _verwerfen(antrag, jetzt)
        antrag.status, antrag.entschieden_am, antrag.entschieden_von = AS.ZURUECKGEZOGEN, jetzt, _benutzer(benutzer)
        antrag.entscheidung_text = (grund or "").strip()[:500]
        antrag.save()
        protokollieren(Aktion.ZURUECKGEZOGEN, (grund or "").strip(), antrag=antrag, benutzer=benutzer)
    return antrag


# ------------------------------------------------------------------ Kennzahlen

def kennzahlen():
    seit = timezone.now() - timedelta(days=30)
    z = Aenderungsantrag.objects.aggregate(
        entwurf=Count("pk", filter=Q(status=AS.ENTWURF)),
        beantragt=Count("pk", filter=Q(status=AS.BEANTRAGT)),
        freigegeben_30=Count("pk", filter=Q(status=AS.FREIGEGEBEN, entschieden_am__gte=seit)),
        gesamt=Count("pk"))
    z["erzeugnisse"] = Stueckliste.objects.filter(status=RS.FREIGEGEBEN).values("artikel").union(
        Arbeitsplan.objects.filter(status=RS.FREIGEGEBEN).values("artikel")).count()
    z["kuenftig_gueltig"] = (Stueckliste.objects.filter(status=RS.FREIGEGEBEN, gueltig_ab__gt=timezone.localdate())
                             .count() + Arbeitsplan.objects.filter(status=RS.FREIGEGEBEN,
                                                                   gueltig_ab__gt=timezone.localdate()).count())
    return z
