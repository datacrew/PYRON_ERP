"""Inventur-Ausbau (Feature B2): Anlage, Zählaufträge, Zählung per Scan, Zweitzählung, Freigabe, Bewertung.

Ablauf und Rechte
* Anlegen (Recht lager „anlegen“): Positionen aus dem Buchbestand des Lagerorts (optional Zone/Artikelbereich),
  gruppiert in Zählaufträge je Zone.
* Zählen (Recht lager „aendern“): Erstzählung; weicht sie vom Buchbestand stärker als die Toleranz ab, wird eine
  Zweitzählung ausgelöst. Maßgeblich ist die Zweitzählung. Bei Blindzählung sehen Zähler keinen Buchbestand.
* Zählung abschließen (Recht „aendern“) → Status „Zur Freigabe“.
* Freigeben (Recht „freigeben“): bewertet zum Bestandspreis (gleitender Ø) und bucht die Differenzen als
  Inventurkorrektur ins unveränderliche Lagerjournal. Zurückweisen (ebenfalls „freigeben“) öffnet die Zählung wieder.
* Stornieren (Recht „loeschen“): nur ohne Buchung.

Bestandsbuchungen während der Zählung (je Inventur einstellbar)
* SPERRE: `services.buchen()` weist Bewegungen im Umfang der Inventur ab (außer Inventurbuchungen).
* FORTSCHREIBUNG: Bewegungen bleiben erlaubt. Zu jeder Zählung wird der Buchbestand gemerkt; gebucht wird
  Differenz = Zählmenge − Buchbestand bei Zählung, gegen den aktuellen Bestand (Bewegungen nach der Zählung
  werden dadurch fortgeschrieben).

Jeder Schritt erzeugt einen Eintrag im unveränderlichen `InventurProtokoll`.
"""
from decimal import ROUND_HALF_UP, Decimal

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.core.events import veroeffentlichen
from apps.core.nummernkreise import naechste_nummer
from apps.stammdaten.models import Artikel

from .models import (
    ArtikelLager, Bestand, Bestandsart, Charge, Inventur, InventurPosition, InventurProtokoll, Lagerbewegung,
    LagerFehler, Lagerplatz, Zaehlauftrag,
)

P = InventurProtokoll.Aktion
S = Inventur.Status
ZWEI = Decimal("0.01")


def offene_zaehlung_q(prefix=""):
    """Positionen, bei denen noch eine Zählung fehlt (Erstzählung oder ausgelöste Zweitzählung)."""
    return Q(**{f"{prefix}zaehlung1__isnull": True}) | Q(**{f"{prefix}zweitzaehlung_noetig": True,
                                                            f"{prefix}zaehlung2__isnull": True})


OFFENE_ZAEHLUNG = offene_zaehlung_q()


def _benutzer(benutzer):
    return benutzer if getattr(benutzer, "pk", None) else None


def _d(wert):
    try:
        return Decimal(str(wert).replace(",", ".")) if wert not in (None, "") else None
    except Exception as exc:  # noqa: BLE001 – ungültige Eingabe → fachlicher Fehler
        raise LagerFehler(f"Ungültige Menge „{wert}“.") from exc


def _txt(menge):
    return f"{Decimal(menge).normalize():f}" if menge is not None else ""


def protokollieren(inv, aktion, benutzer=None, position=None, **felder):
    felder["text"] = (felder.get("text") or "")[:300]
    return InventurProtokoll.objects.create(inventur=inv, position=position, aktion=aktion,
                                            benutzer=_benutzer(benutzer), **felder)


def buchbestand(inv, artikel_id, lagerplatz_id, charge_id, bestandsart):
    return Bestand.objects.filter(
        artikel_id=artikel_id, lagerort_id=inv.lagerort_id, lagerplatz_id=lagerplatz_id, charge_id=charge_id,
        bestandsart=bestandsart).values_list("menge", flat=True).first() or Decimal(0)


def _ueberschneidung(a_zone, a_praefix, b_zone, b_praefix):
    zone = not a_zone or not b_zone or a_zone == b_zone
    praefix = not a_praefix or not b_praefix or a_praefix.startswith(b_praefix) or b_praefix.startswith(a_praefix)
    return zone and praefix


# ---------------------------------------------------------------- Anlage

def anlegen(lagerort, stichtag=None, bezeichnung="", benutzer=None, *, art=Inventur.Art.STICHTAG, zone="",
            artikel_praefix="", verfahren=Inventur.Verfahren.FORTSCHREIBUNG, blindzaehlung=True, zweitzaehlung=True,
            toleranz_prozent=0, zweitzaehlung_anderer_zaehler=False, auftraege_je_zone=True):
    """Legt eine Inventur mit Zählpositionen (Bestände > 0 im Umfang) und Zählaufträgen je Zone an."""
    zone, artikel_praefix = (zone or "").strip(), (artikel_praefix or "").strip()
    toleranz = _d(toleranz_prozent) or Decimal(0)
    if toleranz < 0:
        raise LagerFehler("Die Toleranz darf nicht negativ sein.")
    with transaction.atomic():
        for andere in Inventur.objects.select_for_update().filter(lagerort=lagerort, status__in=[S.OFFEN, S.FREIGABE]):
            if _ueberschneidung(zone, artikel_praefix, andere.zone, andere.artikel_praefix):
                raise LagerFehler(f"Für diesen Bereich läuft bereits {andere} – bitte zuerst abschließen oder "
                                  f"stornieren.")
        stichtag = stichtag or timezone.localdate()
        inv = Inventur.objects.create(
            nummer=naechste_nummer("INVENTUR", stichtag), art=art, lagerort=lagerort, zone=zone,
            artikel_praefix=artikel_praefix, stichtag=stichtag, bezeichnung=bezeichnung, verfahren=verfahren,
            blindzaehlung=blindzaehlung, zweitzaehlung=zweitzaehlung, toleranz_prozent=toleranz,
            zweitzaehlung_anderer_zaehler=zweitzaehlung_anderer_zaehler, erstellt_von=_benutzer(benutzer))
        bestaende = Bestand.objects.filter(lagerort=lagerort, menge__gt=0).select_related("lagerplatz", "artikel")
        if zone:
            bestaende = bestaende.filter(lagerplatz__zone=zone)
        if artikel_praefix:
            bestaende = bestaende.filter(artikel__artikelnummer__startswith=artikel_praefix)
        bestaende = list(bestaende.order_by("lagerplatz__code", "artikel__artikelnummer", "pk"))

        def schluessel(b):
            return (b.lagerplatz.zone if b.lagerplatz_id else "") if auftraege_je_zone else zone

        zonen = sorted({schluessel(b) for b in bestaende} or {zone}, key=lambda z: (z == "", z))
        auftraege = {}
        for nr, z in enumerate(zonen, 1):
            text = f"Zone {z}" if z else ("Ohne Zone" if auftraege_je_zone and len(zonen) > 1 else "Gesamt")
            auftraege[z] = Zaehlauftrag.objects.create(inventur=inv, nummer=nr, bezeichnung=text, zone=z)
        InventurPosition.objects.bulk_create([
            InventurPosition(inventur=inv, zaehlauftrag=auftraege[schluessel(b)], artikel_id=b.artikel_id,
                             lagerplatz_id=b.lagerplatz_id, charge_id=b.charge_id, bestandsart=b.bestandsart,
                             sollmenge=b.menge) for b in bestaende])
        protokollieren(inv, P.ANGELEGT, benutzer, text=(
            f"{inv.get_art_display()}, {len(bestaende)} Positionen, {len(auftraege)} Zählauftrag/-aufträge; "
            f"{inv.get_verfahren_display()}; Blindzählung {'ja' if blindzaehlung else 'nein'}; Zweitzählung "
            f"{'ab ' + _txt(toleranz) + ' % Abweichung' if zweitzaehlung else 'aus'}"
            f"{'; Zone ' + zone if zone else ''}{'; Artikel ' + artikel_praefix + '…' if artikel_praefix else ''}"))
    return inv


# ---------------------------------------------------------------- Zählen

def _offen_pruefen(inv):
    if inv.status != S.OFFEN:
        raise LagerFehler(f"{inv} ist nicht in Zählung ({inv.get_status_display()}).")


def _ausserhalb_toleranz(menge, soll, toleranz):
    abweichung = abs(menge - soll)
    if not abweichung:
        return False
    return abweichung > soll * (toleranz or 0) / 100


def zaehlen(position, menge, benutzer=None, *, addieren=False):
    """Erfasst eine Zählung. Nächste Zählung: Erstzählung, nach Auslöser die Zweitzählung; bereits erfasste
    Zählungen werden korrigiert (jede Erfassung bleibt im Protokoll). `addieren` addiert zur bisherigen Menge."""
    menge = _d(menge)
    if menge is None or menge < 0:
        raise LagerFehler("Bitte eine Zählmenge ≥ 0 angeben.")
    with transaction.atomic():
        pos = (InventurPosition.objects.select_for_update(of=("self",))
               .select_related("inventur", "artikel", "zaehlauftrag").get(pk=position.pk))
        inv = pos.inventur
        _offen_pruefen(inv)
        if pos.zaehlauftrag_id and pos.zaehlauftrag.status == Zaehlauftrag.Status.ABGESCHLOSSEN:
            raise LagerFehler(f"Zählauftrag {pos.zaehlauftrag} ist abgeschlossen.")
        nr = 2 if pos.zweitzaehlung_noetig else 1
        alt = getattr(pos, f"zaehlung{nr}")
        if addieren and alt is not None:
            menge += alt
        if pos.artikel.seriennummernpflicht and menge not in (0, 1):
            raise LagerFehler(f"{pos.artikel.artikelnummer} ist seriennummernpflichtig – je Seriennummer 0 oder 1.")
        if nr == 2 and inv.zweitzaehlung_anderer_zaehler and _benutzer(benutzer) \
                and pos.zaehlung1_von_id == benutzer.pk:
            raise LagerFehler("Die Zweitzählung muss eine andere Person als die Erstzählung erfassen.")
        soll = buchbestand(inv, pos.artikel_id, pos.lagerplatz_id, pos.charge_id, pos.bestandsart)
        setattr(pos, f"zaehlung{nr}", menge)
        setattr(pos, f"zaehlung{nr}_von", _benutzer(benutzer))
        setattr(pos, f"zaehlung{nr}_am", timezone.now())
        pos.istmenge, pos.soll_bei_zaehlung = menge, soll
        protokollieren(inv, P.GEZAEHLT, benutzer, pos, zaehlung=nr, menge=menge, sollmenge=soll,
                       text=("Korrektur" if alt is not None else "") + (" (addiert)" if addieren else ""))
        if nr == 1 and inv.zweitzaehlung and _ausserhalb_toleranz(menge, soll, inv.toleranz_prozent):
            pos.zweitzaehlung_noetig = True
            protokollieren(inv, P.ZWEITZAEHLUNG, benutzer, pos, zaehlung=1, menge=menge, sollmenge=soll,
                           text=f"Abweichung {_txt(menge - soll)} außerhalb der Toleranz "
                                f"{_txt(inv.toleranz_prozent)} %")
        pos.save()
    return pos


def scan_aufloesen(inv, code, lagerplatz=None):
    """Ordnet einen gescannten Code zu: Zähletikett (INVP-…), Lagerplatz, Charge/Seriennummer, Artikelnummer oder
    EAN. Liefert dict(typ, lagerplatz, artikel, charge, positionen)."""
    code = (code or "").strip()
    if not code:
        raise LagerFehler("Bitte einen Code scannen oder eingeben.")
    qs = inv.positionen.select_related("artikel__einheit", "lagerplatz", "charge", "zaehlauftrag")
    ergebnis = {"typ": "", "lagerplatz": lagerplatz, "artikel": None, "charge": None, "positionen": []}
    if code.upper().startswith("INVP-") and code[5:].isdigit():
        pos = qs.filter(pk=int(code[5:])).first()
        if pos is None:
            raise LagerFehler(f"Zähletikett {code} gehört nicht zu {inv}.")
        return ergebnis | {"typ": "position", "lagerplatz": pos.lagerplatz, "artikel": pos.artikel,
                           "charge": pos.charge, "positionen": [pos]}
    platz = Lagerplatz.objects.filter(lagerort_id=inv.lagerort_id, code__iexact=code).first()
    if platz:
        return ergebnis | {"typ": "lagerplatz", "lagerplatz": platz,
                           "positionen": list(qs.filter(lagerplatz=platz))}
    if lagerplatz is not None:
        qs = qs.filter(lagerplatz=lagerplatz)
    chargen = list(Charge.objects.select_related("artikel__einheit").filter(chargennummer=code)[:2])
    if len(chargen) == 1:
        c = chargen[0]
        return ergebnis | {"typ": "charge", "artikel": c.artikel, "charge": c,
                           "positionen": list(qs.filter(charge=c))}
    artikel = Artikel.objects.select_related("einheit").filter(Q(artikelnummer__iexact=code) | Q(ean=code)).first()
    if artikel:
        return ergebnis | {"typ": "artikel", "artikel": artikel, "positionen": list(qs.filter(artikel=artikel))}
    if len(chargen) > 1:
        raise LagerFehler(f"Charge {code} ist mehrdeutig – bitte zuerst den Artikel scannen.")
    raise LagerFehler(f"Code „{code}“ nicht erkannt (weder Zähletikett, Lagerplatz, Charge noch Artikel).")


def nachtragen(inv, artikel, lagerplatz=None, chargennummer="", benutzer=None, bestandsart=Bestandsart.FREI):
    """Position für beim Zählen gefundene Ware anlegen (Buchbestand zum Zeitpunkt, meist 0)."""
    from .services import charge_holen

    inv = Inventur.objects.get(pk=inv.pk)
    _offen_pruefen(inv)
    if lagerplatz is not None and lagerplatz.lagerort_id != inv.lagerort_id:
        raise LagerFehler(f"Lagerplatz {lagerplatz} gehört nicht zu Lagerort {inv.lagerort.code}.")
    if not inv.deckt(lagerplatz.zone if lagerplatz else "", artikel.artikelnummer):
        raise LagerFehler(f"Artikel/Platz liegt außerhalb des Umfangs von {inv}.")
    if (artikel.chargenpflicht or artikel.seriennummernpflicht) and not (chargennummer or "").strip():
        raise LagerFehler(f"{artikel.artikelnummer} ist chargen-/seriennummernpflichtig – bitte Charge angeben.")
    charge = charge_holen(artikel, chargennummer, anlegen=True)
    with transaction.atomic():
        vorhanden = inv.positionen.filter(artikel=artikel, lagerplatz=lagerplatz, charge=charge,
                                          bestandsart=bestandsart).first()
        if vorhanden:
            return vorhanden
        zone = lagerplatz.zone if lagerplatz else ""
        auftraege = list(inv.auftraege.filter(status=Zaehlauftrag.Status.OFFEN))
        auftrag = next((a for a in auftraege if a.zone == zone), auftraege[0] if auftraege else None)
        if auftrag is None:
            raise LagerFehler("Alle Zählaufträge sind abgeschlossen.")
        soll = buchbestand(inv, artikel.pk, getattr(lagerplatz, "pk", None), getattr(charge, "pk", None),
                           bestandsart)
        pos = InventurPosition.objects.create(inventur=inv, zaehlauftrag=auftrag, artikel=artikel,
                                              lagerplatz=lagerplatz, charge=charge, bestandsart=bestandsart,
                                              sollmenge=soll, nachtrag=True)
        protokollieren(inv, P.NACHTRAG, benutzer, pos, sollmenge=soll,
                       text=f"{artikel.artikelnummer} {lagerplatz.code if lagerplatz else ''} "
                            f"{charge.chargennummer if charge else ''}".strip())
    return pos


# ---------------------------------------------------------------- Abschluss, Freigabe, Storno

def auftrag_abschliessen(auftrag, benutzer=None):
    with transaction.atomic():
        a = Zaehlauftrag.objects.select_for_update().select_related("inventur").get(pk=auftrag.pk)
        _offen_pruefen(a.inventur)
        if a.status == Zaehlauftrag.Status.ABGESCHLOSSEN:
            raise LagerFehler(f"Zählauftrag {a} ist bereits abgeschlossen.")
        offen = a.positionen.filter(OFFENE_ZAEHLUNG).count()
        if offen:
            raise LagerFehler(f"{offen} Position(en) in {a} sind noch nicht gezählt bzw. warten auf Zweitzählung.")
        a.status, a.abgeschlossen_von, a.abgeschlossen_am = (Zaehlauftrag.Status.ABGESCHLOSSEN,
                                                             _benutzer(benutzer), timezone.now())
        a.save()
        protokollieren(a.inventur, P.AUFTRAG_FERTIG, benutzer, text=str(a))
    return a


def zaehlung_abschliessen(inventur, benutzer=None, vollstaendig=True):
    """Beendet die Zählung (→ „Zur Freigabe“). `vollstaendig`: alle Positionen müssen gezählt sein; offene
    Zweitzählungen blockieren immer."""
    with transaction.atomic():
        inv = Inventur.objects.select_for_update().get(pk=inventur.pk)
        _offen_pruefen(inv)
        zweit = inv.positionen.filter(zweitzaehlung_noetig=True, zaehlung2__isnull=True).count()
        if zweit:
            raise LagerFehler(f"{zweit} Zweitzählung(en) stehen noch aus.")
        if vollstaendig:
            offen = inv.positionen.filter(zaehlung1__isnull=True).count()
            if offen:
                raise LagerFehler(f"{offen} Position(en) sind noch nicht gezählt. Nicht vorhandene Ware bitte mit "
                                  f"Menge 0 zählen.")
        jetzt = timezone.now()
        inv.auftraege.filter(status=Zaehlauftrag.Status.OFFEN).update(
            status=Zaehlauftrag.Status.ABGESCHLOSSEN, abgeschlossen_von=_benutzer(benutzer), abgeschlossen_am=jetzt)
        inv.status, inv.abgeschlossen_von, inv.abgeschlossen_am = S.FREIGABE, _benutzer(benutzer), jetzt
        inv.save()
        protokollieren(inv, P.ABGESCHLOSSEN, benutzer,
                       text=f"{inv.positionen.filter(istmenge__isnull=False).count()} gezählte Position(en)")
    return inv


def zurueckweisen(inventur, benutzer=None, grund=""):
    """Freigeber gibt die Zählung zur Nachzählung zurück (→ „In Zählung“, alle Zählaufträge wieder offen)."""
    if not (grund or "").strip():
        raise LagerFehler("Bitte einen Grund für die Zurückweisung angeben.")
    with transaction.atomic():
        inv = Inventur.objects.select_for_update().get(pk=inventur.pk)
        if inv.status != S.FREIGABE:
            raise LagerFehler(f"{inv} steht nicht zur Freigabe an.")
        inv.auftraege.update(status=Zaehlauftrag.Status.OFFEN, abgeschlossen_von=None, abgeschlossen_am=None)
        inv.status, inv.abgeschlossen_von, inv.abgeschlossen_am = S.OFFEN, None, None
        inv.save()
        protokollieren(inv, P.ZURUECK, benutzer, text=grund)
    return inv


def _preise(artikel_ids):
    """Bestandspreis je Artikel: gleitender Durchschnittspreis, ersatzweise Einkaufspreis."""
    preise = dict(ArtikelLager.objects.filter(artikel_id__in=artikel_ids)
                  .values_list("artikel_id", "durchschnittspreis"))
    ek = dict(Artikel.objects.filter(pk__in=artikel_ids).values_list("pk", "einkaufspreis"))
    return {a: (preise.get(a) or ek.get(a) or Decimal(0)) for a in artikel_ids}


def freigeben(inventur, benutzer=None):
    """Freigabe: bewertet alle gezählten Positionen zum Bestandspreis und bucht die Differenzen als
    Inventurkorrektur (Stichtagsinventur: Buchungsdatum = Stichtag; permanente Inventur: Freigabedatum)."""
    from .services import buchen

    with transaction.atomic():
        inv = Inventur.objects.select_for_update().select_related("lagerort").get(pk=inventur.pk)
        if inv.status == S.OFFEN:
            raise LagerFehler(f"Die Zählung von {inv} ist noch nicht abgeschlossen.")
        if inv.status != S.FREIGABE:
            raise LagerFehler(f"{inv} ist bereits {inv.get_status_display().lower()}.")
        positionen = list(inv.positionen.select_related("artikel__einheit", "charge", "lagerplatz").order_by("pk"))
        preise = _preise({p.artikel_id for p in positionen})
        datum = inv.stichtag if inv.art == Inventur.Art.STICHTAG else timezone.localdate()
        anzahl, summe_ist, summe_diff = 0, Decimal(0), Decimal(0)
        for pos in positionen:
            if pos.istmenge is None:
                continue
            if pos.istmenge < 0:
                raise LagerFehler(f"Negative Zählmenge bei {pos.artikel.artikelnummer}.")
            aktuell = buchbestand(inv, pos.artikel_id, pos.lagerplatz_id, pos.charge_id, pos.bestandsart)
            fortschreiben = inv.verfahren == Inventur.Verfahren.FORTSCHREIBUNG and pos.soll_bei_zaehlung is not None
            diff = pos.istmenge - (pos.soll_bei_zaehlung if fortschreiben else aktuell)
            ort = (inv.lagerort, pos.lagerplatz, pos.bestandsart)
            bewegung = None
            if diff:
                bewegung = buchen(Lagerbewegung.Art.INVENTUR, pos.artikel, abs(diff), nach=ort if diff > 0 else None,
                                  von=ort if diff < 0 else None, charge=pos.charge, benutzer=benutzer,
                                  quelle="inventur", quelle_id=inv.pk, beleg_nummer=inv.nummer,
                                  grund=f"Inventur {inv.nummer}", buchungsdatum=datum)
                anzahl += 1
            preis = bewegung.bewertungspreis if bewegung else preise[pos.artikel_id]
            pos.differenz, pos.bewertungspreis, pos.bewegung = diff, preis, bewegung
            pos.wert_ist = (pos.istmenge * preis).quantize(ZWEI, ROUND_HALF_UP)
            pos.wert_differenz = bewegung.wert if bewegung else Decimal("0.00")
            pos.save(update_fields=["differenz", "bewertungspreis", "bewegung", "wert_ist", "wert_differenz"])
            summe_ist += pos.wert_ist
            summe_diff += pos.wert_differenz
            if bewegung:
                protokollieren(inv, P.GEBUCHT, benutzer, pos, menge=diff, wert=bewegung.wert,
                               text=f"Lagerbewegung #{bewegung.pk} zum Bestandspreis {preis.normalize():f}")
        inv.status, inv.gebucht_von, inv.gebucht_am = S.GEBUCHT, _benutzer(benutzer), timezone.now()
        inv.save()
        protokollieren(inv, P.FREIGEGEBEN, benutzer, wert=summe_ist,
                       text=f"{anzahl} Korrekturbuchung(en), Inventurwert {summe_ist:.2f} €, "
                            f"Differenzwert {summe_diff:.2f} €")
    veroeffentlichen("inventur.gebucht", inventur=inv, benutzer=benutzer)
    return anzahl


def stornieren(inventur, benutzer=None, grund=""):
    """Storno einer noch nicht gebuchten Inventur (Bestände bleiben unverändert)."""
    if not (grund or "").strip():
        raise LagerFehler("Bitte einen Stornogrund angeben.")
    with transaction.atomic():
        inv = Inventur.objects.select_for_update().get(pk=inventur.pk)
        if not inv.aktiv:
            raise LagerFehler(f"{inv} ist bereits {inv.get_status_display().lower()} – Korrekturen nur per "
                              f"Gegenbuchung bzw. neuer Inventur.")
        protokollieren(inv, P.STORNIERT, benutzer, text=grund)
        inv.status, inv.storniert_von, inv.storniert_am = S.STORNIERT, _benutzer(benutzer), timezone.now()
        inv.storno_grund = grund[:300]
        inv.save()
    return inv


# ---------------------------------------------------------------- Auswertung

def bewertung(inv):
    """Bewertungsliste zum Bestandspreis. Gebuchte Inventur: festgeschriebene Werte; sonst Vorschau mit dem
    aktuellen Durchschnittspreis."""
    positionen = list(inv.positionen.select_related("artikel__einheit", "lagerplatz", "charge")
                      .order_by("artikel__artikelnummer", "lagerplatz__code", "pk"))
    gebucht = inv.status == S.GEBUCHT
    preise = {} if gebucht else _preise({p.artikel_id for p in positionen})
    zeilen, summen = [], {"soll": Decimal(0), "ist": Decimal(0), "mehr": Decimal(0), "minder": Decimal(0)}
    for p in positionen:
        preis = p.bewertungspreis if gebucht and p.bewertungspreis is not None else preise.get(p.artikel_id,
                                                                                               Decimal(0))
        soll = p.soll_bei_zaehlung if p.soll_bei_zaehlung is not None else p.sollmenge
        ist = p.istmenge
        diff = p.differenz if gebucht else (None if ist is None else ist - soll)
        wert_soll = (soll * preis).quantize(ZWEI, ROUND_HALF_UP)
        wert_ist = None if ist is None else (p.wert_ist if gebucht and p.wert_ist is not None
                                             else (ist * preis).quantize(ZWEI, ROUND_HALF_UP))
        wert_diff = None if diff is None else (p.wert_differenz if gebucht and p.wert_differenz is not None
                                               else (diff * preis).quantize(ZWEI, ROUND_HALF_UP))
        summen["soll"] += wert_soll
        summen["ist"] += wert_ist or 0
        if wert_diff and wert_diff > 0:
            summen["mehr"] += wert_diff
        elif wert_diff:
            summen["minder"] += wert_diff
        zeilen.append({"position": p, "preis": preis, "soll": soll, "ist": ist, "differenz": diff,
                       "wert_soll": wert_soll, "wert_ist": wert_ist, "wert_differenz": wert_diff})
    summen["differenz"] = summen["mehr"] + summen["minder"]
    return {"inventur": inv, "zeilen": zeilen, "summen": summen, "gebucht": gebucht}


def bewertung_csv(daten):
    import csv
    import io

    puffer = io.StringIO()
    w = csv.writer(puffer, delimiter=";")
    w.writerow(["Inventur", "Artikel", "Bezeichnung", "Platz", "Charge", "Bestandsart", "Einheit", "Buchbestand",
                "Gezählt", "Differenz", "Bestandspreis", "Wert Buchbestand", "Inventurwert", "Wert Differenz"])

    def z(v):
        return "" if v is None else f"{v}".replace(".", ",")

    for r in daten["zeilen"]:
        p = r["position"]
        w.writerow([daten["inventur"].nummer, p.artikel.artikelnummer, p.artikel.bezeichnung,
                    p.lagerplatz.code if p.lagerplatz_id else "", p.charge.chargennummer if p.charge_id else "",
                    p.get_bestandsart_display(), p.artikel.einheit.code, z(r["soll"]), z(r["ist"]),
                    z(r["differenz"]), z(r["preis"]), z(r["wert_soll"]), z(r["wert_ist"]), z(r["wert_differenz"])])
    s = daten["summen"]
    w.writerow(["Summe", "", "", "", "", "", "", "", "", "", "", z(s["soll"]), z(s["ist"]), z(s["differenz"])])
    return "\ufeff" + puffer.getvalue()


def protokoll_csv(inv):
    import csv
    import io

    puffer = io.StringIO()
    w = csv.writer(puffer, delimiter=";")
    w.writerow(["Zeitpunkt", "Aktion", "Artikel", "Platz", "Charge", "Zählung", "Menge", "Buchbestand", "Wert",
                "Benutzer", "Text"])
    for e in inv.protokoll.select_related("benutzer", "position__artikel", "position__lagerplatz",
                                          "position__charge"):
        p = e.position
        w.writerow([timezone.localtime(e.zeitpunkt).strftime("%d.%m.%Y %H:%M:%S"), e.get_aktion_display(),
                    p.artikel.artikelnummer if p else "", p.lagerplatz.code if p and p.lagerplatz_id else "",
                    p.charge.chargennummer if p and p.charge_id else "", e.zaehlung or "",
                    "" if e.menge is None else f"{e.menge}".replace(".", ","),
                    "" if e.sollmenge is None else f"{e.sollmenge}".replace(".", ","),
                    "" if e.wert is None else f"{e.wert}".replace(".", ","),
                    e.benutzer.username if e.benutzer_id else "", e.text])
    return "\ufeff" + puffer.getvalue()
