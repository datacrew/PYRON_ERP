"""Fachlogik der Werkzeugverwaltung (P6 D2) – einzige Stelle, an der Werkzeuge Einsatzort, Zustand und Status und
Reservierungen ihren Status ändern. Jede Änderung schreibt einen Eintrag ins Werkzeugprotokoll.

Verfügbarkeit eines Werkzeugs in einem Zeitraum:

* Status „Aktiv“ (gesperrte und ausgemusterte Werkzeuge sind nie verfügbar),
* Zustand „Gut“ oder „Verschleiß“ (defekt bzw. in Reparatur → nicht verfügbar),
* keine Überschneidung mit einer aktiven Reservierung (reserviert/ausgegeben) – Vergleich tagesgenau, ``von`` und
  ``bis`` inklusive,
* Prüffrist und Standmenge aus der Instandhaltung: Bei überschrittener Frist (Wartungsplan fällig am < heute bzw.
  Zählerstand ≥ Fälligkeitsstand) oder erreichter Standmenge ist keine Ausgabe möglich; reserviert werden kann
  weiterhin (mit Hinweis), weil die Wartung bis zum Einsatz erledigt sein kann.

Prüffristen, Wartung und Standzeit werden **nur gelesen** (``wartungsinfo``); maßgeblich bleiben die Wartungspläne,
Zähler, Wartungsaufträge und Störmeldungen der Instandhaltung. Die Nutzung bei Rückgabe wird über
``apps.instandhaltung.services.zaehler_ablesen`` auf den Standzeitzähler gebucht (Quelle „Werkzeugrückgabe“).
"""
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import timedelta
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.db.models import Count, Q
from django.utils import timezone

from apps.core.nummernkreise import naechste_nummer

from .models import Reservierung, Werkzeug, Werkzeugprotokoll, WZFehler

Aktion = Werkzeugprotokoll.Aktion
Ort = Werkzeug.Ort
RStatus = Reservierung.Status
NULL = Decimal(0)
#: Prüffristen, die in so vielen Tagen fällig werden, gelten als „bald fällig“ (Hinweis in Listen).
FRIST_HINWEIS_TAGE = 14
#: Stammdatenfelder, die ``werkzeug_aendern`` setzen darf (Einsatzort, Zustand und Status nur über eigene Aktionen).
STAMMFELDER = ("bezeichnung", "art", "artikel", "erzeugnis", "hersteller", "typ", "seriennummer", "zeichnung",
               "eigentuemer", "anlage", "lagerort", "lagerplatz", "standmenge", "bemerkung")


def _benutzer(benutzer):
    return benutzer if getattr(benutzer, "pk", None) else None


def _d(wert, feld="Wert"):
    if wert is None or wert == "":
        return None
    try:
        return Decimal(str(wert).replace(",", "."))
    except (InvalidOperation, ValueError):
        raise WZFehler(f"{feld}: „{wert}“ ist keine gültige Zahl.") from None


def protokollieren(w, aktion, text="", *, reservierung=None, ort_vorher="", zustand_vorher="", menge=None,
                   benutzer=None):
    return Werkzeugprotokoll.objects.create(
        werkzeug=w, reservierung=reservierung, aktion=aktion, ort_vorher=(ort_vorher or "")[:200],
        ort_nachher=w.ort_text[:200], zustand_vorher=zustand_vorher or "", zustand_nachher=w.zustand, menge=menge,
        text=(text or "")[:500], benutzer=_benutzer(benutzer))


def _sperren(werkzeug):
    """Zeilensperre auf dem Werkzeug – serialisiert Reservierung, Ausgabe und Rückgabe desselben Werkzeugs."""
    return (Werkzeug.objects.select_for_update(of=("self",))
            .select_related("ort_arbeitsplatz", "lagerort", "lagerplatz").get(pk=werkzeug.pk))


def _neu_laden(werkzeug):
    werkzeug.refresh_from_db()
    for feld in ("ort_arbeitsplatz", "lagerort", "lagerplatz", "ort_reservierung"):
        werkzeug._state.fields_cache.pop(feld, None)
    return werkzeug


# ------------------------------------------------------------------ Prüffristen / Standzeit (nur lesend)

@dataclass
class Wartungsinfo:
    """Aus der Instandhaltung gelesene Fristen je Werkzeug (keine eigene Datenhaltung)."""
    plaene: list = field(default_factory=list)          # [(Wartungsplan, Faelligkeit)]
    naechste_frist: object = None                       # frühestes Fälligkeitsdatum aller aktiven Pläne
    frist_ueberschritten: bool = False                  # Datum < heute oder Zählerstand ≥ Fälligkeitsstand
    frist_bald: bool = False                            # innerhalb FRIST_HINWEIS_TAGE bzw. im Zählervorlauf
    zaehler: object = None                              # Standzeitzähler (erster aktiver Zähler des Werkzeugs)
    standmenge_erreicht: bool = False
    standzeit_prozent: object = None
    offene_auftraege: int = 0
    offene_stoerungen: int = 0

    @property
    def ampel(self):
        if self.frist_ueberschritten or self.standmenge_erreicht:
            return "rot"
        if self.frist_bald or self.offene_auftraege or self.offene_stoerungen:
            return "gelb"
        return "gruen"

    @property
    def hinweise(self):
        h = []
        if self.frist_ueberschritten:
            h.append("Prüf-/Wartungsfrist überschritten")
        elif self.frist_bald:
            h.append("Prüf-/Wartungsfrist bald fällig")
        if self.standmenge_erreicht:
            h.append("Standmenge erreicht")
        if self.offene_auftraege:
            h.append(f"{self.offene_auftraege} offene(r) Wartungsauftrag/-aufträge")
        if self.offene_stoerungen:
            h.append(f"{self.offene_stoerungen} offene Störmeldung(en)")
        return h


def wartungsinfo(werkzeuge, heute=None):
    """Liest Prüffristen, Standzeit und offene Instandhaltungsvorgänge für mehrere Werkzeuge in vier Abfragen
    (unabhängig von der Anzahl der Werkzeuge). Ergebnis: ``{werkzeug_id: Wartungsinfo}``."""
    from apps.instandhaltung.models import Stoermeldung, Wartungsauftrag, Wartungsplan, Zaehler
    from apps.instandhaltung.services import faelligkeit

    heute = heute or timezone.localdate()
    werkzeuge = list(werkzeuge)
    ids = [w.pk for w in werkzeuge]
    info = {pk: Wartungsinfo() for pk in ids}
    if not ids:
        return info
    for z in Zaehler.objects.filter(werkzeug_id__in=ids, aktiv=True).order_by("pk"):
        if info[z.werkzeug_id].zaehler is None:
            info[z.werkzeug_id].zaehler = z
    for p in Wartungsplan.objects.filter(werkzeug_id__in=ids, aktiv=True).select_related("zaehler").order_by("code"):
        f = faelligkeit(p, heute)
        i = info[p.werkzeug_id]
        i.plaene.append((p, f))
        if f.datum and (i.naechste_frist is None or f.datum < i.naechste_frist):
            i.naechste_frist = f.datum
        if (f.datum and f.datum < heute) or (f.stand is not None and f.zaehler_aktuell >= f.stand):
            i.frist_ueberschritten = True
        elif (f.datum and f.datum <= heute + timedelta(days=FRIST_HINWEIS_TAGE)) or f.zaehler_faellig:
            i.frist_bald = True
    for row in (Wartungsauftrag.objects.filter(werkzeug_id__in=ids, status__in=Wartungsauftrag.OFFENE_STATI)
                .values("werkzeug_id").annotate(n=Count("pk"))):
        info[row["werkzeug_id"]].offene_auftraege = row["n"]
    for row in (Stoermeldung.objects.filter(werkzeug_id__in=ids, status__in=[Stoermeldung.Status.NEU,
                                                                             Stoermeldung.Status.IN_ARBEIT])
                .values("werkzeug_id").annotate(n=Count("pk"))):
        info[row["werkzeug_id"]].offene_stoerungen = row["n"]
    for w in werkzeuge:
        i = info[w.pk]
        if w.standmenge and i.zaehler is not None:
            i.standzeit_prozent = min(Decimal(999), (i.zaehler.stand * 100 / w.standmenge).quantize(Decimal("1")))
            i.standmenge_erreicht = i.zaehler.stand >= w.standmenge
    return info


# ------------------------------------------------------------------ Verfügbarkeit

def konflikte(werkzeug, von, bis, ohne=None):
    """Aktive Reservierungen des Werkzeugs, die sich mit [von, bis] überschneiden."""
    qs = (Reservierung.objects.filter(werkzeug=werkzeug, status__in=Reservierung.AKTIVE_STATI, von__lte=bis,
                                      bis__gte=von).select_related("auftrag", "arbeitsgang"))
    if ohne is not None:
        qs = qs.exclude(pk=ohne.pk)
    return list(qs)


def hindernisse(w, info=None):
    """Gründe, warum ein Werkzeug derzeit nicht ausgegeben werden kann (leer = ausgabebereit)."""
    gruende = []
    if w.status != Werkzeug.Status.AKTIV:
        gruende.append(f"Status „{w.get_status_display()}“")
    if w.zustand not in Werkzeug.NUTZBARE_ZUSTAENDE:
        gruende.append(f"Zustand „{w.get_zustand_display()}“")
    if info is not None:
        if info.frist_ueberschritten:
            gruende.append("Prüf-/Wartungsfrist überschritten (Instandhaltung)")
        if info.standmenge_erreicht:
            gruende.append("Standmenge erreicht (Instandhaltung)")
    return gruende


def verfuegbarkeit(werkzeuge, von, bis, heute=None):
    """Verfügbarkeitsübersicht für einen Zeitraum: ``[(werkzeug, info, reservierungen, frei)]`` in konstant vielen
    Abfragen. ``frei`` = Status aktiv, nutzbarer Zustand und keine überschneidende aktive Reservierung."""
    werkzeuge = list(werkzeuge)
    info = wartungsinfo(werkzeuge, heute)
    res = defaultdict(list)
    for r in (Reservierung.objects.filter(werkzeug__in=[w.pk for w in werkzeuge],
                                          status__in=Reservierung.AKTIVE_STATI, von__lte=bis, bis__gte=von)
              .select_related("auftrag", "arbeitsgang", "arbeitsplatz").order_by("von", "pk")):
        res[r.werkzeug_id].append(r)
    ergebnis = []
    for w in werkzeuge:
        frei = not res[w.pk] and not hindernisse(w)
        ergebnis.append((w, info[w.pk], res[w.pk], frei))
    return ergebnis


# ------------------------------------------------------------------ Stammdaten

def werkzeug_anlegen(*, bezeichnung, nummer="", benutzer=None, **felder):
    if not (bezeichnung or "").strip():
        raise WZFehler("Bitte eine Bezeichnung angeben.")
    unbekannt = set(felder) - set(STAMMFELDER)
    if unbekannt:
        raise WZFehler(f"Unbekannte Felder: {', '.join(sorted(unbekannt))}")
    _stamm_pruefen(felder)
    with transaction.atomic():
        nummer = (nummer or "").strip()
        if nummer:
            if Werkzeug.objects.filter(nummer=nummer).exists():
                raise WZFehler(f"Die Werkzeugnummer {nummer} ist bereits vergeben.")
        else:
            nummer = naechste_nummer("WERKZEUG", timezone.localdate())
        w = Werkzeug.objects.create(nummer=nummer, bezeichnung=bezeichnung.strip(), **felder)
        protokollieren(w, Aktion.ANGELEGT, f"{w.get_art_display()} {w.bezeichnung}", benutzer=benutzer)
    return w


def _stamm_pruefen(felder):
    platz, ort = felder.get("lagerplatz"), felder.get("lagerort")
    if platz is not None and ort is not None and platz.lagerort_id != ort.pk:
        raise WZFehler(f"Der Lagerplatz {platz.code} gehört nicht zum Lagerort {ort.code}.")
    if platz is not None and ort is None:
        felder["lagerort"] = platz.lagerort
    if felder.get("standmenge") is not None and felder["standmenge"] <= 0:
        raise WZFehler("Die Standmenge muss größer als 0 sein (leer = ohne Grenze).")


def werkzeug_aendern(werkzeug, benutzer=None, **felder):
    unbekannt = set(felder) - set(STAMMFELDER)
    if unbekannt:
        raise WZFehler(f"Diese Felder können hier nicht geändert werden: {', '.join(sorted(unbekannt))}")
    _stamm_pruefen(felder)
    with transaction.atomic():
        w = _sperren(werkzeug)
        if w.status == Werkzeug.Status.AUSGEMUSTERT:
            raise WZFehler(f"Werkzeug {w.nummer} ist ausgemustert und kann nicht mehr geändert werden.")
        geaendert = []
        for k, v in felder.items():
            if getattr(w, k) != v:
                setattr(w, k, v)
                geaendert.append(str(Werkzeug._meta.get_field(k).verbose_name))
        if geaendert:
            w.save()
            protokollieren(w, Aktion.GEAENDERT, "Geändert: " + ", ".join(geaendert), ort_vorher=w.ort_text,
                           zustand_vorher=w.zustand, benutzer=benutzer)
    return _neu_laden(werkzeug)


# ------------------------------------------------------------------ Reservierung

def _reservierung_pruefen(w, von, bis, auftrag, arbeitsgang, zweck, ohne=None):
    if not von or not bis:
        raise WZFehler("Bitte den Zeitraum (von/bis) angeben.")
    if bis < von:
        raise WZFehler("Das Ende der Reservierung liegt vor dem Beginn.")
    if w.status != Werkzeug.Status.AKTIV:
        raise WZFehler(f"Werkzeug {w.nummer} ist {w.get_status_display().lower()} und kann nicht reserviert werden.")
    if auftrag is not None and auftrag.status in ("ABGESCHLOSSEN", "STORNIERT"):
        raise WZFehler(f"Der Fertigungsauftrag {auftrag.nummer} ist {auftrag.get_status_display().lower()}.")
    if arbeitsgang is not None and (auftrag is None or arbeitsgang.auftrag_id != auftrag.pk):
        raise WZFehler("Der Arbeitsgang gehört nicht zum gewählten Fertigungsauftrag.")
    if auftrag is None and not (zweck or "").strip():
        raise WZFehler("Ohne Fertigungsauftrag bitte einen Zweck angeben.")
    belegt = konflikte(w, von, bis, ohne=ohne)
    if belegt:
        r = belegt[0]
        raise WZFehler(f"Werkzeug {w.nummer} ist im Zeitraum bereits reserviert: {r.bezug_text} "
                       f"({r.von:%d.%m.%Y}–{r.bis:%d.%m.%Y}).")


def reservieren(werkzeug, *, von, bis, auftrag=None, arbeitsgang=None, arbeitsplatz=None, zweck="", benutzer=None):
    """Reserviert ein Werkzeug; liefert ``(reservierung, hinweise)`` – Hinweise (Zustand, Prüffrist) blockieren die
    Reservierung nicht, wohl aber die spätere Ausgabe."""
    with transaction.atomic():
        w = _sperren(werkzeug)
        _reservierung_pruefen(w, von, bis, auftrag, arbeitsgang, zweck)
        if arbeitsplatz is None and arbeitsgang is not None:
            arbeitsplatz = arbeitsgang.arbeitsplatz
        r = Reservierung.objects.create(werkzeug=w, auftrag=auftrag, arbeitsgang=arbeitsgang,
                                        arbeitsplatz=arbeitsplatz, von=von, bis=bis, zweck=(zweck or "").strip(),
                                        erstellt_von=_benutzer(benutzer))
        protokollieren(w, Aktion.RESERVIERT, f"{r.bezug_text}: {von:%d.%m.%Y}–{bis:%d.%m.%Y}", reservierung=r,
                       ort_vorher=w.ort_text, zustand_vorher=w.zustand, benutzer=benutzer)
    hinweise = [g for g in hindernisse(w, wartungsinfo([w])[w.pk]) if not g.startswith("Status")]
    return r, hinweise


def reservierung_aendern(reservierung, *, von, bis, arbeitsplatz=None, zweck=None, benutzer=None):
    with transaction.atomic():
        w = _sperren(reservierung.werkzeug)
        r = (Reservierung.objects.select_for_update(of=("self",)).select_related("auftrag", "arbeitsgang")
             .get(pk=reservierung.pk))
        if not r.ist_aktiv:
            raise WZFehler(f"Die Reservierung ist {r.get_status_display().lower()} und kann nicht geändert werden.")
        if r.status == RStatus.AUSGEGEBEN and von != r.von:
            raise WZFehler("Das Werkzeug ist bereits ausgegeben – nur das Ende kann verschoben werden.")
        zweck = r.zweck if zweck is None else zweck.strip()
        _reservierung_pruefen(w, von, bis, r.auftrag, r.arbeitsgang, zweck, ohne=r)
        alt = f"{r.von:%d.%m.%Y}–{r.bis:%d.%m.%Y}"
        r.von, r.bis, r.zweck = von, bis, zweck
        if arbeitsplatz is not None:
            r.arbeitsplatz = arbeitsplatz
        r.save(update_fields=["von", "bis", "zweck", "arbeitsplatz"])
        protokollieren(w, Aktion.RES_GEAENDERT, f"{r.bezug_text}: {alt} → {von:%d.%m.%Y}–{bis:%d.%m.%Y}",
                       reservierung=r, ort_vorher=w.ort_text, zustand_vorher=w.zustand, benutzer=benutzer)
    return r


def reservierung_stornieren(reservierung, grund, benutzer=None):
    if not (grund or "").strip():
        raise WZFehler("Bitte einen Stornogrund angeben.")
    with transaction.atomic():
        w = _sperren(reservierung.werkzeug)
        r = (Reservierung.objects.select_for_update(of=("self",)).select_related("auftrag", "arbeitsgang")
             .get(pk=reservierung.pk))
        if r.status != RStatus.RESERVIERT:
            raise WZFehler(f"Nur offene Reservierungen können storniert werden (Status „{r.get_status_display()}“"
                           + (" – bitte zuerst zurückgeben)." if r.status == RStatus.AUSGEGEBEN else ")."))
        r.status, r.stornogrund = RStatus.STORNIERT, grund.strip()[:300]
        r.save(update_fields=["status", "stornogrund"])
        protokollieren(w, Aktion.RES_STORNIERT, f"{r.bezug_text}: {r.stornogrund}", reservierung=r,
                       ort_vorher=w.ort_text, zustand_vorher=w.zustand, benutzer=benutzer)
    reservierung.refresh_from_db()
    return reservierung


# ------------------------------------------------------------------ Einsatzort

def ausgeben(werkzeug, *, arbeitsplatz=None, reservierung=None, benutzer=None, heute=None):
    """Gibt ein Werkzeug aus dem Lager an einen Arbeitsplatz aus. Mit Reservierung wird diese „ausgegeben“; ohne
    Reservierung darf heute keine fremde aktive Reservierung bestehen."""
    heute = heute or timezone.localdate()
    with transaction.atomic():
        w = _sperren(werkzeug)
        if w.ort != Ort.LAGER:
            raise WZFehler(f"Werkzeug {w.nummer} ist nicht im Lager ({w.ort_text}) – bitte umsetzen oder zuerst "
                           f"zurückgeben.")
        gruende = hindernisse(w, wartungsinfo([w], heute)[w.pk])
        if gruende:
            raise WZFehler(f"Werkzeug {w.nummer} kann nicht ausgegeben werden: {'; '.join(gruende)}.")
        r = None
        if reservierung is not None:
            r = (Reservierung.objects.select_for_update(of=("self",))
                 .select_related("auftrag", "arbeitsgang__arbeitsplatz").get(pk=reservierung.pk))
            if r.werkzeug_id != w.pk:
                raise WZFehler("Die Reservierung gehört zu einem anderen Werkzeug.")
            if r.status != RStatus.RESERVIERT:
                raise WZFehler(f"Die Reservierung ist {r.get_status_display().lower()}.")
            if r.bis < heute:
                raise WZFehler(f"Die Reservierung ist abgelaufen (bis {r.bis:%d.%m.%Y}) – bitte verlängern.")
            if r.von > heute:
                if konflikte(w, heute, r.von - timedelta(days=1)):
                    raise WZFehler("Vor Beginn der Reservierung ist das Werkzeug anderweitig reserviert.")
                r.von = heute
            arbeitsplatz = arbeitsplatz or r.arbeitsplatz or (r.arbeitsgang.arbeitsplatz if r.arbeitsgang_id else None)
        else:
            fremd = konflikte(w, heute, heute)
            if fremd:
                raise WZFehler(f"Werkzeug {w.nummer} ist heute reserviert ({fremd[0].bezug_text}) – bitte über die "
                               f"Reservierung ausgeben.")
        if arbeitsplatz is None:
            raise WZFehler("Bitte den Arbeitsplatz angeben, an den das Werkzeug ausgegeben wird.")
        vorher, z = w.ort_text, w.zustand
        w.ort, w.ort_arbeitsplatz, w.ort_extern, w.ort_seit, w.ort_reservierung = (
            Ort.ARBEITSPLATZ, arbeitsplatz, "", timezone.now(), r)
        w.save(update_fields=["ort", "ort_arbeitsplatz", "ort_extern", "ort_seit", "ort_reservierung",
                              "geaendert_am"])
        if r is not None:
            r.status, r.ausgegeben_am = RStatus.AUSGEGEBEN, timezone.now()
            if r.arbeitsplatz_id is None:
                r.arbeitsplatz = arbeitsplatz
            r.save(update_fields=["status", "ausgegeben_am", "von", "arbeitsplatz"])
        protokollieren(w, Aktion.AUSGABE, r.bezug_text if r else "ohne Reservierung", reservierung=r,
                       ort_vorher=vorher, zustand_vorher=z, benutzer=benutzer)
    return _neu_laden(werkzeug)


def umsetzen(werkzeug, *, arbeitsplatz, benutzer=None, text=""):
    if arbeitsplatz is None:
        raise WZFehler("Bitte den neuen Arbeitsplatz angeben.")
    with transaction.atomic():
        w = _sperren(werkzeug)
        if w.ort != Ort.ARBEITSPLATZ:
            raise WZFehler(f"Werkzeug {w.nummer} ist nicht an einem Arbeitsplatz im Einsatz – bitte ausgeben.")
        if w.ort_arbeitsplatz_id == arbeitsplatz.pk:
            raise WZFehler("Das Werkzeug ist bereits an diesem Arbeitsplatz.")
        vorher = w.ort_text
        w.ort_arbeitsplatz, w.ort_seit = arbeitsplatz, timezone.now()
        w.save(update_fields=["ort_arbeitsplatz", "ort_seit", "geaendert_am"])
        protokollieren(w, Aktion.UMSETZUNG, text, reservierung=w.ort_reservierung, ort_vorher=vorher,
                       zustand_vorher=w.zustand, benutzer=benutzer)
    return _neu_laden(werkzeug)


def extern_uebergeben(werkzeug, *, ort_extern, text="", zustand=None, benutzer=None):
    """Übergabe an einen externen Ort (Reparatur, Beschichtung, Kunde). Nur aus dem Lager."""
    if not (ort_extern or "").strip():
        raise WZFehler("Bitte den externen Ort bzw. Dienstleister angeben.")
    with transaction.atomic():
        w = _sperren(werkzeug)
        if w.status == Werkzeug.Status.AUSGEMUSTERT:
            raise WZFehler(f"Werkzeug {w.nummer} ist ausgemustert.")
        if w.ort != Ort.LAGER:
            raise WZFehler(f"Werkzeug {w.nummer} ist nicht im Lager ({w.ort_text}) – bitte zuerst zurückgeben.")
        vorher, z = w.ort_text, w.zustand
        w.ort, w.ort_arbeitsplatz, w.ort_extern, w.ort_seit, w.ort_reservierung = (
            Ort.EXTERN, None, ort_extern.strip()[:150], timezone.now(), None)
        if zustand:
            w.zustand = zustand
        w.save(update_fields=["ort", "ort_arbeitsplatz", "ort_extern", "ort_seit", "ort_reservierung", "zustand",
                              "geaendert_am"])
        protokollieren(w, Aktion.EXTERN, text, ort_vorher=vorher, zustand_vorher=z, benutzer=benutzer)
    return _neu_laden(werkzeug)


def zurueckgeben(werkzeug, *, zustand=None, nutzung=None, text="", stoerung=False, benutzer=None):
    """Rückgabe ins Lager (vom Arbeitsplatz oder von extern). Eine ausgegebene Reservierung wird erledigt.

    ``nutzung`` (z. B. Hübe/Stück seit Ausgabe) wird auf den Standzeitzähler der Instandhaltung gebucht;
    ``stoerung=True`` meldet zusätzlich eine Störung an die Instandhaltung (bei Zustand „Defekt“ empfohlen)."""
    from apps.instandhaltung import services as ih
    from apps.instandhaltung.models import IHFehler, Zaehler, Zaehlerstand

    nutzung = _d(nutzung, "Nutzung")
    if nutzung is not None and nutzung < 0:
        raise WZFehler("Die Nutzung darf nicht negativ sein.")
    if zustand and zustand not in Werkzeug.Zustand.values:
        raise WZFehler("Unbekannter Zustand.")
    with transaction.atomic():
        w = _sperren(werkzeug)
        if w.ort == Ort.LAGER:
            raise WZFehler(f"Werkzeug {w.nummer} ist bereits im Lager.")
        vorher, z = w.ort_text, w.zustand
        r = w.ort_reservierung
        w.ort, w.ort_arbeitsplatz, w.ort_extern, w.ort_seit, w.ort_reservierung = (
            Ort.LAGER, None, "", timezone.now(), None)
        if zustand:
            w.zustand = zustand
        w.save(update_fields=["ort", "ort_arbeitsplatz", "ort_extern", "ort_seit", "ort_reservierung", "zustand",
                              "geaendert_am"])
        if r is not None and r.status == RStatus.AUSGEGEBEN:
            r.status, r.erledigt_am = RStatus.ERLEDIGT, timezone.now()
            r.save(update_fields=["status", "erledigt_am"])
        zusatz = f"; Zustand {Werkzeug.Zustand(z).label} → {w.get_zustand_display()}" if w.zustand != z else ""
        protokollieren(w, Aktion.RUECKGABE, (text or "") + zusatz, reservierung=r, ort_vorher=vorher,
                       zustand_vorher=z, benutzer=benutzer)
        if nutzung:
            zaehler = Zaehler.objects.filter(werkzeug=w, aktiv=True).order_by("pk").first()
            if zaehler is None:
                raise WZFehler(f"Für Werkzeug {w.nummer} ist in der Instandhaltung kein aktiver Standzeitzähler "
                               f"angelegt – Nutzung kann nicht gebucht werden.")
            try:
                ih.zaehler_ablesen(zaehler, zaehler.stand + nutzung, benutzer=benutzer,
                                   quelle=Zaehlerstand.Quelle.WERKZEUG, bemerkung=f"Rückgabe {w.nummer}")
            except IHFehler as exc:
                raise WZFehler(str(exc)) from None
            protokollieren(w, Aktion.NUTZUNG, f"{zaehler.bezeichnung}: +{nutzung.normalize():f} {zaehler.einheit}",
                           reservierung=r, ort_vorher=w.ort_text, zustand_vorher=w.zustand, menge=nutzung,
                           benutzer=benutzer)
        if stoerung:
            _stoerung(w, text or f"Rückgabe mit Zustand „{w.get_zustand_display()}“", benutzer)
    return _neu_laden(werkzeug)


# ------------------------------------------------------------------ Zustand / Status

def zustand_setzen(werkzeug, zustand, text="", benutzer=None):
    if zustand not in Werkzeug.Zustand.values:
        raise WZFehler("Unbekannter Zustand.")
    with transaction.atomic():
        w = _sperren(werkzeug)
        if w.status == Werkzeug.Status.AUSGEMUSTERT:
            raise WZFehler(f"Werkzeug {w.nummer} ist ausgemustert.")
        if w.zustand == zustand:
            raise WZFehler(f"Werkzeug {w.nummer} hat bereits den Zustand „{w.get_zustand_display()}“.")
        z = w.zustand
        w.zustand = zustand
        w.save(update_fields=["zustand", "geaendert_am"])
        protokollieren(w, Aktion.ZUSTAND, text, ort_vorher=w.ort_text, zustand_vorher=z, benutzer=benutzer)
    return _neu_laden(werkzeug)


def sperren(werkzeug, grund, benutzer=None):
    if not (grund or "").strip():
        raise WZFehler("Bitte einen Sperrgrund angeben.")
    with transaction.atomic():
        w = _sperren(werkzeug)
        if w.status != Werkzeug.Status.AKTIV:
            raise WZFehler(f"Werkzeug {w.nummer} ist nicht aktiv ({w.get_status_display()}).")
        w.status, w.sperrgrund = Werkzeug.Status.GESPERRT, grund.strip()[:300]
        w.save(update_fields=["status", "sperrgrund", "geaendert_am"])
        protokollieren(w, Aktion.GESPERRT, w.sperrgrund, ort_vorher=w.ort_text, zustand_vorher=w.zustand,
                       benutzer=benutzer)
    return _neu_laden(werkzeug)


def entsperren(werkzeug, text="", benutzer=None):
    with transaction.atomic():
        w = _sperren(werkzeug)
        if w.status != Werkzeug.Status.GESPERRT:
            raise WZFehler(f"Werkzeug {w.nummer} ist nicht gesperrt.")
        w.status, w.sperrgrund = Werkzeug.Status.AKTIV, ""
        w.save(update_fields=["status", "sperrgrund", "geaendert_am"])
        protokollieren(w, Aktion.ENTSPERRT, text, ort_vorher=w.ort_text, zustand_vorher=w.zustand,
                       benutzer=benutzer)
    return _neu_laden(werkzeug)


def ausmustern(werkzeug, grund, benutzer=None):
    """Endgültige Ausmusterung (nur im Lager, ohne aktive Reservierungen). Offene Wartungspläne in der
    Instandhaltung werden nicht automatisch deaktiviert – das bleibt der Instandhaltung vorbehalten (Hinweis)."""
    if not (grund or "").strip():
        raise WZFehler("Bitte einen Ausmusterungsgrund angeben.")
    with transaction.atomic():
        w = _sperren(werkzeug)
        if w.status == Werkzeug.Status.AUSGEMUSTERT:
            raise WZFehler(f"Werkzeug {w.nummer} ist bereits ausgemustert.")
        if w.ort != Ort.LAGER:
            raise WZFehler(f"Werkzeug {w.nummer} ist nicht im Lager ({w.ort_text}) – bitte zuerst zurückgeben.")
        offen = Reservierung.objects.filter(werkzeug=w, status__in=Reservierung.AKTIVE_STATI).count()
        if offen:
            raise WZFehler(f"Werkzeug {w.nummer} hat {offen} aktive Reservierung(en) – bitte zuerst stornieren.")
        w.status, w.sperrgrund = Werkzeug.Status.AUSGEMUSTERT, grund.strip()[:300]
        w.save(update_fields=["status", "sperrgrund", "geaendert_am"])
        protokollieren(w, Aktion.AUSGEMUSTERT, w.sperrgrund, ort_vorher=w.ort_text, zustand_vorher=w.zustand,
                       benutzer=benutzer)
    return _neu_laden(werkzeug)


def _stoerung(w, beschreibung, benutzer):
    from apps.instandhaltung import services as ih
    from apps.instandhaltung.models import IHFehler

    try:
        m = ih.stoerung_melden(beschreibung=beschreibung, werkzeug=w, benutzer=benutzer)
    except IHFehler as exc:
        raise WZFehler(str(exc)) from None
    protokollieren(w, Aktion.STOERUNG, f"{m.nummer}: {beschreibung}", ort_vorher=w.ort_text,
                   zustand_vorher=w.zustand, benutzer=benutzer)
    return m


def stoerung_melden(werkzeug, beschreibung, benutzer=None):
    """Störmeldung an die Instandhaltung (Objekt = Werkzeug); die Bearbeitung erfolgt dort."""
    if not (beschreibung or "").strip():
        raise WZFehler("Bitte die Störung beschreiben.")
    with transaction.atomic():
        w = _sperren(werkzeug)
        return _stoerung(w, beschreibung.strip(), benutzer)


# ------------------------------------------------------------------ Übersicht

def uebersicht():
    """Kennzahlen der Startseite (eine Abfrage)."""
    return Werkzeug.objects.aggregate(
        gesamt=Count("pk", filter=~Q(status=Werkzeug.Status.AUSGEMUSTERT)),
        im_lager=Count("pk", filter=Q(status=Werkzeug.Status.AKTIV, ort=Ort.LAGER)),
        im_einsatz=Count("pk", filter=Q(ort=Ort.ARBEITSPLATZ) & ~Q(status=Werkzeug.Status.AUSGEMUSTERT)),
        extern=Count("pk", filter=Q(ort=Ort.EXTERN) & ~Q(status=Werkzeug.Status.AUSGEMUSTERT)),
        gesperrt=Count("pk", filter=Q(status=Werkzeug.Status.GESPERRT)),
        nicht_nutzbar=Count("pk", filter=Q(status=Werkzeug.Status.AKTIV)
                            & ~Q(zustand__in=Werkzeug.NUTZBARE_ZUSTAENDE)))
