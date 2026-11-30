"""Tests Feature 18 – Job-Queue: Abholen ohne Doppelausführung (parallele Worker), Retry/Backoff, Eindeutigkeit,
Zeitpläne, verwaiste Jobs, Abbruch/erneut, Advisory-Locks mit Timer-Commands, Rechte (Oberfläche und API),
asynchroner Berichtsexport mit Download nur für den Ersteller, Query-Budget der Liste, Worker-Command, Gesundheit."""
import shutil
import tempfile
import threading
import time
from datetime import timedelta
from io import StringIO
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.management import call_command
from django.db import connection, connections
from django.test import TestCase, TransactionTestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from apps.core.models import Rolle
from apps.core.performance import BUDGET_QUERIES_LISTE
from apps.core.rechte import modulrechte_setzen
from apps.core.sperre import advisory_sperre, sperr_schluessel, NAMENSRAUM

from . import queue
from .models import Job, Worker, Zeitplan
from .registry import JobFehler, jobtyp

User = get_user_model()
TMP_BASIS = Path("/home/ubuntu/.tmp") if Path("/home/ubuntu").is_dir() else None

# ------------------------------------------------------------------ Test-Auftragsarten
AUSGEFUEHRT = []
_AUSGEFUEHRT_LOCK = threading.Lock()
FEHLSCHLAEGE = {"rest": 0}


@jobtyp("test.merken", "Test: merken", max_versuche=1)
def _merken(k):
    time.sleep(float(k.parameter.get("schlafen", 0)))
    with _AUSGEFUEHRT_LOCK:
        AUSGEFUEHRT.append(k.job.pk)
    return {"ok": True}


@jobtyp("test.wackelig", "Test: scheitert zunächst", max_versuche=3)
def _wackelig(k):
    if FEHLSCHLAEGE["rest"] > 0:
        FEHLSCHLAEGE["rest"] -= 1
        raise ConnectionError("Gegenstelle nicht erreichbar")
    return {"geschafft": True}


@jobtyp("test.fachfehler", "Test: fachlicher Fehler", max_versuche=3)
def _fachfehler(k):
    raise JobFehler("Parameter ungültig")


@jobtyp("test.gesperrt", "Test: mit Sperre", max_versuche=1, sperre="test_sperre", zeitplanbar=True)
def _gesperrt(k):
    return {"lief": True}


@jobtyp("test.abbrechbar", "Test: abbrechbar", max_versuche=1)
def _abbrechbar(k):
    Job.objects.filter(pk=k.job.pk).update(abbruch_angefordert=True)  # Benutzer klickt „Abbrechen“
    k.fortschritt(50, "Halbzeit")
    return {"nie": True}


def _abholen_und_ausfuehren(worker="test"):
    job = queue.naechsten_holen(worker)
    return queue.ausfuehren(job, worker) if job else None


# ------------------------------------------------------------------ Kern
class QueueTests(TestCase):
    def setUp(self):
        AUSGEFUEHRT.clear()

    def test_einreihen_abholen_ausfuehren(self):
        job, neu = queue.einreihen("test.merken", {"x": 1})
        self.assertTrue(neu)
        self.assertEqual(job.status, Job.Status.WARTEND)
        job = _abholen_und_ausfuehren("w1")
        self.assertEqual(job.status, Job.Status.ERLEDIGT)
        self.assertEqual(job.ergebnis, {"ok": True})
        self.assertEqual(job.versuche, 1)
        self.assertEqual(job.worker, "w1")
        self.assertIsNotNone(job.beendet_am)
        self.assertEqual(AUSGEFUEHRT, [job.pk])
        self.assertIsNone(queue.naechsten_holen("w1"))

    def test_unbekannte_auftragsart(self):
        with self.assertRaises(JobFehler):
            queue.einreihen("gibt.es.nicht")

    def test_reihenfolge_prioritaet_und_faelligkeit(self):
        spaet, _ = queue.einreihen("test.merken", prioritaet=100)
        frueh, _ = queue.einreihen("test.merken", prioritaet=10)
        zukunft, _ = queue.einreihen("test.merken", prioritaet=1, geplant_fuer=timezone.now() + timedelta(hours=1))
        self.assertEqual(queue.naechsten_holen().pk, frueh.pk)
        self.assertEqual(queue.naechsten_holen().pk, spaet.pk)
        self.assertIsNone(queue.naechsten_holen())  # zukünftiger Job noch nicht fällig
        self.assertEqual(Job.objects.get(pk=zukunft.pk).status, Job.Status.WARTEND)

    def test_eindeutig_verhindert_doppelte_einreihung(self):
        a, neu_a = queue.einreihen("test.merken", eindeutig="export:1")
        b, neu_b = queue.einreihen("test.merken", eindeutig="export:1")
        self.assertTrue(neu_a)
        self.assertFalse(neu_b)
        self.assertEqual(a.pk, b.pk)
        _abholen_und_ausfuehren()
        c, neu_c = queue.einreihen("test.merken", eindeutig="export:1")  # nach Ende wieder möglich
        self.assertTrue(neu_c)
        self.assertNotEqual(c.pk, a.pk)

    def test_retry_mit_backoff_und_erfolg(self):
        FEHLSCHLAEGE["rest"] = 2
        job, _ = queue.einreihen("test.wackelig")
        job = _abholen_und_ausfuehren()
        self.assertEqual(job.status, Job.Status.WARTEND)
        self.assertIn("ConnectionError", job.fehler)
        abstand = (job.geplant_fuer - timezone.now()).total_seconds()
        self.assertTrue(25 <= abstand <= 31, abstand)  # 1. Wiederholung nach 30 s
        self.assertIsNone(queue.naechsten_holen())  # noch nicht fällig
        Job.objects.filter(pk=job.pk).update(geplant_fuer=timezone.now())
        job = _abholen_und_ausfuehren()
        self.assertEqual(job.status, Job.Status.WARTEND)
        self.assertTrue(55 <= (job.geplant_fuer - timezone.now()).total_seconds() <= 61)  # 2. nach 60 s
        Job.objects.filter(pk=job.pk).update(geplant_fuer=timezone.now())
        job = _abholen_und_ausfuehren()
        self.assertEqual(job.status, Job.Status.ERLEDIGT)
        self.assertEqual(job.versuche, 3)
        self.assertEqual(job.fehler, "")

    def test_retry_endet_nach_max_versuchen(self):
        FEHLSCHLAEGE["rest"] = 10
        job, _ = queue.einreihen("test.wackelig")
        for _ in range(3):
            Job.objects.filter(pk=job.pk).update(geplant_fuer=timezone.now())
            job = _abholen_und_ausfuehren()
        self.assertEqual(job.status, Job.Status.FEHLER)
        self.assertEqual(job.versuche, 3)
        FEHLSCHLAEGE["rest"] = 0

    def test_backoff_begrenzt(self):
        self.assertEqual(queue.backoff(1), timedelta(seconds=30))
        self.assertEqual(queue.backoff(4), timedelta(seconds=240))
        self.assertEqual(queue.backoff(20), timedelta(hours=1))

    def test_fachlicher_fehler_ohne_wiederholung(self):
        queue.einreihen("test.fachfehler")
        job = _abholen_und_ausfuehren()
        self.assertEqual(job.status, Job.Status.FEHLER)
        self.assertEqual(job.versuche, 1)
        self.assertEqual(job.fehler, "Parameter ungültig")  # ohne Traceback

    def test_abbruch_wartend_und_laufend(self):
        job, _ = queue.einreihen("test.merken")
        job = queue.abbrechen(job)
        self.assertEqual(job.status, Job.Status.ABGEBROCHEN)
        self.assertIsNone(queue.naechsten_holen())
        queue.einreihen("test.abbrechbar")
        job = _abholen_und_ausfuehren()
        self.assertEqual(job.status, Job.Status.ABGEBROCHEN)
        self.assertIn("Abbruch", job.fehler)

    def test_erneut_legt_kopie_an(self):
        job, _ = queue.einreihen("test.merken", {"a": 1}, titel="Original")
        with self.assertRaises(JobFehler):
            queue.erneut(job)  # wartet noch
        _abholen_und_ausfuehren()
        job.refresh_from_db()
        neu = queue.erneut(job)
        self.assertNotEqual(neu.pk, job.pk)
        self.assertEqual((neu.titel, neu.parameter, neu.erneut_von_id), ("Original", {"a": 1}, job.pk))
        self.assertEqual(Job.objects.get(pk=job.pk).status, Job.Status.ERLEDIGT)  # Historie bleibt

    def test_verwaiste_jobs_werden_neu_eingeplant_bzw_fehlerhaft(self):
        a, _ = queue.einreihen("test.wackelig")
        b, _ = queue.einreihen("test.merken")  # max_versuche=1
        for j in (a, b):
            queue.naechsten_holen("abgestuerzt")
        alt = timezone.now() - timedelta(minutes=30)
        Job.objects.update(heartbeat_am=alt)
        frisch, _ = queue.einreihen("test.merken", prioritaet=1)
        queue.naechsten_holen("lebendig")  # frischer Herzschlag → bleibt laufend
        self.assertEqual(queue.verwaiste_freigeben(15), 2)
        a.refresh_from_db()
        b.refresh_from_db()
        frisch.refresh_from_db()
        self.assertEqual(a.status, Job.Status.WARTEND)
        self.assertIn("Lebenszeichen", a.fehler)
        self.assertEqual(b.status, Job.Status.FEHLER)
        self.assertEqual(frisch.status, Job.Status.LAEUFT)

    def test_sofort_ausfuehren_nur_wartend(self):
        job, _ = queue.einreihen("test.merken")
        job = queue.sofort_ausfuehren(job)
        self.assertEqual(job.status, Job.Status.ERLEDIGT)
        with self.assertRaises(JobFehler):
            queue.sofort_ausfuehren(job)
        self.assertEqual(AUSGEFUEHRT, [job.pk])

    def test_aufraeumen_loescht_alte_jobs(self):
        alt, _ = queue.einreihen("test.merken")
        _abholen_und_ausfuehren()
        fehler, _ = queue.einreihen("test.fachfehler")
        _abholen_und_ausfuehren()
        neu, _ = queue.einreihen("test.merken")
        Job.objects.filter(pk__in=[alt.pk, fehler.pk]).update(beendet_am=timezone.now() - timedelta(days=40))
        self.assertEqual(queue.aufraeumen(30, 90), 1)
        self.assertFalse(Job.objects.filter(pk=alt.pk).exists())
        self.assertTrue(Job.objects.filter(pk=fehler.pk).exists())  # Fehler 90 Tage
        self.assertTrue(Job.objects.filter(pk=neu.pk).exists())


class ZeitplanTests(TestCase):
    def test_faellige_zeitplaene_einmal_einreihen(self):
        jetzt = timezone.now()
        z = Zeitplan.objects.create(name="Test", typ="test.gesperrt", intervall_minuten=5, aktiv=True,
                                    naechster_lauf=jetzt - timedelta(minutes=1))
        Zeitplan.objects.create(name="Inaktiv", typ="test.gesperrt", aktiv=False, naechster_lauf=jetzt)
        jobs = queue.zeitplaene_einreihen(jetzt)
        self.assertEqual(len(jobs), 1)
        z.refresh_from_db()
        self.assertEqual(z.letzter_job, jobs[0])
        self.assertEqual(z.naechster_lauf, jetzt - timedelta(minutes=1) + timedelta(minutes=5))
        # Erneut fällig, aber der vorige Lauf wartet noch → kein zweiter Job
        Zeitplan.objects.filter(pk=z.pk).update(naechster_lauf=jetzt)
        self.assertEqual(queue.zeitplaene_einreihen(jetzt), [])
        self.assertEqual(Job.objects.filter(zeitplan=z).count(), 1)

    def test_verpasste_laeufe_werden_nicht_nachgeholt(self):
        jetzt = timezone.now()
        z = Zeitplan.objects.create(name="Lange aus", typ="test.gesperrt", intervall_minuten=5, aktiv=True,
                                    naechster_lauf=jetzt - timedelta(days=2))
        self.assertEqual(len(queue.zeitplaene_einreihen(jetzt)), 1)
        z.refresh_from_db()
        self.assertEqual(z.naechster_lauf, jetzt + timedelta(minutes=5))

    def test_standard_zeitplaene_idempotent(self):
        queue.standard_zeitplaene_anlegen()
        Zeitplan.objects.filter(typ="dms.mailabruf").update(aktiv=True, intervall_minuten=10)
        self.assertEqual(queue.standard_zeitplaene_anlegen(), 0)
        z = Zeitplan.objects.get(typ="dms.mailabruf")
        self.assertTrue(z.aktiv)  # Einstellungen des Betreibers bleiben
        self.assertEqual(z.intervall_minuten, 10)
        self.assertFalse(Zeitplan.objects.get(typ="dms.eingang").aktiv)  # Timer-Ersatz standardmäßig aus
        self.assertTrue(Zeitplan.objects.get(typ="jobs.aufraeumen").aktiv)


class SperreTests(TestCase):
    """Advisory-Locks: Timer-Commands und Worker schließen sich gegenseitig aus."""

    def _fremd_halten(self, name):
        """Hält die Sperre in einer eigenen Datenbankverbindung (wie ein zweiter Prozess)."""
        bereit, ende = threading.Event(), threading.Event()

        def halten():
            try:
                with advisory_sperre(name) as ok:
                    self.assertTrue(ok)
                    bereit.set()
                    ende.wait(10)
            finally:
                connection.close()

        t = threading.Thread(target=halten)
        t.start()
        bereit.wait(10)
        return t, ende

    def test_sperre_wiedereintrittsfaehig_in_derselben_sitzung(self):
        with advisory_sperre("test_reentrant") as a:
            with advisory_sperre("test_reentrant") as b:
                self.assertTrue(a and b)
        with connection.cursor() as cur:  # vollständig freigegeben
            cur.execute("SELECT count(*) FROM pg_locks WHERE locktype='advisory' AND objid=%s AND classid=%s",
                        [sperr_schluessel("test_reentrant") & 0xFFFFFFFF, NAMENSRAUM])
            self.assertEqual(cur.fetchone()[0], 0)

    def test_command_ueberspringt_bei_fremder_sperre(self):
        t, ende = self._fremd_halten("dms_mailabruf")
        try:
            aus = StringIO()
            call_command("dms_mailabruf", stdout=aus)
            self.assertIn("übersprungen", aus.getvalue())
            aus = StringIO()
            call_command("mail_versand_wiederholen", stdout=aus)  # andere Sperre → läuft normal
            self.assertNotIn("übersprungen", aus.getvalue())
        finally:
            ende.set()
            t.join()

    def test_job_mit_sperre_wird_uebersprungen_statt_doppelt_ausgefuehrt(self):
        queue.einreihen("test.gesperrt")
        t, ende = self._fremd_halten("test_sperre")
        try:
            job = _abholen_und_ausfuehren()
        finally:
            ende.set()
            t.join()
        self.assertEqual(job.status, Job.Status.ERLEDIGT)
        self.assertTrue(job.ergebnis["uebersprungen"])
        queue.einreihen("test.gesperrt")
        self.assertEqual(_abholen_und_ausfuehren().ergebnis, {"lief": True})  # Sperre frei → läuft

    def test_jobtyp_dms_eingang_mit_verschachtelter_sperre(self):
        """dms.eingang hält „dms_verarbeiten“ und ruft den gleichnamig gesperrten Command auf (gleiche Sitzung)."""
        with tempfile.TemporaryDirectory(dir=TMP_BASIS) as eingang, override_settings(ERP_DMS_EINGANG=Path(eingang)):
            queue.einreihen("dms.eingang")
            job = _abholen_und_ausfuehren()
        self.assertEqual(job.status, Job.Status.ERLEDIGT, job.fehler)
        self.assertNotIn("übersprungen", job.ergebnis.get("ausgabe", ""))


class ParallelWorkerTests(TransactionTestCase):
    def test_parallele_worker_fuehren_jeden_job_genau_einmal_aus(self):
        AUSGEFUEHRT.clear()
        ids = [queue.einreihen("test.merken", {"schlafen": 0.01})[0].pk for _ in range(30)]
        fehler = []

        def arbeiten(name):
            try:
                while True:
                    job = queue.naechsten_holen(name)
                    if job is None:
                        break
                    queue.ausfuehren(job, name)
            except Exception as exc:  # pragma: no cover
                fehler.append(exc)
            finally:
                connection.close()

        threads = [threading.Thread(target=arbeiten, args=(f"w{i}",)) for i in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertFalse(fehler)
        self.assertEqual(sorted(AUSGEFUEHRT), sorted(ids))  # keine Doppelausführung, nichts vergessen
        self.assertEqual(Job.objects.filter(status=Job.Status.ERLEDIGT).count(), 30)
        self.assertTrue(set(Job.objects.values_list("worker", flat=True)) <= {"w0", "w1", "w2", "w3"})

    def test_parallele_einreihung_mit_gleichem_schluessel(self):
        ergebnisse = []

        def einreihen():
            try:
                ergebnisse.append(queue.einreihen("test.merken", eindeutig="doppelklick")[0].pk)
            finally:
                connection.close()

        threads = [threading.Thread(target=einreihen) for _ in range(6)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(len(set(ergebnisse)), 1)
        self.assertEqual(Job.objects.filter(eindeutig="doppelklick").count(), 1)


class WorkerCommandTests(TestCase):
    def test_einmal_arbeitet_ab_und_meldet_herzschlag(self):
        AUSGEFUEHRT.clear()
        a, _ = queue.einreihen("test.merken")
        Zeitplan.objects.create(name="Z", typ="test.gesperrt", intervall_minuten=60, aktiv=True,
                                naechster_lauf=timezone.now())
        aus = StringIO()
        call_command("erp_worker", "--einmal", "--name", "testworker", stdout=aus)
        self.assertEqual(Job.objects.get(pk=a.pk).status, Job.Status.ERLEDIGT)
        self.assertTrue(Job.objects.filter(typ="test.gesperrt", status=Job.Status.ERLEDIGT).exists())
        w = Worker.objects.get(name="testworker")
        self.assertEqual(w.verarbeitet, 2)
        self.assertTrue(w.beendet)
        self.assertIn("beendet", aus.getvalue())

    def test_worker_status(self):
        self.assertFalse(queue.worker_status()["ok"])
        Worker.objects.create(name="lebt", heartbeat_am=timezone.now())
        Worker.objects.create(name="tot", heartbeat_am=timezone.now() - timedelta(minutes=10))
        st = queue.worker_status()
        self.assertTrue(st["ok"])
        self.assertEqual(st["aktiv"], 1)

    def test_einzelner_job_per_kommandozeile(self):
        job, _ = queue.einreihen("test.merken")
        aus = StringIO()
        call_command("erp_worker", "--job", str(job.pk), stdout=aus)
        self.assertIn("Erledigt", aus.getvalue())


# ------------------------------------------------------------------ Oberfläche, Rechte, API, Export
class _MitMedia:
    @classmethod
    def setUpClass(cls):
        if TMP_BASIS:
            TMP_BASIS.mkdir(parents=True, exist_ok=True)
        cls._media = tempfile.mkdtemp(prefix="jobs_media_", dir=TMP_BASIS)
        cls._override = override_settings(MEDIA_ROOT=cls._media)
        cls._override.enable()
        super().setUpClass()

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        cls._override.disable()
        shutil.rmtree(cls._media, ignore_errors=True)


class OberflaechenTests(_MitMedia, TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("erp_grunddaten", verbosity=0)
        cls.admin = User.objects.create_superuser("jobadmin", password="x")
        cls.rolle = Rolle.objects.create(name="J Controlling")
        modulrechte_setzen(cls.rolle, {"reporting": ["lesen"], "fibu": ["lesen"]})
        cls.anwender = User.objects.create_user("jobanwender", password="x")
        cls.anwender.groups.add(cls.rolle)
        cls.fremd = User.objects.create_user("jobfremd", password="x")
        cls.fremd.groups.add(cls.rolle)
        cls.leser_rolle = Rolle.objects.create(name="J Leser")
        modulrechte_setzen(cls.leser_rolle, {"jobs": ["lesen"]})
        cls.leser = User.objects.create_user("jobleser", password="x")
        cls.leser.groups.add(cls.leser_rolle)

    def setUp(self):
        cache.clear()

    def _export(self, user, fmt="xlsx", bericht="fibu.op_altersstruktur"):
        self.client.force_login(user)
        r = self.client.post(reverse("reporting:export_hintergrund", args=[bericht]), {"format": fmt, "query": ""})
        self.assertEqual(r.status_code, 302)
        return Job.objects.filter(erstellt_von=user).latest("pk"), r

    def test_asynchroner_export_end_to_end(self):
        job, r = self._export(self.anwender)
        self.assertEqual(r["Location"], reverse("jobs:detail", args=[job.pk]))
        self.assertEqual(job.typ, "reporting.export")
        seite = self.client.get(r["Location"])
        self.assertContains(seite, "Wartet auf einen freien Worker")
        job = queue.sofort_ausfuehren(job)
        self.assertEqual(job.status, Job.Status.ERLEDIGT, job.fehler)
        self.assertTrue(job.dateiname.endswith(".xlsx"))
        self.assertTrue(job.datei.storage.exists(job.datei.name))
        self.assertTrue(str(Path(job.datei.path)).startswith(self._media))
        seite = self.client.get(reverse("jobs:detail", args=[job.pk]))
        self.assertContains(seite, reverse("jobs:datei", args=[job.pk]))
        r = self.client.get(reverse("jobs:datei", args=[job.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertIn("attachment", r["Content-Disposition"])
        self.assertEqual(b"".join(r.streaming_content)[:2], b"PK")  # xlsx = ZIP
        # Anderer Benutzer: weder Detail noch Datei
        self.client.force_login(self.fremd)
        self.assertEqual(self.client.get(reverse("jobs:detail", args=[job.pk])).status_code, 403)
        self.assertEqual(self.client.get(reverse("jobs:datei", args=[job.pk])).status_code, 403)
        # Nur-Leser im Modul jobs: Detail ja, Datei nein (erst mit „freigeben“)
        self.client.force_login(self.leser)
        self.assertEqual(self.client.get(reverse("jobs:detail", args=[job.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse("jobs:datei", args=[job.pk])).status_code, 403)
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(reverse("jobs:datei", args=[job.pk])).status_code, 200)

    def test_doppelter_export_wird_nicht_zweimal_eingereiht(self):
        a, _ = self._export(self.anwender)
        b, _ = self._export(self.anwender)
        self.assertEqual(a.pk, b.pk)
        c, _ = self._export(self.anwender, fmt="csv")
        self.assertNotEqual(a.pk, c.pk)

    def test_rechteentzug_vor_ausfuehrung(self):
        job, _ = self._export(self.anwender)
        modulrechte_setzen(self.rolle, {"reporting": ["lesen"]})  # fibu-Recht entzogen
        cache.clear()
        job = queue.sofort_ausfuehren(job)
        self.assertEqual(job.status, Job.Status.FEHLER)
        self.assertIn("Berechtigung", job.fehler)
        self.assertFalse(job.datei)
        modulrechte_setzen(self.rolle, {"reporting": ["lesen"], "fibu": ["lesen"]})

    def test_export_ohne_berichtsrecht_verboten(self):
        self.client.force_login(self.leser)
        r = self.client.post(reverse("reporting:export_hintergrund", args=["fibu.op_altersstruktur"]),
                             {"format": "xlsx"})
        self.assertEqual(r.status_code, 403)
        self.assertFalse(Job.objects.exists())

    def test_langsamer_bericht_wird_automatisch_asynchron(self):
        from apps.reporting.jobtypen import dauer_merken

        self.client.force_login(self.anwender)
        url = reverse("reporting:bericht", args=["fibu.op_altersstruktur"])
        r = self.client.get(url, {"format": "csv"})
        self.assertEqual(r.status_code, 200)  # schnell → direkt
        dauer_merken("fibu.op_altersstruktur", 5.0)
        r = self.client.get(url, {"format": "csv"})
        self.assertEqual(r.status_code, 302)
        job = Job.objects.get(typ="reporting.export")
        self.assertEqual(r["Location"], reverse("jobs:detail", args=[job.pk]))
        self.assertEqual(job.parameter["format"], "csv")
        # Die Anzeige misst selbst neu (geglättet); bei deutlich langsamer Historie bleibt der Hinweis stehen
        dauer_merken("fibu.op_altersstruktur", 20.0)
        self.assertContains(self.client.get(url), "automatisch im Hintergrund")

    def test_navigation_und_rechte_der_listen(self):
        self.client.force_login(self.anwender)
        self.assertEqual(self.client.get(reverse("jobs:liste")).status_code, 403)
        self.assertEqual(self.client.get(reverse("jobs:zeitplaene")).status_code, 403)
        r = self.client.get(reverse("jobs:meine"))
        self.assertEqual(r.status_code, 200)
        self.assertNotContains(r, reverse("jobs:zeitplaene"))
        self.assertContains(self.client.get(reverse("core:dashboard")), reverse("jobs:meine"))
        self.client.force_login(self.leser)
        self.assertEqual(self.client.get(reverse("jobs:liste")).status_code, 200)
        self.assertEqual(self.client.get(reverse("jobs:zeitplaene")).status_code, 403)
        self.client.force_login(self.admin)
        r = self.client.get(reverse("jobs:liste"))
        self.assertContains(r, "keiner aktiv")
        self.assertContains(r, reverse("jobs:zeitplaene"))

    def test_meine_auftraege_nur_eigene(self):
        eigen, _ = queue.einreihen("test.merken", titel="Mein Export", benutzer=self.anwender)
        queue.einreihen("test.merken", titel="Fremder Export", benutzer=self.fremd)
        self.client.force_login(self.anwender)
        r = self.client.get(reverse("jobs:meine"))
        self.assertContains(r, "Mein Export")
        self.assertNotContains(r, "Fremder Export")

    def test_abbrechen_und_erneut_nur_mit_recht_und_post(self):
        job, _ = queue.einreihen("test.merken", benutzer=self.fremd)
        self.client.force_login(self.leser)  # nur lesen
        self.assertEqual(self.client.post(reverse("jobs:abbrechen", args=[job.pk])).status_code, 403)
        self.client.force_login(self.fremd)
        self.assertEqual(self.client.get(reverse("jobs:abbrechen", args=[job.pk])).status_code, 405)
        r = self.client.get(reverse("jobs:detail", args=[job.pk]))
        self.assertContains(r, "confirm(")
        self.client.post(reverse("jobs:abbrechen", args=[job.pk]))
        self.assertEqual(Job.objects.get(pk=job.pk).status, Job.Status.ABGEBROCHEN)
        r = self.client.post(reverse("jobs:erneut", args=[job.pk]))
        neu = Job.objects.latest("pk")
        self.assertRedirects(r, reverse("jobs:detail", args=[neu.pk]))
        self.assertEqual(neu.erneut_von_id, job.pk)

    def test_zeitplan_pflegen_mit_feldfehlern(self):
        self.client.force_login(self.admin)
        url = reverse("jobs:zeitplaene")
        r = self.client.post(url, {"name": "Test", "typ": "test.gesperrt", "intervall_minuten": "0",
                                   "naechster_lauf": "2026-12-01T08:00", "parameter": "{}"})
        self.assertContains(r, "mindestens 1 Minute")
        r = self.client.post(url, {"name": "Test", "typ": "test.merken", "intervall_minuten": "5",
                                   "naechster_lauf": "2026-12-01T08:00", "parameter": "{}"})
        self.assertEqual(r.status_code, 200)  # nicht zeitplanbar → Auswahlfehler
        self.assertFalse(Zeitplan.objects.filter(name="Test").exists())
        r = self.client.post(url, {"name": "Test", "typ": "test.gesperrt", "intervall_minuten": "5", "aktiv": "on",
                                   "naechster_lauf": "2026-12-01T08:00", "parameter": ""})
        self.assertRedirects(r, url)
        z = Zeitplan.objects.get(name="Test")
        self.assertTrue(z.aktiv)
        r = self.client.post(reverse("jobs:zeitplan_jetzt", args=[z.pk]))
        job = Job.objects.get(zeitplan=z)
        self.assertRedirects(r, reverse("jobs:detail", args=[job.pk]))

    def test_api_eigene_jobs_bzw_alle_mit_recht(self):
        eigen, _ = queue.einreihen("test.merken", benutzer=self.anwender)
        fremd, _ = queue.einreihen("test.merken", benutzer=self.fremd)
        api = APIClient()
        self.assertIn(api.get("/api/v1/jobs/").status_code, (401, 403))
        api.force_authenticate(self.anwender)
        r = api.get("/api/v1/jobs/")
        self.assertEqual(r.status_code, 200)
        self.assertEqual([j["id"] for j in r.data["results"]], [eigen.pk])
        self.assertEqual(api.get(f"/api/v1/jobs/{fremd.pk}/").status_code, 404)
        detail = api.get(f"/api/v1/jobs/{eigen.pk}/").data
        self.assertEqual((detail["status"], detail["aktiv"], detail["datei_url"]), ("WARTEND", True, None))
        self.assertEqual(api.post("/api/v1/jobs/", {}).status_code, 405)
        api.force_authenticate(self.leser)
        self.assertEqual(api.get("/api/v1/jobs/").data["count"], 2)
        self.assertEqual(api.get("/api/v1/jobs/", {"status": "FEHLER"}).data["count"], 0)

    def test_dashboard_widget(self):
        from apps.core.widgets import WidgetKontext, holen

        queue.einreihen("test.fachfehler")
        _abholen_und_ausfuehren()
        w = holen("jobs_fehler")
        self.assertFalse(w.erlaubt(self.anwender))
        self.assertTrue(w.erlaubt(self.leser))
        daten = w.daten(WidgetKontext(request=None, user=self.admin))
        self.assertEqual(daten["kacheln"][0]["text"], "1")
        self.assertEqual(daten["kacheln"][2]["text"], "keiner aktiv")

    def test_gesundheit_meldet_worker_ohne_status_zu_aendern(self):
        r = self.client.get("/gesundheit/")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["worker"], "nicht eingerichtet")
        Worker.objects.create(name="alt", heartbeat_am=timezone.now() - timedelta(hours=1))
        self.assertEqual(self.client.get("/gesundheit/").json()["worker"], "kein Worker aktiv")
        Worker.objects.create(name="neu", heartbeat_am=timezone.now())
        self.assertEqual(self.client.get("/gesundheit/").json()["worker"], "ok")


class QueryBudgetTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("erp_grunddaten", verbosity=0)
        cls.admin = User.objects.create_superuser("jobbudget", password="x")

    def _queries(self, name):
        self.client.force_login(self.admin)
        self.client.get(reverse(name))  # Caches füllen
        with CaptureQueriesContext(connections["default"]) as ctx:
            r = self.client.get(reverse(name))
        self.assertEqual(r.status_code, 200)
        return len(ctx)

    def test_liste_konstant_und_im_budget(self):
        for i in range(10):
            queue.einreihen("test.merken", titel=f"Job {i}", benutzer=self.admin)
        wenig = {n: self._queries(n) for n in ("jobs:liste", "jobs:meine")}
        for i in range(50):
            queue.einreihen("test.merken", titel=f"Job x{i}", benutzer=self.admin)
        viel = {n: self._queries(n) for n in ("jobs:liste", "jobs:meine")}
        self.assertEqual(wenig, viel)
        for n, anzahl in viel.items():
            self.assertLessEqual(anzahl, BUDGET_QUERIES_LISTE, n)
