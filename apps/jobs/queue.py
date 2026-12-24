"""Kern der Job-Queue: Einreihen, Abholen (SKIP LOCKED), Ausführen mit Wiederholung/Backoff, Zeitpläne, Aufräumen.

Garantien:
* Ein Job wird von genau einem Worker abgeholt (``SELECT … FOR UPDATE SKIP LOCKED`` + Statuswechsel in derselben
  Transaktion); weitere Worker überspringen gesperrte Zeilen, statt zu warten.
* Ein Eindeutigkeitsschlüssel (``eindeutig``) verhindert per Datenbank-Constraint, dass derselbe Auftrag zweimal
  gleichzeitig wartet oder läuft (z. B. Zeitpläne, Doppelklick).
* Auftragsarten mit ``sperre`` laufen zusätzlich unter einem Advisory-Lock – derselbe Name wird von den
  Management-Commands der systemd-Timer verwendet, sodass Timer und Worker nie gleichzeitig arbeiten.
* Bricht ein Worker hart ab (kill -9, Stromausfall), erkennt ``verwaiste_freigeben`` den Job am fehlenden
  Lebenszeichen und plant ihn neu ein bzw. markiert ihn als fehlgeschlagen.
"""
import logging
import threading
import traceback
from datetime import timedelta

from django.conf import settings
from django.core.files.base import ContentFile
from django.db import IntegrityError, close_old_connections, connection, transaction
from django.db.models import F
from django.utils import timezone

from apps.core.sperre import advisory_sperre

from . import registry
from .models import Job, Worker, Zeitplan
from .registry import JobAbgebrochen, JobFehler

log = logging.getLogger("erp.jobs")

BACKOFF_START_SEKUNDEN = 30
BACKOFF_MAX_SEKUNDEN = 3600
FEHLERTEXT_MAX = 4000


def verwaist_minuten():
    return int(getattr(settings, "ERP_JOBS_VERWAIST_MINUTEN", 15))


def backoff(versuch):
    """Wartezeit vor dem nächsten Versuch: 30 s, 60 s, 120 s … höchstens 1 h."""
    return timedelta(seconds=min(BACKOFF_START_SEKUNDEN * 2 ** max(versuch - 1, 0), BACKOFF_MAX_SEKUNDEN))


# ------------------------------------------------------------------ Einreihen

def einreihen(typ, parameter=None, *, titel="", benutzer=None, prioritaet=100, geplant_fuer=None, eindeutig="",
              max_versuche=None, zeitplan=None, erneut_von=None):
    """Reiht einen Job ein → ``(job, neu)``. Wartet/läuft bereits ein Job mit gleichem ``eindeutig``, wird dieser
    zurückgegeben (``neu=False``)."""
    t = registry.holen(typ)
    if t is None:
        raise JobFehler(f"Unbekannte Auftragsart „{typ}“.")
    job = Job(typ=typ, titel=(titel or t.name)[:200], parameter=parameter or {}, prioritaet=prioritaet,
              geplant_fuer=geplant_fuer or timezone.now(), eindeutig=eindeutig[:120],
              max_versuche=max_versuche or t.max_versuche, zeitplan=zeitplan, erneut_von=erneut_von,
              erstellt_von=benutzer if benutzer is not None and benutzer.is_authenticated else None)
    try:
        with transaction.atomic():
            job.save()
    except IntegrityError:
        vorhanden = Job.objects.filter(eindeutig=job.eindeutig, status__in=Job.AKTIV).first()
        if vorhanden is None:  # inzwischen beendet – erneut versuchen
            return einreihen(typ, parameter, titel=titel, benutzer=benutzer, prioritaet=prioritaet,
                             geplant_fuer=geplant_fuer, eindeutig=eindeutig, max_versuche=max_versuche,
                             zeitplan=zeitplan, erneut_von=erneut_von)
        return vorhanden, False
    return job, True


# ------------------------------------------------------------------ Abholen

def naechsten_holen(worker=""):
    """Holt den nächsten fälligen Job und markiert ihn als laufend (oder ``None``)."""
    jetzt = timezone.now()
    with transaction.atomic():
        job = (Job.objects.select_for_update(skip_locked=True)
               .filter(status=Job.Status.WARTEND, geplant_fuer__lte=jetzt)
               .order_by("prioritaet", "geplant_fuer", "id").first())
        if job is None:
            return None
        job.status = Job.Status.LAEUFT
        job.versuche += 1
        job.gestartet_am = jetzt
        job.beendet_am = None
        job.heartbeat_am = jetzt
        job.worker = worker[:120]
        job.fortschritt, job.fortschritt_text = 0, ""
        job.save(update_fields=["status", "versuche", "gestartet_am", "beendet_am", "heartbeat_am", "worker",
                                "fortschritt", "fortschritt_text"])
    return job


# ------------------------------------------------------------------ Ausführen

class JobKontext:
    """Wird der Auftragsfunktion übergeben."""

    def __init__(self, job):
        self.job = job
        self.parameter = job.parameter or {}
        self.benutzer = job.erstellt_von

    def fortschritt(self, prozent, text=""):
        prozent = max(0, min(int(prozent), 100))
        Job.objects.filter(pk=self.job.pk).update(fortschritt=prozent, fortschritt_text=text[:200],
                                                  heartbeat_am=timezone.now())
        self.job.fortschritt, self.job.fortschritt_text = prozent, text[:200]
        _live(self.job, "LAEUFT")
        self.abbruch_pruefen()

    def abbruch_pruefen(self):
        if Job.objects.filter(pk=self.job.pk, abbruch_angefordert=True).exists():
            raise JobAbgebrochen("Abbruch durch Benutzer angefordert.")

    def datei_speichern(self, dateiname, inhalt):
        if isinstance(inhalt, str):
            inhalt = inhalt.encode("utf-8")
        self.job.datei.save(dateiname, ContentFile(inhalt), save=False)
        self.job.dateiname = dateiname[:200]
        Job.objects.filter(pk=self.job.pk).update(datei=self.job.datei.name, dateiname=self.job.dateiname)


class _Herzschlag(threading.Thread):
    """Aktualisiert während langer Aufträge regelmäßig das Lebenszeichen (eigene DB-Verbindung)."""

    def __init__(self, job_id, worker_name, sekunden):
        super().__init__(daemon=True, name=f"herzschlag-{job_id}")
        self.job_id, self.worker_name, self.sekunden = job_id, worker_name, sekunden
        self.stopp = threading.Event()

    def run(self):
        try:
            while not self.stopp.wait(self.sekunden):
                jetzt = timezone.now()
                Job.objects.filter(pk=self.job_id, status=Job.Status.LAEUFT).update(heartbeat_am=jetzt)
                if self.worker_name:
                    Worker.objects.filter(name=self.worker_name).update(heartbeat_am=jetzt)
        except Exception:  # noqa: BLE001 – Herzschlag darf den Auftrag nie stören
            log.exception("Herzschlag für Job %s fehlgeschlagen", self.job_id)
        finally:
            connection.close()


def _live(job, status):
    """Live-Signal (WebSocket, UI-Modernisierung Punkt 2): nur Kennung und Status, keine Inhalte."""
    from apps.core import live

    live.senden("job", id=job.pk, benutzer=job.erstellt_von_id, status=status)


def _abschliessen(job, status, **felder):
    felder.setdefault("beendet_am", timezone.now())
    Job.objects.filter(pk=job.pk, status=Job.Status.LAEUFT).update(status=status, **felder)
    job.refresh_from_db()
    _live(job, job.status)
    return job


def ausfuehren(job, worker="", herzschlag_sekunden=0):
    """Führt einen (bereits abgeholten, laufenden) Job aus und setzt den Endstatus bzw. plant neu ein."""
    t = registry.holen(job.typ)
    if t is None:
        return _abschliessen(job, Job.Status.FEHLER, fehler=f"Unbekannte Auftragsart „{job.typ}“.")
    herz = _Herzschlag(job.pk, worker, herzschlag_sekunden) if herzschlag_sekunden > 0 else None
    if herz:
        herz.start()
    try:
        kontext = JobKontext(job)
        kontext.abbruch_pruefen()
        if t.sperre:
            with advisory_sperre(t.sperre) as erhalten:
                if not erhalten:
                    return _abschliessen(job, Job.Status.ERLEDIGT, fortschritt=100, ergebnis={
                        "uebersprungen": True,
                        "meldung": "Übersprungen – derselbe Ablauf läuft bereits (z. B. über den systemd-Timer)."})
                ergebnis = t.fn(kontext)
        else:
            ergebnis = t.fn(kontext)
    except JobAbgebrochen as exc:
        return _abschliessen(job, Job.Status.ABGEBROCHEN, fehler=str(exc))
    except Exception as exc:  # noqa: BLE001 – jeder Fehler wird am Job festgehalten
        if isinstance(exc, JobFehler):
            text = str(exc)
        else:
            text = f"{exc.__class__.__name__}: {exc}\n\n{traceback.format_exc()}"
            log.exception("Job #%s (%s) fehlgeschlagen", job.pk, job.typ)
        text = text[-FEHLERTEXT_MAX:]
        job.refresh_from_db(fields=["versuche", "max_versuche", "abbruch_angefordert"])
        if not isinstance(exc, JobFehler) and job.versuche < job.max_versuche and not job.abbruch_angefordert:
            return _abschliessen(job, Job.Status.WARTEND, fehler=text, beendet_am=None,
                                 geplant_fuer=timezone.now() + backoff(job.versuche))
        return _abschliessen(job, Job.Status.FEHLER, fehler=text)
    finally:
        if herz:
            herz.stopp.set()
            herz.join(timeout=5)
    return _abschliessen(job, Job.Status.ERLEDIGT, fortschritt=100, fehler="",
                         ergebnis=ergebnis if isinstance(ergebnis, dict) else {"ergebnis": ergebnis})


def sofort_ausfuehren(job, worker="sofort"):
    """Job ohne Worker im aktuellen Prozess ausführen (Tests, Kommandozeile ``erp_worker --job``)."""
    with transaction.atomic():
        gesperrt = Job.objects.select_for_update(skip_locked=True).filter(pk=job.pk, status=Job.Status.WARTEND)
        n = gesperrt.update(status=Job.Status.LAEUFT, versuche=F("versuche") + 1, gestartet_am=timezone.now(),
                            heartbeat_am=timezone.now(), worker=worker)
    if not n:
        raise JobFehler(f"Auftrag #{job.pk} wartet nicht (Status {job.get_status_display()}).")
    job.refresh_from_db()
    return ausfuehren(job, worker)


# ------------------------------------------------------------------ Verwaiste Jobs

def verwaiste_freigeben(minuten=None):
    """Laufende Jobs ohne Lebenszeichen seit ``minuten`` → neu einplanen bzw. fehlgeschlagen. Liefert Anzahl."""
    grenze = timezone.now() - timedelta(minutes=minuten or verwaist_minuten())
    anzahl = 0
    with transaction.atomic():
        for job in Job.objects.select_for_update(skip_locked=True).filter(status=Job.Status.LAEUFT,
                                                                          heartbeat_am__lt=grenze):
            text = (f"Kein Lebenszeichen vom Worker „{job.worker}“ seit {job.heartbeat_am:%d.%m.%Y %H:%M} "
                    f"– Worker vermutlich abgebrochen.")
            if job.versuche < job.max_versuche and not job.abbruch_angefordert:
                job.status, job.geplant_fuer = Job.Status.WARTEND, timezone.now() + backoff(job.versuche)
            else:
                job.status, job.beendet_am = Job.Status.FEHLER, timezone.now()
            job.fehler = text
            job.save(update_fields=["status", "geplant_fuer", "beendet_am", "fehler"])
            log.warning("Job #%s verwaist: %s", job.pk, text)
            anzahl += 1
    return anzahl


# ------------------------------------------------------------------ Zeitpläne

def zeitplaene_einreihen(jetzt=None):
    """Reiht fällige, aktive Zeitpläne ein (je Zeitplan höchstens ein wartender/laufender Job)."""
    jetzt = jetzt or timezone.now()
    jobs = []
    with transaction.atomic():
        for z in Zeitplan.objects.select_for_update(skip_locked=True).filter(aktiv=True, naechster_lauf__lte=jetzt):
            if registry.holen(z.typ) is None:
                log.warning("Zeitplan „%s“: unbekannte Auftragsart %s – übersprungen", z.name, z.typ)
                continue
            job, neu = einreihen(z.typ, z.parameter, titel=z.name, zeitplan=z, eindeutig=f"zeitplan:{z.pk}",
                                 prioritaet=50)
            intervall = timedelta(minutes=max(z.intervall_minuten, 1))
            naechster = z.naechster_lauf + intervall
            if naechster <= jetzt:  # nach längerer Pause nicht alle verpassten Läufe nachholen
                naechster = jetzt + intervall
            z.naechster_lauf, z.letzter_lauf = naechster, jetzt
            if neu:
                z.letzter_job = job
                jobs.append(job)
            z.save(update_fields=["naechster_lauf", "letzter_lauf", "letzter_job"])
    return jobs


STANDARD_ZEITPLAENE = [
    # (Name, Auftragsart, Intervall in Minuten, aktiv, Beschreibung)
    ("Belegempfang per E-Mail", "dms.mailabruf", 5, False,
     "Ersetzt den Timer erp-dms-mailabruf. Erst aktivieren, wenn der Timer abgeschaltet ist."),
    ("E-Mail-Versand wiederholen", "postfach.wiederholen", 15, False,
     "Ersetzt den Timer erp-mail-wiederholen (höchstens 3 Versuche, 10 Minuten Wartezeit)."),
    ("DMS-Eingangsordner und Texterkennung", "dms.eingang", 5, False,
     "Ersetzt den Timer erp-dms-eingang (Eingangsordner einlesen, OCR-Warteschlange abarbeiten)."),
    ("Erledigte Aufträge aufräumen", "jobs.aufraeumen", 1440, True,
     "Löscht erledigte Aufträge nach 30 Tagen, fehlgeschlagene nach 90 Tagen (inkl. Ergebnisdateien)."),
    ("Marktplätze & Shops synchronisieren", "shopapi.planer", 5, True,
     "Reiht je aktivem Verkaufskanal fällige Bestellabrufe, Bestandsabgleiche und Versandmeldungen ein "
     "(Intervalle je Kanal). Ohne aktive Kanäle ohne Wirkung."),
    ("Prognoselauf & Bestellvorschläge", "einkauf.prognoselauf", 1440, False,
     "Berechnet nachts Verbrauchsprognosen und Bestellvorschläge (Feature 12). Bei Bedarf aktivieren."),
    ("Workflow-Fristen & Eskalation", "workflows.eskalation", 15, True,
     "Eskaliert überfällige Freigabestufen bzw. erinnert die Genehmiger (Feature 10). Ohne Freigabeketten ohne "
     "Wirkung."),
    ("ArbZG-Prüfung der Stempelzeiten", "zeiterfassung.arbzg_pruefung", 1440, True,
     "Prüft täglich die Anwesenheiten der letzten Tage auf Verstöße gegen das Arbeitszeitgesetz (Feature 11)."),
    ("Löschfristen Zeitdaten", "zeiterfassung.loeschfristen", 1440, True,
     "Wendet die Aufbewahrungsfristen der aktiven Betriebsvereinbarung an (Feature 11). Ohne Vereinbarung ohne "
     "Wirkung."),
    ("Druckstatus abgleichen", "druck.status", 2, True,
     "Fragt den Status gesendeter Druckaufträge beim CUPS-Server ab (P5 Feature A1). Ohne offene Aufträge ohne "
     "Wirkung."),
    ("Instandhaltung: Wartungsfälligkeiten", "instandhaltung.faelligkeit", 1440, True,
     "Erzeugt täglich Wartungsaufträge für fällige zeit- und zählerbasierte Wartungspläne (P5 Feature E3). Ohne "
     "aktive Pläne ohne Wirkung."),
    ("Gefahrgut: Sicherheitsdatenblätter prüfen", "gefahrgut.sdb_pruefung", 1440, True,
     "Prüft täglich die Sicherheitsdatenblätter der Gefahrgutartikel auf Veralterung und benachrichtigt die "
     "Gefahrgutbeauftragten per E-Mail (P5 Feature E4). Ohne Gefahrgutartikel ohne Wirkung."),
    ("Prüfmittel: Kalibrierfälligkeiten", "pruefmittel.faelligkeit", 1440, True,
     "Sperrt täglich Prüfmittel mit überfälliger Kalibrierung und meldet bald fällige (P5 Feature E6). Ohne "
     "aktive Prüfmittel ohne Wirkung."),
    ("Verträge: Fristenüberwachung", "vertraege.fristen", 1440, True,
     "Verlängert täglich Verträge mit Verlängerungsautomatik, beendet abgelaufene bzw. gekündigte Verträge und "
     "erinnert die Verantwortlichen an anstehende Kündigungs-, Verlängerungs- und Wiedervorlagetermine "
     "(P5 Feature E9). Ohne laufende Verträge ohne Wirkung."),
    ("Benachrichtigungen abgleichen", "benachrichtigungen.abgleich", 15, True,
     "Gleicht alle 15 Minuten die Benachrichtigungszentrale aller berechtigten Benutzer mit Fehlteilen, Freigaben, "
     "Wartungen, Qualifikationen, Vertragsfristen und Schichtbuch ab (P6 Feature D3). Ohne Empfänger ohne "
     "Wirkung."),
    ("Datenqualität prüfen", "datenqualitaet.pruefung", 1440, True,
     "Führt täglich alle Prüfregeln des Datenqualitäts-Cockpits aus – Stammdaten, Einstellungen, GoBD-Trigger und "
     "Hash-Ketten – und schließt behobene Befunde automatisch (P6 Feature D4). Ändert keine Fachdaten."),
]


def standard_zeitplaene_anlegen():
    """Legt die mitgelieferten Zeitpläne an (idempotent, bestehende Einstellungen bleiben unverändert)."""
    neu = 0
    for name, typ, minuten, aktiv, text in STANDARD_ZEITPLAENE:
        _, angelegt = Zeitplan.objects.get_or_create(
            typ=typ, defaults={"name": name, "intervall_minuten": minuten, "aktiv": aktiv, "beschreibung": text})
        neu += angelegt
    return neu


# ------------------------------------------------------------------ Steuerung durch Benutzer

def abbrechen(job):
    """Wartende Jobs sofort abbrechen; laufende erhalten eine Abbruch-Anforderung. Liefert den neuen Stand."""
    jetzt = timezone.now()
    if not Job.objects.filter(pk=job.pk, status=Job.Status.WARTEND).update(
            status=Job.Status.ABGEBROCHEN, beendet_am=jetzt, abbruch_angefordert=True,
            fehler="Vor dem Start abgebrochen."):
        Job.objects.filter(pk=job.pk, status=Job.Status.LAEUFT).update(abbruch_angefordert=True)
    job.refresh_from_db()
    return job


def erneut(job, benutzer=None):
    """Legt eine Kopie eines beendeten Jobs als neuen Auftrag an (Historie bleibt erhalten)."""
    if job.aktiv:
        raise JobFehler("Der Auftrag wartet oder läuft noch.")
    neu, _ = einreihen(job.typ, job.parameter, titel=job.titel, benutzer=job.erstellt_von or benutzer,
                       prioritaet=job.prioritaet, eindeutig=job.eindeutig, zeitplan=job.zeitplan, erneut_von=job)
    return neu


# ------------------------------------------------------------------ Aufräumen

def aufraeumen(tage_erledigt=30, tage_fehler=90):
    """Löscht alte beendete Jobs samt Ergebnisdatei → Anzahl gelöschter Jobs."""
    jetzt = timezone.now()
    alt = (Job.objects.filter(status__in=[Job.Status.ERLEDIGT, Job.Status.ABGEBROCHEN],
                              beendet_am__lt=jetzt - timedelta(days=tage_erledigt))
           | Job.objects.filter(status=Job.Status.FEHLER, beendet_am__lt=jetzt - timedelta(days=tage_fehler)))
    anzahl = 0
    for job in alt.iterator():
        if job.datei:
            job.datei.delete(save=False)
        job.delete()
        anzahl += 1
    Worker.objects.filter(heartbeat_am__lt=jetzt - timedelta(days=7)).delete()
    return anzahl


def worker_status():
    """{'aktiv': n, 'letztes': datetime|None, 'ok': bool} – Worker gilt als aktiv bei Lebenszeichen < 2 Minuten."""
    grenze = timezone.now() - timedelta(seconds=int(getattr(settings, "ERP_JOBS_WORKER_TOLERANZ_SEKUNDEN", 120)))
    letzte = Worker.objects.filter(beendet=False).order_by("-heartbeat_am").values_list("heartbeat_am", flat=True)
    letztes = letzte.first()
    aktiv = Worker.objects.filter(beendet=False, heartbeat_am__gte=grenze).count()
    return {"aktiv": aktiv, "letztes": letztes, "ok": aktiv > 0}


def verbindungen_aufraeumen():
    close_old_connections()
