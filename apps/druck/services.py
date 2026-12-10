"""Fachlogik Druck: Druckregeln auflösen, Druckaufträge anlegen, über die Job-Queue an CUPS senden, Status abgleichen,
wiederholen und abbrechen, Drucker prüfen. Jeder Schritt wird im unveränderlichen Druckprotokoll festgehalten.

GoBD: Druckquellen werden nur gelesen. Für festgeschriebene Belege wird das archivierte Original-PDF unverändert
gedruckt (Prüfsumme der Druckdatei = Prüfsumme des Archivs); Entwürfe werden wie in der PDF-Vorschau gerendert.
"""
import hashlib
from dataclasses import dataclass
from typing import Callable

from django.conf import settings
from django.core.files.base import ContentFile
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.core.permissions import hat_recht

from . import adapter as A
from .models import Belegart, Drucker, Druckauftrag, DruckFehler, DruckProtokoll, Druckregel

M = "druck"
ST = Druckauftrag.Status


def protokollieren(aktion, objekt, text="", benutzer=None, auftrag=None, drucker=None):
    return DruckProtokoll.objects.create(
        aktion=aktion, objekt=str(objekt)[:200], text=str(text)[:500], auftrag=auftrag,
        drucker=drucker or (auftrag.drucker if auftrag else None),
        benutzer=benutzer if benutzer is not None and getattr(benutzer, "is_authenticated", False) else None)


# ------------------------------------------------------------------ Verfügbarkeit / Regeln

def adapter():
    return A.adapter_holen()


def druck_moeglich(user, request=None):
    """Drucken-Schaltflächen anzeigen? Druckserver eingerichtet, aktiver Drucker vorhanden, Recht „anlegen“.

    Ergebnis wird am Request zwischengespeichert (Listen mit vielen Schaltflächen → eine Abfrage)."""
    if request is not None and hasattr(request, "_druck_moeglich"):
        return request._druck_moeglich
    ergebnis = bool(hat_recht(user, M, "anlegen") and adapter().verfuegbar
                    and Drucker.objects.filter(aktiv=True).exists())
    if request is not None:
        request._druck_moeglich = ergebnis
    return ergebnis


def regel_fuer(belegart, benutzer=None):
    """Druckregel des Benutzers, sonst Standardregel der Belegart, sonst Standardregel „Sonstige“ (nur aktive
    Drucker) → ``Druckregel`` oder ``None``."""
    qs = Druckregel.objects.select_related("drucker").filter(drucker__aktiv=True)
    bed = Q(benutzer=None)
    if benutzer is not None and getattr(benutzer, "is_authenticated", False):
        bed |= Q(benutzer=benutzer)
    kandidaten = list(qs.filter(bed, belegart__in=[belegart, Belegart.SONSTIGE]))

    def rang(r):
        return (r.belegart != belegart, r.benutzer_id is None)

    return min(kandidaten, key=rang) if kandidaten else None


# ------------------------------------------------------------------ Druckquellen

@dataclass
class Quelle:
    code: str
    laden: Callable          # pk → Objekt (DoesNotExist bei unbekannter ID)
    darf: Callable           # (user, obj) → bool
    belegart: Callable       # obj → Belegart
    titel: Callable          # obj → str
    daten: Callable          # obj → (bytes, dateiname)
    zurueck: Callable        # obj → URL


def _beleg_laden(pk):
    from apps.belege.models import Beleg

    return Beleg.objects.get(pk=pk)


def _beleg_belegart(b):
    return {"LIEFERSCHEIN": Belegart.LIEFERSCHEIN, "RECHNUNG": Belegart.RECHNUNG,
            "GUTSCHRIFT": Belegart.RECHNUNG}.get(b.belegart, Belegart.SONSTIGE)


def _beleg_daten(b):
    name = f"{b.nummer or f'entwurf-{b.pk}'}.pdf"
    if b.pdf:  # archiviertes Original – nur lesen (GoBD)
        with b.pdf.open("rb") as f:
            return f.read(), name
    from apps.belege.pdf import beleg_pdf

    return beleg_pdf(b), name


def _mahnung_laden(pk):
    from apps.fibu.models import Mahnung

    return Mahnung.objects.select_related("mahnlauf", "partner", "stufe").get(pk=pk)


def _mahnung_daten(m):
    from apps.fibu import mahnwesen

    return mahnwesen.mahnung_pdf(m), f"Mahnung_{m.mahnlauf.nummer}_{m.partner.nummer}.pdf"


def _url(name, *args):
    from django.urls import reverse

    return reverse(name, args=args)


QUELLEN = {
    "beleg": Quelle("beleg", _beleg_laden, lambda u, b: hat_recht(u, "belege", "lesen"), _beleg_belegart,
                    lambda b: f"{b.get_belegart_display()} {b.nummer or f'(Entwurf {b.pk})'}", _beleg_daten,
                    lambda b: _url("belege:detail", b.pk)),
    "mahnung": Quelle("mahnung", _mahnung_laden, lambda u, m: hat_recht(u, "fibu_mahnwesen", "lesen"),
                      lambda m: Belegart.MAHNUNG,
                      lambda m: f"Mahnung {m.mahnlauf.nummer} {m.partner.name}"[:200], _mahnung_daten,
                      lambda m: _url("fibu:mahnlauf", m.mahnlauf_id)),
}


class KeinRecht(DruckFehler):
    """Kein Leserecht auf die Druckquelle (Oberfläche/API: HTTP 403)."""


def quelle_holen(code, pk, user):
    q = QUELLEN.get(code)
    if q is None:
        raise DruckFehler(f"Unbekannte Druckquelle „{code}“.")
    try:
        obj = q.laden(pk)
    except Exception as exc:  # noqa: BLE001 – DoesNotExist/ValueError
        raise DruckFehler(f"Druckquelle {code} #{pk} nicht gefunden.") from exc
    if not q.darf(user, obj):
        raise KeinRecht("Keine Berechtigung, diesen Beleg zu lesen.")
    return q, obj


# ------------------------------------------------------------------ Druckauftrag anlegen

def _sha256(daten):
    return hashlib.sha256(daten).hexdigest()


def auftrag_anlegen(*, daten, dateiname, titel, belegart, benutzer, drucker=None, kopien=None, schacht=None,
                    quelle="", quelle_id=None, raw=False, inhaltstyp=None):
    """Legt einen Druckauftrag an und reiht den Versand ein. Ohne ``drucker`` gilt die Druckregel."""
    if not daten:
        raise DruckFehler("Die Druckdatei ist leer.")
    regel = None
    if drucker is None:
        regel = regel_fuer(belegart, benutzer)
        if regel is None:
            raise DruckFehler(f"Für „{Belegart(belegart).label}“ ist kein Standarddrucker hinterlegt – bitte einen "
                              f"Drucker wählen oder unter Druck → Druckregeln einrichten.")
        drucker = regel.drucker
    if not drucker.aktiv:
        raise DruckFehler(f"Drucker „{drucker}“ ist deaktiviert.")
    kopien = int(kopien) if kopien is not None else (regel.kopien if regel else 1)
    if not 1 <= kopien <= 99:
        raise DruckFehler("Kopienzahl muss zwischen 1 und 99 liegen.")
    raw = bool(raw or drucker.raw)
    if raw and dateiname.lower().endswith(".pdf"):
        raise DruckFehler(f"Drucker „{drucker}“ ist ein Raw-/Etikettendrucker (ZPL/EPL) und kann kein PDF drucken.")
    with transaction.atomic():
        auftrag = Druckauftrag(
            belegart=belegart, titel=titel[:200], quelle=quelle, quelle_id=quelle_id, drucker=drucker,
            kopien=kopien, schacht=(schacht if schacht is not None else (regel.schacht if regel else "")) or
            drucker.schacht, papierformat=drucker.papierformat, raw=raw, dateiname=dateiname[:200],
            inhaltstyp=inhaltstyp or ("application/octet-stream" if raw else "application/pdf"),
            pruefsumme=_sha256(daten), erstellt_von=benutzer if getattr(benutzer, "is_authenticated", False)
            else None)
        auftrag.datei.save(dateiname, ContentFile(daten), save=False)
        auftrag.save()
        protokollieren(DruckProtokoll.Aktion.ANGELEGT, auftrag.titel,
                       f"{kopien} Kopie(n) auf {drucker} ({drucker.warteschlange}), SHA-256 {auftrag.pruefsumme[:16]}…",
                       benutzer, auftrag)
    _einreihen(auftrag, benutzer)
    auftrag.refresh_from_db()
    return auftrag


def quelle_drucken(code, pk, benutzer, drucker=None, kopien=None, schacht=None):
    q, obj = quelle_holen(code, pk, benutzer)
    daten, name = q.daten(obj)
    return auftrag_anlegen(daten=daten, dateiname=name, titel=q.titel(obj), belegart=q.belegart(obj),
                           benutzer=benutzer, drucker=drucker, kopien=kopien, schacht=schacht, quelle=code,
                           quelle_id=obj.pk)


def raw_drucken(drucker, inhalt, titel, benutzer, kopien=1, belegart=Belegart.ETIKETT):
    """Raw-Druck (z. B. ZPL für Zebra-Etikettendrucker) – vorbereitet für den Etiketten-Designer (A2)."""
    if not drucker.raw:
        raise DruckFehler(f"Drucker „{drucker}“ ist nicht als Raw-Drucker (ZPL/EPL) eingerichtet.")
    daten = inhalt.encode("utf-8") if isinstance(inhalt, str) else inhalt
    return auftrag_anlegen(daten=daten, dateiname="etikett.zpl", titel=titel, belegart=belegart, benutzer=benutzer,
                           drucker=drucker, kopien=kopien, quelle="raw", raw=True,
                           inhaltstyp="application/vnd.zebra-zpl")


# ------------------------------------------------------------------ Versand über die Job-Queue

def sofort_modus():
    """``ERP_DRUCK_SOFORT``: ``ja`` = im Request senden, ``nein`` = immer über den Worker, ``auto`` (Standard) =
    über den Worker, wenn einer läuft, sonst sofort (Druck funktioniert auch ohne Worker)."""
    wert = str(getattr(settings, "ERP_DRUCK_SOFORT", "auto")).strip().lower()
    if wert in ("1", "ja", "true", "yes"):
        return True
    if wert in ("0", "nein", "false", "no"):
        return False
    from apps.jobs.queue import worker_status

    return not worker_status()["ok"]


def _einreihen(auftrag, benutzer):
    from apps.jobs import queue

    job, _ = queue.einreihen("druck.senden", {"auftrag": auftrag.pk}, titel=f"Druck: {auftrag.titel}"[:200],
                             benutzer=benutzer, prioritaet=20, eindeutig=f"druck:{auftrag.pk}")
    Druckauftrag.objects.filter(pk=auftrag.pk).update(job=job)
    if sofort_modus():
        try:
            queue.sofort_ausfuehren(job)
        except Exception:  # noqa: BLE001 – Fehler stehen am Auftrag/Job, der Request bleibt erfolgreich
            pass
    return job


def senden(auftrag_id):
    """Vom Job „druck.senden“ aufgerufen: Druckdatei an CUPS übergeben."""
    with transaction.atomic():
        auftrag = Druckauftrag.objects.select_for_update().select_related("drucker").get(pk=auftrag_id)
        if auftrag.status != ST.WARTEND:
            return {"uebersprungen": True, "status": auftrag.status}
        auftrag.versuche += 1
        d = auftrag.drucker
        try:
            with auftrag.datei.open("rb") as f:
                daten = f.read()
            if _sha256(daten) != auftrag.pruefsumme:
                raise DruckFehler("Prüfsumme der Druckdatei stimmt nicht – Datei wurde verändert.")
            opt = A.optionen(auftrag.kopien, auftrag.papierformat, auftrag.schacht, d.duplex, auftrag.raw)
            cups_id = adapter().drucken(d.warteschlange, daten, auftrag.titel, opt)
        except (A.AdapterFehler, DruckFehler, OSError) as exc:
            auftrag.status, auftrag.fehler, auftrag.abgeschlossen_am = ST.FEHLER, str(exc)[:4000], timezone.now()
            auftrag.save(update_fields=["status", "fehler", "versuche", "abgeschlossen_am"])
            protokollieren(DruckProtokoll.Aktion.FEHLER, auftrag.titel, str(exc), auftrag.erstellt_von, auftrag)
            return {"fehler": str(exc), "status": ST.FEHLER}
        auftrag.status, auftrag.cups_auftrag, auftrag.fehler = ST.GESENDET, cups_id, ""
        auftrag.gesendet_am = timezone.now()
        auftrag.save(update_fields=["status", "cups_auftrag", "fehler", "versuche", "gesendet_am"])
        protokollieren(DruckProtokoll.Aktion.GESENDET, auftrag.titel, f"CUPS-Auftrag {cups_id} an {d.warteschlange}",
                       auftrag.erstellt_von, auftrag)
    return {"status": ST.GESENDET, "cups_auftrag": cups_id}


def status_abgleichen(auftrag):
    """Fragt den CUPS-Status eines gesendeten Auftrags ab und übernimmt Endzustände."""
    if auftrag.status != ST.GESENDET or not auftrag.cups_auftrag:
        return auftrag
    try:
        status, text = adapter().auftrag_status(auftrag.drucker.warteschlange, auftrag.cups_auftrag)
    except A.AdapterFehler:
        return auftrag  # Server vorübergehend nicht erreichbar → beim nächsten Lauf erneut
    if status == ST.GESENDET:
        return auftrag
    n = Druckauftrag.objects.filter(pk=auftrag.pk, status=ST.GESENDET).update(
        status=status, abgeschlossen_am=timezone.now(), fehler=text if status == ST.FEHLER else "")
    if n:
        aktion = {ST.GEDRUCKT: DruckProtokoll.Aktion.GEDRUCKT, ST.FEHLER: DruckProtokoll.Aktion.FEHLER,
                  ST.ABGEBROCHEN: DruckProtokoll.Aktion.ABGEBROCHEN}[status]
        auftrag.refresh_from_db()
        protokollieren(aktion, auftrag.titel, text or f"CUPS-Auftrag {auftrag.cups_auftrag}", None, auftrag)
    return auftrag


def offene_abgleichen(limit=500):
    anzahl = {"geprueft": 0, "abgeschlossen": 0}
    for auftrag in Druckauftrag.objects.filter(status=ST.GESENDET).select_related("drucker")[:limit]:
        anzahl["geprueft"] += 1
        if status_abgleichen(auftrag).status != ST.GESENDET:
            anzahl["abgeschlossen"] += 1
    return anzahl


# ------------------------------------------------------------------ Steuerung durch Benutzer

def darf_steuern(user, auftrag):
    """Eigene Aufträge mit Recht „anlegen“, fremde mit Recht „aendern“."""
    if auftrag.erstellt_von_id == user.pk:
        return hat_recht(user, M, "anlegen")
    return hat_recht(user, M, "aendern")


def wiederholen(auftrag, benutzer):
    if not auftrag.wiederholbar:
        raise DruckFehler(f"Nur fehlgeschlagene oder abgebrochene Aufträge können wiederholt werden "
                          f"(Status: {auftrag.get_status_display()}).")
    if not auftrag.drucker.aktiv:
        raise DruckFehler(f"Drucker „{auftrag.drucker}“ ist deaktiviert.")
    n = Druckauftrag.objects.filter(pk=auftrag.pk, status__in=Druckauftrag.WIEDERHOLBAR).update(
        status=ST.WARTEND, fehler="", cups_auftrag="", gesendet_am=None, abgeschlossen_am=None)
    if not n:
        raise DruckFehler("Der Auftrag wurde inzwischen geändert – bitte neu laden.")
    protokollieren(DruckProtokoll.Aktion.WIEDERHOLT, auftrag.titel, "", benutzer, auftrag)
    _einreihen(auftrag, benutzer)
    auftrag.refresh_from_db()
    return auftrag


def abbrechen(auftrag, benutzer):
    from apps.jobs import queue

    if auftrag.status == ST.WARTEND:
        if auftrag.job_id:
            queue.abbrechen(auftrag.job)
    elif auftrag.status == ST.GESENDET:
        try:
            adapter().abbrechen(auftrag.cups_auftrag)
        except A.AdapterFehler as exc:
            raise DruckFehler(str(exc)) from exc
    else:
        raise DruckFehler(f"Auftrag ist bereits abgeschlossen ({auftrag.get_status_display()}).")
    n = Druckauftrag.objects.filter(pk=auftrag.pk, status__in=Druckauftrag.OFFEN).update(
        status=ST.ABGEBROCHEN, abgeschlossen_am=timezone.now())
    if n:
        protokollieren(DruckProtokoll.Aktion.ABGEBROCHEN, auftrag.titel, "", benutzer, auftrag)
    auftrag.refresh_from_db()
    return auftrag


# ------------------------------------------------------------------ Drucker

def drucker_pruefen(drucker):
    """Status beim CUPS-Server abfragen und am Drucker speichern."""
    try:
        status, text = adapter().drucker_status(drucker.warteschlange)
    except A.AdapterFehler as exc:
        status, text = Drucker.Status.NICHT_ERREICHBAR, str(exc)
    drucker.status, drucker.status_text, drucker.status_am = status, text[:255], timezone.now()
    Drucker.objects.filter(pk=drucker.pk).update(status=status, status_text=drucker.status_text,
                                                 status_am=drucker.status_am)
    return drucker


def drucker_speichern(drucker, benutzer, neu=False):
    drucker.save()
    protokollieren(DruckProtokoll.Aktion.DRUCKER, drucker.name,
                   ("angelegt" if neu else "geändert") + f": Warteschlange {drucker.warteschlange}, "
                   f"{'aktiv' if drucker.aktiv else 'inaktiv'}{', Raw' if drucker.raw else ''}", benutzer,
                   drucker=drucker)
    return drucker


def drucker_importieren(benutzer):
    """Legt alle CUPS-Warteschlangen, die noch fehlen, als (inaktive) Drucker an → Anzahl."""
    try:
        liste = adapter().drucker_liste()
    except A.AdapterFehler as exc:
        raise DruckFehler(str(exc)) from exc
    vorhanden = set(Drucker.objects.values_list("warteschlange", flat=True))
    namen = set(Drucker.objects.values_list("name", flat=True))
    neu = 0
    for d in liste:
        if d["name"] in vorhanden:
            continue
        name = d["name"] if d["name"] not in namen else f"{d['name']} (CUPS)"
        drucker_speichern(Drucker(name=name[:80], warteschlange=d["name"], beschreibung=d["beschreibung"][:255],
                                  aktiv=False, status=d["status"], status_text=d["text"][:255],
                                  status_am=timezone.now()), benutzer, neu=True)
        neu += 1
    return neu


TESTSEITE_HTML = """<html><head><style>@page{{size:A4;margin:20mm}}body{{font-family:sans-serif}}</style></head>
<body><h1>PYRON ERP – Testseite</h1><p>Drucker: <b>{name}</b><br>Warteschlange: {ws}<br>Papierformat: {fmt}<br>
Schacht: {schacht}<br>Zeitpunkt: {zeit}</p><p>Wenn Sie diese Seite lesen können, ist der Drucker richtig
eingerichtet.</p></body></html>"""

TESTETIKETT_ZPL = "^XA^CF0,40^FO30,30^FDPYRON ERP^FS^CF0,25^FO30,85^FD{name}^FS^FO30,125^BY2^BCN,60,Y,N,N^FDTEST123^FS^XZ"


def testseite(drucker, benutzer):
    from django.utils.html import escape

    if drucker.raw:
        return raw_drucken(drucker, TESTETIKETT_ZPL.format(name=drucker.name[:30]), f"Testetikett {drucker}",
                           benutzer, belegart=Belegart.SONSTIGE)
    from weasyprint import HTML

    html = TESTSEITE_HTML.format(name=escape(drucker.name), ws=escape(drucker.warteschlange),
                                 fmt=escape(drucker.get_papierformat_display()), schacht=escape(drucker.schacht or
                                                                                                "Standard"),
                                 zeit=timezone.localtime().strftime("%d.%m.%Y %H:%M"))
    return auftrag_anlegen(daten=HTML(string=html).write_pdf(), dateiname="testseite.pdf",
                           titel=f"Testseite {drucker}", belegart=Belegart.SONSTIGE, benutzer=benutzer,
                           drucker=drucker, kopien=1, quelle="test")
