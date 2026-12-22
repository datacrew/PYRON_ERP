"""Fachlogik der Instandhaltung (P5 Feature E3) – einzige Stelle, an der Aufträge, Störmeldungen und Zähler ihren
Zustand ändern.

Fälligkeit eines Wartungsplans („was zuerst eintritt"):

* zeitbasiert: ``letzte_ausfuehrung + Intervall`` (ohne Ausführung: ``beginn``); fällig ab ``Datum − Vorlauf (Tage)``
* zählerbasiert: ``letzter_zaehlerstand + Zählerintervall`` (ohne Ausführung: Intervall ab 0); fällig, sobald der
  aktuelle Zählerstand ``Fälligkeitsstand − Vorlauf (Einheiten)`` erreicht
* Je Plan existiert höchstens ein offener Auftrag; erst die Erledigung setzt die Basis (Datum/Zählerstand) neu.

Kapazitätswirkung: Ein eingeplanter Auftrag mit Arbeitsplatz erzeugt bzw. pflegt eine ``produktion.Ausfallzeit``
(Grund Wartung bzw. Störung) – die Kapazitätsplanung (``apps.produktion.kalender``) rechnet sie automatisch ab.
Wird früher erledigt, wird die Ausfallzeit auf den Erledigungstag gekürzt; Stornierung entfernt sie.

Ersatzteile werden über ``apps.lager.services.buchen`` (Quelle „instandhaltung") entnommen; Korrektur nur als
Rückgabe (Zugang), nie durch Ändern der Entnahme.
"""
import calendar
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from apps.core.events import veroeffentlichen
from apps.core.nummernkreise import naechste_nummer

from .models import (
    Ersatzteilentnahme, IHFehler, IHProtokoll, Prioritaet, Stoermeldung, Wartungsauftrag, Wartungsplan, Zaehler,
    Zaehlerstand, sha256,
)

Status = Wartungsauftrag.Status
Aktion = IHProtokoll.Aktion
NULL = Decimal(0)


def _d(wert, feld="Wert"):
    if wert is None or wert == "":
        return None
    try:
        return Decimal(str(wert).replace(",", "."))
    except (InvalidOperation, ValueError):
        raise IHFehler(f"{feld}: „{wert}“ ist keine gültige Zahl.") from None


def _benutzer(benutzer):
    return benutzer if getattr(benutzer, "pk", None) else None


def protokollieren(aktion, text="", *, auftrag=None, plan=None, stoermeldung=None, benutzer=None):
    bezug = (auftrag.nummer if auftrag else stoermeldung.nummer if stoermeldung else plan.code if plan else "")
    return IHProtokoll.objects.create(aktion=aktion, auftrag=auftrag, plan=plan, stoermeldung=stoermeldung,
                                      bezug=bezug[:40], text=(text or "")[:500], benutzer=_benutzer(benutzer))


# ------------------------------------------------------------------ Fälligkeit

def monate_addieren(d, monate):
    m = d.month - 1 + monate
    jahr, monat = d.year + m // 12, m % 12 + 1
    return d.replace(year=jahr, month=monat, day=min(d.day, calendar.monthrange(jahr, monat)[1]))


def intervall_addieren(d, wert, einheit):
    if einheit == Wartungsplan.Einheit.TAGE:
        return d + timedelta(days=wert)
    if einheit == Wartungsplan.Einheit.WOCHEN:
        return d + timedelta(weeks=wert)
    return monate_addieren(d, wert)


@dataclass
class Faelligkeit:
    datum: object = None            # zeitbasierte Fälligkeit (date) oder None
    stand: Decimal = None           # zählerbasierte Fälligkeit (Zählerstand) oder None
    zaehler_aktuell: Decimal = None
    zeit_faellig: bool = False
    zaehler_faellig: bool = False

    @property
    def faellig(self):
        return self.zeit_faellig or self.zaehler_faellig

    @property
    def grund(self):
        teile = []
        if self.zeit_faellig:
            teile.append(f"Termin {self.datum:%d.%m.%Y}")
        if self.zaehler_faellig:
            teile.append(f"Zählerstand {self.zaehler_aktuell.normalize():f} ≥ {self.stand.normalize():f}")
        return " und ".join(teile) or "nicht fällig"


def faelligkeit(plan, heute=None):
    """Berechnet die nächste Fälligkeit eines Plans (ohne Datenbankzugriff außer dem bereits geladenen Zähler)."""
    heute = heute or timezone.localdate()
    f = Faelligkeit()
    if plan.intervall_wert:
        f.datum = (intervall_addieren(plan.letzte_ausfuehrung, plan.intervall_wert, plan.intervall_einheit)
                   if plan.letzte_ausfuehrung else plan.beginn)
        f.zeit_faellig = heute >= f.datum - timedelta(days=plan.vorlauf_tage)
    if plan.zaehler_id and plan.intervall_zaehler:
        f.stand = (plan.letzter_zaehlerstand or NULL) + plan.intervall_zaehler
        f.zaehler_aktuell = plan.zaehler.stand
        f.zaehler_faellig = f.zaehler_aktuell >= f.stand - (plan.vorlauf_zaehler or NULL)
    return f


def _nummer(code):
    return naechste_nummer(code, timezone.localdate())


def _auftrag_erzeugen(*, art, titel, benutzer, **felder):
    a = Wartungsauftrag.objects.create(nummer=_nummer("WARTUNG"), art=art, titel=titel[:200],
                                       erstellt_von=_benutzer(benutzer), **felder)
    protokollieren(Aktion.AUFTRAG, f"{a.get_art_display()}: {a.titel}", auftrag=a, plan=a.plan,
                   stoermeldung=a.stoermeldung, benutzer=benutzer)
    return a


def auftrag_aus_plan(plan, f=None, benutzer=None, heute=None):
    """Legt den Wartungsauftrag für einen fälligen Plan an (ohne Fälligkeitsprüfung, z. B. „jetzt auslösen")."""
    heute = heute or timezone.localdate()
    f = f or faelligkeit(plan, heute)
    with transaction.atomic():
        plan = Wartungsplan.objects.select_for_update(of=("self",)).select_related("zaehler").get(pk=plan.pk)
        if plan.auftraege.filter(status__in=Wartungsauftrag.OFFENE_STATI).exists():
            raise IHFehler(f"Für den Wartungsplan {plan.code} gibt es bereits einen offenen Auftrag.")
        a = _auftrag_erzeugen(
            art=Wartungsauftrag.Art.PLAN, titel=plan.bezeichnung, benutzer=benutzer, plan=plan,
            arbeitsplatz=plan.arbeitsplatz, anlage=plan.anlage, werkzeug=plan.werkzeug, beschreibung=plan.beschreibung,
            faellig_am=f.datum if f.datum else heute, faellig_zaehlerstand=f.stand,
            prioritaet=Prioritaet.MITTEL, zustaendig=plan.verantwortlich,
            checkliste=[{"text": t, "erledigt": False} for t in plan.checkliste],
            stunden_je_tag=plan.dauer_stunden)
        if plan.automatisch_einplanen and plan.arbeitsplatz_id:
            von = max(a.faellig_am, heute)
            einplanen(a, von, von + timedelta(days=plan.dauer_tage - 1), plan.dauer_stunden, benutzer=benutzer)
    return a


@dataclass
class Pruefergebnis:
    geprueft: int = 0
    erzeugt: int = 0
    eingeplant: int = 0
    offen_vorhanden: int = 0
    auftraege: list = None

    def als_dict(self):
        return {"geprueft": self.geprueft, "erzeugt": self.erzeugt, "eingeplant": self.eingeplant,
                "offen_vorhanden": self.offen_vorhanden, "auftraege": [a.nummer for a in self.auftraege or []]}

    @property
    def meldung(self):
        return (f"{self.geprueft} Wartungspläne geprüft, {self.erzeugt} Aufträge erzeugt "
                f"({self.eingeplant} automatisch eingeplant), {self.offen_vorhanden} bereits offen.")


def faelligkeiten_pruefen(heute=None, benutzer=None, fortschritt=None):
    """Erzeugt für alle aktiven, fälligen Pläne ohne offenen Auftrag einen Wartungsauftrag (Job und Oberfläche)."""
    heute = heute or timezone.localdate()
    erg = Pruefergebnis(auftraege=[])
    offen = set(Wartungsauftrag.objects.filter(status__in=Wartungsauftrag.OFFENE_STATI, plan__isnull=False)
                .values_list("plan_id", flat=True))
    plaene = list(Wartungsplan.objects.filter(aktiv=True).select_related("zaehler"))
    for i, plan in enumerate(plaene, 1):
        erg.geprueft += 1
        f = faelligkeit(plan, heute)
        if not f.faellig:
            continue
        if plan.pk in offen:
            erg.offen_vorhanden += 1
            continue
        a = auftrag_aus_plan(plan, f, benutzer=benutzer, heute=heute)
        erg.erzeugt += 1
        erg.eingeplant += a.status == Status.GEPLANT
        erg.auftraege.append(a)
        if fortschritt:
            fortschritt(int(i * 100 / len(plaene)), f"{plan.code}: {f.grund}")
    protokollieren(Aktion.FAELLIGKEIT, erg.meldung, benutzer=benutzer)
    return erg


# ------------------------------------------------------------------ Aufträge

def _sperren(auftrag):
    return Wartungsauftrag.objects.select_for_update().get(pk=auftrag.pk)


def _status_pruefen(a, erlaubt, was):
    if a.status not in erlaubt:
        raise IHFehler(f"Wartungsauftrag {a.nummer} ({a.get_status_display()}) kann nicht {was} werden.")


def auftrag_anlegen(*, titel, arbeitsplatz=None, anlage=None, werkzeug=None, benutzer=None,
                    art=Wartungsauftrag.Art.SONSTIG, **felder):
    if not (arbeitsplatz or anlage or werkzeug):
        raise IHFehler("Bitte einen Arbeitsplatz, eine Anlage oder ein Werkzeug angeben.")
    if not (titel or "").strip():
        raise IHFehler("Bitte einen Titel angeben.")
    checkliste = felder.pop("checkliste", None) or []
    if isinstance(checkliste, str):
        checkliste = [{"text": z.strip(), "erledigt": False} for z in checkliste.splitlines() if z.strip()]
    return _auftrag_erzeugen(art=art, titel=titel.strip(), benutzer=benutzer, arbeitsplatz=arbeitsplatz,
                             anlage=anlage, werkzeug=werkzeug, checkliste=checkliste, **felder)


def einplanen(auftrag, von, bis=None, stunden_je_tag=None, benutzer=None):
    """Plant den Auftrag ein; mit Arbeitsplatz entsteht/ändert sich die Ausfallzeit in der Kapazitätsplanung."""
    from apps.produktion.models import Ausfallzeit

    bis = bis or von
    if von is None or bis < von:
        raise IHFehler("Der Planungszeitraum ist ungültig (Bis vor Von).")
    stunden = _d(stunden_je_tag, "Stillstand je Tag")
    if stunden is not None and not (NULL < stunden <= 24):
        raise IHFehler("Der Stillstand je Tag muss zwischen 0 und 24 Stunden liegen (leer = ganztägig).")
    with transaction.atomic():
        a = _sperren(auftrag)
        _status_pruefen(a, (Status.OFFEN, Status.GEPLANT, Status.IN_ARBEIT), "eingeplant")
        a.geplant_von, a.geplant_bis, a.stunden_je_tag = von, bis, stunden
        if a.arbeitsplatz_id:
            grund = Ausfallzeit.Grund.STOERUNG if a.art == Wartungsauftrag.Art.STOERUNG else Ausfallzeit.Grund.WARTUNG
            daten = {"arbeitsplatz_id": a.arbeitsplatz_id, "von": von, "bis": bis, "stunden_je_tag": stunden,
                     "grund": grund, "bemerkung": f"{a.nummer} {a.titel}"[:200]}
            if a.ausfallzeit_id:
                Ausfallzeit.objects.filter(pk=a.ausfallzeit_id).update(**daten)
            else:
                a.ausfallzeit = Ausfallzeit.objects.create(**daten)
        if a.status == Status.OFFEN:
            a.status = Status.GEPLANT
        a.save()
        dauer = "ganztägig" if stunden is None else f"{stunden.normalize():f} h/Tag"
        protokollieren(Aktion.GEPLANT, f"{von:%d.%m.%Y}–{bis:%d.%m.%Y}, {dauer}"
                       + (" (Ausfallzeit in der Kapazitätsplanung)" if a.ausfallzeit_id else ""),
                       auftrag=a, benutzer=benutzer)
    auftrag.refresh_from_db()
    return auftrag


def beginnen(auftrag, benutzer=None):
    with transaction.atomic():
        a = _sperren(auftrag)
        _status_pruefen(a, (Status.OFFEN, Status.GEPLANT), "begonnen")
        a.status, a.begonnen_am = Status.IN_ARBEIT, timezone.now()
        if benutzer and not a.zustaendig_id and _benutzer(benutzer):
            a.zustaendig = benutzer
        a.save()
        protokollieren(Aktion.BEGONNEN, auftrag=a, benutzer=benutzer)
    auftrag.refresh_from_db()
    return auftrag


def _netto_entnommen(auftrag, artikel, charge=None):
    qs = auftrag.entnahmen.filter(artikel=artikel, charge=charge)
    summen = dict(qs.values("art").annotate(s=Sum("menge")).values_list("art", "s"))
    return (summen.get(Ersatzteilentnahme.Art.ENTNAHME) or NULL) - (summen.get(Ersatzteilentnahme.Art.RUECKGABE)
                                                                    or NULL)


def ersatzteil_buchen(auftrag, artikel, menge, lagerort, *, lagerplatz=None, charge=None, rueckgabe=False,
                      benutzer=None):
    """Entnahme (Lagerabgang) bzw. Rückgabe (Lagerzugang) eines Ersatzteils zum Auftrag."""
    from apps.lager import services as lager
    from apps.lager.models import Bestandsart, LagerFehler, Lagerbewegung

    menge = _d(menge, "Menge")
    if menge is None or menge <= 0:
        raise IHFehler("Die Menge muss größer als 0 sein.")
    with transaction.atomic():
        a = _sperren(auftrag)
        _status_pruefen(a, Wartungsauftrag.OFFENE_STATI, "mit Ersatzteilen bebucht")
        ort = (lagerort, lagerplatz, Bestandsart.FREI)
        if rueckgabe and _netto_entnommen(a, artikel, charge) < menge:
            raise IHFehler(f"Es kann höchstens die entnommene Menge von {artikel.artikelnummer} zurückgegeben "
                           f"werden ({_netto_entnommen(a, artikel, charge).normalize():f}).")
        try:
            bewegung = lager.buchen(
                Lagerbewegung.Art.ZUGANG if rueckgabe else Lagerbewegung.Art.ABGANG, artikel, menge,
                nach=ort if rueckgabe else None, von=None if rueckgabe else ort, charge=charge, benutzer=benutzer,
                quelle="instandhaltung", quelle_id=a.pk, beleg_nummer=a.nummer,
                grund=f"Wartungsauftrag {a.nummer}: {a.titel}")
        except LagerFehler as exc:
            raise IHFehler(str(exc)) from None
        e = Ersatzteilentnahme.objects.create(
            auftrag=a, art=Ersatzteilentnahme.Art.RUECKGABE if rueckgabe else Ersatzteilentnahme.Art.ENTNAHME,
            artikel=artikel, charge=charge, lagerort=lagerort, lagerplatz=lagerplatz, menge=menge,
            wert=abs(bewegung.wert), bewegung=bewegung, benutzer=_benutzer(benutzer))
        protokollieren(Aktion.RUECKGABE if rueckgabe else Aktion.ENTNAHME,
                       f"{menge.normalize():f} × {artikel.artikelnummer} {artikel.bezeichnung} "
                       f"({'an' if rueckgabe else 'aus'} {lagerort.code}, {e.wert} €)", auftrag=a, benutzer=benutzer)
    return e


def nachweis_text(a, erledigte):
    """Deterministischer Klartext des Wartungsnachweises (Grundlage der SHA-256-Prüfsumme)."""
    zeilen = [f"Wartungsnachweis {a.nummer}", f"Art: {a.get_art_display()}", f"Titel: {a.titel}",
              f"Objekt: {a.objekt_text}"]
    if a.plan_id:
        zeilen.append(f"Wartungsplan: {a.plan.code} {a.plan.bezeichnung}")
    if a.stoermeldung_id:
        zeilen.append(f"Störmeldung: {a.stoermeldung.nummer}")
    zeilen += [f"Erledigt am: {a.erledigt_am:%d.%m.%Y}", f"Ausgeführt von: {a.ausgefuehrt_von or '–'}",
               f"Arbeitszeit (h): {a.arbeitszeit_stunden if a.arbeitszeit_stunden is not None else '–'}",
               f"Zählerstand: {a.zaehlerstand_erledigung if a.zaehlerstand_erledigung is not None else '–'}"]
    if a.checkliste:
        zeilen.append("Checkliste:")
        zeilen += [f"  [{'x' if i in erledigte else ' '}] {p['text']}" for i, p in enumerate(a.checkliste)]
    entnahmen = list(a.entnahmen.select_related("artikel").order_by("pk"))
    if entnahmen:
        zeilen.append("Ersatzteile:")
        zeilen += [f"  {'-' if e.art == Ersatzteilentnahme.Art.ENTNAHME else '+'}{e.menge.normalize():f} "
                   f"{e.artikel.artikelnummer} {e.artikel.bezeichnung} ({e.wert} €)" for e in entnahmen]
    zeilen += ["Ergebnis / Befund:", a.ergebnis or "–"]
    return "\n".join(zeilen)


def erledigen(auftrag, *, erledigt_am=None, ergebnis="", ausgefuehrt_von="", arbeitszeit_stunden=None,
              zaehlerstand=None, erledigte_punkte=None, benutzer=None):
    """Schließt den Auftrag ab: Nachweis wird erzeugt und per SHA-256 festgeschrieben (danach unveränderbar)."""
    from apps.produktion.models import Ausfallzeit

    erledigt_am = erledigt_am or timezone.localdate()
    if erledigt_am > timezone.localdate():
        raise IHFehler("Das Erledigungsdatum darf nicht in der Zukunft liegen.")
    if not (ergebnis or "").strip():
        raise IHFehler("Bitte Ergebnis / Befund angeben – er ist Teil des Wartungsnachweises.")
    stand = _d(zaehlerstand, "Zählerstand")
    stunden = _d(arbeitszeit_stunden, "Arbeitszeit")
    if stunden is not None and stunden < 0:
        raise IHFehler("Die Arbeitszeit darf nicht negativ sein.")
    erledigte = {int(i) for i in (erledigte_punkte or [])}
    with transaction.atomic():
        a = _sperren(auftrag)
        _status_pruefen(a, Wartungsauftrag.OFFENE_STATI, "erledigt")
        zaehler = a.plan.zaehler if a.plan_id and a.plan.zaehler_id else None
        if stand is not None and zaehler is not None:
            zaehler_ablesen(zaehler, stand, benutzer=benutzer, quelle=Zaehlerstand.Quelle.ERLEDIGUNG,
                            bemerkung=f"Erledigung {a.nummer}")
            zaehler.refresh_from_db()
        if stand is None and zaehler is not None:
            stand = zaehler.stand
        # Kapazität: Ausfallzeit auf den tatsächlichen Erledigungstag kürzen bzw. entfernen
        if a.ausfallzeit_id:
            az = Ausfallzeit.objects.filter(pk=a.ausfallzeit_id).first()
            if az and erledigt_am < az.bis:
                if erledigt_am >= az.von:
                    Ausfallzeit.objects.filter(pk=az.pk).update(bis=erledigt_am)
                else:
                    a.ausfallzeit = None
                    a.save(update_fields=["ausfallzeit"])
                    az.delete()
        a.checkliste = [{"text": p["text"], "erledigt": i in erledigte} for i, p in enumerate(a.checkliste or [])]
        a.erledigt_am, a.ergebnis, a.ausgefuehrt_von = erledigt_am, ergebnis.strip(), (ausgefuehrt_von or "")[:120]
        a.arbeitszeit_stunden, a.zaehlerstand_erledigung = stunden, stand
        a.erledigt_von = _benutzer(benutzer)
        a.nachweis = nachweis_text(a, erledigte)
        a.nachweis_pruefsumme = sha256(a.nachweis)
        a.status = Status.ERLEDIGT
        a.save()
        if a.plan_id:
            Wartungsplan.objects.filter(pk=a.plan_id).update(
                letzte_ausfuehrung=erledigt_am, letzter_zaehlerstand=stand if zaehler is not None else None)
        if a.stoermeldung_id:
            Stoermeldung.objects.filter(pk=a.stoermeldung_id).update(status=Stoermeldung.Status.BEHOBEN)
        protokollieren(Aktion.ERLEDIGT, f"Nachweis SHA-256 {a.nachweis_pruefsumme}", auftrag=a, benutzer=benutzer)
    veroeffentlichen("instandhaltung.erledigt", auftrag=a, benutzer=benutzer)
    auftrag.refresh_from_db()
    return auftrag


def stornieren(auftrag, grund, benutzer=None):
    if not (grund or "").strip():
        raise IHFehler("Bitte einen Stornogrund angeben.")
    with transaction.atomic():
        a = _sperren(auftrag)
        _status_pruefen(a, (Status.OFFEN, Status.GEPLANT), "storniert")
        for artikel_id, charge_id in a.entnahmen.values_list("artikel_id", "charge_id").distinct():
            if _netto_entnommen(a, artikel_id, charge_id) != 0:
                raise IHFehler("Vor dem Storno müssen alle entnommenen Ersatzteile zurückgegeben werden.")
        az_id = a.ausfallzeit_id
        a.status, a.stornogrund, a.ausfallzeit = Status.STORNIERT, grund.strip()[:300], None
        a.save()
        if az_id:
            from apps.produktion.models import Ausfallzeit
            Ausfallzeit.objects.filter(pk=az_id).delete()
        if a.stoermeldung_id:
            Stoermeldung.objects.filter(pk=a.stoermeldung_id, status=Stoermeldung.Status.IN_ARBEIT).update(
                status=Stoermeldung.Status.NEU)
        protokollieren(Aktion.STORNIERT, a.stornogrund, auftrag=a, benutzer=benutzer)
    auftrag.refresh_from_db()
    return auftrag


# ------------------------------------------------------------------ Störmeldungen

def stoerung_melden(*, beschreibung, arbeitsplatz=None, anlage=None, werkzeug=None, prioritaet=Prioritaet.MITTEL,
                    stillstand=False, benutzer=None):
    if not (arbeitsplatz or anlage or werkzeug):
        raise IHFehler("Bitte die betroffene Maschine (Arbeitsplatz), Anlage oder das Werkzeug angeben.")
    if not (beschreibung or "").strip():
        raise IHFehler("Bitte die Störung beschreiben.")
    if stillstand:
        prioritaet = Prioritaet.STILLSTAND
    with transaction.atomic():
        m = Stoermeldung.objects.create(nummer=_nummer("STOERUNG"), beschreibung=beschreibung.strip(),
                                        arbeitsplatz=arbeitsplatz, anlage=anlage, werkzeug=werkzeug,
                                        prioritaet=prioritaet,
                                        stillstand=bool(stillstand), gemeldet_von=_benutzer(benutzer))
        protokollieren(Aktion.STOERUNG, f"{m.get_prioritaet_display()}: {m.beschreibung[:200]}", stoermeldung=m,
                       benutzer=benutzer)
    veroeffentlichen("instandhaltung.stoerung", stoermeldung=m, benutzer=benutzer)
    return m


def stoerung_uebernehmen(meldung, benutzer=None, zustaendig=None, titel=""):
    """Überführt eine Störmeldung in einen Störungsauftrag; bei Stillstand sofort Ausfallzeit für heute."""
    with transaction.atomic():
        m = Stoermeldung.objects.select_for_update().get(pk=meldung.pk)
        if m.status != Stoermeldung.Status.NEU:
            raise IHFehler(f"Störmeldung {m.nummer} ist nicht mehr neu ({m.get_status_display()}).")
        a = _auftrag_erzeugen(art=Wartungsauftrag.Art.STOERUNG, benutzer=benutzer,
                              titel=(titel or f"Störung {m.nummer}: {m.beschreibung.splitlines()[0]}")[:200],
                              beschreibung=m.beschreibung, stoermeldung=m, arbeitsplatz=m.arbeitsplatz,
                              anlage=m.anlage, werkzeug=m.werkzeug, prioritaet=m.prioritaet,
                              faellig_am=timezone.localdate(),
                              zustaendig=zustaendig)
        m.status = Stoermeldung.Status.IN_ARBEIT
        m.save(update_fields=["status"])
        if m.stillstand and a.arbeitsplatz_id:
            heute = timezone.localdate()
            einplanen(a, heute, heute, None, benutzer=benutzer)
    a.refresh_from_db()
    return a


def stoerung_ablehnen(meldung, grund, benutzer=None):
    if not (grund or "").strip():
        raise IHFehler("Bitte einen Ablehnungsgrund angeben.")
    with transaction.atomic():
        m = Stoermeldung.objects.select_for_update().get(pk=meldung.pk)
        if m.status != Stoermeldung.Status.NEU:
            raise IHFehler(f"Störmeldung {m.nummer} ist nicht mehr neu ({m.get_status_display()}).")
        m.status, m.ablehnungsgrund = Stoermeldung.Status.ABGELEHNT, grund.strip()[:300]
        m.save(update_fields=["status", "ablehnungsgrund"])
        protokollieren(Aktion.STOERUNG_ABGELEHNT, m.ablehnungsgrund, stoermeldung=m, benutzer=benutzer)
    meldung.refresh_from_db()
    return meldung


# ------------------------------------------------------------------ Zähler

def zaehler_ablesen(zaehler, stand, *, benutzer=None, quelle=Zaehlerstand.Quelle.MANUELL, zeitpunkt=None,
                    bemerkung=""):
    stand = _d(stand, "Zählerstand")
    if stand is None or stand < 0:
        raise IHFehler("Bitte einen gültigen Zählerstand (≥ 0) angeben.")
    with transaction.atomic():
        z = Zaehler.objects.select_for_update().get(pk=zaehler.pk)
        if not z.aktiv:
            raise IHFehler(f"Der Zähler „{z.bezeichnung}“ ist inaktiv.")
        if stand < z.stand:
            raise IHFehler(f"Der Zählerstand darf nicht kleiner werden (bisher {z.stand.normalize():f} "
                           f"{z.einheit}).")
        zs = Zaehlerstand.objects.create(zaehler=z, stand=stand, zeitpunkt=zeitpunkt or timezone.now(),
                                         quelle=quelle, bemerkung=(bemerkung or "")[:200],
                                         benutzer=_benutzer(benutzer))
        z.stand, z.stand_am = stand, zs.zeitpunkt
        z.save(update_fields=["stand", "stand_am"])
        protokollieren(Aktion.ZAEHLER, f"{z.bezeichnung}: {stand.normalize():f} {z.einheit}", benutzer=benutzer)
    zaehler.refresh_from_db()
    return zs


def uebersicht(heute=None):
    """Kennzahlen für Übersicht/Dashboard (wenige, konstante Abfragen)."""
    from django.db.models import Count, Q

    heute = heute or timezone.localdate()
    auftraege = Wartungsauftrag.objects.aggregate(
        offen=Count("pk", filter=Q(status__in=Wartungsauftrag.OFFENE_STATI)),
        ueberfaellig=Count("pk", filter=Q(status__in=Wartungsauftrag.OFFENE_STATI, faellig_am__lt=heute)),
        in_arbeit=Count("pk", filter=Q(status=Status.IN_ARBEIT)))
    auftraege["stoerungen_neu"] = Stoermeldung.objects.filter(status=Stoermeldung.Status.NEU).count()
    plaene = list(Wartungsplan.objects.filter(aktiv=True).select_related("zaehler", "arbeitsplatz", "anlage",
                                                                               "werkzeug"))
    offen = set(Wartungsauftrag.objects.filter(status__in=Wartungsauftrag.OFFENE_STATI, plan__isnull=False)
                .values_list("plan_id", flat=True))
    vorschau = []
    for p in plaene:
        f = faelligkeit(p, heute)
        vorschau.append((p, f, p.pk in offen))
    vorschau.sort(key=lambda t: (not t[1].faellig, t[1].datum or heute + timedelta(days=36500)))
    auftraege["plaene_faellig"] = sum(1 for _, f, o in vorschau if f.faellig and not o)
    return auftraege, vorschau
