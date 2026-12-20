"""Fachlogik Schichtübergabebuch (P6 A3).

Alle Änderungen laufen über diese Funktionen; jede fachliche Änderung erzeugt einen unveränderlichen
``Verlauf``-Eintrag. Freigegebene Versionen und abgeschlossene Übergaben schützt zusätzlich ein Datenbank-Trigger
(Migration ``0002_gobd_trigger``). Nummern kommen ausschließlich aus ``apps.core.nummernkreise``.
"""
import hashlib
import json
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Exists, OuterRef, Q
from django.utils import timezone

from apps.core.models import recht_codename
from apps.core.nummernkreise import naechste_nummer
from apps.core.permissions import hat_recht
from apps.hallenmonitor.models import Produktionslinie

from .models import (Eintrag, EintragVersion, Kategorie, Lesebestaetigung, Linienzuordnung, Schicht,
                     SchichtbuchFehler, Uebergabe, UebergabeBestaetigung, UebergabePunkt, Verlauf)

MODUL = "schichtbuch"
NK_EINTRAG = "SCHICHTBUCH"
NK_UEBERGABE = "SCHICHTUEBERGABE"

# Inhaltsfelder einer Version (Formular, Korrekturkopie)
INHALTSFELDER = ["kategorie", "titel", "text", "datum", "schicht", "linie", "arbeitsplatz", "fertigungsauftrag",
                 "wartungsauftrag", "stoermeldung", "lesebestaetigung"]


def _name(user):
    if user is None:
        return ""
    return (user.get_full_name() or user.get_username())[:150]


# ------------------------------------------------------------------ Schichten

def aktive_schichten():
    return list(Schicht.objects.filter(aktiv=True).order_by("reihenfolge", "beginn", "code"))


def aktuelle_schicht(jetzt=None):
    """(Schicht, Schichtdatum) zum Zeitpunkt ``jetzt``; Nachtschicht nach Mitternacht gehört zum Vortag.
    (None, heute), wenn keine aktive Schicht den Zeitpunkt abdeckt."""
    jetzt = timezone.localtime(jetzt or timezone.now())
    for s in aktive_schichten():
        for datum in (jetzt.date(), jetzt.date() - timedelta(days=1)):
            start, ende = s.zeitraum(datum)
            if start <= jetzt < ende:
                return s, datum
    return None, jetzt.date()


def folgeschicht(schicht, datum):
    """(Folgeschicht, Datum): nächste aktive Schicht nach Reihenfolge, nach der letzten wieder die erste."""
    liste = aktive_schichten()
    if not liste:
        return None, None
    if schicht in liste:
        i = liste.index(schicht)
        naechste = liste[(i + 1) % len(liste)]
        umlauf = i + 1 >= len(liste)
    else:
        naechste, umlauf = liste[0], True
    # nach der letzten Schicht des Tages beginnt die Folgeschicht am nächsten Tag
    return naechste, datum + timedelta(days=1) if umlauf else datum


# ------------------------------------------------------------------ Sichtbarkeit

def sieht_alle_linien(user):
    """Schichtleitung (Recht „freigeben“) sieht alle Linien."""
    return hat_recht(user, MODUL, "freigeben")


def linien_ids(user):
    if not getattr(user, "is_authenticated", False):
        return set()
    if not hasattr(user, "_schichtbuch_linien"):
        user._schichtbuch_linien = set(Linienzuordnung.objects.filter(benutzer=user, linie__aktiv=True)
                                       .values_list("linie_id", flat=True))
    return user._schichtbuch_linien


def _linien_q(linien, praefix):
    """Bezug auf eine der ``linien`` – direkt über die Linie oder über einen Arbeitsplatz dieser Linien."""
    zuordnung = Produktionslinie.arbeitsplaetze.through.objects.filter(
        arbeitsplatz_id=OuterRef(f"{praefix}arbeitsplatz_id"), produktionslinie_id__in=linien)
    return Q(**{f"{praefix}linie_id__in": linien}) | Q(Exists(zuordnung))


def eintraege_sichtbar(user):
    """Freigegebene Einträge, die für ``user`` relevant sind:
    alle (Schichtleitung) bzw. Einträge seiner Linien, linienlose Einträge (nur Schicht), eigene und ihm zugewiesene."""
    qs = Eintrag.objects.filter(aktuelle_version__isnull=False)
    if sieht_alle_linien(user):
        return qs
    p = "aktuelle_version__"
    q = (Q(**{f"{p}linie__isnull": True, f"{p}arbeitsplatz__isnull": True}) | Q(angelegt_von=user)
         | Q(verantwortlich=user))
    linien = linien_ids(user)
    if linien:
        q |= _linien_q(linien, p)
    return qs.filter(q)


def uebergaben_sichtbar(user):
    qs = Uebergabe.objects.all()
    if sieht_alle_linien(user):
        return qs
    q = Q(linie__isnull=True) | Q(erstellt_von=user)
    if linien_ids(user):
        q |= Q(linie_id__in=linien_ids(user))
    return qs.filter(q)


def darf_sehen(user, eintrag):
    if eintrag.aktuelle_version_id is None:
        return eintrag.versionen.filter(erstellt_von=user).exists()
    return eintraege_sichtbar(user).filter(pk=eintrag.pk).exists()


def zustaendige_auswahl():
    """Aktive Benutzer mit Leserecht im Schichtbuch (Auswahl „Zuständig“)."""
    cn = recht_codename(MODUL, "lesen")
    return (get_user_model().objects.filter(is_active=True)
            .filter(Q(is_superuser=True) | Q(groups__permissions__codename=cn) | Q(user_permissions__codename=cn))
            .distinct().order_by("last_name", "first_name", "username"))


# ------------------------------------------------------------------ Einträge

def _pruefen(daten):
    linie, ap = daten.get("linie"), daten.get("arbeitsplatz")
    if linie and ap and not linie.arbeitsplaetze.filter(pk=ap.pk).exists():
        raise SchichtbuchFehler(f"Arbeitsplatz {ap.code} gehört nicht zur Produktionslinie {linie.code}.")
    if not (daten.get("titel") or "").strip():
        raise SchichtbuchFehler("Bitte einen Titel angeben.")


def _verlauf(eintrag, user, art, version=None, alt="", neu="", text=""):
    return Verlauf.objects.create(eintrag=eintrag, benutzer=user, art=art, version=version,
                                  alt=str(alt)[:150], neu=str(neu)[:150], text=text)


@transaction.atomic
def entwurf_anlegen(daten, user):
    """Neuer Eintrag als Entwurf (noch ohne Nummer, nur für den Ersteller sichtbar)."""
    _pruefen(daten)
    eintrag = Eintrag.objects.create(angelegt_von=user,
                                     verantwortlich=daten.get("verantwortlich"))
    EintragVersion.objects.create(eintrag=eintrag, version=1, erstellt_von=user,
                                  **{f: daten.get(f) for f in INHALTSFELDER if f in daten})
    return eintrag


@transaction.atomic
def entwurf_speichern(version, daten, user):
    if version.ist_freigegeben:
        raise SchichtbuchFehler("Freigegebene Einträge sind unveränderlich – bitte eine Korrektur anlegen.")
    if version.erstellt_von_id != user.pk:
        raise SchichtbuchFehler("Nur der Ersteller kann den Entwurf bearbeiten.")
    _pruefen({f: daten[f] if f in daten else getattr(version, f) for f in INHALTSFELDER})
    for f in INHALTSFELDER:
        if f in daten:
            setattr(version, f, daten[f])
    if "korrekturgrund" in daten and version.vorgaenger_id:
        version.korrekturgrund = daten["korrekturgrund"] or ""
    version.save()
    if "verantwortlich" in daten and version.eintrag.aktuelle_version_id is None:
        Eintrag.objects.filter(pk=version.eintrag_id).update(verantwortlich=daten["verantwortlich"])
    return version


@transaction.atomic
def freigeben(version, user):
    """Entwurf freigeben → unveränderlich. Erste Freigabe vergibt die Nummer; eine Korrektur wird gültige Version."""
    eintrag = Eintrag.objects.select_for_update().get(pk=version.eintrag_id)
    version = EintragVersion.objects.select_for_update().get(pk=version.pk)
    if version.ist_freigegeben:
        raise SchichtbuchFehler("Diese Version ist bereits freigegeben.")
    if version.erstellt_von_id != user.pk:
        raise SchichtbuchFehler("Nur der Ersteller kann den Entwurf freigeben.")
    if version.vorgaenger_id and not version.korrekturgrund.strip():
        raise SchichtbuchFehler("Für eine Korrektur ist ein Korrekturgrund anzugeben.")
    jetzt = timezone.now()
    erste = eintrag.aktuelle_version_id is None
    if erste:
        eintrag.nummer = naechste_nummer(NK_EINTRAG, timezone.localdate())
        eintrag.freigegeben_am = jetzt
        # Information: dient der Kenntnisnahme – gilt als erledigt und erscheint einmal als „neu“ in der Übergabe
        if version.kategorie == Kategorie.INFO:
            eintrag.status, eintrag.erledigt_am = Eintrag.Status.ERLEDIGT, jetzt
    version.status = EintragVersion.Status.FREIGEGEBEN
    version.freigegeben_am, version.freigegeben_von = jetzt, user
    version.pruefsumme = version.pruefsumme_berechnen()
    version.save()            # Entwurf → freigegeben; ab jetzt sperrt der Trigger jede Änderung
    eintrag.aktuelle_version = version
    eintrag.save()
    if erste:
        _verlauf(eintrag, user, Verlauf.Art.FREIGEGEBEN, version.version, neu=eintrag.get_status_display())
        if eintrag.verantwortlich_id:
            _verlauf(eintrag, user, Verlauf.Art.ZUSTAENDIG, version.version, neu=_name(eintrag.verantwortlich))
    else:
        _verlauf(eintrag, user, Verlauf.Art.KORRIGIERT, version.version, alt=f"Version {version.version - 1}",
                 neu=f"Version {version.version}", text=version.korrekturgrund)
    return eintrag


@transaction.atomic
def korrektur_anlegen(eintrag, user, korrekturgrund=""):
    """Neue Version (Entwurf) als Kopie der gültigen Version mit Verweis auf den Vorgänger."""
    eintrag = Eintrag.objects.select_for_update().get(pk=eintrag.pk)
    if eintrag.aktuelle_version_id is None:
        raise SchichtbuchFehler("Nur freigegebene Einträge können korrigiert werden.")
    offen = eintrag.versionen.filter(status=EintragVersion.Status.ENTWURF).first()
    if offen:
        raise SchichtbuchFehler(f"Es gibt bereits einen Korrekturentwurf (Version {offen.version}).")
    alt = eintrag.aktuelle_version
    neu_nr = (eintrag.versionen.order_by("-version").values_list("version", flat=True).first() or 0) + 1
    return EintragVersion.objects.create(
        eintrag=eintrag, version=neu_nr, vorgaenger=alt, erstellt_von=user, korrekturgrund=korrekturgrund[:300],
        **{f: getattr(alt, f) for f in INHALTSFELDER})


@transaction.atomic
def entwurf_loeschen(version, user):
    if version.ist_freigegeben:
        raise SchichtbuchFehler("Freigegebene Einträge können nicht gelöscht werden.")
    if version.erstellt_von_id != user.pk and not hat_recht(user, MODUL, "loeschen"):
        raise SchichtbuchFehler("Nur der Ersteller oder Benutzer mit Löschrecht können den Entwurf löschen.")
    eintrag = version.eintrag
    if eintrag.aktuelle_version_id is None:
        eintrag.delete()          # löscht den einzigen Entwurf mit
    else:
        version.delete()


@transaction.atomic
def bearbeiten(eintrag, user, status=None, verantwortlich=False, kommentar=""):
    """Bearbeitungsstatus und/oder Zuständigkeit ändern, optional mit Kommentar – jede Änderung im Verlauf.
    ``verantwortlich=False`` bedeutet „nicht ändern“, ``None`` „niemand zuständig“."""
    eintrag = Eintrag.objects.select_for_update(of=("self",)).select_related("verantwortlich").get(pk=eintrag.pk)
    if eintrag.aktuelle_version_id is None:
        raise SchichtbuchFehler("Der Eintrag ist noch nicht freigegeben.")
    v = eintrag.aktuelle_version.version
    geaendert = False
    if status and status != eintrag.status:
        if status not in Eintrag.Status.values:
            raise SchichtbuchFehler("Unbekannter Bearbeitungsstatus.")
        alt = eintrag.get_status_display()
        eintrag.status = status
        eintrag.erledigt_am = timezone.now() if status == Eintrag.Status.ERLEDIGT else None
        _verlauf(eintrag, user, Verlauf.Art.STATUS, v, alt=alt, neu=eintrag.get_status_display(), text=kommentar)
        geaendert = True
    if verantwortlich is not False and getattr(verantwortlich, "pk", None) != eintrag.verantwortlich_id:
        alt = _name(eintrag.verantwortlich)
        eintrag.verantwortlich = verantwortlich
        _verlauf(eintrag, user, Verlauf.Art.ZUSTAENDIG, v, alt=alt, neu=_name(verantwortlich) or "niemand",
                 text="" if geaendert else kommentar)
        geaendert = True
    if geaendert:
        eintrag.save(update_fields=["status", "erledigt_am", "verantwortlich"])
    elif kommentar.strip():
        _verlauf(eintrag, user, Verlauf.Art.KOMMENTAR, v, text=kommentar.strip())
    else:
        raise SchichtbuchFehler("Keine Änderung angegeben.")
    return eintrag


@transaction.atomic
def lesen_bestaetigen(eintrag, user):
    """Lesebestätigung zur gültigen Version (nur, wenn angefordert). Idempotent."""
    version = eintrag.aktuelle_version
    if version is None or not version.lesebestaetigung:
        raise SchichtbuchFehler("Für diesen Eintrag ist keine Lesebestätigung angefordert.")
    lb, neu = Lesebestaetigung.objects.get_or_create(version=version, benutzer=user)
    if neu:
        _verlauf(eintrag, user, Verlauf.Art.GELESEN, version.version, neu=_name(user))
    return lb


def ungelesen(user, qs=None):
    """Sichtbare Einträge, deren gültige Version eine Lesebestätigung verlangt, die ``user`` noch nicht gegeben hat."""
    qs = eintraege_sichtbar(user) if qs is None else qs
    gelesen = Lesebestaetigung.objects.filter(version_id=OuterRef("aktuelle_version_id"), benutzer=user)
    return qs.filter(aktuelle_version__lesebestaetigung=True).exclude(Exists(gelesen))


# ------------------------------------------------------------------ Übergaben

@transaction.atomic
def uebergabe_anlegen(datum, schicht, linie, user, bemerkung=""):
    if Uebergabe.objects.filter(datum=datum, schicht=schicht, linie=linie).exists():
        raise SchichtbuchFehler("Für diese Schicht und Linie gibt es bereits eine Übergabe.")
    if linie is not None and not linie.aktiv:
        raise SchichtbuchFehler("Die Produktionslinie ist inaktiv.")
    return Uebergabe.objects.create(datum=datum, schicht=schicht, linie=linie, erstellt_von=user,
                                    bemerkung=bemerkung)


def _seit(uebergabe):
    """Ab wann erledigte Punkte in die Übergabe gehören: Abschluss der letzten Übergabe derselben Linie, sonst
    Beginn der übergebenden Schicht."""
    vorher = (Uebergabe.objects.filter(linie=uebergabe.linie, status=Uebergabe.Status.ABGESCHLOSSEN)
              .exclude(pk=uebergabe.pk).order_by("-abgeschlossen_am").values_list("abgeschlossen_am", flat=True)
              .first())
    return vorher or uebergabe.schicht.zeitraum(uebergabe.datum)[0]


def punkte_ermitteln(uebergabe):
    """Live-Ermittlung (Vorschau): offene Punkte und seit ``seit`` erledigte Punkte der Linie.
    Rückgabe ``(seit, [(art, neu, eintrag)])``."""
    seit = _seit(uebergabe)
    qs = (Eintrag.objects.filter(aktuelle_version__isnull=False)
          .select_related("aktuelle_version__schicht", "aktuelle_version__linie", "aktuelle_version__arbeitsplatz",
                          "verantwortlich"))
    if uebergabe.linie_id:
        qs = qs.filter(_linien_q([uebergabe.linie_id], "aktuelle_version__"))
    qs = qs.filter(~Q(status=Eintrag.Status.ERLEDIGT) | Q(erledigt_am__gte=seit))
    punkte = []
    for e in qs.order_by("aktuelle_version__kategorie", "freigegeben_am", "pk"):
        art = UebergabePunkt.Art.ERLEDIGT if e.status == Eintrag.Status.ERLEDIGT else UebergabePunkt.Art.OFFEN
        punkte.append((art, bool(e.freigegeben_am and e.freigegeben_am >= seit), e))
    punkte.sort(key=lambda t: (t[0] != UebergabePunkt.Art.OFFEN, ))
    return seit, punkte


def inhalt_json(uebergabe, punkte):
    daten = {
        "nummer": uebergabe.nummer, "datum": uebergabe.datum.isoformat(), "schicht": uebergabe.schicht.code,
        "folgeschicht": uebergabe.folgeschicht.code if uebergabe.folgeschicht_id else None,
        "folgedatum": uebergabe.folgedatum.isoformat() if uebergabe.folgedatum else None,
        "linie": uebergabe.linie.code if uebergabe.linie_id else None, "bemerkung": uebergabe.bemerkung,
        "seit": uebergabe.seit.isoformat(),
        "punkte": [{"nummer": p.eintrag.nummer, "version": p.version.version, "kategorie": p.version.kategorie,
                    "titel": p.version.titel, "art": p.art, "neu": p.neu, "status": p.status,
                    "zustaendig": p.verantwortlich} for p in punkte],
    }
    return json.dumps(daten, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


@transaction.atomic
def uebergabe_abschliessen(uebergabe, user):
    """Übergabe festschreiben: Punkte mit Version und Status zum Zeitpunkt der Übergabe, Nummer, Prüfsumme."""
    u = Uebergabe.objects.select_for_update(of=("self",)).select_related("schicht", "linie").get(pk=uebergabe.pk)
    if u.ist_abgeschlossen:
        raise SchichtbuchFehler("Die Übergabe ist bereits abgeschlossen.")
    seit, liste = punkte_ermitteln(u)
    u.seit = seit
    u.folgeschicht, u.folgedatum = folgeschicht(u.schicht, u.datum)
    punkte = UebergabePunkt.objects.bulk_create([
        UebergabePunkt(uebergabe=u, eintrag=e, version=e.aktuelle_version, art=art, neu=neu, status=e.status,
                       verantwortlich=_name(e.verantwortlich)) for art, neu, e in liste])
    u.nummer = naechste_nummer(NK_UEBERGABE, u.datum)
    u.abgeschlossen_am, u.abgeschlossen_von = timezone.now(), user
    u.inhalt = inhalt_json(u, punkte)
    u.pruefsumme = hashlib.sha256(u.inhalt.encode("utf-8")).hexdigest()
    u.status = Uebergabe.Status.ABGESCHLOSSEN
    u.save()                  # Statuswechsel ENTWURF → ABGESCHLOSSEN (danach sperrt der Trigger)
    return u


@transaction.atomic
def uebernahme_bestaetigen(uebergabe, user):
    if not uebergabe.ist_abgeschlossen:
        raise SchichtbuchFehler("Nur abgeschlossene Übergaben können übernommen werden.")
    return UebergabeBestaetigung.objects.get_or_create(uebergabe=uebergabe, benutzer=user)[0]


# ------------------------------------------------------------------ Integrität

def integritaet_pruefen():
    """Prüfsummen aller freigegebenen Versionen und abgeschlossenen Übergaben → (Anzahl, [Fehler])."""
    fehler, n = [], 0
    for v in EintragVersion.objects.filter(status=EintragVersion.Status.FREIGEGEBEN).select_related("eintrag"):
        n += 1
        if v.pruefsumme != v.pruefsumme_berechnen():
            fehler.append(f"Schichtbuch {v.eintrag.nummer} Version {v.version}: Prüfsumme abweichend.")
    for u in Uebergabe.objects.filter(status=Uebergabe.Status.ABGESCHLOSSEN):
        n += 1
        if u.pruefsumme != hashlib.sha256(u.inhalt.encode("utf-8")).hexdigest():
            fehler.append(f"Schichtübergabe {u.nummer}: Prüfsumme abweichend.")
    return n, fehler
