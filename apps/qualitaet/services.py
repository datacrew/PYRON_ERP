"""Fachlogik Abweichungsmanagement und Lieferantenstatus.

Workflow einer Abweichung (Lieferantenreklamation):

    OFFEN ──melden──▶ GEMELDET ──Maßnahmen──▶ MASSNAHMEN ──abschließen──▶ ABGESCHLOSSEN
      └──────────────────── stornieren (mit Grund) ──────────────────▶ STORNIERT
    ABGESCHLOSSEN ──wiedereröffnen (mit Grund)──▶ MASSNAHMEN

* Melden belegt die Antwortfrist vor (ERP_LQ_ANTWORTFRIST_TAGE), falls leer.
* „Maßnahmen in Umsetzung" verlangt die Ursache (D4) des Lieferanten.
* Abschließen verlangt bei mittlerer/kritischer Schwere Ursache (D4) und Korrekturmaßnahme (D5/D6),
  bei kritischer zusätzlich die Wirksamkeitsprüfung (D8).
* Jede Aktion wird unveränderlich protokolliert und als Ereignis veröffentlicht.
"""
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from apps.core.events import veroeffentlichen
from apps.core.nummernkreise import naechste_nummer

from .models import Abweichung, Lieferantenstatus, QualitaetFehler, Qualitaetsprotokoll

S = Abweichung.Status
BEARBEITBAR = ("titel", "beschreibung", "art", "schwere", "artikel", "charge", "menge_betroffen", "einheit",
               "forderung", "lieferant_referenz", "erkannt_am", "frist_antwort", "sofortmassnahme", "ursache",
               "korrekturmassnahme", "vorbeugemassnahme", "wirksamkeit", "kosten", "gutschrift")


def _benutzer(benutzer):
    return benutzer if getattr(benutzer, "pk", None) else None


def _wert(v):
    if v is None or isinstance(v, (str, int, bool)):
        return v
    if isinstance(v, Decimal):
        return str(v.normalize()) if v == v.to_integral() else str(v)
    if hasattr(v, "pk"):
        return str(v)
    return str(v)


def protokollieren(lieferant_id, aktion, *, abweichung=None, benutzer=None, vorher=None, nachher=None, text=""):
    return Qualitaetsprotokoll.objects.create(
        lieferant_id=lieferant_id, abweichung=abweichung, benutzer=_benutzer(benutzer), aktion=aktion,
        vorher=vorher or {}, nachher=nachher or {}, text=text[:300])


def _sperren(abweichung):
    return Abweichung.objects.select_for_update().select_related("lieferant").get(pk=abweichung.pk)


def _status(a, neu, benutzer, text, **felder):
    alt = a.status
    a.status = neu
    for k, v in felder.items():
        setattr(a, k, v)
    a._status_wechsel = True
    a.save()
    a._status_wechsel = False
    protokollieren(a.lieferant_id, Qualitaetsprotokoll.Aktion.STATUS, abweichung=a, benutzer=benutzer,
                   vorher={"status": alt}, nachher={"status": neu}, text=text)
    return a


# ---------------------------------------------------------------- Anlegen / Bearbeiten

def abweichung_anlegen(*, lieferant=None, titel, benutzer=None, automatisch=False, **daten):
    """Legt eine Abweichung an. Lieferant, Bestellung und Artikel werden aus WE-Position/Wareneingang abgeleitet."""
    pos, we = daten.get("we_position"), daten.get("wareneingang")
    if pos is not None:
        we = we or pos.wareneingang
        if we.pk != pos.wareneingang_id:
            raise QualitaetFehler("Die Wareneingangsposition gehört nicht zum gewählten Wareneingang.")
        daten.setdefault("artikel", pos.artikel)
        if daten.get("charge") is None and pos.charge_id:
            daten["charge"] = pos.charge
        daten.setdefault("einheit", pos.einheit)
    if we is not None:
        daten["wareneingang"] = we
        if lieferant is not None and lieferant.pk != we.lieferant_id:
            raise QualitaetFehler("Der Lieferant passt nicht zum Wareneingang.")
        lieferant = we.lieferant
        daten.setdefault("bestellung", we.bestellung)
    elif daten.get("bestellung") is not None:
        b = daten["bestellung"]
        if lieferant is not None and lieferant.pk != b.lieferant_id:
            raise QualitaetFehler("Der Lieferant passt nicht zur Bestellung.")
        lieferant = b.lieferant
    if lieferant is None:
        raise QualitaetFehler("Bitte einen Lieferanten angeben.")
    if not lieferant.ist_lieferant:
        raise QualitaetFehler(f"{lieferant.name} ist nicht als Lieferant gekennzeichnet.")
    if not (titel or "").strip():
        raise QualitaetFehler("Bitte eine Kurzbeschreibung angeben.")
    if daten.get("einheit") is None:
        daten["einheit"] = ""
    daten = {k: v for k, v in daten.items() if v is not None}
    with transaction.atomic():
        a = Abweichung(lieferant=lieferant, titel=titel.strip()[:200], automatisch=automatisch,
                       erstellt_von=_benutzer(benutzer), **daten)
        a.nummer = naechste_nummer("QS_ABWEICHUNG")
        a.full_clean(exclude=["nummer"])
        a.save()
        protokollieren(lieferant.pk, Qualitaetsprotokoll.Aktion.ANGELEGT, abweichung=a, benutzer=benutzer,
                       nachher={"art": a.art, "schwere": a.schwere, "titel": a.titel},
                       text=f"{a.nummer} angelegt" + (" (automatisch aus QS-Sperre)" if automatisch else ""))
        transaction.on_commit(lambda: veroeffentlichen("qualitaet.abweichung_angelegt", abweichung=a,
                                                       benutzer=benutzer))
    return a


def abweichung_bearbeiten(abweichung, daten, benutzer=None):
    """Ändert die bearbeitbaren Felder einer offenen Abweichung; Änderungen werden feldgenau protokolliert."""
    with transaction.atomic():
        a = _sperren(abweichung)
        if not a.ist_bearbeitbar:
            raise QualitaetFehler(f"{a} ist {a.get_status_display().lower()} und kann nicht bearbeitet werden.")
        vorher, nachher = {}, {}
        for feld, wert in daten.items():
            if feld not in BEARBEITBAR:
                raise QualitaetFehler(f"Das Feld „{feld}“ kann nicht bearbeitet werden.")
            alt = getattr(a, feld)
            if alt != wert:
                vorher[feld], nachher[feld] = _wert(alt), _wert(wert)
                setattr(a, feld, wert)
        if not nachher:
            return a
        a.full_clean(exclude=["nummer"])
        a.save()
        protokollieren(a.lieferant_id, Qualitaetsprotokoll.Aktion.GEAENDERT, abweichung=a, benutzer=benutzer,
                       vorher=vorher, nachher=nachher, text="Geändert: " + ", ".join(
                           str(Abweichung._meta.get_field(f).verbose_name) for f in nachher))
    return a


# ---------------------------------------------------------------- Workflow

def melden(abweichung, benutzer=None, frist=None):
    with transaction.atomic():
        a = _sperren(abweichung)
        if a.status != S.OFFEN:
            raise QualitaetFehler(f"{a} wurde bereits gemeldet bzw. ist {a.get_status_display().lower()}.")
        frist = frist or a.frist_antwort or timezone.localdate() + timedelta(days=settings.ERP_LQ_ANTWORTFRIST_TAGE)
        _status(a, S.GEMELDET, benutzer, f"An Lieferant gemeldet, Antwortfrist {frist:%d.%m.%Y}",
                frist_antwort=frist, gemeldet_am=timezone.now())
    veroeffentlichen("qualitaet.abweichung_gemeldet", abweichung=a, benutzer=benutzer)
    return a


def massnahmen(abweichung, benutzer=None):
    with transaction.atomic():
        a = _sperren(abweichung)
        if a.status not in (S.OFFEN, S.GEMELDET):
            raise QualitaetFehler(f"{a} ist {a.get_status_display().lower()}.")
        if not a.ursache.strip():
            raise QualitaetFehler("Bitte zuerst die Ursache (D4) erfassen.")
        _status(a, S.MASSNAHMEN, benutzer, "Maßnahmen in Umsetzung")
    return a


def abschluss_fehlend(a):
    """Liste der für den Abschluss noch fehlenden Pflichtfelder (für Hinweise in der Oberfläche)."""
    fehlt = []
    if a.schwere in (Abweichung.Schwere.MITTEL, Abweichung.Schwere.KRITISCH):
        if not a.ursache.strip():
            fehlt.append("Ursache (D4)")
        if not a.korrekturmassnahme.strip():
            fehlt.append("Korrekturmaßnahme (D5/D6)")
    if a.schwere == Abweichung.Schwere.KRITISCH and not a.wirksamkeit.strip():
        fehlt.append("Wirksamkeitsprüfung (D8)")
    return fehlt


def abschliessen(abweichung, benutzer=None):
    with transaction.atomic():
        a = _sperren(abweichung)
        if not a.ist_offen:
            raise QualitaetFehler(f"{a} ist {a.get_status_display().lower()}.")
        fehlt = abschluss_fehlend(a)
        if fehlt:
            raise QualitaetFehler(f"Für den Abschluss einer Abweichung mit Schwere „{a.get_schwere_display()}“ fehlen: "
                                  + ", ".join(fehlt) + ".")
        _status(a, S.ABGESCHLOSSEN, benutzer, "Abgeschlossen", abgeschlossen_am=timezone.now(),
                abgeschlossen_von=_benutzer(benutzer))
    veroeffentlichen("qualitaet.abweichung_abgeschlossen", abweichung=a, benutzer=benutzer)
    return a


def wiedereroeffnen(abweichung, benutzer=None, grund=""):
    if not (grund or "").strip():
        raise QualitaetFehler("Bitte einen Grund für das Wiedereröffnen angeben.")
    with transaction.atomic():
        a = _sperren(abweichung)
        if a.status != S.ABGESCHLOSSEN:
            raise QualitaetFehler("Nur abgeschlossene Abweichungen können wiedereröffnet werden.")
        _status(a, S.MASSNAHMEN, benutzer, f"Wiedereröffnet: {grund.strip()}", abgeschlossen_am=None,
                abgeschlossen_von=None)
    return a


def stornieren(abweichung, benutzer=None, grund=""):
    if not (grund or "").strip():
        raise QualitaetFehler("Bitte einen Stornogrund angeben.")
    with transaction.atomic():
        a = _sperren(abweichung)
        if not a.ist_offen:
            raise QualitaetFehler(f"{a} ist {a.get_status_display().lower()} und kann nicht storniert werden.")
        _status(a, S.STORNIERT, benutzer, f"Storniert: {grund.strip()}")
    return a


# ---------------------------------------------------------------- Lieferantenstatus

def status_von(lieferant):
    """Qualitätsstatus (ohne Eintrag: freigegeben)."""
    try:
        return lieferant.qualitaetsstatus
    except Lieferantenstatus.DoesNotExist:
        return Lieferantenstatus(lieferant=lieferant)


def verschaerfte_pruefung(lieferant_id):
    return Lieferantenstatus.objects.filter(lieferant_id=lieferant_id, verschaerfte_pruefung=True).exists()


def ist_gesperrt(lieferant_id):
    return Lieferantenstatus.objects.filter(lieferant_id=lieferant_id, status=Lieferantenstatus.Status.GESPERRT).exists()


def lieferantenstatus_setzen(lieferant, status, *, verschaerfte_pruefung=None, grund="", naechste_pruefung=None,
                             benutzer=None):
    if status not in Lieferantenstatus.Status.values:
        raise QualitaetFehler("Unbekannter Lieferantenstatus.")
    grund = (grund or "").strip()
    if status != Lieferantenstatus.Status.FREIGEGEBEN and not grund:
        raise QualitaetFehler("Bitte eine Begründung für die bedingte Freigabe bzw. Sperre angeben.")
    with transaction.atomic():
        ls, _neu = Lieferantenstatus.objects.select_for_update().get_or_create(lieferant_id=lieferant.pk)
        vorher = {"status": ls.status, "verschaerfte_pruefung": ls.verschaerfte_pruefung,
                  "naechste_pruefung": _wert(ls.naechste_pruefung)}
        ls.status = status
        if verschaerfte_pruefung is not None:
            ls.verschaerfte_pruefung = bool(verschaerfte_pruefung)
        ls.grund, ls.naechste_pruefung, ls.geaendert_von = grund[:300], naechste_pruefung, _benutzer(benutzer)
        ls.save()
        nachher = {"status": ls.status, "verschaerfte_pruefung": ls.verschaerfte_pruefung,
                   "naechste_pruefung": _wert(ls.naechste_pruefung)}
        if nachher == vorher and not grund:
            return ls
        text = f"Lieferantenstatus: {ls.get_status_display()}" + (
            ", verschärfte Eingangsprüfung" if ls.verschaerfte_pruefung else "") + (f" – {grund}" if grund else "")
        protokollieren(lieferant.pk, Qualitaetsprotokoll.Aktion.LIEFERANTENSTATUS, benutzer=benutzer,
                       vorher=vorher, nachher=nachher, text=text)
        gesperrt = status == Lieferantenstatus.Status.GESPERRT and vorher["status"] != status
        transaction.on_commit(lambda: veroeffentlichen("qualitaet.lieferantenstatus", lieferant=lieferant,
                                                       status=ls, benutzer=benutzer))
        if gesperrt:
            transaction.on_commit(lambda: veroeffentlichen("qualitaet.lieferant_gesperrt", lieferant=lieferant,
                                                           grund=grund, benutzer=benutzer))
    return ls
