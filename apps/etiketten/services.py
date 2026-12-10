"""Fachlogik Etiketten: Vorlagen versioniert speichern, kopieren, wiederherstellen; Vorschau; Etiketten erzeugen und
über das Druckmodul (A1) drucken bzw. als PDF/ZPL ausgeben. Jede Ausgabe wird im Etikettenprotokoll festgehalten.

GoBD: Vorlagenversionen und Protokoll sind unveränderlich (DB-Trigger). Standardformate/-vorlagen sind
schreibgeschützt; Änderungen nur an Kopien.
"""
import hashlib

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from apps.core.permissions import hat_recht

from . import daten as D
from . import render
from .models import (Etikettendruck, Etikettenformat, EtikettenFehler, Etikettenvorlage, Kontext, SCHEMA_VERSION,
                     VorlagenVersion, inhalt_pruefsumme)

M, MV = "etiketten", "etiketten_vorlagen"


class KeinRecht(EtikettenFehler):
    """Fehlende Berechtigung (Oberfläche/API: HTTP 403)."""


def darf_drucken(user):
    return hat_recht(user, M, "anlegen")


def darf_pflegen(user, aktion="aendern"):
    return hat_recht(user, MV, aktion)


def max_etiketten():
    return int(getattr(settings, "ERP_ETIKETTEN_MAX", 1000))


def _benutzer(b):
    return b if b is not None and getattr(b, "is_authenticated", False) else None


# ------------------------------------------------------------------ Formate

def format_pruefen_aenderbar(fmt):
    if fmt.standard:
        raise EtikettenFehler(f"„{fmt}“ ist ein mitgeliefertes Standardformat und kann nicht geändert werden – "
                              f"bitte kopieren.")


def format_loeschen(fmt):
    if fmt.standard:
        raise EtikettenFehler(f"„{fmt}“ ist ein Standardformat und kann nicht gelöscht werden.")
    if fmt.vorlagen.exists():
        raise EtikettenFehler(f"„{fmt}“ wird von Vorlagen verwendet – bitte stattdessen deaktivieren.")
    fmt.delete()


def _freier_name(modell, basis, laenge):
    name, n = f"{basis} (Kopie)"[:laenge], 2
    while modell.objects.filter(name=name).exists():
        name, n = f"{basis} (Kopie {n})"[:laenge], n + 1
    return name


def format_kopieren(fmt, name=None):
    felder = {f.name: getattr(fmt, f.name) for f in Etikettenformat._meta.concrete_fields
              if f.name not in ("id", "name", "standard", "angelegt_am")}
    name = (name or "").strip() or _freier_name(Etikettenformat, fmt.name, 80)
    if Etikettenformat.objects.filter(name=name).exists():
        raise EtikettenFehler(f"Ein Format „{name}“ existiert bereits.")
    return Etikettenformat.objects.create(name=name, standard=False, **felder)


# ------------------------------------------------------------------ Vorlagen und Versionen

def _version_anlegen(vorlage, inhalt, benutzer, kommentar):
    return VorlagenVersion.objects.create(
        vorlage=vorlage, version=vorlage.version, schema_version=SCHEMA_VERSION, inhalt=inhalt,
        format_name=vorlage.format.name, pruefsumme=inhalt_pruefsumme(inhalt), kommentar=kommentar[:255],
        erstellt_von=_benutzer(benutzer))


def vorlage_anlegen(*, name, kontext, format, benutzer, inhalt=None, beschreibung="", kommentar="Angelegt"):
    inhalt = render.inhalt_pruefen(inhalt or {"schema": SCHEMA_VERSION, "elemente": []})
    if Etikettenvorlage.objects.filter(name=name).exists():
        raise EtikettenFehler(f"Eine Vorlage „{name}“ existiert bereits.")
    if kontext not in Kontext.values:
        raise EtikettenFehler(f"Unbekannter Datenkontext „{kontext}“.")
    with transaction.atomic():
        v = Etikettenvorlage.objects.create(name=name, kontext=kontext, format=format, inhalt=inhalt, version=1,
                                            beschreibung=beschreibung, geaendert_von=_benutzer(benutzer))
        _version_anlegen(v, inhalt, benutzer, kommentar)
    return v


def vorlage_speichern(vorlage, benutzer, inhalt=None, kommentar="", **felder):
    """Speichert Inhalt und/oder Stammfelder (name, beschreibung, kontext, format, aktiv).

    Neue Version nur, wenn sich Inhalt oder Format tatsächlich geändert haben (Prüfsumme). → (Vorlage, neu: bool)"""
    if vorlage.standard:
        raise EtikettenFehler(f"„{vorlage}“ ist eine mitgelieferte Standardvorlage und kann nicht geändert werden – "
                              f"bitte kopieren.")
    erlaubt = {"name", "beschreibung", "kontext", "format", "aktiv"}
    unbekannt = set(felder) - erlaubt
    if unbekannt:
        raise EtikettenFehler(f"Unbekannte Felder: {', '.join(sorted(unbekannt))}.")
    with transaction.atomic():
        v = Etikettenvorlage.objects.select_for_update().select_related("format").get(pk=vorlage.pk)
        if "name" in felder and felder["name"] != v.name:
            if not str(felder["name"]).strip():
                raise EtikettenFehler("Die Bezeichnung darf nicht leer sein.")
            if Etikettenvorlage.objects.filter(name=felder["name"]).exclude(pk=v.pk).exists():
                raise EtikettenFehler(f"Eine Vorlage „{felder['name']}“ existiert bereits.")
        if "kontext" in felder and felder["kontext"] not in Kontext.values:
            raise EtikettenFehler(f"Unbekannter Datenkontext „{felder['kontext']}“.")
        alt_format = v.format_id
        for k, wert in felder.items():
            setattr(v, k, wert)
        neu = False
        if inhalt is not None:
            inhalt = render.inhalt_pruefen(inhalt)
        else:
            inhalt = v.inhalt
        if inhalt_pruefsumme(inhalt) != inhalt_pruefsumme(v.inhalt) or v.format_id != alt_format:
            v.inhalt, v.version, neu = inhalt, v.version + 1, True
        v.geaendert_am, v.geaendert_von = timezone.now(), _benutzer(benutzer)
        v.save()
        if neu:
            v.format = Etikettenformat.objects.get(pk=v.format_id)
            _version_anlegen(v, inhalt, benutzer, kommentar or "Geändert")
    return v, neu


def vorlage_kopieren(vorlage, benutzer, name=None, format=None):
    name = (name or "").strip() or _freier_name(Etikettenvorlage, vorlage.name, 100)
    with transaction.atomic():
        neu = vorlage_anlegen(name=name, kontext=vorlage.kontext, format=format or vorlage.format,
                              benutzer=benutzer, inhalt=vorlage.inhalt, beschreibung=vorlage.beschreibung,
                              kommentar=f"Kopie von „{vorlage.name}“ v{vorlage.version}")
        Etikettenvorlage.objects.filter(pk=neu.pk).update(kopie_von=vorlage)
        neu.kopie_von = vorlage
    return neu


def version_wiederherstellen(vorlage, version, benutzer):
    try:
        alt = vorlage.versionen.get(version=version)
    except VorlagenVersion.DoesNotExist:
        raise EtikettenFehler(f"Version {version} existiert nicht.") from None
    return vorlage_speichern(vorlage, benutzer, inhalt=alt.inhalt, kommentar=f"Wiederhergestellt aus v{version}")


# ------------------------------------------------------------------ Vorschau / Erzeugen

def vorschau_svg(vorlage, inhalt=None, datensatz=None):
    """SVG mit Beispieldaten (oder übergebenem Datensatz); Barcodefehler werden als roter Hinweis gezeichnet."""
    inhalt = render.inhalt_pruefen(vorlage.inhalt if inhalt is None else inhalt)
    hinweise, unbekannt = [], set()
    svg = render.etikett_svg(inhalt, vorlage.format.breite_mm, vorlage.format.hoehe_mm,
                             datensatz or D.beispiel(vorlage.kontext)[0], hinweise=hinweise, unbekannt=unbekannt,
                             rahmen=True)
    if unbekannt:
        hinweise.append("Unbekannte Variablen: " + ", ".join(sorted(unbekannt)))
    return svg, hinweise


def vorschau_pdf(vorlage):
    return render.pdf(render.inhalt_pruefen(vorlage.inhalt), vorlage.format, D.beispiel(vorlage.kontext),
                      streng=False)


def _ganzzahl(wert, name, mini, maxi):
    try:
        wert = int(wert)
    except (TypeError, ValueError):
        raise EtikettenFehler(f"{name} muss eine ganze Zahl sein.") from None
    if not mini <= wert <= maxi:
        raise EtikettenFehler(f"{name} muss zwischen {mini} und {maxi} liegen.")
    return wert


def erzeugen(vorlage, ids, benutzer, anzahl=1, startposition=1, ausgabe=Etikettendruck.Ausgabe.PDF, menge=None):
    """Erzeugt die Druckdatei → dict(daten, dateiname, inhaltstyp, etiketten, hinweise, ids, anzahl, start)."""
    if not vorlage.aktiv:
        raise EtikettenFehler(f"Vorlage „{vorlage}“ ist deaktiviert.")
    if ausgabe not in Etikettendruck.Ausgabe.values:
        raise EtikettenFehler(f"Unbekannte Ausgabe „{ausgabe}“ (PDF oder ZPL).")
    anzahl = _ganzzahl(anzahl, "Anzahl je Datensatz", 1, max_etiketten())
    fmt = vorlage.format
    startposition = _ganzzahl(startposition or 1, "Startposition", 1, fmt.je_seite)
    ids = D.ids_lesen(ids)
    datensaetze = D.aufloesen(vorlage.kontext, ids, benutzer, menge=menge)
    etiketten = [d for d in datensaetze for _ in range(anzahl)]
    if len(etiketten) > max_etiketten():
        raise EtikettenFehler(f"Zu viele Etiketten ({len(etiketten)}); höchstens {max_etiketten()} je Druck "
                              f"(ERP_ETIKETTEN_MAX).")
    inhalt = render.inhalt_pruefen(vorlage.inhalt)
    bekannte = set(D.VARIABLEN[vorlage.kontext])
    hinweise = []
    fremd = sorted(render.variablen_im_inhalt(inhalt) - bekannte)
    if fremd:
        hinweise.append("Unbekannte Variablen (leer gedruckt): " + ", ".join(fremd))
    basis = f"etiketten_{vorlage.pk}_{timezone.localtime().strftime('%Y%m%d_%H%M%S')}"
    if ausgabe == Etikettendruck.Ausgabe.ZPL:
        text, zh = render.zpl(inhalt, fmt, etiketten)
        hinweise += [h for h in zh if h not in hinweise and not h.startswith("Unbekannte")]
        daten, dateiname, typ = text.encode("utf-8"), basis + ".zpl", "application/vnd.zebra-zpl"
        startposition = 1
    else:
        daten = render.pdf(inhalt, fmt, etiketten, startposition=startposition, streng=True)
        dateiname, typ = basis + ".pdf", "application/pdf"
        if not fmt.ist_bogen:
            startposition = 1
    return {"daten": daten, "dateiname": dateiname, "inhaltstyp": typ, "etiketten": len(etiketten),
            "hinweise": hinweise, "ids": ids, "start": startposition, "ausgabe": ausgabe}


def protokollieren(vorlage, ergebnis, benutzer, auftrag=None):
    ids = ",".join(str(i) for i in ergebnis["ids"])
    return Etikettendruck.objects.create(
        benutzer=_benutzer(benutzer), vorlage=vorlage, vorlage_name=vorlage.name[:100],
        vorlage_version=vorlage.version, kontext=vorlage.kontext,
        objekte=ids if len(ids) <= 500 else ids[:497] + "…", anzahl=ergebnis["etiketten"],
        startposition=ergebnis["start"], ausgabe=ergebnis["ausgabe"], gedruckt=auftrag is not None,
        druckauftrag=auftrag, pruefsumme=hashlib.sha256(ergebnis["daten"]).hexdigest())


def drucken(vorlage, ids, benutzer, *, anzahl=1, startposition=1, ausgabe=Etikettendruck.Ausgabe.PDF,
            drucker=None, an_drucker=True, menge=None):
    """Etiketten erzeugen und über das Druckmodul drucken (``an_drucker``) oder nur als Datei liefern.

    Ohne ``drucker`` gilt die Druckregel „Etikett“. ZPL geht nur an Raw-Drucker, PDF nicht an Raw-Drucker.
    → dict wie ``erzeugen`` plus ``auftrag`` (Druckauftrag oder None) und ``protokoll``."""
    if not darf_drucken(benutzer):
        raise KeinRecht("Keine Berechtigung, Etiketten zu drucken (Modul „Etiketten drucken“, Recht „anlegen“).")
    from apps.druck import services as DS
    from apps.druck.models import Belegart, DruckFehler

    if an_drucker and not hat_recht(benutzer, "druck", "anlegen"):
        raise KeinRecht("Keine Berechtigung zum Drucken über das Druckmodul (Recht „druck/anlegen“).")
    if an_drucker and drucker is None:
        regel = DS.regel_fuer(Belegart.ETIKETT, benutzer)
        if regel is None:
            raise EtikettenFehler("Für Etiketten ist kein Standarddrucker hinterlegt – bitte einen Drucker wählen "
                                  "oder unter Druck → Druckregeln einrichten (oder als Datei herunterladen).")
        drucker = regel.drucker
    if an_drucker:
        if drucker.raw and ausgabe != Etikettendruck.Ausgabe.ZPL:
            ausgabe = Etikettendruck.Ausgabe.ZPL  # Zebra/Raw-Drucker: automatisch ZPL
        elif not drucker.raw and ausgabe == Etikettendruck.Ausgabe.ZPL:
            raise EtikettenFehler(f"Drucker „{drucker}“ ist kein Raw-/ZPL-Drucker – bitte PDF wählen.")
    ergebnis = erzeugen(vorlage, ids, benutzer, anzahl=anzahl, startposition=startposition, ausgabe=ausgabe,
                        menge=menge)
    auftrag = None
    titel = f"Etiketten: {vorlage.name} ({ergebnis['etiketten']} St.)"
    with transaction.atomic():
        if an_drucker:
            try:
                if ergebnis["ausgabe"] == Etikettendruck.Ausgabe.ZPL:
                    auftrag = DS.raw_drucken(drucker, ergebnis["daten"], titel, benutzer)
                else:
                    auftrag = DS.auftrag_anlegen(daten=ergebnis["daten"], dateiname=ergebnis["dateiname"],
                                                 titel=titel, belegart=Belegart.ETIKETT, benutzer=benutzer,
                                                 drucker=drucker, kopien=1, quelle="etiketten",
                                                 quelle_id=vorlage.pk)
            except DruckFehler as exc:
                raise EtikettenFehler(str(exc)) from exc
        ergebnis["protokoll"] = protokollieren(vorlage, ergebnis, benutzer, auftrag)
    ergebnis["auftrag"] = auftrag
    return ergebnis
