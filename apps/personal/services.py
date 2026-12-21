"""Fachlogik Personal (P6 C1): Stichtagsabfrage, Entwurf/Freigabe/Korrektur von Vertragsständen, Mindestlohnprüfung,
Abgleich mit dem Mitarbeiterstamm, Personalunterlagen und das unveränderliche Änderungsprotokoll (Hash-Kette)."""
import hashlib
import json
import mimetypes
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.core.files.base import ContentFile
from django.db import connection, transaction
from django.db.models import Exists, OuterRef, Q
from django.utils import timezone

from apps.core.nummernkreise import naechste_nummer
from apps.core.permissions import hat_recht

from .models import (ENTGELTFELDER, STAMMFELDER, UNTERLAGE_AENDERBAR, VERTRAGSFELDER, Personalakte, PersonalFehler,
                     Personalprotokoll, Personalunterlage, Vertragsstand)

MODUL = "personal"
MODUL_ENTGELT = "personal_entgelt"
MODUL_UNTERLAGEN = "personal_unterlagen"
NK_VORGANG = "PERSONALVORGANG"
NK_UNTERLAGE = "PERSONALUNTERLAGE"
KETTEN_SPERRE = 470840  # pg_advisory_xact_lock-Schlüssel der Personalprotokoll-Kette
FRIST_TAGE = 60  # Vorlauf für Hinweise auf auslaufende Befristungen, Probezeiten und Unterlagenfristen
MAX_DATEI = 20 * 1024 * 1024
MASKE = "***"


def darf_entgelt(user, aktion="lesen"):
    return hat_recht(user, MODUL_ENTGELT, aktion)


def _name(benutzer):
    return benutzer.get_username() if getattr(benutzer, "pk", None) else "System"


def _json(wert):
    if wert is None or isinstance(wert, (bool, int, str)):
        return wert
    if isinstance(wert, Decimal):
        return str(wert)
    if hasattr(wert, "isoformat"):
        return wert.isoformat()
    if hasattr(wert, "pk"):
        return str(wert)
    return str(wert)


# ------------------------------------------------------------------ Änderungsprotokoll (Hash-Kette)

def pruefsumme_protokoll(p):
    daten = {"zeitpunkt": p.zeitpunkt.isoformat(), "akte": p.akte_id, "aktion": p.aktion, "objekt": p.objekt,
             "vorher": p.vorher, "nachher": p.nachher, "grund": p.grund, "benutzer": p.benutzername,
             "vorgaenger": p.vorgaenger_pruefsumme}
    return hashlib.sha256(json.dumps(daten, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()


def protokollieren(akte, aktion, *, objekt="", vorher=None, nachher=None, grund="", benutzer=None):
    """Hängt einen Eintrag an das Personalprotokoll an (in der Transaktion der Änderung, serialisiert per
    Advisory-Lock, damit die Kette auch bei parallelen Änderungen lückenlos bleibt)."""
    with transaction.atomic():
        if connection.vendor == "postgresql":
            with connection.cursor() as cur:
                cur.execute("SELECT pg_advisory_xact_lock(%s)", [KETTEN_SPERRE])
        vorgaenger = Personalprotokoll.objects.order_by("-pk").values_list("pruefsumme", flat=True).first() or ""
        p = Personalprotokoll(zeitpunkt=timezone.now().replace(microsecond=0), akte=akte, aktion=aktion,
                              objekt=objekt[:60], vorher={k: _json(v) for k, v in (vorher or {}).items()},
                              nachher={k: _json(v) for k, v in (nachher or {}).items()}, grund=(grund or "")[:300],
                              benutzer=benutzer if getattr(benutzer, "pk", None) else None,
                              benutzername=_name(benutzer), vorgaenger_pruefsumme=vorgaenger)
        p.pruefsumme = pruefsumme_protokoll(p)
        p.save()
    return p


def kette_pruefen():
    """Prüft die Hash-Kette des Personalprotokolls → (Anzahl, [Fehler])."""
    fehler, vorher, anzahl = [], "", 0
    for p in Personalprotokoll.objects.order_by("pk").iterator():
        anzahl += 1
        if p.vorgaenger_pruefsumme != vorher:
            fehler.append(f"Personalprotokoll #{p.pk}: Verkettung unterbrochen.")
        if pruefsumme_protokoll(p) != p.pruefsumme:
            fehler.append(f"Personalprotokoll #{p.pk}: Prüfsumme abweichend.")
        vorher = p.pruefsumme
    return anzahl, fehler


def integritaet_pruefen():
    """Hash-Kette des Protokolls und Prüfsummen aller freigegebenen Vertragsstände → (Anzahl, [Fehler])."""
    anzahl, fehler = kette_pruefen()
    for s in Vertragsstand.objects.filter(status=Vertragsstand.Status.FREIGEGEBEN).iterator():
        anzahl += 1
        if pruefsumme_stand(s) != s.pruefsumme:
            fehler.append(f"Vertragsstand {s.nummer}: Prüfsumme abweichend.")
    for u in Personalunterlage.objects.iterator():
        anzahl += 1
        if len(u.sha256) != 64:
            fehler.append(f"Personalunterlage {u.nummer}: SHA-256 fehlt.")
    return anzahl, fehler


# ------------------------------------------------------------------ Vertragsstand: Prüfsumme

def _txt(wert):
    if wert is None:
        return ""
    if isinstance(wert, Decimal):
        return str(wert.quantize(Decimal("0.01")))
    if hasattr(wert, "isoformat"):
        return wert.isoformat()
    return str(wert)


def pruefsumme_stand(s):
    """SHA-256 über die fachlichen Felder – identisch zur Berechnung im Trigger ``personal_vertragsstand_gobd``."""
    werte = [s.akte_id, s.nummer, s.gueltig_ab, s.art, s.quelle, s.quelle_text, s.beschaeftigungsart, s.eintritt,
             s.austritt, s.befristet_bis, s.probezeit_bis, s.wochenstunden, s.arbeitszeitmodell_id, s.team_id,
             s.kostenstelle_id, s.taetigkeit, s.lohngruppe_id, s.entgeltart, s.stundenlohn, s.monatsgehalt,
             s.mindestlohn_begruendung, s.bemerkung, s.korrektur_von_id, s.erstellt_von_id, s.freigegeben_von_id]
    return hashlib.sha256("\x1f".join(_txt(w) for w in werte).encode("utf-8")).hexdigest()


# ------------------------------------------------------------------ Stichtag

def _ersetzt_q(bekannt_am=None):
    """Bedingung „wurde durch eine (bis ``bekannt_am`` freigegebene) Korrektur ersetzt“."""
    korr = Vertragsstand.objects.filter(korrektur_von=OuterRef("pk"), status=Vertragsstand.Status.FREIGEGEBEN)
    if bekannt_am is not None:
        korr = korr.filter(freigegeben_am__lte=bekannt_am)
    return Exists(korr)


def wirksame_staende(akte, bekannt_am=None):
    """Freigegebene, nicht durch Korrektur ersetzte Stände (optional: Wissensstand zu einem Zeitpunkt)."""
    qs = akte.vertragsstaende.filter(status=Vertragsstand.Status.FREIGEGEBEN)
    if bekannt_am is not None:
        qs = qs.filter(freigegeben_am__lte=bekannt_am)
    return qs.annotate(ersetzt=_ersetzt_q(bekannt_am)).filter(ersetzt=False)


def verlauf(akte, bekannt_am=None):
    """Wirksame Stände aufsteigend mit abgeleitetem ``gueltig_bis`` (Tag vor dem nächsten Stand)."""
    staende = list(wirksame_staende(akte, bekannt_am).select_related(
        "arbeitszeitmodell", "team", "kostenstelle", "lohngruppe", "freigegeben_von")
        .order_by("gueltig_ab", "freigegeben_am", "pk"))
    for s, naechster in zip(staende, staende[1:] + [None]):
        s.gueltig_bis = naechster.gueltig_ab - timedelta(days=1) if naechster else None
    return staende


def stand_am(akte, datum, bekannt_am=None):
    """Der am ``datum`` gültige Vertragsstand (optional so, wie er am ``bekannt_am`` bekannt war) oder None."""
    gueltig = [s for s in verlauf(akte, bekannt_am) if s.gueltig_ab <= datum]
    return gueltig[-1] if gueltig else None


def beschaeftigt_am(stand, datum):
    return bool(stand and stand.eintritt <= datum and (stand.austritt is None or datum <= stand.austritt))


def aktuelle_staende(akten_ids, datum):
    """{akte_id: Stand} für viele Akten mit einer Abfrage (Übersicht)."""
    qs = (Vertragsstand.objects.filter(akte_id__in=akten_ids, status=Vertragsstand.Status.FREIGEGEBEN,
                                       gueltig_ab__lte=datum)
          .annotate(ersetzt=_ersetzt_q()).filter(ersetzt=False)
          .select_related("team", "kostenstelle", "lohngruppe", "arbeitszeitmodell")
          .order_by("akte_id", "gueltig_ab", "freigegeben_am", "pk"))
    ergebnis = {}
    for s in qs:
        ergebnis[s.akte_id] = s
    return ergebnis


# ------------------------------------------------------------------ Personalakte

def akte_anlegen(mitarbeiter, daten, benutzer):
    with transaction.atomic():
        if Personalakte.objects.filter(mitarbeiter=mitarbeiter).exists():
            raise PersonalFehler(f"Für {mitarbeiter} besteht bereits eine Personalakte.")
        akte = Personalakte.objects.create(mitarbeiter=mitarbeiter, **{f: daten.get(f) for f in STAMMFELDER
                                                                       if daten.get(f) is not None})
        protokollieren(akte, Personalprotokoll.Aktion.AKTE_ANGELEGT, objekt=str(mitarbeiter),
                       nachher={f: getattr(akte, f) for f in STAMMFELDER if getattr(akte, f) not in ("", None)},
                       benutzer=benutzer)
    return akte


def akte_aendern(akte, daten, benutzer, grund=""):
    alt = Personalakte.objects.get(pk=akte.pk)
    geaendert = {f for f in STAMMFELDER if f in daten and getattr(alt, f) != daten[f]}
    if not geaendert:
        return akte
    with transaction.atomic():
        for f in geaendert:
            setattr(akte, f, daten[f])
        akte.save()
        protokollieren(akte, Personalprotokoll.Aktion.AKTE_GEAENDERT, objekt=str(akte.mitarbeiter),
                       vorher={f: getattr(alt, f) for f in sorted(geaendert)},
                       nachher={f: getattr(akte, f) for f in sorted(geaendert)}, grund=grund, benutzer=benutzer)
    return akte


# ------------------------------------------------------------------ Vertragsstand: Entwurf, Freigabe, Korrektur

def vorlage(akte, gueltig_ab=None):
    """Startwerte für einen neuen Stand: letzter wirksamer Stand (ohne Nummer/Status/Freigabe)."""
    letzter = stand_am(akte, gueltig_ab or timezone.localdate()) or (verlauf(akte) or [None])[-1]
    if letzter is None:
        return {}
    return {f: getattr(letzter, f) for f in VERTRAGSFELDER + ENTGELTFELDER if f not in ("gueltig_ab", "bemerkung")}


def mindestlohn_hinweis(stand):
    """Text für Formular/Detail, wenn der effektive Stundenlohn unter ERP_MINDESTLOHN liegt – sonst ''."""
    if not stand.unter_mindestlohn:
        return ""
    text = (f"Effektiver Stundenlohn {stand.effektiver_stundenlohn:.2f} € liegt unter dem Mindestlohn "
            f"{settings.ERP_MINDESTLOHN:.2f} €/h (ERP_MINDESTLOHN).")
    if stand.beschaeftigungsart in Vertragsstand.OHNE_MINDESTLOHN:
        text += " Für Auszubildende und bestimmte Praktika gilt der Mindestlohn ggf. nicht (§ 22 MiLoG)."
    return text


def _pruefen(stand):
    if stand.status != Vertragsstand.Status.ENTWURF:
        raise PersonalFehler("Nur Entwürfe können bearbeitet werden – freigegebene Stände nur per Korrektur.")
    if stand.austritt and stand.austritt < stand.eintritt:
        raise PersonalFehler("Der Austritt darf nicht vor dem Eintritt liegen.")
    if stand.gueltig_ab < stand.eintritt:
        raise PersonalFehler("„Gültig ab“ darf nicht vor dem Eintritt liegen.")
    if stand.befristet_bis and stand.befristet_bis < stand.eintritt:
        raise PersonalFehler("Das Befristungsende darf nicht vor dem Eintritt liegen.")
    if stand.entgeltart == Vertragsstand.Entgeltart.STUNDENLOHN:
        stand.monatsgehalt = None
    else:
        stand.stundenlohn = None
    if stand.art == Vertragsstand.Art.AUSTRITT and not stand.austritt:
        raise PersonalFehler("Bei einem Austritt ist das Austrittsdatum anzugeben.")
    if stand.korrektur_von_id:
        stand.art = Vertragsstand.Art.KORREKTUR
        if not stand.quelle_text and not stand.bemerkung:
            raise PersonalFehler("Bitte den Korrekturgrund unter „Beleg / Referenz“ oder „Bemerkung“ angeben.")


def entwurf_speichern(stand, benutzer, darf_entgelt_aendern=True):
    """Speichert einen Entwurf. Ohne Entgelt-Recht werden die Entgeltfelder vom Vorgängerstand übernommen."""
    if not darf_entgelt_aendern:
        basis = (vorlage(stand.akte, stand.gueltig_ab) if not stand.korrektur_von_id
                 else {f: getattr(stand.korrektur_von, f) for f in ENTGELTFELDER})
        for f in ENTGELTFELDER:
            setattr(stand, f, basis.get(f, Vertragsstand._meta.get_field(f).get_default()))
    _pruefen(stand)
    neu = stand.pk is None
    with transaction.atomic():
        if neu:
            stand.erstellt_von = benutzer if getattr(benutzer, "pk", None) else None
            stand.erstellt_am = timezone.now()
        stand.save()
        protokollieren(stand.akte, Personalprotokoll.Aktion.ENTWURF, objekt=f"Entwurf ab {stand.gueltig_ab:%d.%m.%Y}",
                       nachher=stand_daten(stand), benutzer=benutzer)
    return stand


def entwurf_loeschen(stand, benutzer):
    if stand.status != Vertragsstand.Status.ENTWURF:
        raise PersonalFehler("Freigegebene Vertragsstände sind nicht löschbar.")
    with transaction.atomic():
        protokollieren(stand.akte, Personalprotokoll.Aktion.ENTWURF_GELOESCHT,
                       objekt=f"Entwurf ab {stand.gueltig_ab:%d.%m.%Y}", vorher=stand_daten(stand), benutzer=benutzer)
        stand.delete()


def stand_daten(stand):
    return {f: getattr(stand, f) for f in VERTRAGSFELDER + ENTGELTFELDER}


def freigeben(stand, benutzer):
    """Gibt einen Entwurf frei: Nummer aus dem Nummernkreis, Prüfsumme, danach unveränderlich. Liefert den Stand."""
    with transaction.atomic():
        stand = Vertragsstand.objects.select_for_update().get(pk=stand.pk)
        _pruefen(stand)
        if stand.unter_mindestlohn and not stand.mindestlohn_begruendung.strip():
            raise PersonalFehler(mindestlohn_hinweis(stand) + " Freigabe nur mit Begründung der Unterschreitung.")
        if stand.korrektur_von_id:
            alt = stand.korrektur_von
            if alt.status != Vertragsstand.Status.FREIGEGEBEN or alt.akte_id != stand.akte_id:
                raise PersonalFehler("Korrigiert werden können nur freigegebene Stände derselben Akte.")
            if alt.korrekturen.filter(status=Vertragsstand.Status.FREIGEGEBEN).exists():
                raise PersonalFehler("Dieser Stand wurde bereits korrigiert – bitte den aktuellen Stand korrigieren.")
        doppelt = (wirksame_staende(stand.akte).filter(gueltig_ab=stand.gueltig_ab)
                   .exclude(pk=stand.korrektur_von_id or 0).first())
        if doppelt:
            raise PersonalFehler(f"Ab {stand.gueltig_ab:%d.%m.%Y} gilt bereits {doppelt.nummer} – "
                                 "Änderungen am selben Tag bitte als Korrektur dieses Stands erfassen.")
        stand.nummer = naechste_nummer(NK_VORGANG)
        stand.status = Vertragsstand.Status.FREIGEGEBEN
        stand.freigegeben_von = benutzer if getattr(benutzer, "pk", None) else None
        stand.freigegeben_am = timezone.now()
        stand.pruefsumme = pruefsumme_stand(stand)
        stand.save()
        protokollieren(stand.akte, Personalprotokoll.Aktion.FREIGEGEBEN, objekt=stand.nummer,
                       vorher=stand_daten(stand.korrektur_von) if stand.korrektur_von_id else {},
                       nachher=stand_daten(stand), grund=stand.quelle_text, benutzer=benutzer)
        mitarbeiter_abgleichen(stand.akte, benutzer)
    return stand


def korrektur_entwurf(alt, benutzer):
    """Legt einen Korrektur-Entwurf als Kopie des freigegebenen Stands an (gleiches „gültig ab“)."""
    if alt.status != Vertragsstand.Status.FREIGEGEBEN:
        raise PersonalFehler("Nur freigegebene Stände können korrigiert werden.")
    if alt.korrekturen.filter(status=Vertragsstand.Status.FREIGEGEBEN).exists():
        raise PersonalFehler("Dieser Stand wurde bereits korrigiert.")
    offen = alt.korrekturen.filter(status=Vertragsstand.Status.ENTWURF).first()
    if offen:
        return offen
    neu = Vertragsstand(akte=alt.akte, korrektur_von=alt, status=Vertragsstand.Status.ENTWURF,
                        **{f: getattr(alt, f) for f in VERTRAGSFELDER + ENTGELTFELDER})
    neu.art = Vertragsstand.Art.KORREKTUR
    neu.quelle = Vertragsstand.Quelle.KORREKTUR
    neu.quelle_text = ""
    neu.erstellt_von = benutzer if getattr(benutzer, "pk", None) else None
    neu.save()
    return neu


# ------------------------------------------------------------------ Abgleich mit dem Mitarbeiterstamm

def mitarbeiter_abgleichen(akte, benutzer=None, datum=None):
    """Überträgt den heute gültigen Stand in ``stammdaten.Mitarbeiter`` (Lohngruppe, Stundenlohn bei Stundenlohn,
    Aktiv-Kennzeichen nach Beschäftigung). Änderungen werden protokolliert. Liefert die geänderten Felder."""
    datum = datum or timezone.localdate()
    stand = stand_am(akte, datum)
    if stand is None:
        return {}
    ma = akte.mitarbeiter
    soll = {"aktiv": beschaeftigt_am(stand, datum) or datum < stand.eintritt and ma.aktiv,
            "lohngruppe": stand.lohngruppe.code if stand.lohngruppe_id else ma.lohngruppe}
    if stand.entgeltart == Vertragsstand.Entgeltart.STUNDENLOHN and stand.stundenlohn is not None:
        soll["stundenlohn"] = stand.stundenlohn
    diff = {f: w for f, w in soll.items() if getattr(ma, f) != w}
    if diff:
        with transaction.atomic():
            vorher = {f: getattr(ma, f) for f in diff}
            for f, w in diff.items():
                setattr(ma, f, w)
            ma.save(update_fields=list(diff))
            protokollieren(akte, Personalprotokoll.Aktion.ABGLEICH, objekt=ma.personalnummer, vorher=vorher,
                           nachher=diff, grund=f"Stand {stand.nummer} gültig am {datum:%d.%m.%Y}", benutzer=benutzer)
    return diff


def alle_abgleichen(benutzer=None, datum=None):
    anzahl = 0
    for akte in Personalakte.objects.select_related("mitarbeiter"):
        anzahl += bool(mitarbeiter_abgleichen(akte, benutzer, datum))
    return anzahl


# ------------------------------------------------------------------ Personalunterlagen

def unterlage_hochladen(akte, datei, *, kategorie, titel, benutzer, frist=None, aufbewahren_bis=None,
                        fuer_mitarbeiter=False, bemerkung=""):
    inhalt = datei.read()
    if not inhalt:
        raise PersonalFehler("Die Datei ist leer.")
    if len(inhalt) > MAX_DATEI:
        raise PersonalFehler(f"Die Datei ist größer als {MAX_DATEI // (1024 * 1024)} MB.")
    if aufbewahren_bis and aufbewahren_bis < timezone.localdate():
        raise PersonalFehler("Die Aufbewahrungsfrist darf nicht in der Vergangenheit liegen.")
    name = (getattr(datei, "name", "") or "unterlage").rsplit("/", 1)[-1][:200]
    with transaction.atomic():
        u = Personalunterlage(akte=akte, nummer=naechste_nummer(NK_UNTERLAGE), kategorie=kategorie, titel=titel,
                              dateiname=name, mime=mimetypes.guess_type(name)[0] or "application/octet-stream",
                              groesse=len(inhalt), sha256=hashlib.sha256(inhalt).hexdigest(), frist=frist,
                              aufbewahren_bis=aufbewahren_bis, fuer_mitarbeiter=fuer_mitarbeiter, bemerkung=bemerkung,
                              hochgeladen_von=benutzer if getattr(benutzer, "pk", None) else None)
        u.datei.save(f"{u.nummer}{_endung(name)}", ContentFile(inhalt), save=False)
        u.save()
        protokollieren(akte, Personalprotokoll.Aktion.UNTERLAGE_NEU, objekt=u.nummer,
                       nachher={"titel": titel, "kategorie": kategorie, "dateiname": name, "sha256": u.sha256,
                                "frist": frist, "aufbewahren_bis": aufbewahren_bis}, benutzer=benutzer)
    return u


def _endung(name):
    teile = name.rsplit(".", 1)
    return f".{teile[1][:10].lower()}" if len(teile) == 2 and teile[1].isalnum() else ""


def unterlage_aendern(u, daten, benutzer):
    alt = Personalunterlage.objects.get(pk=u.pk)
    geaendert = [f for f in UNTERLAGE_AENDERBAR if f in daten and getattr(alt, f) != daten[f]]
    if not geaendert:
        return u
    if "aufbewahren_bis" in geaendert and daten["aufbewahren_bis"] and daten["aufbewahren_bis"] < timezone.localdate():
        raise PersonalFehler("Die Aufbewahrungsfrist darf nicht in die Vergangenheit gesetzt werden.")
    with transaction.atomic():
        for f in geaendert:
            setattr(u, f, daten[f])
        u.save(update_fields=geaendert)
        protokollieren(u.akte, Personalprotokoll.Aktion.UNTERLAGE_GEAENDERT, objekt=u.nummer,
                       vorher={f: getattr(alt, f) for f in geaendert}, nachher={f: getattr(u, f) for f in geaendert},
                       benutzer=benutzer)
    return u


def unterlage_abgerufen(u, benutzer, selbst=False):
    protokollieren(u.akte, Personalprotokoll.Aktion.UNTERLAGE_ABGERUFEN, objekt=u.nummer,
                   grund="Abruf im Mitarbeiterbereich" if selbst else "", benutzer=benutzer)


def unterlage_loeschen(u, benutzer):
    if u.aufbewahren_bis is None or u.aufbewahren_bis >= timezone.localdate():
        raise PersonalFehler("Löschen erst nach Ablauf der Aufbewahrungsfrist möglich.")
    datei = u.datei.name
    with transaction.atomic():
        protokollieren(u.akte, Personalprotokoll.Aktion.UNTERLAGE_GELOESCHT, objekt=u.nummer,
                       vorher={"titel": u.titel, "dateiname": u.dateiname, "sha256": u.sha256,
                               "aufbewahren_bis": u.aufbewahren_bis}, benutzer=benutzer)
        u.delete()
        transaction.on_commit(lambda: Personalunterlage.datei.field.storage.delete(datei))


# ------------------------------------------------------------------ Fristen und Hinweise

def fristen(datum=None, tage=FRIST_TAGE, mit_unterlagen=True):
    """Auslaufende Befristungen/Probezeiten (aktueller Stand) und Unterlagenfristen bis ``datum + tage``."""
    datum = datum or timezone.localdate()
    grenze = datum + timedelta(days=tage)
    eintraege = []
    akten = list(Personalakte.objects.select_related("mitarbeiter"))
    staende = aktuelle_staende([a.pk for a in akten], datum)
    for akte in akten:
        s = staende.get(akte.pk)
        if not s or not beschaeftigt_am(s, datum):
            continue
        for art, wert in (("Befristung endet", s.befristet_bis), ("Probezeit endet", s.probezeit_bis),
                          ("Austritt", s.austritt)):
            if wert and wert <= grenze and wert >= datum - timedelta(days=7):
                eintraege.append({"datum": wert, "art": art, "akte": akte, "text": s.nummer, "unterlage": None})
    if mit_unterlagen:
        for u in (Personalunterlage.objects.filter(frist__isnull=False, frist_erledigt=False, frist__lte=grenze)
                  .select_related("akte__mitarbeiter")):
            eintraege.append({"datum": u.frist, "art": f"Unterlage: {u.get_kategorie_display()}", "akte": u.akte,
                              "text": f"{u.nummer} {u.titel}", "unterlage": u})
    return sorted(eintraege, key=lambda e: e["datum"])


def mindestlohn_unterschreitungen(datum=None):
    datum = datum or timezone.localdate()
    staende = aktuelle_staende(list(Personalakte.objects.values_list("pk", flat=True)), datum)
    return [s for s in staende.values() if beschaeftigt_am(s, datum) and s.unter_mindestlohn]


def mitarbeiter_ohne_akte():
    from apps.stammdaten.models import Mitarbeiter

    return Mitarbeiter.objects.filter(aktiv=True, personalakte__isnull=True)


def akten_suchen(q):
    qs = Personalakte.objects.select_related("mitarbeiter")
    if q:
        qs = qs.filter(Q(mitarbeiter__personalnummer__icontains=q) | Q(mitarbeiter__nachname__icontains=q)
                       | Q(mitarbeiter__vorname__icontains=q))
    return qs
