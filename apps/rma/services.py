"""Fachlogik Retouren/RMA (P5 Feature B1).

Statusmodell::

    ANGELEGT ──genehmigen──▶ GENEHMIGT ──wareneingang──▶ EINGEGANGEN ──entscheiden──▶ GEPRUEFT ──erledigen──▶ ERLEDIGT
       │  └─ablehnen──▶ ABGELEHNT
       └──── stornieren (ANGELEGT/GENEHMIGT) ──▶ STORNIERT

Lagerbewegung „Retoure" = Bewegungen mit ``quelle="rma"`` über ``lager.services.buchen`` (kein neues Enum):
Wareneingang als Zugang in den Sperrbestand (Quarantäne), danach je Position Umbuchung Sperr- → freier Bestand
(Wiedereinlagerung) bzw. Abgang aus dem Sperrbestand (Verschrottung, Rücksendung an Lieferant/Kunde, Reparatur).
Gutschriften laufen ausschließlich über ``vertrieb.services.gutschrift_erstellen`` (Beleg-Hashkette, Fibu-Automatik).
"""
from decimal import ROUND_HALF_UP, Decimal

from dateutil.relativedelta import relativedelta
from django.conf import settings
from django.db import transaction
from django.db.models import Count, Q, Sum
from django.utils import timezone

from apps.core.nummernkreise import naechste_nummer
from apps.lager import services as lager
from apps.lager.models import Bestandsart, LagerFehler, Lagerort

from .models import RMAFehler, Rueckgabe, Rueckgabegrund, Rueckgabeposition, Rueckgabeprotokoll

S = Rueckgabe.Status
E = Rueckgabeposition.Entscheidung
NULL = Decimal("0.00")
QUELLE = "rma"
PROZESS = "rma.genehmigung"
# Positionen, die bei Gutschrift/Ersatz nicht berücksichtigt werden (Ware geht unverändert an den Kunden zurück)
OHNE_LEISTUNG = (E.KUNDE,)


def _d(wert):
    try:
        return Decimal(str(wert)) if wert not in (None, "") else None
    except Exception as exc:  # noqa: BLE001
        raise RMAFehler(f"Ungültige Zahl: {wert}") from exc


def _benutzer(benutzer):
    return benutzer if getattr(benutzer, "pk", None) else None


def _menge(m):
    return f"{m.normalize():f}"


def protokollieren(r, aktion, benutzer=None, vorher="", text="", **daten):
    return Rueckgabeprotokoll.objects.create(
        rueckgabe=r, aktion=aktion, status_vorher=vorher, status_nachher=r.status, benutzer=_benutzer(benutzer),
        text=(text or "")[:500], daten={k: (str(v) if isinstance(v, Decimal) else v) for k, v in daten.items()})


def _sperren(r):
    return Rueckgabe.objects.select_for_update().get(pk=r.pk)


def _status_pruefen(r, erlaubt, aktion):
    if r.status not in erlaubt:
        raise RMAFehler(f"{r} ist {r.get_status_display().lower()} – „{aktion}“ ist nicht möglich.")


def _wechsel(r, neu, aktion, benutzer, text="", felder=(), **daten):
    vorher = r.status
    r.status = neu
    r.save(update_fields=["status", "geaendert_am", *felder])
    protokollieren(r, aktion, benutzer, vorher, text, **daten)
    return r


# ---------------------------------------------------------------- Gewährleistung

def gewaehrleistung_bis(lieferdatum):
    if not lieferdatum:
        return None
    return lieferdatum + relativedelta(months=settings.ERP_RMA_GEWAEHRLEISTUNG_MONATE)


def retourenlager():
    code = (getattr(settings, "ERP_RMA_LAGERORT", "") or "").strip()
    if code:
        ort = Lagerort.objects.filter(code=code, aktiv=True).first()
        if ort:
            return ort
    from apps.vertrieb.services import versandlager

    return versandlager()


# ---------------------------------------------------------------- Antrag

def bereits_retourniert(lieferposition, ausser=None):
    """Menge einer Lieferscheinposition, die schon in (nicht stornierten/abgelehnten) Retouren steckt."""
    qs = Rueckgabeposition.objects.filter(lieferposition=lieferposition).exclude(
        rueckgabe__status__in=(S.STORNIERT, S.ABGELEHNT))
    if ausser is not None:
        qs = qs.exclude(rueckgabe=ausser)
    return qs.aggregate(s=Sum("menge"))["s"] or Decimal(0)


def _preis_lieferposition(lp):
    ap = lp.auftrag_position
    preis = ap.einzelpreis or Decimal(0)
    rabatt = ap.rabatt_prozent or Decimal(0)
    return (preis * (100 - rabatt) / 100).quantize(Decimal("0.0001"), ROUND_HALF_UP)


def _position_aufloesen(eintrag, lieferung, offen):
    """eintrag: dict(grund, menge, lieferposition?|artikel?, charge?|chargennummer?, fehlerbeschreibung?,
    einzelpreis?) → Felder für Rueckgabeposition. ``offen`` = {Lieferposition-ID: noch retournierbare Menge}."""
    from apps.lager.models import Charge

    menge = _d(eintrag.get("menge"))
    if menge is None or menge <= 0:
        raise RMAFehler("Die Rückgabemenge muss größer als 0 sein.")
    grund = eintrag.get("grund")
    if not isinstance(grund, Rueckgabegrund):
        grund = Rueckgabegrund.objects.filter(Q(code=grund) | Q(pk=grund if str(grund).isdigit() else None)).first()
    if grund is None:
        raise RMAFehler("Bitte einen Rückgabegrund angeben.")
    lp = eintrag.get("lieferposition")
    artikel = eintrag.get("artikel")
    charge = eintrag.get("charge")
    if lieferung is not None and lp is None:
        if artikel is None:
            raise RMAFehler("Bitte eine Lieferscheinposition oder einen Artikel angeben.")
        kandidaten = [x for x in lieferung.positionen.all() if x.auftrag_position.artikel_id == artikel.pk
                      and (charge is None or x.charge_id == charge.pk) and offen.get(x.pk, 0) >= menge]
        if not kandidaten:
            raise RMAFehler(f"Artikel {artikel.artikelnummer}{' Charge ' + charge.chargennummer if charge else ''} "
                            f"mit Menge {_menge(menge)} ist auf {lieferung.beleg.nummer} nicht (mehr) retournierbar.")
        lp = kandidaten[0]
    if lp is not None:
        if lieferung is None or lp.lieferung_id != lieferung.pk:
            raise RMAFehler("Die Lieferscheinposition gehört nicht zum gewählten Lieferschein.")
        rest = offen.get(lp.pk, Decimal(0))
        if menge > rest:
            raise RMAFehler(f"Rückgabemenge {_menge(menge)} größer als geliefert bzw. noch retournierbar "
                            f"({_menge(rest)}) – {lp.auftrag_position.artikel.artikelnummer}.")
        offen[lp.pk] = rest - menge
        artikel = lp.auftrag_position.artikel
        if charge is not None and lp.charge_id and charge.pk != lp.charge_id:
            raise RMAFehler(f"Charge {charge.chargennummer} wurde mit dieser Position nicht geliefert.")
        charge = lp.charge or charge
        preis = _d(eintrag.get("einzelpreis"))
        preis = _preis_lieferposition(lp) if preis is None else preis
        einheit = lp.auftrag_position.einheit or artikel.einheit.code
    else:
        if artikel is None:
            raise RMAFehler("Bitte einen Artikel angeben.")
        preis = _d(eintrag.get("einzelpreis"))
        preis = artikel.verkaufspreis if preis is None else preis
        einheit = artikel.einheit.code
    if charge is None and (eintrag.get("chargennummer") or "").strip():
        try:
            charge = lager.charge_holen(artikel, eintrag["chargennummer"])
        except LagerFehler as exc:
            raise RMAFehler(str(exc)) from exc
    if charge is not None and charge.artikel_id != artikel.pk:
        raise RMAFehler(f"Charge {charge.chargennummer} gehört nicht zu Artikel {artikel.artikelnummer}.")
    if artikel.chargenpflicht and charge is None:
        raise RMAFehler(f"Artikel {artikel.artikelnummer} ist chargen-/seriennummernpflichtig – bitte die "
                        "Charge bzw. Seriennummer angeben (Rückverfolgung).")
    if artikel.seriennummernpflicht and menge != 1:
        raise RMAFehler(f"Artikel {artikel.artikelnummer} ist seriennummernpflichtig – je Seriennummer eine "
                        "Position mit Menge 1.")
    if charge is not None and not isinstance(charge, Charge):
        raise RMAFehler("Ungültige Charge.")
    return {"artikel": artikel, "menge": menge, "einheit": einheit, "charge": charge, "lieferposition": lp,
            "grund": grund, "fehlerbeschreibung": (eintrag.get("fehlerbeschreibung") or "").strip()[:300],
            "einzelpreis": preis or Decimal(0)}


def rueckgabe_anlegen(*, positionen, benutzer=None, kunde=None, lieferung=None, auftrag=None, rechnung=None,
                      datum=None, kunde_referenz="", beschreibung=""):
    """Legt einen RMA-Antrag an (Status ANGELEGT). Mit Lieferschein werden Kunde, Auftrag, Rechnung, Lieferdatum,
    Chargen/Seriennummern und Preise aus der Lieferung übernommen und die Menge gegen die Liefermenge geprüft."""
    from apps.vertrieb.services import BERECHENBAR

    if not positionen:
        raise RMAFehler("Eine Retoure braucht mindestens eine Position.")
    datum = datum or timezone.localdate()
    offen = {}
    lieferdatum = None
    if lieferung is not None:
        lieferung = type(lieferung).objects.select_related("auftrag__partner", "beleg", "rechnung").get(
            pk=lieferung.pk)
        if lieferung.status not in BERECHENBAR:
            raise RMAFehler(f"{lieferung} ist nicht gebucht – Retouren nur zu gebuchten Lieferscheinen.")
        if kunde is not None and kunde.pk != lieferung.auftrag.partner_id:
            raise RMAFehler("Der Kunde passt nicht zum Lieferschein.")
        kunde, auftrag = lieferung.auftrag.partner, lieferung.auftrag
        rechnung = rechnung or lieferung.rechnung
        lieferdatum = lieferung.lieferdatum
        for lp in lieferung.positionen.select_related("auftrag_position__artikel__einheit", "charge"):
            offen[lp.pk] = lp.menge - bereits_retourniert(lp)
    if auftrag is not None:
        if kunde is not None and kunde.pk != auftrag.partner_id:
            raise RMAFehler("Der Kunde passt nicht zum Auftrag.")
        kunde = auftrag.partner
    if rechnung is not None:
        if rechnung.belegart != "RECHNUNG":
            raise RMAFehler("Als Rechnungsbezug ist nur eine Ausgangsrechnung möglich.")
        if kunde is not None and kunde.pk != rechnung.partner_id:
            raise RMAFehler("Der Kunde passt nicht zur Rechnung.")
        kunde = rechnung.partner
        lieferdatum = lieferdatum or rechnung.leistungsdatum
    if kunde is None:
        raise RMAFehler("Bitte einen Kunden angeben.")
    if not kunde.ist_kunde:
        raise RMAFehler(f"{kunde.name} ist nicht als Kunde gekennzeichnet.")
    zeilen = [_position_aufloesen(dict(p), lieferung, offen) for p in positionen]
    frist = gewaehrleistung_bis(lieferdatum)
    with transaction.atomic():
        r = Rueckgabe(kunde=kunde, auftrag=auftrag, lieferung=lieferung, rechnung=rechnung, datum=datum,
                      kunde_referenz=(kunde_referenz or "").strip()[:50], beschreibung=(beschreibung or "").strip(),
                      lieferdatum=lieferdatum, gewaehrleistung_bis=frist, kulanz=bool(frist and datum > frist),
                      lagerort=retourenlager(), erstellt_von=_benutzer(benutzer))
        r.nummer = naechste_nummer("RMA", datum)
        r.save()
        wert = NULL
        for i, z in enumerate(zeilen, start=1):
            pos = Rueckgabeposition.objects.create(rueckgabe=r, position=i * 10, **z)
            wert += pos.wert
        r.warenwert = wert
        r.save(update_fields=["warenwert"])
        hinweis = " – außerhalb der Gewährleistung (Kulanz)" if r.kulanz else ""
        protokollieren(r, Rueckgabeprotokoll.Aktion.ANGELEGT, benutzer, "",
                       f"{r.nummer} angelegt: {len(zeilen)} Position(en), Warenwert {wert} €{hinweis}",
                       positionen=len(zeilen), warenwert=wert)
    return r


# ---------------------------------------------------------------- Genehmigung

def genehmigen(rueckgabe, benutzer=None):
    """Genehmigt den Antrag. Ist eine Freigabekette für „rma.genehmigung" aktiv, nur nach deren Genehmigung."""
    with transaction.atomic():
        r = _sperren(rueckgabe)
        _status_pruefen(r, (S.ANGELEGT,), "genehmigen")
        if "apps.workflows" in settings.INSTALLED_APPS:
            from apps.workflows import sperre

            sperre.pruefen(r, PROZESS, RMAFehler, benutzer)
        r.genehmigt_von, r.genehmigt_am = _benutzer(benutzer), timezone.now()
        return _wechsel(r, S.GENEHMIGT, Rueckgabeprotokoll.Aktion.GENEHMIGT, benutzer, f"{r.nummer} genehmigt",
                        felder=("genehmigt_von", "genehmigt_am"))


def ablehnen(rueckgabe, benutzer=None, grund=""):
    if not (grund or "").strip():
        raise RMAFehler("Bitte einen Ablehnungsgrund angeben.")
    with transaction.atomic():
        r = _sperren(rueckgabe)
        _status_pruefen(r, (S.ANGELEGT,), "ablehnen")
        r.genehmigt_von, r.genehmigt_am, r.ablehngrund = _benutzer(benutzer), timezone.now(), grund.strip()[:300]
        return _wechsel(r, S.ABGELEHNT, Rueckgabeprotokoll.Aktion.ABGELEHNT, benutzer, f"Abgelehnt: {grund}",
                        felder=("genehmigt_von", "genehmigt_am", "ablehngrund"))


def stornieren(rueckgabe, benutzer=None, grund=""):
    if not (grund or "").strip():
        raise RMAFehler("Bitte einen Stornogrund angeben.")
    with transaction.atomic():
        r = _sperren(rueckgabe)
        _status_pruefen(r, (S.ANGELEGT, S.GENEHMIGT), "stornieren")
        return _wechsel(r, S.STORNIERT, Rueckgabeprotokoll.Aktion.STORNIERT, benutzer, f"Storniert: {grund}")


# ---------------------------------------------------------------- Wareneingang

def _buchen(art, pos, benutzer, grund, *, von=None, nach=None, preis=None, datum=None):
    r = pos.rueckgabe
    try:
        return lager.buchen(art, pos.artikel, pos.menge, von=von, nach=nach, charge=pos.charge, preis=preis,
                            benutzer=benutzer, quelle=QUELLE, quelle_id=r.pk, beleg_nummer=r.nummer,
                            grund=f"Retoure {r.nummer} Pos. {pos.position}: {grund}", buchungsdatum=datum)
    except LagerFehler as exc:
        raise RMAFehler(f"Pos. {pos.position}: {exc}") from exc


def wareneingang_buchen(rueckgabe, benutzer=None, datum=None, lagerort=None):
    """Bucht die zurückgesandte Ware als Zugang in den Sperrbestand (Quarantäne) des Retourenlagers – je Position
    mit Charge/Seriennummer und dem Bewertungspreis des ursprünglichen Warenausgangs."""
    datum = datum or timezone.localdate()
    with transaction.atomic():
        r = _sperren(rueckgabe)
        _status_pruefen(r, (S.GENEHMIGT,), "Wareneingang buchen")
        ort = lagerort or r.lagerort or retourenlager()
        if ort is None:
            raise RMAFehler("Kein Retourenlager gefunden (Einstellung ERP_RMA_LAGERORT bzw. Versandlager).")
        for pos in r.positionen.select_related("artikel__einheit", "charge", "lieferposition__lagerbewegung"):
            pos.rueckgabe = r
            bew = pos.lieferposition.lagerbewegung if pos.lieferposition_id else None
            pos.bewegung_eingang = _buchen(lager.Art.ZUGANG, pos, benutzer, f"Wareneingang Retoure ({pos.grund})",
                                           nach=(ort, None, Bestandsart.GESPERRT),
                                           preis=bew.bewertungspreis if bew else None, datum=datum)
            pos.save(update_fields=["bewegung_eingang"])
        r.lagerort, r.eingegangen_am = ort, datum
        return _wechsel(r, S.EINGEGANGEN, Rueckgabeprotokoll.Aktion.EINGANG, benutzer,
                        f"Wareneingang in den Sperrbestand {ort.code} gebucht", felder=("lagerort", "eingegangen_am"))


# ---------------------------------------------------------------- Prüfung / Entscheidung

def befund_erfassen(position, befund, benutzer=None):
    with transaction.atomic():
        r = _sperren(position.rueckgabe)
        _status_pruefen(r, (S.EINGEGANGEN,), "Befund erfassen")
        Rueckgabeposition.objects.filter(pk=position.pk).update(befund=(befund or "").strip())
        protokollieren(r, Rueckgabeprotokoll.Aktion.BEFUND, benutzer, r.status,
                       f"Befund Pos. {position.position}: {(befund or '').strip()[:400]}")
    position.befund = (befund or "").strip()
    return position


def regress_lieferant(pos):
    """Vorschlag für den Regress-Lieferanten: Lieferant der Charge, sonst Hauptlieferant des Artikels."""
    if pos.charge_id and pos.charge.lieferant_id:
        return pos.charge.lieferant
    from apps.einkauf.models import Lieferantenartikel

    la = Lieferantenartikel.objects.filter(artikel=pos.artikel, hauptlieferant=True).select_related(
        "lieferant").first()
    return la.lieferant if la else None


def _reklamation(pos, lieferant, benutzer):
    from apps.qualitaet import services as qs
    from apps.qualitaet.models import Abweichung, QualitaetFehler

    r = pos.rueckgabe
    try:
        return qs.abweichung_anlegen(
            lieferant=lieferant, titel=f"Kundenretoure {r.nummer}: {pos.artikel.artikelnummer} – {pos.grund}",
            benutzer=benutzer, art=Abweichung.Art.QUALITAET, artikel=pos.artikel, charge=pos.charge,
            menge_betroffen=pos.menge, einheit=pos.einheit, forderung=Abweichung.Forderung.GUTSCHRIFT,
            beschreibung=(f"Kundenreklamation {r.nummer} ({r.kunde.name}), Pos. {pos.position}.\n"
                          f"Grund: {pos.grund}. {pos.fehlerbeschreibung}\nBefund: {pos.befund}").strip())
    except QualitaetFehler as exc:
        raise RMAFehler(f"Pos. {pos.position}: Lieferantenreklamation nicht möglich – {exc}") from exc


def entscheiden(rueckgabe, entscheidungen, benutzer=None):
    """Entscheidung je Position (``{Position-ID: Entscheidung}`` oder ``{Position-ID: (Entscheidung, Lieferant)}``)
    mit Lagerbuchung aus dem Sperrbestand; alle Positionen müssen entschieden werden → GEPRUEFT."""
    with transaction.atomic():
        r = _sperren(rueckgabe)
        _status_pruefen(r, (S.EINGEGANGEN,), "entscheiden")
        positionen = list(r.positionen.select_related("artikel__einheit", "charge__lieferant", "grund"))
        werte = {str(k): v for k, v in (entscheidungen or {}).items()}
        fehlend = [p.position for p in positionen if not werte.get(str(p.pk))]
        if fehlend:
            raise RMAFehler("Bitte für alle Positionen eine Entscheidung treffen (fehlt: Pos. "
                            f"{', '.join(map(str, fehlend))}).")
        ort = r.lagerort
        sperr = (ort, None, Bestandsart.GESPERRT)
        zusammenfassung = {}
        for pos in positionen:
            pos.rueckgabe = r
            wert = werte[str(pos.pk)]
            ent, lieferant = (wert if isinstance(wert, (tuple, list)) else (wert, None))
            if ent not in E.values:
                raise RMAFehler(f"Pos. {pos.position}: unbekannte Entscheidung „{ent}“.")
            felder = ["entscheidung"]
            if ent == E.LAGER:
                pos.bewegung_entscheidung = _buchen(lager.Art.UMBUCHUNG, pos, benutzer, "Wiedereinlagerung",
                                                    von=sperr, nach=(ort, None, Bestandsart.FREI))
            elif ent == E.VERSCHROTTUNG:
                pos.bewegung_entscheidung = _buchen(lager.Art.ABGANG, pos, benutzer, "Verschrottung", von=sperr)
            elif ent == E.KUNDE:
                pos.bewegung_entscheidung = _buchen(lager.Art.ABGANG, pos, benutzer, "Rücksendung an den Kunden",
                                                    von=sperr)
            elif ent == E.LIEFERANT:
                lieferant = lieferant or regress_lieferant(pos)
                if lieferant is None:
                    raise RMAFehler(f"Pos. {pos.position}: Bitte den Lieferanten für den Regress angeben.")
                pos.lieferant = lieferant
                pos.abweichung = _reklamation(pos, lieferant, benutzer)
                pos.bewegung_entscheidung = _buchen(lager.Art.ABGANG, pos, benutzer,
                                                    f"Rücksendung an Lieferant ({pos.abweichung.nummer})", von=sperr)
                felder += ["lieferant", "abweichung"]
            pos.entscheidung = ent
            if pos.bewegung_entscheidung_id:
                felder.append("bewegung_entscheidung")
            pos.save(update_fields=felder)
            zusammenfassung[str(pos.position)] = ent
        r.geprueft_am = timezone.now()
        text = "Prüfung abgeschlossen: " + ", ".join(f"Pos. {k} {E(v).label}" for k, v in zusammenfassung.items())
        return _wechsel(r, S.GEPRUEFT, Rueckgabeprotokoll.Aktion.GEPRUEFT, benutzer, text,
                        felder=("geprueft_am",), entscheidungen=zusammenfassung)


# ---------------------------------------------------------------- Erledigung

def gutschrift_mengen(r, rechnung, positionen):
    """Ordnet die gutzuschreibenden RMA-Mengen den Rechnungspositionen (gleicher Artikel) zu → {BelegPosition: Menge}."""
    rest = {}
    for p in rechnung.positionen.exclude(artikel=None).order_by("position"):
        rest[p.pk] = [p, p.menge]
    mengen = {}
    for pos in positionen:
        offen = pos.menge
        for pk, (bp, frei) in rest.items():
            if offen <= 0:
                break
            if bp.artikel_id != pos.artikel_id or frei <= 0:
                continue
            nimm = min(offen, frei)
            mengen[pk] = mengen.get(pk, Decimal(0)) + nimm
            rest[pk][1] -= nimm
            offen -= nimm
        if offen > 0:
            raise RMAFehler(f"Pos. {pos.position}: {pos.artikel.artikelnummer} ist auf Rechnung {rechnung.nummer} "
                            f"nicht in ausreichender Menge berechnet ({_menge(offen)} fehlen).")
    return mengen


def erledigen(rueckgabe, art, benutzer=None, bemerkung="", kosten=None):
    """Schließt die Retoure ab: Gutschrift (bestehender Belegweg inkl. Fibu-Buchung), Ersatzlieferung (neuer
    Kundenauftrag zum Preis 0), Reparatur (Abgang der nachgearbeiteten Ware an den Kunden) oder Ablehnung."""
    A = Rueckgabe.Erledigungsart
    if art not in A.values:
        raise RMAFehler(f"Unbekannte Erledigungsart „{art}“.")
    if art == A.ABLEHNUNG and not (bemerkung or "").strip():
        raise RMAFehler("Bitte die Ablehnung begründen.")
    kosten = _d(kosten)
    if kosten is not None and kosten < 0:
        raise RMAFehler("Die Kosten dürfen nicht negativ sein.")
    with transaction.atomic():
        r = _sperren(rueckgabe)
        _status_pruefen(r, (S.GEPRUEFT,), "erledigen")
        positionen = list(r.positionen.select_related("artikel__einheit", "charge", "grund"))
        leistung = [p for p in positionen if p.entscheidung not in OHNE_LEISTUNG]
        felder = ["erledigungsart", "bemerkung", "erledigt_am"]
        text = A(art).label
        if art == A.GUTSCHRIFT:
            from apps.vertrieb import services as vt
            from apps.vertrieb.models import VertriebFehler

            rechnung = r.rechnung or (r.lieferung.rechnung if r.lieferung_id else None)
            if rechnung is None:
                raise RMAFehler("Für eine Gutschrift wird eine Rechnung benötigt – der Lieferschein ist noch nicht "
                                "berechnet bzw. keine Rechnung zugeordnet.")
            if not leistung:
                raise RMAFehler("Keine gutzuschreibenden Positionen (alle gehen an den Kunden zurück).")
            mengen = gutschrift_mengen(r, rechnung, leistung)
            try:
                gs = vt.gutschrift_erstellen(rechnung, benutzer, mengen={k: v for k, v in mengen.items()},
                                             grund=f"Retoure {r.nummer}" + (f" – {bemerkung}" if bemerkung else ""))
            except VertriebFehler as exc:
                raise RMAFehler(str(exc)) from exc
            r.rechnung, r.gutschrift, r.gutschrift_betrag = rechnung, gs, gs.summe_netto
            felder += ["rechnung", "gutschrift", "gutschrift_betrag"]
            text = f"Gutschrift {gs.nummer} über {gs.summe_netto} € netto"
        elif art == A.ERSATZ:
            from apps.vertrieb import services as vt
            from apps.vertrieb.models import VertriebFehler

            if not leistung:
                raise RMAFehler("Keine Positionen für eine Ersatzlieferung.")
            try:
                auftrag = vt.auftrag_anlegen(
                    r.kunde, [{"artikel": p.artikel, "menge": p.menge, "einzelpreis": Decimal(0),
                               "rabatt_prozent": Decimal(0),
                               "bezeichnung": f"{p.artikel.bezeichnung} – Ersatz zu Retoure {r.nummer} "
                                              f"Pos. {p.position}"[:300]}
                              for p in leistung],
                    benutzer, ihre_referenz=(r.kunde_referenz or r.nummer)[:100],
                    bemerkung=f"Kostenlose Ersatzlieferung zu Retoure {r.nummer}")
            except VertriebFehler as exc:
                raise RMAFehler(str(exc)) from exc
            r.ersatzauftrag = auftrag
            felder.append("ersatzauftrag")
            text = f"Ersatzlieferung: Auftrag {auftrag.nummer or auftrag.pk} angelegt"
        elif art == A.REPARATUR:
            reparatur = [p for p in positionen if p.entscheidung == E.NACHARBEIT]
            if not reparatur:
                raise RMAFehler("Reparatur setzt mindestens eine Position mit Entscheidung „Nacharbeit“ voraus.")
            for pos in reparatur:
                pos.rueckgabe = r
                pos.bewegung_erledigung = _buchen(lager.Art.ABGANG, pos, benutzer,
                                                  "Reparatur – Rücksendung an den Kunden",
                                                  von=(r.lagerort, None, Bestandsart.GESPERRT))
                pos.save(update_fields=["bewegung_erledigung"])
            text = f"Reparatur: {len(reparatur)} Position(en) an den Kunden zurückgesandt"
        else:
            r.ablehngrund = bemerkung.strip()[:300]
            felder.append("ablehngrund")
            text = f"Abgelehnt nach Prüfung: {bemerkung}"
        if kosten is not None:
            r.kosten = kosten
            felder.append("kosten")
        r.erledigungsart, r.bemerkung, r.erledigt_am = art, (bemerkung or "").strip(), timezone.now()
        return _wechsel(r, S.ERLEDIGT, Rueckgabeprotokoll.Aktion.ERLEDIGT, benutzer, text, felder=felder,
                        erledigungsart=art, kosten=r.kosten, gutschrift=r.gutschrift_betrag)


# ---------------------------------------------------------------- Statistik

ZAEHLEN = Q(rueckgabe__status__in=(S.ANGELEGT, S.GENEHMIGT, S.EINGEGANGEN, S.GEPRUEFT, S.ERLEDIGT))


def _quote(teil, basis):
    if not basis:
        return None
    return (Decimal(teil) * 100 / Decimal(basis)).quantize(Decimal("0.1"), ROUND_HALF_UP)


def _positionen(von, bis, kunde=None, artikel=None):
    qs = Rueckgabeposition.objects.filter(ZAEHLEN, rueckgabe__datum__gte=von, rueckgabe__datum__lte=bis)
    if kunde is not None:
        qs = qs.filter(rueckgabe__kunde=kunde)
    if artikel is not None:
        qs = qs.filter(artikel=artikel)
    return qs


def _geliefert(von, bis, kunde=None, artikel=None):
    from apps.vertrieb.models import LieferPosition
    from apps.vertrieb.services import BERECHENBAR

    qs = LieferPosition.objects.filter(lieferung__status__in=BERECHENBAR, lieferung__lieferdatum__gte=von,
                                       lieferung__lieferdatum__lte=bis)
    if kunde is not None:
        qs = qs.filter(lieferung__auftrag__partner=kunde)
    if artikel is not None:
        qs = qs.filter(auftrag_position__artikel=artikel)
    return qs


def quote_je_artikel(von, bis, kunde=None, artikel=None):
    """Rückgabequote je Artikel = retournierte Menge / gelieferte Menge im Zeitraum (in %)."""
    geliefert = {z["auftrag_position__artikel"]: z["m"] for z in _geliefert(von, bis, kunde, artikel).values(
        "auftrag_position__artikel").annotate(m=Sum("menge"))}
    zeilen = []
    for z in _positionen(von, bis, kunde, artikel).values("artikel", "artikel__artikelnummer",
                                                          "artikel__bezeichnung").annotate(
            m=Sum("menge"), n=Count("rueckgabe", distinct=True)).order_by("artikel__artikelnummer"):
        g = geliefert.get(z["artikel"]) or Decimal(0)
        zeilen.append({"artikel_id": z["artikel"], "artikelnummer": z["artikel__artikelnummer"],
                       "bezeichnung": z["artikel__bezeichnung"], "retourniert": z["m"], "geliefert": g,
                       "quote": _quote(z["m"], g), "rueckgaben": z["n"]})
    return zeilen


def quote_je_kunde(von, bis, kunde=None):
    """Retouren je Kunde: Anzahl, retournierte/gelieferte Menge (Quote), Warenwert, Gutschriften und Kosten."""
    from apps.vertrieb.models import Lieferung
    from apps.vertrieb.services import BERECHENBAR

    geliefert = {z["lieferung__auftrag__partner"]: z["m"] for z in _geliefert(von, bis, kunde).values(
        "lieferung__auftrag__partner").annotate(m=Sum("menge"))}
    lqs = Lieferung.objects.filter(status__in=BERECHENBAR, lieferdatum__gte=von, lieferdatum__lte=bis)
    if kunde is not None:
        lqs = lqs.filter(auftrag__partner=kunde)
    lieferungen = dict(lqs.values("auftrag__partner").annotate(n=Count("pk")).values_list("auftrag__partner", "n"))
    mengen = dict(_positionen(von, bis, kunde).values("rueckgabe__kunde").annotate(m=Sum("menge")).values_list(
        "rueckgabe__kunde", "m"))
    rqs = Rueckgabe.objects.exclude(status__in=(S.STORNIERT, S.ABGELEHNT)).filter(datum__gte=von, datum__lte=bis)
    if kunde is not None:
        rqs = rqs.filter(kunde=kunde)
    zeilen = []
    for z in rqs.values("kunde", "kunde__nummer", "kunde__name").annotate(
            n=Count("pk"), wert=Sum("warenwert"), gs=Sum("gutschrift_betrag"), kosten=Sum("kosten")).order_by(
            "kunde__name"):
        m, g = mengen.get(z["kunde"]) or Decimal(0), geliefert.get(z["kunde"]) or Decimal(0)
        zeilen.append({"kunde_id": z["kunde"], "kundennummer": z["kunde__nummer"], "kunde": z["kunde__name"],
                       "rueckgaben": z["n"], "lieferungen": lieferungen.get(z["kunde"], 0), "retourniert": m,
                       "geliefert": g, "quote": _quote(m, g), "warenwert": z["wert"] or NULL,
                       "gutschrift": z["gs"] or NULL, "kosten": z["kosten"] or NULL})
    return zeilen


def gruende(von, bis, kunde=None, artikel=None):
    """Verteilung der Rückgabegründe (Positionen, Menge, Anteil an allen Positionen, Warenwert)."""
    zeilen = list(_positionen(von, bis, kunde, artikel).values("grund__code", "grund__bezeichnung").annotate(
        n=Count("pk"), m=Sum("menge")).order_by("-n", "grund__bezeichnung"))
    werte = {}
    for p in _positionen(von, bis, kunde, artikel).only("grund_id", "menge", "einzelpreis").select_related("grund"):
        werte[p.grund.code] = werte.get(p.grund.code, NULL) + p.wert
    gesamt = sum(z["n"] for z in zeilen)
    return [{"code": z["grund__code"], "grund": z["grund__bezeichnung"], "positionen": z["n"], "menge": z["m"],
             "anteil": _quote(z["n"], gesamt), "warenwert": werte.get(z["grund__code"], NULL)} for z in zeilen]


def kennzahlen(von, bis):
    """Kopfzahlen für Übersicht und Dashboard."""
    rqs = Rueckgabe.objects.filter(datum__gte=von, datum__lte=bis).exclude(status__in=(S.STORNIERT, S.ABGELEHNT))
    k = rqs.aggregate(n=Count("pk"), wert=Sum("warenwert"), gs=Sum("gutschrift_betrag"), kosten=Sum("kosten"))
    geliefert = _geliefert(von, bis).aggregate(m=Sum("menge"))["m"] or Decimal(0)
    retourniert = _positionen(von, bis).aggregate(m=Sum("menge"))["m"] or Decimal(0)
    offen = Rueckgabe.objects.filter(status__in=Rueckgabe.OFFENE_STATI).values("status").annotate(n=Count("pk"))
    return {"rueckgaben": k["n"], "warenwert": k["wert"] or NULL, "gutschrift": k["gs"] or NULL,
            "kosten": k["kosten"] or NULL, "geliefert": geliefert, "retourniert": retourniert,
            "quote": _quote(retourniert, geliefert), "offen": {z["status"]: z["n"] for z in offen}}


def standard_zeitraum(heute=None):
    heute = heute or timezone.localdate()
    return heute - relativedelta(months=12) + relativedelta(days=1), heute
