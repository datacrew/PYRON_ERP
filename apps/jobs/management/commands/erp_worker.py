"""Job-Worker: arbeitet die Hintergrundaufträge ab (Dauerprozess für systemd bzw. Docker).

    python manage.py erp_worker                  # Dauerbetrieb, beendet sich sauber bei SIGTERM/SIGINT
    python manage.py erp_worker --einmal         # alle fälligen Aufträge abarbeiten, dann beenden (Cron/Test)
    python manage.py erp_worker --job 123        # genau diesen wartenden Auftrag sofort ausführen

Mehrere Worker (auch auf mehreren Servern) dürfen parallel laufen – die Datenbank verteilt die Aufträge.
Bei SIGTERM wird der laufende Auftrag noch zu Ende geführt, danach beendet sich der Worker.
"""
import os
import signal
import socket
import time

from django.core.management.base import BaseCommand, CommandError
from django.db import close_old_connections, connection
from django.utils import timezone

from apps.jobs import queue
from apps.jobs.models import Job, Worker
from apps.jobs.registry import JobFehler

WARTUNG_SEKUNDEN = 60  # Zeitpläne und verwaiste Aufträge so oft prüfen


class Command(BaseCommand):
    help = "Arbeitet Hintergrundaufträge ab (Job-Queue auf PostgreSQL-Basis, ohne Redis/Celery)."

    def add_arguments(self, parser):
        parser.add_argument("--name", help="Name des Workers (Standard: Rechner:PID)")
        parser.add_argument("--intervall", type=float, default=5.0,
                            help="Sekunden Pause, wenn kein Auftrag wartet (Standard 5)")
        parser.add_argument("--einmal", action="store_true",
                            help="Fällige Zeitpläne und Aufträge abarbeiten und dann beenden")
        parser.add_argument("--max-auftraege", type=int, default=0,
                            help="Nach N Aufträgen beenden (0 = unbegrenzt; systemd startet neu)")
        parser.add_argument("--herzschlag", type=int, default=30,
                            help="Sekunden zwischen zwei Lebenszeichen während eines Auftrags (0 = aus)")
        parser.add_argument("--job", type=int, help="Nur diesen wartenden Auftrag sofort ausführen")

    def handle(self, *args, **o):
        if o["job"]:
            return self._einzeln(o["job"])
        self.stopp = False
        signal.signal(signal.SIGTERM, self._signal)
        signal.signal(signal.SIGINT, self._signal)
        rechner = socket.gethostname()
        name = (o["name"] or f"{rechner}:{os.getpid()}")[:120]
        Worker.objects.update_or_create(name=name, defaults={
            "rechner": rechner[:120], "pid": os.getpid(), "gestartet_am": timezone.now(),
            "heartbeat_am": timezone.now(), "aktueller_job": None, "verarbeitet": 0, "beendet": False})
        self.stdout.write(f"Worker „{name}“ gestartet.")
        verarbeitet, letzte_wartung = 0, 0.0
        try:
            while not self.stopp:
                if not connection.in_atomic_block:  # in Tests (TestCase) läuft alles in einer Transaktion
                    close_old_connections()
                Worker.objects.filter(name=name).update(heartbeat_am=timezone.now(), aktueller_job=None)
                if time.monotonic() - letzte_wartung >= WARTUNG_SEKUNDEN or o["einmal"]:
                    letzte_wartung = time.monotonic()
                    n = queue.verwaiste_freigeben()
                    if n:
                        self.stdout.write(self.style.WARNING(f"{n} verwaiste(r) Auftrag/Aufträge neu eingeplant."))
                    for j in queue.zeitplaene_einreihen():
                        self.stdout.write(f"Zeitplan eingereiht: {j}")
                job = queue.naechsten_holen(name)
                if job is None:
                    if o["einmal"]:
                        break
                    self._schlafen(o["intervall"])
                    continue
                Worker.objects.filter(name=name).update(aktueller_job=job)
                self.stdout.write(f"Starte {job} (Versuch {job.versuche}/{job.max_versuche}) …")
                job = queue.ausfuehren(job, name, herzschlag_sekunden=o["herzschlag"])
                verarbeitet += 1
                Worker.objects.filter(name=name).update(verarbeitet=verarbeitet, aktueller_job=None,
                                                        heartbeat_am=timezone.now())
                stil = self.style.SUCCESS if job.status == Job.Status.ERLEDIGT else self.style.WARNING
                self.stdout.write(stil(f"  {job}: {job.get_status_display()}"))
                if o["max_auftraege"] and verarbeitet >= o["max_auftraege"]:
                    break
        finally:
            Worker.objects.filter(name=name).update(beendet=True, aktueller_job=None, heartbeat_am=timezone.now())
            self.stdout.write(f"Worker „{name}“ beendet ({verarbeitet} Auftrag/Aufträge).")

    def _signal(self, signum, frame):
        self.stopp = True
        self.stdout.write("Beenden angefordert – laufender Auftrag wird noch abgeschlossen.")

    def _schlafen(self, sekunden):
        ende = time.monotonic() + sekunden
        while not self.stopp and time.monotonic() < ende:
            time.sleep(min(0.5, sekunden))

    def _einzeln(self, pk):
        job = Job.objects.filter(pk=pk).first()
        if job is None:
            raise CommandError(f"Auftrag #{pk} gibt es nicht.")
        try:
            job = queue.sofort_ausfuehren(job, worker=f"{socket.gethostname()}:{os.getpid()}")
        except JobFehler as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(f"{job}: {job.get_status_display()}")
        if job.fehler:
            self.stdout.write(job.fehler)
