"""Synchronisationsläufe je Kanal mit Protokoll (SyncLauf).

Fehler der Kanal-API werden im Lauf festgehalten und weitergereicht: wiederholbare Fehler (Rate-Limit,
Zeitüberschreitung, 5xx) plant die Job-Queue mit Backoff erneut ein, alle anderen beenden den Job.
"""
import logging
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from . import abgleich, bestellimport
from .adapter import adapter_fuer
from .adapter.base import KanalFehler
from .models import Klaerfall, SyncLauf, Versandmeldung

log = logging.getLogger(__name__)

ERSTABRUF_TAGE = 7
UEBERLAPPUNG = timedelta(minutes=5)


def _benutzer(b):
    return b if b is not None and getattr(b, "is_authenticated", False) else None


def _lauf(kanal, art, benutzer=None, job=None, arbeit=None):
    lauf = SyncLauf.objects.create(kanal=kanal, art=art, ausgeloest_von=_benutzer(benutzer), job=job)
    try:
        arbeit(lauf)
    except KanalFehler as exc:
        lauf.status, lauf.fehler = SyncLauf.Status.FEHLER, str(exc)
        lauf.melden(str(exc), fehler=True)
        raise
    except Exception as exc:
        lauf.status = SyncLauf.Status.FEHLER
        lauf.fehler = f"Interner Fehler: {exc.__class__.__name__}: {exc}"[:2000]
        lauf.melden(lauf.fehler, fehler=True)
        raise
    else:
        lauf.status = SyncLauf.Status.OK if not (lauf.anzahl_fehler or lauf.anzahl_klaerfaelle) \
            else SyncLauf.Status.TEILWEISE
    finally:
        lauf.beendet_am = timezone.now()
        lauf.save()
    return lauf


def _bestellungen_uebernehmen(kanal, lauf, bestellungen):
    zaehler = {bestellimport.NEU: 0, bestellimport.VORHANDEN: 0, bestellimport.KLAERUNG: 0,
               bestellimport.IGNORIERT: 0}
    for daten in bestellungen:
        nummer = daten.get("nummer") or daten.get("externe_id")
        try:
            kb, ergebnis, faelle = bestellimport.bestellung_verarbeiten(kanal, daten)
        except Exception as exc:  # noqa: BLE001 – eine fehlerhafte Bestellung stoppt den Lauf nicht
            log.exception("Bestellung %s (Kanal %s) nicht übernommen", nummer, kanal.pk)
            text = f"Bestellung {nummer}: nicht übernommen – {exc}"
            lauf.melden(text, fehler=True)
            bestellimport.klaerfall(kanal, Klaerfall.Art.DATEN, text, referenz=str(nummer))
            continue
        zaehler[ergebnis] += 1
        lauf.anzahl_klaerfaelle += faelle
        if ergebnis == bestellimport.NEU:
            lauf.anzahl_ok += 1
            lauf.melden(f"Bestellung {kb.externe_nummer} → Auftrag {kb.auftrag.nummer}"
                        + (f" ({kb.meldung})" if kb.meldung else ""))
        elif ergebnis == bestellimport.KLAERUNG:
            lauf.melden(f"Bestellung {kb.externe_nummer} in Klärung: {kb.meldung}")
        elif ergebnis == bestellimport.IGNORIERT:
            lauf.melden(f"Bestellung {kb.externe_nummer} nicht übernommen: {kb.meldung}")
    return zaehler


def bestellungen_synchronisieren(kanal, benutzer=None, job=None, adapter=None):
    def arbeit(lauf):
        start = timezone.now()
        # zuerst wartende Klärungen (ohne Netz) – z. B. nach neuer Artikel-Zuordnung
        wartend = [kb.daten for kb in kanal.bestellungen.filter(status="KLAERUNG", auftrag__isnull=True)]
        if wartend:
            _bestellungen_uebernehmen(kanal, lauf, wartend)
        seit = kanal.bestellungen_seit or start - timedelta(days=ERSTABRUF_TAGE)
        bestellungen = (adapter or adapter_fuer(kanal)).bestellungen_abrufen(seit)
        z = _bestellungen_uebernehmen(kanal, lauf, bestellungen)
        seit_text = timezone.localtime(seit).strftime("%d.%m.%Y %H:%M")
        lauf.meldungen.insert(0, {"text": f"{len(bestellungen)} Bestellung(en) seit {seit_text} abgerufen: "
                                          f"{z['neu']} neu, {z['vorhanden']} bereits vorhanden, "
                                          f"{z['klaerung']} in Klärung, {z['ignoriert']} nicht übernommen.",
                                  "fehler": False})
        type(kanal).objects.filter(pk=kanal.pk).update(bestellungen_seit=start - UEBERLAPPUNG,
                                                       letzter_bestellabruf=timezone.now())

    return _lauf(kanal, SyncLauf.Art.BESTELLUNGEN, benutzer, job, arbeit)


def bestand_synchronisieren(kanal, voll=False, benutzer=None, job=None, adapter=None):
    def arbeit(lauf):
        eintraege = abgleich.bestand_eintraege(kanal, voll)
        if eintraege:
            ergebnis = (adapter or adapter_fuer(kanal)).bestand_melden(eintraege)
            ok, fehler = abgleich.bestand_ergebnis_speichern(eintraege, ergebnis)
            lauf.anzahl_ok = ok
            for ka, text in fehler:
                lauf.melden(f"SKU {ka.sku}: {text}", fehler=True)
                bestellimport.klaerfall(kanal, Klaerfall.Art.BESTAND, f"Bestand für SKU „{ka.sku}“ nicht gemeldet: "
                                        f"{text}", referenz=ka.sku, sku=ka.sku)
            erfolgreich = [ka.sku for ka, _ in eintraege if ergebnis.get(ka.sku, "") is None]
            bestellimport.klaerfaelle_erledigen(kanal.klaerfaelle.filter(art=Klaerfall.Art.BESTAND,
                                                                          sku__in=erfolgreich))
        lauf.meldungen.insert(0, {"text": f"{len(eintraege)} Bestand/Bestände zu melden"
                                          f"{' (Vollabgleich)' if voll else ' (nur Änderungen)'}, "
                                          f"{lauf.anzahl_ok} gemeldet.", "fehler": False})
        type(kanal).objects.filter(pk=kanal.pk).update(letzter_bestandsabgleich=timezone.now())

    return _lauf(kanal, SyncLauf.Art.BESTAND, benutzer, job, arbeit)


def versand_synchronisieren(kanal, benutzer=None, job=None, adapter=None):
    def arbeit(lauf):
        meldungen = list(abgleich.offene_versandmeldungen(kanal))
        if not meldungen:
            lauf.melden("Keine offenen Versandmeldungen.")
            return
        ad = adapter or adapter_fuer(kanal)
        for vm in meldungen:
            kb = vm.kanal_bestellung
            try:
                ad.versand_melden(kb, vm.trackingnummer, vm.versanddienstleister)
            except KanalFehler as exc:
                vm.versuche += 1
                vm.fehler = str(exc)[:2000]
                if exc.wiederholbar and vm.versuche < Versandmeldung.MAX_VERSUCHE:
                    vm.save(update_fields=["versuche", "fehler"])
                    raise  # Job-Queue wiederholt mit Backoff
                vm.status = Versandmeldung.Status.FEHLER
                vm.save(update_fields=["versuche", "fehler", "status"])
                lauf.melden(f"Bestellung {kb.externe_nummer}: {exc}", fehler=True)
                bestellimport.klaerfall(kanal, Klaerfall.Art.VERSANDMELDUNG,
                                        f"Versandmeldung für Bestellung {kb.externe_nummer} abgelehnt: {exc}",
                                        referenz=kb.externe_nummer, kanal_bestellung=kb)
                continue
            with transaction.atomic():
                vm.status, vm.gemeldet_am, vm.fehler = Versandmeldung.Status.GEMELDET, timezone.now(), ""
                vm.versuche += 1
                vm.save(update_fields=["status", "gemeldet_am", "fehler", "versuche"])
                bestellimport.klaerfaelle_erledigen(kb.klaerfaelle.filter(art=Klaerfall.Art.VERSANDMELDUNG))
            lauf.anzahl_ok += 1
            lauf.melden(f"Bestellung {kb.externe_nummer}: Versand gemeldet"
                        + (f" (Tracking {vm.trackingnummer})" if vm.trackingnummer else " (ohne Tracking)"))

    return _lauf(kanal, SyncLauf.Art.VERSAND, benutzer, job, arbeit)


def verbindung_testen(kanal, benutzer=None, adapter=None):
    """Verbindungstest (synchron, wirft nicht) → (ok, Meldung)."""
    ergebnis = {}

    def arbeit(lauf):
        ergebnis["text"] = (adapter or adapter_fuer(kanal)).verbindung_testen()
        lauf.anzahl_ok = 1
        lauf.melden(ergebnis["text"])

    try:
        _lauf(kanal, SyncLauf.Art.TEST, benutzer, None, arbeit)
        ok, text = True, ergebnis["text"]
    except Exception as exc:  # noqa: BLE001 – Ergebnis wird angezeigt
        ok = False
        text = str(exc) if isinstance(exc, KanalFehler) else f"Interner Fehler: {exc.__class__.__name__}"
    type(kanal).objects.filter(pk=kanal.pk).update(letzter_test_am=timezone.now(), letzter_test_ok=ok,
                                                   letzter_test_meldung=text[:2000])
    return ok, text


def webhook_verarbeiten(kanal, bestellung):
    """Einzelne Bestellung aus einem Webhook übernehmen (eigener Lauf „Webhook“)."""
    return _lauf(kanal, SyncLauf.Art.WEBHOOK, None, None,
                 lambda lauf: _bestellungen_uebernehmen(kanal, lauf, [bestellung]))


# ------------------------------------------------------------------ Einreihen (manuell / Planer)

JOBTYPEN = {SyncLauf.Art.BESTELLUNGEN: "shopapi.bestellungen", SyncLauf.Art.BESTAND: "shopapi.bestand",
            SyncLauf.Art.VERSAND: "shopapi.versand"}


def einreihen(kanal, art, benutzer=None, voll=False, prioritaet=60):
    """Sync-Job für einen Kanal einreihen → (job, neu). Läuft bereits einer, wird dieser geliefert."""
    from apps.jobs import queue

    parameter = {"kanal": kanal.pk}
    if voll:
        parameter["voll"] = True
    art_text = dict(SyncLauf.Art.choices)[art]
    return queue.einreihen(JOBTYPEN[art], parameter, titel=f"{art_text} {kanal.name}", benutzer=benutzer,
                           eindeutig=f"shopapi:{art.lower()}:{kanal.pk}", prioritaet=prioritaet)


def faellige_einreihen(jetzt=None):
    """Für alle aktiven Kanäle fällige Läufe einreihen (Zeitplan „Marktplätze & Shops synchronisieren“)."""
    from .models import Verkaufskanal

    jetzt = jetzt or timezone.now()
    jobs = []
    for kanal in Verkaufskanal.objects.filter(aktiv=True):
        if not kanal.letzter_bestellabruf or \
                kanal.letzter_bestellabruf <= jetzt - timedelta(minutes=max(kanal.intervall_bestellungen, 1)):
            jobs.append(einreihen(kanal, SyncLauf.Art.BESTELLUNGEN, prioritaet=80))
        if kanal.bestand_sync_aktiv and kanal.intervall_bestand and (
                not kanal.letzter_bestandsabgleich or
                kanal.letzter_bestandsabgleich <= jetzt - timedelta(minutes=kanal.intervall_bestand)):
            jobs.append(einreihen(kanal, SyncLauf.Art.BESTAND, prioritaet=80))
        if abgleich.offene_versandmeldungen(kanal).exists():
            jobs.append(einreihen(kanal, SyncLauf.Art.VERSAND, prioritaet=70))
    return [job for job, neu in jobs if neu]
