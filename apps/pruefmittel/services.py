"""Fachlogik Prüfmittel & QS-Dokumentation (P5 Feature E6) – einzige Stelle, an der Prüfmittel, Kalibrierungen,
8D-Reports und Erstmusterprüfberichte ihren Zustand ändern.

Kalibrierung / Fälligkeit:

* Nächste Fälligkeit = Datum der letzten erfolgreichen Kalibrierung + Kalibrierintervall (Monate, Monatsende wird
  gekappt). Warnung ab ``Fälligkeit − Warntage``; ohne Fälligkeit gilt das Prüfmittel als sofort fällig.
* Ergebnis „nicht i. O." sperrt das Prüfmittel sofort; eine spätere Kalibrierung „i. O." hebt die Sperre auf.
* Der tägliche Job ``pruefmittel.faelligkeit`` sperrt überfällige aktive Prüfmittel und meldet bald fällige.
* Nur verwendbare Prüfmittel (aktiv, nicht überfällig) dürfen in einem Erstmusterprüfbericht eingesetzt werden.

8D-Report: Stufen D1/D2 → D3 → D4 → D5/D6 → D7 → D8 → Abgeschlossen. Weiter nur, wenn die Pflichtfelder der
aktuellen Stufe gefüllt sind; Abschluss (Recht „freigeben") schreibt den Report mit SHA-256 fest.

Erstmusterprüfbericht: messende Merkmale werden gegen Soll ± Toleranz automatisch bewertet, attributive manuell.
Entscheidung „freigegeben" nur, wenn alle Merkmale i. O. sind; „bedingt" und „abgelehnt" verlangen eine Begründung.
"""
import calendar
from dataclasses import asdict, dataclass, field
from datetime import timedelta
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.db.models import Count, Max, Q
from django.utils import timezone

from apps.core.events import veroeffentlichen
from apps.core.nummernkreise import naechste_nummer

from .models import AchtDReport, EmpbMerkmal, Erstmusterbericht, Kalibrierung, PMFehler, PMProtokoll, Pruefmittel, sha256

Aktion = PMProtokoll.Aktion
PMStatus = Pruefmittel.Status


def _benutzer(benutzer):
    return benutzer if getattr(benutzer, "pk", None) else None


def _name(benutzer):
    b = _benutzer(benutzer)
    return (b.get_full_name() or b.username) if b else "System"


def _d(wert, feld="Wert"):
    if wert is None or wert == "":
        return None
    try:
        return Decimal(str(wert).replace(",", "."))
    except (InvalidOperation, ValueError):
        raise PMFehler(f"{feld}: „{wert}“ ist keine gültige Zahl.") from None


def protokollieren(aktion, text="", *, pruefmittel=None, achtd=None, empb=None, benutzer=None):
    obj = achtd or empb or pruefmittel
    return PMProtokoll.objects.create(aktion=aktion, pruefmittel=pruefmittel, achtd=achtd, empb=empb,
                                      bezug=(obj.nummer if obj else "")[:40], text=(text or "")[:500],
                                      benutzer=_benutzer(benutzer))


def monate_addieren(d, monate):
    m = d.month - 1 + monate
    jahr, monat = d.year + m // 12, m % 12 + 1
    return d.replace(year=jahr, month=monat, day=min(d.day, calendar.monthrange(jahr, monat)[1]))


def _nummer(code):
    return naechste_nummer(code, timezone.localdate())


def _sperren_lokal(pm):
    return Pruefmittel.objects.select_for_update().get(pk=pm.pk)


# ------------------------------------------------------------------ Prüfmittel

def pruefmittel_anlegen(benutzer=None, **felder):
    with transaction.atomic():
        if not (felder.get("nummer") or "").strip():
            felder["nummer"] = _nummer("PRUEFMITTEL")
        if Pruefmittel.objects.filter(nummer=felder["nummer"]).exists():
            raise PMFehler(f"Die Prüfmittelnummer {felder['nummer']} ist bereits vergeben.")
        pm = Pruefmittel.objects.create(**felder)
        protokollieren(Aktion.PRUEFMITTEL, "angelegt", pruefmittel=pm, benutzer=benutzer)
    return pm


def pruefmittel_geaendert(pm, geaendert, benutzer=None):
    """Protokolliert eine Stammdatenänderung (das Speichern übernimmt Formular bzw. Serializer)."""
    if pm.status == PMStatus.AUSGEMUSTERT:
        raise PMFehler("Ausgemusterte Prüfmittel können nicht mehr geändert werden.")
    protokollieren(Aktion.PRUEFMITTEL, f"geändert: {', '.join(geaendert) or '–'}", pruefmittel=pm,
                   benutzer=benutzer)


def kalibriernachweis_text(k, pm):
    zeilen = [
        f"Kalibriernachweis {k.nummer}",
        f"Prüfmittel: {pm.nummer} {pm.bezeichnung}",
        f"Art: {pm.get_art_display()} | Hersteller/Typ: {pm.hersteller} {pm.typ}".rstrip(),
        f"Seriennummer: {pm.seriennummer or '–'} | Messbereich: {pm.messbereich or '–'}",
        f"Kalibriert am: {k.datum:%d.%m.%Y}",
        f"Ergebnis: {k.get_ergebnis_display()}",
        f"Durchgeführt von: {k.durchgefuehrt_von}",
        f"Zertifikat: {k.zertifikat_nr or '–'} | Normal/Referenz: {k.normal or '–'}",
        f"Kalibrierintervall: {pm.intervall_monate} Monate",
        f"Nächste Fälligkeit: {k.naechste_faelligkeit:%d.%m.%Y}" if k.naechste_faelligkeit
        else "Nächste Fälligkeit: – (Prüfmittel gesperrt)",
        "Messwerte:", k.messwerte or "–",
        "Bemerkung:", k.bemerkung or "–",
        f"Erfasst: {k.erfasst_am:%d.%m.%Y %H:%M} von {_name(k.benutzer)}",
    ]
    return "\n".join(zeilen)


def kalibrieren(pm, *, datum=None, ergebnis, durchgefuehrt_von, zertifikat_nr="", normal="", messwerte="",
                bemerkung="", benutzer=None):
    """Erfasst einen Kalibriernachweis (unveränderbar) und führt die Fälligkeit des Prüfmittels nach."""
    heute = timezone.localdate()
    datum = datum or heute
    if ergebnis not in Kalibrierung.Ergebnis.values:
        raise PMFehler("Unbekanntes Kalibrierergebnis.")
    if datum > heute:
        raise PMFehler("Das Kalibrierdatum darf nicht in der Zukunft liegen.")
    if not (durchgefuehrt_von or "").strip():
        raise PMFehler("Bitte angeben, wer kalibriert hat (Name oder Dienstleister).")
    original = pm
    with transaction.atomic():
        pm = _sperren_lokal(pm)
        if pm.status == PMStatus.AUSGEMUSTERT:
            raise PMFehler(f"Prüfmittel {pm.nummer} ist ausgemustert.")
        if pm.letzte_kalibrierung and datum < pm.letzte_kalibrierung:
            raise PMFehler(f"Es gibt bereits eine Kalibrierung vom {pm.letzte_kalibrierung:%d.%m.%Y}; "
                           "ältere Nachweise können nicht nachgetragen werden.")
        k = Kalibrierung(nummer=_nummer("KALIBRIERUNG"), pruefmittel=pm, datum=datum, ergebnis=ergebnis,
                         durchgefuehrt_von=durchgefuehrt_von.strip()[:150], zertifikat_nr=zertifikat_nr or "",
                         normal=normal or "", messwerte=messwerte or "", bemerkung=bemerkung or "",
                         benutzer=_benutzer(benutzer), erfasst_am=timezone.now())
        if k.bestanden:
            k.naechste_faelligkeit = monate_addieren(datum, pm.intervall_monate)
        k.nachweis = kalibriernachweis_text(k, pm)
        k.nachweis_pruefsumme = sha256(k.nachweis)
        k.save()
        felder = ["letzte_kalibrierung", "naechste_faelligkeit", "geaendert_am"]
        if k.bestanden:
            pm.letzte_kalibrierung, pm.naechste_faelligkeit = datum, k.naechste_faelligkeit
            if pm.status == PMStatus.GESPERRT:
                pm.status, pm.sperrgrund = PMStatus.AKTIV, ""
                felder += ["status", "sperrgrund"]
                protokollieren(Aktion.ENTSPERRT, f"durch Kalibrierung {k.nummer}", pruefmittel=pm, benutzer=benutzer)
        else:
            pm.letzte_kalibrierung = datum
            pm.status, pm.sperrgrund = PMStatus.GESPERRT, f"Kalibrierung {k.nummer} nicht i. O."
            felder += ["status", "sperrgrund"]
        pm.save(update_fields=felder)
        protokollieren(Aktion.KALIBRIERUNG, f"{k.nummer}: {k.get_ergebnis_display()}"
                       + (f", nächste Fälligkeit {k.naechste_faelligkeit:%d.%m.%Y}" if k.naechste_faelligkeit
                          else " – Prüfmittel gesperrt"), pruefmittel=pm, benutzer=benutzer)
        if not k.bestanden:
            protokollieren(Aktion.GESPERRT, pm.sperrgrund, pruefmittel=pm, benutzer=benutzer)
            veroeffentlichen("pruefmittel.gesperrt", pruefmittel=pm.pk, grund=pm.sperrgrund)
    _zurueckspiegeln(original, pm)
    return k


def _zurueckspiegeln(original, pm):
    """Überträgt den gesperrt gelesenen Stand auf das Objekt des Aufrufers."""
    for f in ("status", "sperrgrund", "letzte_kalibrierung", "naechste_faelligkeit", "geaendert_am"):
        setattr(original, f, getattr(pm, f))


def sperren(pm, grund, benutzer=None):
    if not (grund or "").strip():
        raise PMFehler("Bitte einen Sperrgrund angeben.")
    original = pm
    with transaction.atomic():
        pm = _sperren_lokal(pm)
        if pm.status != PMStatus.AKTIV:
            raise PMFehler(f"Prüfmittel {pm.nummer} ist nicht aktiv ({pm.get_status_display()}).")
        pm.status, pm.sperrgrund = PMStatus.GESPERRT, grund.strip()[:300]
        pm.save(update_fields=["status", "sperrgrund", "geaendert_am"])
        protokollieren(Aktion.GESPERRT, pm.sperrgrund, pruefmittel=pm, benutzer=benutzer)
    veroeffentlichen("pruefmittel.gesperrt", pruefmittel=pm.pk, grund=pm.sperrgrund)
    _zurueckspiegeln(original, pm)
    return pm


def entsperren(pm, benutzer=None, heute=None):
    heute = heute or timezone.localdate()
    original = pm
    with transaction.atomic():
        pm = _sperren_lokal(pm)
        if pm.status != PMStatus.GESPERRT:
            raise PMFehler(f"Prüfmittel {pm.nummer} ist nicht gesperrt.")
        if pm.naechste_faelligkeit is None or pm.naechste_faelligkeit < heute:
            raise PMFehler("Die Kalibrierung ist überfällig – bitte zuerst eine Kalibrierung „i. O.“ erfassen.")
        letzte = pm.kalibrierungen.order_by("-datum", "-pk").first()
        if letzte is not None and not letzte.bestanden:
            raise PMFehler(f"Die letzte Kalibrierung {letzte.nummer} war nicht i. O. – "
                           "bitte zuerst eine Kalibrierung „i. O.“ erfassen.")
        pm.status, alt, pm.sperrgrund = PMStatus.AKTIV, pm.sperrgrund, ""
        pm.save(update_fields=["status", "sperrgrund", "geaendert_am"])
        protokollieren(Aktion.ENTSPERRT, f"Sperre aufgehoben (war: {alt})", pruefmittel=pm, benutzer=benutzer)
    _zurueckspiegeln(original, pm)
    return pm


def ausmustern(pm, grund, benutzer=None):
    if not (grund or "").strip():
        raise PMFehler("Bitte einen Grund für die Ausmusterung angeben.")
    original = pm
    with transaction.atomic():
        pm = _sperren_lokal(pm)
        if pm.status == PMStatus.AUSGEMUSTERT:
            raise PMFehler(f"Prüfmittel {pm.nummer} ist bereits ausgemustert.")
        pm.status, pm.sperrgrund = PMStatus.AUSGEMUSTERT, grund.strip()[:300]
        pm.save(update_fields=["status", "sperrgrund", "geaendert_am"])
        protokollieren(Aktion.AUSGEMUSTERT, pm.sperrgrund, pruefmittel=pm, benutzer=benutzer)
    _zurueckspiegeln(original, pm)
    return pm


@dataclass
class FaelligkeitErgebnis:
    geprueft: int = 0
    gesperrt: list = field(default_factory=list)
    bald: list = field(default_factory=list)

    @property
    def meldung(self):
        return (f"{self.geprueft} Prüfmittel geprüft: {len(self.gesperrt)} wegen überfälliger Kalibrierung gesperrt, "
                f"{len(self.bald)} bald fällig.")

    def als_dict(self):
        return asdict(self)


def faelligkeiten_pruefen(benutzer=None, fortschritt=None, heute=None):
    """Täglicher Lauf: überfällige aktive Prüfmittel sperren, bald fällige melden (Ereignis + Protokoll)."""
    heute = heute or timezone.localdate()
    erg = FaelligkeitErgebnis()
    aktive = list(Pruefmittel.objects.filter(status=PMStatus.AKTIV).order_by("nummer"))
    erg.geprueft = len(aktive)
    for pm in aktive:
        ampel = pm.ampel(heute)
        if ampel == "ueberfaellig":
            grund = (f"Kalibrierung überfällig seit {pm.naechste_faelligkeit:%d.%m.%Y}" if pm.naechste_faelligkeit
                     else "Keine gültige Kalibrierung vorhanden")
            with transaction.atomic():
                gesperrt = (Pruefmittel.objects.filter(pk=pm.pk, status=PMStatus.AKTIV)
                            .update(status=PMStatus.GESPERRT, sperrgrund=grund, geaendert_am=timezone.now()))
                if gesperrt:
                    protokollieren(Aktion.GESPERRT, f"automatisch: {grund}", pruefmittel=pm, benutzer=benutzer)
                    erg.gesperrt.append(pm.nummer)
        elif ampel == "bald":
            erg.bald.append(pm.nummer)
    if erg.gesperrt or erg.bald:
        veroeffentlichen("pruefmittel.faellig", gesperrt=erg.gesperrt, bald=erg.bald)
    protokollieren(Aktion.FAELLIGKEIT, erg.meldung, benutzer=benutzer)
    if fortschritt:
        fortschritt(100, erg.meldung)
    return erg


def kennzahlen(heute=None):
    heute = heute or timezone.localdate()
    aktiv = Q(status=PMStatus.AKTIV)
    k = Pruefmittel.objects.aggregate(
        aktiv=Count("pk", filter=aktiv),
        gesperrt=Count("pk", filter=Q(status=PMStatus.GESPERRT)),
        ueberfaellig=Count("pk", filter=aktiv & (Q(naechste_faelligkeit__isnull=True)
                                                 | Q(naechste_faelligkeit__lt=heute))))
    k["bald"] = sum(1 for pm in Pruefmittel.objects.filter(aktiv, naechste_faelligkeit__gte=heute,
                                                           naechste_faelligkeit__lte=heute + timedelta(days=366))
                    .only("naechste_faelligkeit", "warn_tage", "status") if pm.ampel(heute) == "bald")
    k["achtd_offen"] = AchtDReport.objects.filter(status__in=AchtDReport.OFFENE_STATI).count()
    k["achtd_ueberfaellig"] = AchtDReport.objects.filter(status__in=AchtDReport.OFFENE_STATI,
                                                         zieltermin__lt=heute).count()
    k["empb_offen"] = Erstmusterbericht.objects.filter(status=Erstmusterbericht.Status.OFFEN).count()
    return k


# ------------------------------------------------------------------ 8D-Report

ACHTD_TEXTFELDER = ("d1_team", "d2_problem", "d3_sofort", "d4_ursache", "d5_massnahmen", "d6_umsetzung",
                    "d7_vorbeugung", "d8_abschluss")
ACHTD_KOPFFELDER = ("titel", "art", "partner", "artikel", "referenz", "teamleiter", "zieltermin")


def achtd_anlegen(benutzer=None, *, abweichung=None, rueckgabe=None, **felder):
    """Legt einen 8D-Report an; aus einer Lieferanten- bzw. Kundenreklamation werden Kopf und D2/D3 vorbelegt."""
    if abweichung is not None:
        felder.setdefault("art", AchtDReport.Art.LIEFERANT)
        felder["partner"] = felder.get("partner") or abweichung.lieferant
        felder["artikel"] = felder.get("artikel") or abweichung.artikel
        felder["referenz"] = felder.get("referenz") or abweichung.lieferant_referenz
        felder["titel"] = felder.get("titel") or abweichung.titel
        felder["d2_problem"] = felder.get("d2_problem") or abweichung.beschreibung
        felder["d3_sofort"] = felder.get("d3_sofort") or abweichung.sofortmassnahme
    if rueckgabe is not None:
        felder.setdefault("art", AchtDReport.Art.KUNDE)
        felder["partner"] = felder.get("partner") or rueckgabe.kunde
        felder["referenz"] = felder.get("referenz") or rueckgabe.kunde_referenz
        felder["titel"] = felder.get("titel") or f"Kundenreklamation {rueckgabe.nummer}"
        felder["d2_problem"] = felder.get("d2_problem") or rueckgabe.beschreibung
    if not (felder.get("titel") or "").strip():
        raise PMFehler("Bitte einen Titel angeben.")
    felder = {k: v for k, v in felder.items() if v is not None}
    with transaction.atomic():
        r = AchtDReport.objects.create(nummer=_nummer("ACHTD"), abweichung=abweichung, rueckgabe=rueckgabe,
                                       erstellt_von=_benutzer(benutzer), **felder)
        bezug = (f" aus Reklamation {abweichung.nummer}" if abweichung else "") + \
                (f" aus RMA {rueckgabe.nummer}" if rueckgabe else "")
        protokollieren(Aktion.ACHTD, f"angelegt{bezug}", achtd=r, benutzer=benutzer)
    return r


def _offen_pruefen(r):
    if not r.ist_offen:
        raise PMFehler(f"{r._meta.verbose_name} {r.nummer} ist {r.get_status_display().lower()} und "
                       "unveränderbar.")


def achtd_bearbeiten(r, daten, benutzer=None):
    erlaubt = set(ACHTD_TEXTFELDER) | set(ACHTD_KOPFFELDER)
    with transaction.atomic():
        r = AchtDReport.objects.select_for_update().get(pk=r.pk)
        _offen_pruefen(r)
        geaendert = []
        for k, v in daten.items():
            if k in erlaubt and getattr(r, k) != v:
                setattr(r, k, "" if v is None and k in ACHTD_TEXTFELDER else v)
                geaendert.append(k)
        if geaendert:
            if not (r.titel or "").strip():
                raise PMFehler("Bitte einen Titel angeben.")
            r.save()
            protokollieren(Aktion.ACHTD, f"geändert: {', '.join(geaendert)}", achtd=r, benutzer=benutzer)
    return r


def achtd_weiter(r, benutzer=None):
    """Nächste Stufe der 8D-Kette (Pflichtfelder der aktuellen Stufe müssen gefüllt sein)."""
    with transaction.atomic():
        r = AchtDReport.objects.select_for_update().get(pk=r.pk)
        _offen_pruefen(r)
        if r.status == AchtDReport.Status.D8:
            raise PMFehler("Der Report steht auf D8 – bitte abschließen.")
        fehlend = r.fehlende_pflichtfelder()
        if fehlend:
            raise PMFehler("Bitte zuerst ausfüllen: " + ", ".join(str(f) for f in fehlend) + ".")
        alt = r.get_status_display()
        r.status = AchtDReport.KETTE[r.stufe_index + 1]
        r.save(update_fields=["status"])
        protokollieren(Aktion.ACHTD_STATUS, f"{alt} → {r.get_status_display()}", achtd=r, benutzer=benutzer)
    return r


def achtd_zurueck(r, benutzer=None):
    with transaction.atomic():
        r = AchtDReport.objects.select_for_update().get(pk=r.pk)
        _offen_pruefen(r)
        if r.stufe_index == 0:
            raise PMFehler("Der Report steht bereits auf der ersten Stufe.")
        alt = r.get_status_display()
        r.status = AchtDReport.KETTE[r.stufe_index - 1]
        r.save(update_fields=["status"])
        protokollieren(Aktion.ACHTD_STATUS, f"zurück: {alt} → {r.get_status_display()}", achtd=r, benutzer=benutzer)
    return r


def achtd_nachweis_text(r):
    zeilen = [f"8D-Report {r.nummer}: {r.titel}", f"Art: {r.get_art_display()}",
              f"Kunde/Lieferant: {r.partner or '–'} | Artikel: {r.artikel.artikelnummer if r.artikel else '–'}",
              f"Reklamation: {r.abweichung.nummer if r.abweichung else '–'} | RMA: "
              f"{r.rueckgabe.nummer if r.rueckgabe else '–'} | Referenz: {r.referenz or '–'}",
              f"Eröffnet: {r.eroeffnet_am:%d.%m.%Y} | Abgeschlossen: {r.abgeschlossen_am:%d.%m.%Y} von "
              f"{_name(r.abgeschlossen_von)}"]
    for feld in ACHTD_TEXTFELDER:
        zeilen += [f"{r._meta.get_field(feld).verbose_name}:", getattr(r, feld) or "–"]
    return "\n".join(zeilen)


def achtd_abschliessen(r, benutzer=None, datum=None):
    with transaction.atomic():
        r = AchtDReport.objects.select_for_update(of=("self",)).select_related("partner", "artikel", "abweichung",
                                                                   "rueckgabe").get(pk=r.pk)
        _offen_pruefen(r)
        if r.status != AchtDReport.Status.D8:
            raise PMFehler("Abschließen ist erst auf Stufe D8 möglich.")
        fehlend = r.fehlende_pflichtfelder()
        if fehlend:
            raise PMFehler("Bitte zuerst ausfüllen: " + ", ".join(str(f) for f in fehlend) + ".")
        r.status, r.abgeschlossen_am, r.abgeschlossen_von = (AchtDReport.Status.ABGESCHLOSSEN,
                                                             datum or timezone.localdate(), _benutzer(benutzer))
        r.nachweis = achtd_nachweis_text(r)
        r.nachweis_pruefsumme = sha256(r.nachweis)
        r.save()
        protokollieren(Aktion.ACHTD_ABSCHLUSS, f"festgeschrieben (SHA-256 {r.nachweis_pruefsumme[:12]}…)", achtd=r,
                       benutzer=benutzer)
    veroeffentlichen("pruefmittel.achtd_abgeschlossen", achtd=r.pk)
    return r


def achtd_stornieren(r, grund, benutzer=None):
    if not (grund or "").strip():
        raise PMFehler("Bitte einen Stornogrund angeben.")
    with transaction.atomic():
        r = AchtDReport.objects.select_for_update().get(pk=r.pk)
        _offen_pruefen(r)
        r.status, r.stornogrund = AchtDReport.Status.STORNIERT, grund.strip()[:300]
        r.save(update_fields=["status", "stornogrund"])
        protokollieren(Aktion.STORNIERT, r.stornogrund, achtd=r, benutzer=benutzer)
    return r


# ------------------------------------------------------------------ Erstmusterprüfbericht

EMPB_KOPFFELDER = ("artikel", "richtung", "partner", "anlass", "zeichnung", "zeichnung_index", "muster_menge", "los",
                   "abweichung", "pruefer", "pruef_datum", "bemerkung")


def empb_anlegen(benutzer=None, **felder):
    if not felder.get("artikel"):
        raise PMFehler("Bitte einen Artikel angeben.")
    felder = {k: v for k, v in felder.items() if k in EMPB_KOPFFELDER and v is not None}
    with transaction.atomic():
        b = Erstmusterbericht.objects.create(nummer=_nummer("EMPB"), erstellt_von=_benutzer(benutzer), **felder)
        protokollieren(Aktion.EMPB, "angelegt", empb=b, benutzer=benutzer)
    return b


def empb_bearbeiten(b, daten, benutzer=None):
    with transaction.atomic():
        b = Erstmusterbericht.objects.select_for_update().get(pk=b.pk)
        _offen_pruefen(b)
        geaendert = [k for k, v in daten.items() if k in EMPB_KOPFFELDER and getattr(b, k) != v]
        for k in geaendert:
            setattr(b, k, daten[k])
        if geaendert:
            b.save()
            protokollieren(Aktion.EMPB, f"geändert: {', '.join(geaendert)}", empb=b, benutzer=benutzer)
    return b


def _pruefmittel_pruefen(pm, heute=None):
    if pm is not None and not pm.verwendbar(heute):
        grund = {"gesperrt": f"gesperrt ({pm.sperrgrund})", "ausgemustert": "ausgemustert",
                 "ueberfaellig": "Kalibrierung überfällig"}[pm.ampel(heute)]
        raise PMFehler(f"Prüfmittel {pm.nummer} darf nicht verwendet werden: {grund}.")


def bewerten(m, ergebnis_attributiv=None):
    """Setzt das Ergebnis eines Merkmals (messend automatisch, attributiv aus der Eingabe)."""
    if m.art == EmpbMerkmal.Art.VARIABEL:
        if m.sollwert is None:
            raise PMFehler(f"Merkmal {m.position}: messende Merkmale brauchen einen Sollwert.")
        if m.toleranz_unten is not None and m.toleranz_oben is not None and m.toleranz_unten > m.toleranz_oben:
            raise PMFehler(f"Merkmal {m.position}: die untere Toleranz ist größer als die obere.")
        if m.istwert is None:
            m.ergebnis = EmpbMerkmal.Ergebnis.OFFEN
        else:
            m.ergebnis = (EmpbMerkmal.Ergebnis.IO if m.untergrenze <= m.istwert <= m.obergrenze
                          else EmpbMerkmal.Ergebnis.NIO)
    else:
        if ergebnis_attributiv is not None:
            if ergebnis_attributiv not in EmpbMerkmal.Ergebnis.values:
                raise PMFehler("Unbekanntes Ergebnis.")
            m.ergebnis = ergebnis_attributiv
    return m.ergebnis


MERKMAL_FELDER = ("merkmal", "art", "sollwert", "toleranz_unten", "toleranz_oben", "einheit", "vorgabe", "istwert",
                  "befund", "pruefmittel")


def merkmal_hinzufuegen(b, benutzer=None, *, ergebnis=None, position=None, **felder):
    with transaction.atomic():
        b = Erstmusterbericht.objects.select_for_update().get(pk=b.pk)
        _offen_pruefen(b)
        if not (felder.get("merkmal") or "").strip():
            raise PMFehler("Bitte das Merkmal benennen.")
        _pruefmittel_pruefen(felder.get("pruefmittel"))
        if position is None:
            position = (b.merkmale.aggregate(m=Max("position"))["m"] or 0) + 1
        elif b.merkmale.filter(position=position).exists():
            raise PMFehler(f"Position {position} ist bereits vergeben.")
        m = EmpbMerkmal(bericht=b, position=position, **{k: v for k, v in felder.items()
                                                         if k in MERKMAL_FELDER and v is not None})
        bewerten(m, ergebnis)
        m.save()
        protokollieren(Aktion.EMPB, f"Merkmal {m.position} „{m.merkmal[:60]}“ ergänzt ({m.get_ergebnis_display()})",
                       empb=b, benutzer=benutzer)
    return m


def merkmal_erfassen(m, benutzer=None, *, ergebnis=None, **felder):
    """Ändert ein Merkmal (Messwert, Befund, Prüfmittel, Vorgaben) und bewertet neu."""
    with transaction.atomic():
        b = Erstmusterbericht.objects.select_for_update().get(pk=m.bericht_id)
        _offen_pruefen(b)
        m = EmpbMerkmal.objects.select_related("pruefmittel").get(pk=m.pk)
        geaendert = [k for k, v in felder.items() if k in MERKMAL_FELDER and getattr(m, k) != v]
        for k in geaendert:
            setattr(m, k, felder[k])
        if "pruefmittel" in geaendert:
            _pruefmittel_pruefen(m.pruefmittel)
        if "istwert" in geaendert and m.istwert is not None and m.pruefmittel_id:
            _pruefmittel_pruefen(m.pruefmittel)
        alt = m.ergebnis
        bewerten(m, ergebnis)
        if geaendert or alt != m.ergebnis:
            m.save()
            protokollieren(Aktion.EMPB, f"Merkmal {m.position}: {', '.join(geaendert) or 'Ergebnis'} → "
                           f"{m.get_ergebnis_display()}", empb=b, benutzer=benutzer)
    return m


def merkmal_entfernen(m, benutzer=None):
    with transaction.atomic():
        b = Erstmusterbericht.objects.select_for_update().get(pk=m.bericht_id)
        _offen_pruefen(b)
        text = f"Merkmal {m.position} „{m.merkmal[:60]}“ entfernt"
        m.delete()
        protokollieren(Aktion.EMPB, text, empb=b, benutzer=benutzer)


def empb_nachweis_text(b, merkmale):
    zeilen = [f"Erstmusterprüfbericht {b.nummer}",
              f"Artikel: {b.artikel.artikelnummer} {b.artikel.bezeichnung} | Zeichnung: {b.zeichnung or '–'} "
              f"Index {b.zeichnung_index or '–'}",
              f"Richtung: {b.get_richtung_display()} | Partner: {b.partner or '–'} | Anlass: {b.get_anlass_display()}",
              f"Muster: {b.muster_menge} | Los: {b.los or '–'} | Prüfdatum: {b.pruef_datum:%d.%m.%Y} | "
              f"Prüfer: {_name(b.pruefer)}",
              "Merkmale:"]
    for m in merkmale:
        if m.art == EmpbMerkmal.Art.VARIABEL:
            vorgabe = f"Soll {m.sollwert} ({m.untergrenze} … {m.obergrenze}) {m.einheit}".rstrip()
            ist = f"Ist {m.istwert} {m.einheit}".rstrip()
        else:
            vorgabe, ist = m.vorgabe or "–", m.befund or "–"
        pm = m.pruefmittel.nummer if m.pruefmittel_id else "–"
        zeilen.append(f"{m.position}. {m.merkmal} | {vorgabe} | {ist} | Prüfmittel {pm} | {m.get_ergebnis_display()}")
    zeilen += [f"Entscheidung: {b.get_entscheidung_display()} am {b.abgeschlossen_am:%d.%m.%Y} von "
               f"{_name(b.abgeschlossen_von)}", "Begründung / Auflagen:", b.begruendung or "–"]
    return "\n".join(zeilen)


def empb_abschliessen(b, entscheidung, begruendung="", benutzer=None, datum=None):
    if entscheidung not in Erstmusterbericht.Entscheidung.values:
        raise PMFehler("Bitte eine Entscheidung wählen.")
    begruendung = (begruendung or "").strip()
    with transaction.atomic():
        b = Erstmusterbericht.objects.select_for_update(of=("self",)).select_related("artikel", "partner", "pruefer").get(pk=b.pk)
        _offen_pruefen(b)
        merkmale = list(b.merkmale.select_related("pruefmittel").order_by("position", "pk"))
        if not merkmale:
            raise PMFehler("Der Bericht enthält noch keine Merkmale.")
        offen = [str(m.position) for m in merkmale if m.ergebnis == EmpbMerkmal.Ergebnis.OFFEN]
        if offen:
            raise PMFehler(f"Merkmale ohne Ergebnis: Pos. {', '.join(offen)}.")
        nio = [m for m in merkmale if m.ergebnis == EmpbMerkmal.Ergebnis.NIO]
        if entscheidung == Erstmusterbericht.Entscheidung.FREIGEGEBEN and nio:
            raise PMFehler(f"{len(nio)} Merkmal(e) n. i. O. – nur „bedingt freigegeben“ oder „abgelehnt“ möglich.")
        if entscheidung != Erstmusterbericht.Entscheidung.FREIGEGEBEN and not begruendung:
            raise PMFehler("Bitte Begründung bzw. Auflagen angeben.")
        b.status, b.entscheidung, b.begruendung = Erstmusterbericht.Status.ABGESCHLOSSEN, entscheidung, begruendung
        b.abgeschlossen_am, b.abgeschlossen_von = datum or timezone.localdate(), _benutzer(benutzer)
        b.nachweis = empb_nachweis_text(b, merkmale)
        b.nachweis_pruefsumme = sha256(b.nachweis)
        b.save()
        protokollieren(Aktion.EMPB_ENTSCHEIDUNG, f"{b.get_entscheidung_display()} (SHA-256 "
                       f"{b.nachweis_pruefsumme[:12]}…)", empb=b, benutzer=benutzer)
    veroeffentlichen("pruefmittel.empb_entschieden", empb=b.pk, entscheidung=entscheidung)
    return b


def empb_stornieren(b, grund, benutzer=None):
    if not (grund or "").strip():
        raise PMFehler("Bitte einen Stornogrund angeben.")
    with transaction.atomic():
        b = Erstmusterbericht.objects.select_for_update().get(pk=b.pk)
        _offen_pruefen(b)
        b.status, b.stornogrund = Erstmusterbericht.Status.STORNIERT, grund.strip()[:300]
        b.save(update_fields=["status", "stornogrund"])
        protokollieren(Aktion.STORNIERT, b.stornogrund, empb=b, benutzer=benutzer)
    return b
