"""Fachlogik Projektplanung: Projekt anlegen/bearbeiten (Budgetänderungen protokolliert), Status-Workflow mit
Festschreibung der Kennzahlen beim Abschluss, Phasen/Meilensteine (Terminprüfung, Vorgänger, Verschieben),
Zuordnung von Belegen als Ist-Quelle sowie manuelle Projektbuchungen mit Storno per Gegenbuchung.

Alle Änderungen schreiben einen Eintrag ins unveränderliche ``Projektprotokoll``."""
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from apps.core.events import veroeffentlichen
from apps.core.nummernkreise import naechste_nummer
from apps.core.permissions import hat_recht

from .models import BUDGETFELDER, NULL, Kostenart, Meilenstein, Projekt, Projektbuchung, ProjektFehler, Projektphase, \
    Projektprotokoll, Projektzuordnung

M = "projekte"
ZWEI = Decimal("0.01")
S = Projekt.Status

PROJEKT_FELDER = ("titel", "beschreibung", "kunde", "auftrag", "kostenstelle", "verantwortlich", "start", "ende",
                  "stundensatz") + tuple(BUDGETFELDER.values())
PHASE_FELDER = ("name", "beschreibung", "reihenfolge", "start", "ende", "fortschritt", "budget", "vorgaenger",
                "verantwortlich")
MEILENSTEIN_FELDER = ("name", "termin", "phase", "beschreibung")


def _user(benutzer):
    return benutzer if getattr(benutzer, "pk", None) else None


def euro(wert):
    from apps.fibu.services import euro as fibu_euro

    return fibu_euro(wert)


def protokoll(projekt, aktion, text, benutzer=None, **daten):
    return Projektprotokoll.objects.create(projekt=projekt, aktion=aktion, text=text[:300], benutzer=_user(benutzer),
                                           daten=daten)


def _wert(v):
    return getattr(v, "pk", v)


def _offen(projekt):
    if not projekt.ist_offen:
        raise ProjektFehler(f"{projekt.nummer} ist {projekt.get_status_display().lower()} – keine Änderungen "
                            "mehr möglich (ggf. wiederaufnehmen).")


def _sperren(projekt):
    return Projekt.objects.select_for_update().get(pk=projekt.pk)


# ---------------------------------------------------------------- Projekt

def _projekt_validieren(p):
    fehler = {}
    if p.start and p.ende and p.ende < p.start:
        fehler["ende"] = ["Das Ende darf nicht vor dem Start liegen."]
    for feld in BUDGETFELDER.values():
        if getattr(p, feld) is None:
            setattr(p, feld, NULL)
        elif getattr(p, feld) < 0:
            fehler[feld] = ["Das Budget darf nicht negativ sein."]
    if p.stundensatz is not None and p.stundensatz < 0:
        fehler["stundensatz"] = ["Der Stundensatz darf nicht negativ sein."]
    if p.auftrag_id:
        andere = Projekt.objects.filter(auftrag_id=p.auftrag_id).exclude(pk=p.pk).first()
        if andere:
            fehler["auftrag"] = [f"Der Auftrag ist bereits dem Projekt {andere.nummer} zugeordnet."]
        elif p.kunde_id and p.auftrag.partner_id != p.kunde_id:
            fehler["kunde"] = ["Der Kunde muss zum Kundenauftrag passen."]
    if p.pk and p.start and p.ende:
        ausserhalb = [ph.name for ph in p.phasen.all() if ph.start < p.start or ph.ende > p.ende]
        ausserhalb += [ms.name for ms in p.meilensteine.all() if not p.start <= ms.termin <= p.ende]
        if ausserhalb:
            fehler["ende" if p.ende else "start"] = [
                "Phasen/Meilensteine liegen außerhalb des neuen Zeitraums: " + ", ".join(ausserhalb[:5])
                + " – zuerst anpassen oder das Projekt verschieben."]
    if fehler:
        raise ValidationError(fehler)


@transaction.atomic
def projekt_anlegen(benutzer=None, **daten):
    p = Projekt(erstellt_von=_user(benutzer), **{k: v for k, v in daten.items() if k in PROJEKT_FELDER})
    if p.auftrag_id and not p.kunde_id:
        p.kunde_id = p.auftrag.partner_id
    _projekt_validieren(p)
    p.nummer = naechste_nummer("PROJEKT", p.start or timezone.localdate())
    p.save()
    protokoll(p, Projektprotokoll.Aktion.ANGELEGT, f"{p.nummer} angelegt: {p.titel} (Budget {euro(p.budget)})",
              benutzer, budget={k: str(v) for k, v in p.budget_je_art().items()})
    return p


def budget_aenderbar(projekt, benutzer):
    """Budget ist im Status „Geplant“ mit Änderungsrecht, danach nur mit Freigaberecht änderbar."""
    if not projekt.ist_offen:
        return False
    if projekt.status == S.GEPLANT:
        return hat_recht(benutzer, M, "aendern")
    return hat_recht(benutzer, M, "freigeben")


@transaction.atomic
def projekt_bearbeiten(projekt, daten, benutzer=None):
    p = _sperren(projekt)
    _offen(p)
    geaendert, budget = {}, {}
    for feld, wert in daten.items():
        if feld in PROJEKT_FELDER and _wert(getattr(p, feld)) != _wert(wert):
            ziel = budget if feld in BUDGETFELDER.values() else geaendert
            ziel[feld] = (str(_wert(getattr(p, feld))), str(_wert(wert)))
            setattr(p, feld, wert)
    if not geaendert and not budget:
        return p
    if budget and not budget_aenderbar(p, benutzer):
        raise ProjektFehler("Nach dem Projektstart darf das Budget nur mit Freigaberecht geändert werden.")
    if "auftrag" in geaendert and p.auftrag_id and not p.kunde_id:
        p.kunde_id = p.auftrag.partner_id
    _projekt_validieren(p)
    p.save()
    if geaendert:
        protokoll(p, Projektprotokoll.Aktion.GEAENDERT, f"{p.nummer} geändert: {', '.join(geaendert)}", benutzer,
                  aenderungen=geaendert)
    if budget:
        alt = sum((Decimal(a) for a, _n in budget.values()), NULL) + sum(
            (getattr(p, f) for f in BUDGETFELDER.values() if f not in budget), NULL)
        protokoll(p, Projektprotokoll.Aktion.BUDGET, f"Budget {euro(alt)} → {euro(p.budget)}", benutzer,
                  aenderungen=budget)
    return p


# Aktion: (erlaubte Ausgangsstati, Zielstatus, Recht, Grund Pflicht)
AKTIONEN = {
    "starten": ((S.GEPLANT,), S.AKTIV, "aendern", False),
    "pausieren": ((S.AKTIV,), S.PAUSIERT, "aendern", True),
    "fortsetzen": ((S.PAUSIERT,), S.AKTIV, "aendern", False),
    "abschliessen": ((S.AKTIV, S.PAUSIERT), S.ABGESCHLOSSEN, "freigeben", False),
    "abbrechen": ((S.GEPLANT, S.AKTIV, S.PAUSIERT), S.ABGEBROCHEN, "freigeben", True),
    "wiederaufnehmen": ((S.ABGESCHLOSSEN, S.ABGEBROCHEN), S.AKTIV, "freigeben", True),
}
AKTIONSTEXTE = {"starten": "gestartet", "pausieren": "pausiert", "fortsetzen": "fortgesetzt",
                "abschliessen": "abgeschlossen – Kennzahlen festgeschrieben", "abbrechen": "abgebrochen",
                "wiederaufnehmen": "wieder aufgenommen"}


@transaction.atomic
def projekt_status(projekt, aktion, benutzer=None, grund=""):
    from .auswertung import kennzahlen

    if aktion not in AKTIONEN:
        raise ProjektFehler("Unbekannte Aktion.")
    von, ziel, _recht, mit_grund = AKTIONEN[aktion]
    p = _sperren(projekt)
    if p.status not in von:
        raise ProjektFehler(f"{p.nummer} ist {p.get_status_display().lower()} – Aktion nicht möglich.")
    grund = (grund or "").strip()
    if mit_grund and not grund:
        raise ProjektFehler("Bitte einen Grund angeben.")
    daten = {"vorher": p.status, "nachher": ziel}
    if aktion == "abschliessen":
        offen = list(p.meilensteine.filter(erreicht_am__isnull=True).values_list("name", flat=True)[:5])
        if offen:
            raise ProjektFehler("Offene Meilensteine: " + ", ".join(offen) + " – zuerst als erreicht melden oder "
                                "entfernen.")
        daten["kennzahlen"] = kennzahlen([p])[p.pk].als_dict()
    alt = p.status
    p.status = ziel
    p.abgeschlossen_am = timezone.now() if ziel in (S.ABGESCHLOSSEN, S.ABGEBROCHEN) else None
    p.save(update_fields=["status", "abgeschlossen_am", "geaendert_am"])
    aktion_code = Projektprotokoll.Aktion.ABSCHLUSS if aktion == "abschliessen" else Projektprotokoll.Aktion.STATUS
    protokoll(p, aktion_code, f"{p.nummer}: {S(alt).label} → {p.get_status_display()}"
              f"{' – ' + grund if grund else ''}", benutzer, **daten)
    if aktion == "abschliessen":
        transaction.on_commit(lambda: veroeffentlichen("projekte.abgeschlossen", projekt=p, benutzer=benutzer))
    return p


@transaction.atomic
def projekt_verschieben(projekt, tage, benutzer=None):
    """Verschiebt Projekt, alle Phasen und offenen Meilensteine um ``tage`` Kalendertage (negativ = früher)."""
    p = _sperren(projekt)
    _offen(p)
    if not tage:
        return p
    delta = timedelta(days=int(tage))
    p.start, p.ende = p.start + delta, p.ende + delta
    p.save(update_fields=["start", "ende", "geaendert_am"])
    for ph in p.phasen.all():
        ph.start, ph.ende = ph.start + delta, ph.ende + delta
        ph.save(update_fields=["start", "ende"])
    for ms in p.meilensteine.filter(erreicht_am__isnull=True):
        ms.termin += delta
        ms.save(update_fields=["termin"])
    protokoll(p, Projektprotokoll.Aktion.GEAENDERT, f"{p.nummer} um {int(tage)} Tage verschoben "
              f"({p.start:%d.%m.%Y} – {p.ende:%d.%m.%Y})", benutzer, tage=int(tage))
    return p


# ---------------------------------------------------------------- Phasen

def _phase_validieren(ph):
    p, fehler = ph.projekt, {}
    if ph.start and ph.ende:
        if ph.ende < ph.start:
            fehler["ende"] = ["Das Ende darf nicht vor dem Start liegen."]
        elif ph.start < p.start or ph.ende > p.ende:
            fehler["start"] = [f"Die Phase muss im Projektzeitraum {p.start:%d.%m.%Y} – {p.ende:%d.%m.%Y} liegen."]
    if ph.fortschritt is None or not 0 <= ph.fortschritt <= 100:
        fehler["fortschritt"] = ["Der Fortschritt muss zwischen 0 und 100 % liegen."]
    if ph.budget is None:
        ph.budget = NULL
    elif ph.budget < 0:
        fehler["budget"] = ["Das Phasenbudget darf nicht negativ sein."]
    v = ph.vorgaenger
    if v is not None:
        if v.projekt_id != p.pk:
            fehler["vorgaenger"] = ["Der Vorgänger muss zum selben Projekt gehören."]
        elif ph.pk and v.pk == ph.pk:
            fehler["vorgaenger"] = ["Eine Phase kann nicht ihr eigener Vorgänger sein."]
        else:
            kette, gesehen = v, set()
            while kette is not None and kette.pk not in gesehen:
                if ph.pk and kette.pk == ph.pk:
                    fehler["vorgaenger"] = ["Zirkuläre Abhängigkeit der Phasen."]
                    break
                gesehen.add(kette.pk)
                kette = kette.vorgaenger
            if "vorgaenger" not in fehler and ph.start and ph.start < v.ende:
                fehler["start"] = [f"Die Phase kann erst nach Ende des Vorgängers „{v.name}“ ({v.ende:%d.%m.%Y}) "
                                   "beginnen (Ende-Anfang-Beziehung)."]
    if fehler:
        raise ValidationError(fehler)


@transaction.atomic
def phase_speichern(projekt, daten, benutzer=None, phase=None):
    p = _sperren(projekt)
    _offen(p)
    neu = phase is None
    ph = Projektphase(projekt=p) if neu else Projektphase.objects.select_for_update().get(pk=phase.pk, projekt=p)
    if neu and "reihenfolge" not in daten:
        letzte = p.phasen.order_by("-reihenfolge").values_list("reihenfolge", flat=True).first()
        ph.reihenfolge = (letzte or 0) + 10
    geaendert = {}
    for feld, wert in daten.items():
        if feld in PHASE_FELDER and (neu or _wert(getattr(ph, feld)) != _wert(wert)):
            geaendert[feld] = str(_wert(wert))
            setattr(ph, feld, wert)
    if not neu and not geaendert:
        return ph
    _phase_validieren(ph)
    ph.save()
    if not neu and ("ende" in geaendert):
        konflikte = [n.name for n in ph.nachfolger.all() if n.start < ph.ende]
        if konflikte:
            raise ValidationError({"ende": ["Nachfolgende Phasen beginnen vor dem neuen Ende: "
                                            + ", ".join(konflikte) + " – bitte zuerst verschieben."]})
    protokoll(p, Projektprotokoll.Aktion.PHASE, f"Phase „{ph.name}“ {'angelegt' if neu else 'geändert'}"
              f"{'' if neu else ': ' + ', '.join(geaendert)}", benutzer, phase=ph.pk, felder=geaendert)
    return ph


@transaction.atomic
def phase_entfernen(phase, benutzer=None):
    p = _sperren(phase.projekt)
    _offen(p)
    if phase.buchungen.exists():
        raise ProjektFehler(f"Auf die Phase „{phase.name}“ sind Kosten gebucht – sie kann nicht entfernt werden.")
    name, pk = phase.name, phase.pk
    phase.delete()
    protokoll(p, Projektprotokoll.Aktion.PHASE, f"Phase „{name}“ entfernt", benutzer, phase=pk)


# ---------------------------------------------------------------- Meilensteine

def _ms_validieren(ms):
    p, fehler = ms.projekt, {}
    if ms.termin and not p.start <= ms.termin <= p.ende:
        fehler["termin"] = [f"Der Termin muss im Projektzeitraum {p.start:%d.%m.%Y} – {p.ende:%d.%m.%Y} liegen."]
    if ms.phase_id and ms.phase.projekt_id != p.pk:
        fehler["phase"] = ["Die Phase muss zum selben Projekt gehören."]
    if fehler:
        raise ValidationError(fehler)


@transaction.atomic
def meilenstein_speichern(projekt, daten, benutzer=None, meilenstein=None):
    p = _sperren(projekt)
    _offen(p)
    neu = meilenstein is None
    ms = Meilenstein(projekt=p) if neu else Meilenstein.objects.select_for_update().get(pk=meilenstein.pk, projekt=p)
    geaendert = {}
    for feld, wert in daten.items():
        if feld in MEILENSTEIN_FELDER and (neu or _wert(getattr(ms, feld)) != _wert(wert)):
            geaendert[feld] = str(_wert(wert))
            setattr(ms, feld, wert)
    if not neu and not geaendert:
        return ms
    _ms_validieren(ms)
    ms.save()
    protokoll(p, Projektprotokoll.Aktion.MEILENSTEIN, f"Meilenstein „{ms.name}“ ({ms.termin:%d.%m.%Y}) "
              f"{'angelegt' if neu else 'geändert'}", benutzer, meilenstein=ms.pk, felder=geaendert)
    return ms


@transaction.atomic
def meilenstein_erreicht(meilenstein, benutzer=None, datum=None):
    p = _sperren(meilenstein.projekt)
    _offen(p)
    ms = Meilenstein.objects.select_for_update().get(pk=meilenstein.pk)
    if ms.erreicht_am:
        raise ProjektFehler(f"Der Meilenstein „{ms.name}“ ist bereits erreicht.")
    datum = datum or timezone.localdate()
    if datum > timezone.localdate():
        raise ProjektFehler("Das Datum „erreicht am“ darf nicht in der Zukunft liegen.")
    ms.erreicht_am = datum
    ms.save(update_fields=["erreicht_am"])
    verzug = (datum - ms.termin).days
    protokoll(p, Projektprotokoll.Aktion.MEILENSTEIN, f"Meilenstein „{ms.name}“ erreicht am {datum:%d.%m.%Y}"
              f"{f' ({verzug} Tage Verzug)' if verzug > 0 else ''}", benutzer, meilenstein=ms.pk,
              erreicht=str(datum), verzug_tage=verzug)
    transaction.on_commit(lambda: veroeffentlichen("projekte.meilenstein_erreicht", meilenstein=ms,
                                                   benutzer=benutzer))
    return ms


@transaction.atomic
def meilenstein_zuruecksetzen(meilenstein, benutzer=None, grund=""):
    p = _sperren(meilenstein.projekt)
    _offen(p)
    if not (grund or "").strip():
        raise ProjektFehler("Bitte einen Grund angeben.")
    ms = Meilenstein.objects.select_for_update().get(pk=meilenstein.pk)
    if not ms.erreicht_am:
        raise ProjektFehler(f"Der Meilenstein „{ms.name}“ ist noch nicht erreicht.")
    alt = ms.erreicht_am
    ms.erreicht_am = None
    ms.save(update_fields=["erreicht_am"])
    protokoll(p, Projektprotokoll.Aktion.MEILENSTEIN, f"Meilenstein „{ms.name}“ wieder offen – {grund.strip()}",
              benutzer, meilenstein=ms.pk, erreicht_vorher=str(alt))
    return ms


@transaction.atomic
def meilenstein_entfernen(meilenstein, benutzer=None):
    p = _sperren(meilenstein.projekt)
    _offen(p)
    name, pk, termin = meilenstein.name, meilenstein.pk, meilenstein.termin
    meilenstein.delete()
    protokoll(p, Projektprotokoll.Aktion.MEILENSTEIN, f"Meilenstein „{name}“ ({termin:%d.%m.%Y}) entfernt", benutzer,
              meilenstein=pk)


# ---------------------------------------------------------------- Zuordnungen (Ist-Quellen)

STANDARD_KOSTENART = {Projektzuordnung.Art.BESTELLUNG: Kostenart.MATERIAL,
                      Projektzuordnung.Art.EINGANGSRECHNUNG: Kostenart.FREMDLEISTUNG,
                      Projektzuordnung.Art.FERTIGUNGSAUFTRAG: Kostenart.MATERIAL}


@transaction.atomic
def zuordnen(projekt, art, beleg, benutzer=None, kostenart="", phase=None):
    """Ordnet eine Bestellung, Eingangsrechnung oder einen Fertigungsauftrag dem Projekt zu."""
    from apps.einkauf.models import Bestellung
    from apps.fibu.models import Eingangsrechnung
    from apps.produktion.models import Fertigungsauftrag

    p = _sperren(projekt)
    _offen(p)
    A = Projektzuordnung.Art
    if art not in A.values or beleg is None:
        raise ProjektFehler("Bitte Art und Beleg angeben.")
    if phase is not None and phase.projekt_id != p.pk:
        raise ProjektFehler("Die Phase muss zum selben Projekt gehören.")
    z = Projektzuordnung(projekt=p, art=art, phase=phase, erstellt_von=_user(benutzer),
                         kostenart=kostenart or STANDARD_KOSTENART[art])
    if art == A.BESTELLUNG:
        b = Bestellung.objects.get(pk=beleg.pk)
        if b.typ != Bestellung.Typ.BESTELLUNG or b.status == Bestellung.Status.STORNIERT:
            raise ProjektFehler(f"{b.nummer}: nur Bestellungen (keine Anfragen, nicht storniert) sind zuordenbar.")
        direkt = Projektzuordnung.objects.filter(eingangsrechnung__bestellung=b).select_related("projekt").first()
        if direkt:
            raise ProjektFehler(f"Eine Rechnung zu {b.nummer} ist bereits direkt {direkt.projekt.nummer} zugeordnet.")
        z.bestellung, text = b, b.nummer
    elif art == A.EINGANGSRECHNUNG:
        er = Eingangsrechnung.objects.get(pk=beleg.pk)
        if er.status == Eingangsrechnung.Status.STORNIERT:
            raise ProjektFehler(f"{er.nummer} ist storniert.")
        if er.bestellung_id and Projektzuordnung.objects.filter(bestellung_id=er.bestellung_id).exists():
            raise ProjektFehler(f"{er.nummer} wird bereits über die zugeordnete Bestellung berücksichtigt.")
        z.eingangsrechnung, text = er, er.nummer
    else:
        fa = Fertigungsauftrag.objects.get(pk=beleg.pk)
        if fa.status == Fertigungsauftrag.Status.STORNIERT:
            raise ProjektFehler(f"{fa.nummer} ist storniert.")
        z.fertigungsauftrag, text = fa, fa.nummer
        z.kostenart = Kostenart.MATERIAL  # Aufteilung erfolgt automatisch (Material/Personal)
    vorhanden = Projektzuordnung.objects.filter(**{art.lower(): beleg}).select_related("projekt").first()
    if vorhanden:
        raise ProjektFehler(f"{text} ist bereits dem Projekt {vorhanden.projekt.nummer} zugeordnet.")
    z.save()
    protokoll(p, Projektprotokoll.Aktion.ZUORDNUNG, f"{z.get_art_display()} {text} zugeordnet "
              f"({z.get_kostenart_display()})", benutzer, zuordnung=z.pk, art=art, beleg=beleg.pk)
    return z


@transaction.atomic
def zuordnung_loesen(zuordnung, benutzer=None, grund=""):
    p = _sperren(zuordnung.projekt)
    _offen(p)
    text = f"{zuordnung.get_art_display()} {zuordnung.beleg}"
    pk, art, beleg = zuordnung.pk, zuordnung.art, getattr(zuordnung.beleg, "pk", None)
    zuordnung.delete()
    protokoll(p, Projektprotokoll.Aktion.ZUORDNUNG, f"Zuordnung gelöst: {text}"
              f"{' – ' + grund.strip() if grund and grund.strip() else ''}", benutzer, zuordnung=pk, art=art,
              beleg=beleg)


# ---------------------------------------------------------------- Projektbuchungen

@transaction.atomic
def buchen(projekt, benutzer=None, *, datum=None, kostenart="", text="", betrag=None, stunden=None, phase=None):
    """Manuelle Projektkosten. Mit Stunden und ohne Betrag: Betrag = Stunden × Stundensatz (Kostenart Personal)."""
    p = _sperren(projekt)
    _offen(p)
    fehler = {}
    if stunden is not None and stunden <= 0:
        fehler["stunden"] = ["Die Stunden müssen größer als 0 sein."]
    if betrag is None and stunden:
        betrag = (stunden * p.satz).quantize(ZWEI, ROUND_HALF_UP)
        kostenart = kostenart or Kostenart.PERSONAL
    if betrag is None or betrag == 0:
        fehler["betrag"] = ["Bitte einen Betrag (≠ 0) oder Stunden angeben."]
    if kostenart not in Kostenart.values:
        fehler["kostenart"] = ["Bitte eine Kostenart wählen."]
    if not (text or "").strip():
        fehler["text"] = ["Bitte einen Buchungstext angeben."]
    datum = datum or timezone.localdate()
    if datum > timezone.localdate():
        fehler["datum"] = ["Das Datum darf nicht in der Zukunft liegen."]
    if phase is not None and phase.projekt_id != p.pk:
        fehler["phase"] = ["Die Phase muss zum selben Projekt gehören."]
    if fehler:
        raise ValidationError(fehler)
    b = Projektbuchung.objects.create(projekt=p, phase=phase, datum=datum, kostenart=kostenart, text=text.strip(),
                                      stunden=stunden, betrag=Decimal(betrag).quantize(ZWEI, ROUND_HALF_UP),
                                      erstellt_von=_user(benutzer))
    protokoll(p, Projektprotokoll.Aktion.BUCHUNG, f"{b.get_kostenart_display()}: {b.text} {euro(b.betrag)}",
              benutzer, buchung=b.pk, betrag=str(b.betrag))
    return b


@transaction.atomic
def buchung_stornieren(buchung, benutzer=None, grund=""):
    p = _sperren(buchung.projekt)
    _offen(p)
    grund = (grund or "").strip()
    if not grund:
        raise ProjektFehler("Bitte einen Stornogrund angeben.")
    b = Projektbuchung.objects.select_for_update().get(pk=buchung.pk)
    if b.storno_zu_id:
        raise ProjektFehler("Eine Stornobuchung kann nicht storniert werden.")
    if Projektbuchung.objects.filter(storno_zu=b).exists():
        raise ProjektFehler("Die Buchung ist bereits storniert.")
    g = Projektbuchung.objects.create(projekt=p, phase=b.phase, datum=timezone.localdate(), kostenart=b.kostenart,
                                      text=f"Storno: {b.text} – {grund}"[:200],
                                      stunden=-b.stunden if b.stunden else None, betrag=-b.betrag, storno_zu=b,
                                      erstellt_von=_user(benutzer))
    protokoll(p, Projektprotokoll.Aktion.STORNO, f"Buchung „{b.text}“ storniert ({euro(b.betrag)}) – {grund}",
              benutzer, buchung=b.pk, gegenbuchung=g.pk)
    return g
