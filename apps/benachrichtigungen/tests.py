"""Tests Benachrichtigungszentrale (P6 D3): Abgleich (neu, aktualisiert, automatisch erledigt, wieder geöffnet),
Rechtefilter je Quelle, Zuständigkeit, persönlicher Status (gelesen, ausblenden, einblenden), Einstellungen
(abbestellen, nur zugewiesene), Fehlerisolation, echte Quellen (Wartung, alle Quellen mit Demodaten), Datenbank-
Trigger, E-Mail-Zusammenfassung, Job/Zeitplan, Oberfläche, Glocke, Widget, Abfragebudget und Registrierung."""
from datetime import timedelta
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import connection, transaction
from django.db.utils import DatabaseError
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from apps.core.models import Modul
from apps.core.performance import BUDGET_QUERIES_LISTE
from apps.core.permissions import hat_recht
from apps.core.profile import PROFIL_DASHBOARDS, PROFILE
from apps.jobs import queue
from apps.jobs.models import Job, Zeitplan
from apps.stammdaten.models import Arbeitsplatz

from . import quellen as Q
from . import services as S
from .models import Benachrichtigung, BNFehler, Einstellung, Protokoll

User = get_user_model()
E = Benachrichtigung.Erledigung


class FakeQuellen:
    """Ersetzt die Quellen-Registry durch steuerbare Testquellen."""

    def __init__(self):
        self.daten = {}
        self.fehler = set()

    def registrieren(self, code, modul="", recht="lesen", kategorie="wartung"):
        def ermitteln(lauf, benutzer, code=code):
            if code in self.fehler:
                raise RuntimeError("Quelle defekt")
            werte = self.daten.get(code, [])
            return [h(benutzer) if callable(h) else h for h in werte]

        return Q.Quelle(code=code, titel=f"Test {code}", kategorie=kategorie, ermitteln=ermitteln, modul=modul,
                        recht=recht)


class Basis(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("erp_demodaten", verbosity=0)
        cls.admin = User.objects.get(username="admin")
        cls.meister = User.objects.get(username="meister")        # Fertigungsleitung
        cls.produktion = User.objects.get(username="produktion")
        cls.leitung = User.objects.get(username="leitung")
        cls.gast = User.objects.get(username="gast")              # Nur Lesen
        cls.betriebsrat = User.objects.get(username="betriebsrat")
        cls.terminal = User.objects.get(username="terminal")
        cls.heute = timezone.localdate()

    def setUp(self):
        self.fake = FakeQuellen()
        self.registry = {
            "test_a": self.fake.registrieren("test_a", modul="instandhaltung"),
            "test_q": self.fake.registrieren("test_q", modul="qualifikationen", kategorie="qualifikationen"),
            "test_p": self.fake.registrieren("test_p"),
        }
        patcher = mock.patch.dict(Q.QUELLEN, self.registry, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def hinweis(self, n, stufe="warning", zustaendig=None, **kw):
        return Q.Hinweis(schluessel=f"t:{n}", titel=f"Vorgang {n}", text="Text", url="/instandhaltung/",
                         stufe=stufe, zustaendig_id=zustaendig.pk if zustaendig else None,
                         zustaendig_text=Q.name(zustaendig) or "nicht zugewiesen", **kw)

    def offen(self, u):
        return {b.schluessel: b for b in S.offene(u)}


class AbgleichTests(Basis):
    def test_neu_aktualisiert_erledigt_und_wieder_geoeffnet(self):
        self.fake.daten["test_a"] = [self.hinweis(1), self.hinweis(2, zustaendig=self.meister)]
        erg = S.abgleichen(self.meister)
        self.assertEqual((erg.neu, erg.erledigt), (2, 0))
        o = self.offen(self.meister)
        self.assertFalse(o["t:1"].mir_zugewiesen)
        self.assertTrue(o["t:2"].mir_zugewiesen)
        self.assertEqual(o["t:2"].zustaendig_text, "Martin Meister")
        self.assertEqual(S.anzahl_ungelesen(self.meister), 2)
        # Stufe ändert sich → aktualisiert, Vorgang 1 erledigt → automatisch geschlossen
        self.fake.daten["test_a"] = [self.hinweis(2, stufe="danger", zustaendig=self.meister)]
        erg = S.abgleichen(self.meister)
        self.assertEqual((erg.neu, erg.aktualisiert, erg.erledigt), (0, 1, 1))
        b1 = Benachrichtigung.objects.get(empfaenger=self.meister, schluessel="t:1")
        self.assertEqual(b1.erledigung, E.AUTOMATISCH)
        self.assertIsNotNone(b1.erledigt_am)
        self.assertEqual(S.anzahl_ungelesen(self.meister), 1)
        # Vorgang taucht wieder auf → wieder geöffnet (gleiche Benachrichtigung, erste Meldung bleibt)
        erstmals = b1.erstmals_am
        self.fake.daten["test_a"].append(self.hinweis(1))
        S.abgleichen(self.meister)
        b1.refresh_from_db()
        self.assertIsNone(b1.erledigt_am)
        self.assertEqual((b1.erledigung, b1.erstmals_am), ("", erstmals))
        self.assertEqual(Benachrichtigung.objects.filter(empfaenger=self.meister).count(), 2)
        # Protokoll nur bei Änderungen
        anzahl = Protokoll.objects.count()
        S.abgleichen(self.meister)
        self.assertEqual(Protokoll.objects.count(), anzahl)

    def test_rechtefilter_je_quelle(self):
        self.fake.daten = {"test_a": [self.hinweis(1)], "test_q": [self.hinweis(2)], "test_p": [self.hinweis(3)]}
        # Produktion: Instandhaltung ja, Qualifikationen nein (personenbezogen)
        self.assertTrue(hat_recht(self.produktion, "instandhaltung", "lesen"))
        self.assertFalse(hat_recht(self.produktion, "qualifikationen", "lesen"))
        S.abgleichen(self.produktion)
        self.assertEqual(set(self.offen(self.produktion)), {"t:1", "t:3"})
        # Fertigungsleitung hat Qualifikationen
        S.abgleichen(self.meister)
        self.assertEqual(set(self.offen(self.meister)), {"t:1", "t:2", "t:3"})
        # ohne Recht auf die Zentrale (Betriebsrat, Terminal) wird nichts angelegt
        for u in (self.betriebsrat, self.terminal):
            self.assertFalse(S.darf_lesen(u))
            S.abgleichen(u)
            self.assertFalse(Benachrichtigung.objects.filter(empfaenger=u).exists())
        self.assertNotIn(self.betriebsrat, S.empfaenger())
        self.assertIn(self.gast, S.empfaenger())

    def test_abbestellt_und_nur_zugewiesen(self):
        self.fake.daten = {"test_a": [self.hinweis(1), self.hinweis(2, zustaendig=self.meister)],
                           "test_p": [self.hinweis(3, persoenlich=True)]}
        S.abgleichen(self.meister)
        S.einstellung_speichern(self.meister, ["test_p", "unbekannt"], nur_zugewiesen=True, mail=False)
        self.assertEqual(Einstellung.objects.get(benutzer=self.meister).quellen_aus, ["test_p"])
        S.abgleichen(self.meister)
        self.assertEqual(set(self.offen(self.meister)), {"t:2"})
        self.assertEqual(Benachrichtigung.objects.get(empfaenger=self.meister, schluessel="t:3").erledigung,
                         E.KEIN_RECHT)
        self.assertEqual(Benachrichtigung.objects.get(empfaenger=self.meister, schluessel="t:1").erledigung,
                         E.AUTOMATISCH)
        self.assertTrue(Protokoll.objects.filter(aktion=Protokoll.Aktion.EINSTELLUNG, empfaenger=self.meister).exists())

    def test_fehlerisolation_und_abgeschnittene_liste(self):
        self.fake.daten = {"test_a": [self.hinweis(1)], "test_p": [self.hinweis(2)]}
        S.abgleichen(self.meister)
        self.fake.fehler.add("test_a")
        self.fake.daten["test_p"] = []
        erg = S.abgleichen(self.meister)
        self.assertEqual(erg.fehler, ["Test test_a"])
        self.assertIn("Fehler in Quelle", erg.meldung)
        self.assertEqual(set(self.offen(self.meister)), {"t:1"})       # defekte Quelle: nichts falsch „erledigt"
        self.fake.fehler.clear()
        with mock.patch.object(S, "MAX_JE_QUELLE", 2):
            self.fake.daten["test_a"] = [self.hinweis(n, stufe="info") for n in range(3, 6)]
            S.abgleichen(self.meister)
        o = self.offen(self.meister)
        self.assertIn("t:1", o)                                         # abgeschnitten → kein Auto-Erledigen
        self.assertEqual(len([s for s in o if s != "t:1"]), 2)

    def test_gelesen_ausblenden_einblenden(self):
        self.fake.daten["test_a"] = [self.hinweis(1), self.hinweis(2)]
        S.abgleichen(self.meister)
        o = self.offen(self.meister)
        self.assertEqual(S.gelesen(self.meister, [o["t:1"].pk]), 1)
        self.assertEqual(S.anzahl_ungelesen(self.meister), 1)
        self.assertTrue(S.ausblenden(self.meister, o["t:2"]))
        self.assertFalse(S.ausblenden(self.produktion, o["t:1"]))      # fremde Benachrichtigung
        S.abgleichen(self.meister)                                      # bleibt ausgeblendet
        self.assertEqual(set(self.offen(self.meister)), {"t:1"})
        b2 = Benachrichtigung.objects.get(pk=o["t:2"].pk)
        self.assertEqual(b2.erledigung, E.MANUELL)
        # dringender geworden → erscheint wieder, ungelesen
        self.fake.daten["test_a"] = [self.hinweis(1), self.hinweis(2, stufe="danger")]
        S.abgleichen(self.meister)
        b2.refresh_from_db()
        self.assertIsNone(b2.erledigt_am)
        self.assertIsNone(b2.gelesen_am)
        S.ausblenden(self.meister, b2)
        b2.refresh_from_db()
        self.assertTrue(S.wieder_einblenden(self.meister, b2))
        b2.refresh_from_db()
        self.assertIsNone(b2.erledigt_am)
        self.assertEqual(S.gelesen(self.meister), 0)                  # ausgeblendet gilt als gelesen
        self.assertEqual(S.anzahl_ungelesen(self.meister), 0)

    def test_alle_abgleichen_ein_protokolleintrag(self):
        self.fake.daten["test_p"] = [self.hinweis(1)]
        vorher = Protokoll.objects.count()
        erg = S.alle_abgleichen(benutzer_liste=[self.meister, self.produktion])
        self.assertEqual((erg.neu, erg.benutzer), (2, 2))
        self.assertEqual(Protokoll.objects.count(), vorher + 1)
        self.assertIsNone(Protokoll.objects.first().empfaenger)

    def test_bei_bedarf_nur_nach_intervall(self):
        self.fake.daten["test_p"] = [self.hinweis(1)]
        self.assertIsNotNone(S.bei_bedarf_abgleichen(self.meister))
        self.assertIsNone(S.bei_bedarf_abgleichen(self.meister))
        with self.settings(ERP_BENACHRICHTIGUNG_AKTUALISIEREN_MINUTEN=0):
            self.assertIsNone(S.bei_bedarf_abgleichen(self.produktion))

    def test_ereignis_und_mail_nach_commit(self):
        self.fake.daten["test_a"] = [self.hinweis(1, stufe="danger", zustaendig=self.meister), self.hinweis(2)]
        S.einstellung_speichern(self.meister, [], nur_zugewiesen=False, mail=True)
        with mock.patch("apps.benachrichtigungen.services.veroeffentlichen") as ereignis, \
                mock.patch("apps.benachrichtigungen.services.mail_aktiv", return_value=True), \
                mock.patch("apps.benachrichtigungen.services._mail_senden") as mail, \
                self.captureOnCommitCallbacks(execute=True):
            S.abgleichen(self.meister)
        self.assertEqual(ereignis.call_args.args[0], "benachrichtigungen.neu")
        self.assertEqual(ereignis.call_args.kwargs["anzahl"], 2)
        self.assertEqual(mail.call_count, 1)
        benutzer_id, eintraege = mail.call_args.args
        self.assertEqual((benutzer_id, [e[0] for e in eintraege]), (self.meister.pk, ["Vorgang 1"]))  # nur dringend+mir

    def test_mail_senden_ueber_postfach(self):
        provider = mock.MagicMock()
        postfach = mock.MagicMock(absender_adresse="erp@musterwerk.example")
        with mock.patch("apps.postfach.models.Postfach.standard_versand", return_value=postfach), \
                mock.patch("apps.postfach.provider.provider_fuer", return_value=provider):
            self.assertTrue(S._mail_senden(self.meister.pk, [("Titel", "Text", "/x/")]))
        mail = provider.senden.call_args.args[0]
        self.assertEqual(mail.an, [self.meister.email])
        self.assertIn("Titel", mail.text)
        self.assertTrue(Protokoll.objects.filter(aktion=Protokoll.Aktion.MAIL, empfaenger=self.meister).exists())
        self.assertFalse(S.mail_aktiv())                               # ohne Versandpostfach keine Mails
        with self.settings(ERP_BENACHRICHTIGUNG_MAIL=False):
            self.assertFalse(S.mail_aktiv())


class TriggerTests(Basis):
    def test_protokoll_unveraenderlich(self):
        p = Protokoll.objects.create(aktion=Protokoll.Aktion.ABGLEICH, text="x")
        with self.assertRaises(BNFehler):
            p.save()
        with self.assertRaises(BNFehler):
            p.delete()
        for aktion in (lambda: Protokoll.objects.filter(pk=p.pk).update(text="y"),
                       lambda: Protokoll.objects.filter(pk=p.pk).delete()):
            with self.assertRaises(DatabaseError), transaction.atomic():
                aktion()

    def test_schluessel_und_empfaenger_fest(self):
        self.fake.daten["test_p"] = [self.hinweis(1)]
        S.abgleichen(self.meister)
        b = Benachrichtigung.objects.get(empfaenger=self.meister)
        for felder in ({"schluessel": "anders"}, {"empfaenger": self.produktion},
                       {"erstmals_am": timezone.now() - timedelta(days=3)}):
            with self.assertRaises(DatabaseError), transaction.atomic():
                Benachrichtigung.objects.filter(pk=b.pk).update(**felder)
        Benachrichtigung.objects.filter(pk=b.pk).update(gelesen_am=timezone.now())   # Status bleibt änderbar
        with connection.cursor() as c:
            c.execute("SELECT count(*) FROM pg_trigger WHERE tgname IN ('bn_protokoll_unveraenderlich', "
                      "'bn_benachrichtigung_schutz')")
            self.assertEqual(c.fetchone()[0], 2)


class EchteQuellenTests(TestCase):
    """Echte Quellen mit Demodaten (ohne Testregistry)."""

    @classmethod
    def setUpTestData(cls):
        call_command("erp_demodaten", verbosity=0)
        cls.admin = User.objects.get(username="admin")
        cls.meister = User.objects.get(username="meister")
        cls.gast = User.objects.get(username="gast")
        cls.vertrieb = User.objects.get(username="vertrieb")
        cls.heute = timezone.localdate()

    def test_alle_quellen_laufen_fehlerfrei(self):
        self.assertGreaterEqual(len(Q.QUELLEN), 12)
        for u in (self.admin, self.meister, self.gast, self.vertrieb):
            with self.subTest(benutzer=u.username):
                erg = S.abgleichen(u)
                self.assertEqual(erg.fehler, [])

    def test_wartungsauftrag_zustaendigkeit_und_erledigung(self):
        from apps.instandhaltung import services as IH

        ap = Arbeitsplatz.objects.create(code="BN-AP1", bezeichnung="Presse BN")
        wa = IH.auftrag_anlegen(titel="Ölwechsel", arbeitsplatz=ap, faellig_am=self.heute - timedelta(days=1),
                                zustaendig=self.meister)
        S.abgleichen(self.meister)
        S.abgleichen(self.gast)
        b = Benachrichtigung.objects.get(empfaenger=self.meister, schluessel=f"wartung:{wa.pk}")
        self.assertEqual((b.stufe, b.mir_zugewiesen, b.kategorie), ("danger", True, "wartung"))
        self.assertEqual(b.zustaendig_text, "Martin Meister")
        self.assertIn(wa.nummer, b.titel)
        self.assertEqual(b.url, reverse("instandhaltung:auftrag_detail", args=[wa.pk]))
        self.assertFalse(Benachrichtigung.objects.get(empfaenger=self.gast, schluessel=f"wartung:{wa.pk}").mir_zugewiesen)
        self.assertFalse(Benachrichtigung.objects.filter(empfaenger=self.vertrieb, schluessel=f"wartung:{wa.pk}").exists())
        IH.stornieren(wa, "nicht nötig")
        S.abgleichen(self.meister)
        b.refresh_from_db()
        self.assertEqual(b.erledigung, E.AUTOMATISCH)

    def test_qualifikationsquelle_nur_mit_recht(self):
        self.assertTrue(Q.QUELLEN["qualifikationen"].erlaubt(self.meister))
        self.assertFalse(Q.QUELLEN["qualifikationen"].erlaubt(self.vertrieb))
        self.assertTrue(Q.QUELLEN["qualifikationen_eigen"].erlaubt(self.vertrieb))   # nur eigene Nachweise
        self.assertTrue(Q.QUELLEN["freigaben"].erlaubt(self.vertrieb))               # nur eigene Freigaben


class JobTests(Basis):
    def test_job_ueber_zeitplan_und_rechtepruefung(self):
        self.fake.daten["test_p"] = [self.hinweis(1)]
        queue.standard_zeitplaene_anlegen()
        zp = Zeitplan.objects.get(typ="benachrichtigungen.abgleich")
        self.assertTrue(zp.aktiv)
        self.assertEqual(zp.intervall_minuten, 15)
        job, _ = queue.einreihen("benachrichtigungen.abgleich", benutzer=None)
        queue.sofort_ausfuehren(job)
        job.refresh_from_db()
        self.assertNotEqual(job.status, Job.Status.ERLEDIGT)                     # ohne Benutzer nur per Zeitplan
        job, _ = queue.einreihen("benachrichtigungen.abgleich", benutzer=self.betriebsrat)
        queue.sofort_ausfuehren(job)
        job.refresh_from_db()
        self.assertNotEqual(job.status, Job.Status.ERLEDIGT)                     # kein Recht
        job, _ = queue.einreihen("benachrichtigungen.abgleich", benutzer=self.meister)
        queue.sofort_ausfuehren(job)
        job.refresh_from_db()
        self.assertEqual((job.status, job.ergebnis["benutzer"]), (Job.Status.ERLEDIGT, 1))   # nur sich selbst
        job, _ = queue.einreihen("benachrichtigungen.abgleich", zeitplan=zp)
        queue.sofort_ausfuehren(job)
        job.refresh_from_db()
        self.assertEqual(job.status, Job.Status.ERLEDIGT, job.fehler)
        self.assertGreater(job.ergebnis["benutzer"], 5)
        self.assertTrue(Benachrichtigung.objects.filter(empfaenger=self.gast, schluessel="t:1").exists())


class OberflaecheTests(Basis):
    def test_liste_filter_und_aktionen(self):
        self.fake.daten["test_a"] = [self.hinweis(1, stufe="danger", zustaendig=self.meister), self.hinweis(2)]
        self.client.force_login(self.meister)
        url = reverse("benachrichtigungen:index")
        r = self.client.get(url)
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Vorgang 1")
        self.assertContains(r, "Ihnen zugewiesen")
        self.assertEqual(r.context["k"]["offen"], 2)
        self.assertEqual(r.context["k"]["dringend"], 1)
        self.assertEqual(r.context["page_obj"].object_list[0].schluessel, "t:1")        # dringend zuerst
        self.assertEqual(len(self.client.get(url, {"zugewiesen": "1"}).context["page_obj"].object_list), 1)
        self.assertEqual(len(self.client.get(url, {"kategorie": "fristen"}).context["page_obj"].object_list), 0)
        self.assertEqual(self.client.get(reverse("benachrichtigungen:anzahl")).json(), {"ungelesen": 2})
        b1 = Benachrichtigung.objects.get(empfaenger=self.meister, schluessel="t:1")
        r = self.client.get(reverse("benachrichtigungen:oeffnen", args=[b1.pk]))
        self.assertRedirects(r, "/instandhaltung/", fetch_redirect_response=False)
        b1.refresh_from_db()
        self.assertIsNotNone(b1.gelesen_am)
        b2 = Benachrichtigung.objects.get(empfaenger=self.meister, schluessel="t:2")
        self.client.post(reverse("benachrichtigungen:ausblenden", args=[b2.pk]))
        r = self.client.get(url, {"status": "erledigt"})
        self.assertContains(r, "Vom Empfänger ausgeblendet")
        self.client.post(reverse("benachrichtigungen:einblenden", args=[b2.pk]))
        self.client.post(reverse("benachrichtigungen:gelesen"))
        self.assertEqual(S.anzahl_ungelesen(self.meister), 0)
        r = self.client.post(reverse("benachrichtigungen:abgleichen"), {"weiter": "https://boese.example/"})
        self.assertRedirects(r, url, fetch_redirect_response=False)                      # keine offene Weiterleitung

    def test_fremde_benachrichtigung_nicht_erreichbar(self):
        self.fake.daten["test_p"] = [self.hinweis(1)]
        S.abgleichen(self.produktion)
        b = Benachrichtigung.objects.get(empfaenger=self.produktion)
        self.client.force_login(self.meister)
        self.assertEqual(self.client.get(reverse("benachrichtigungen:oeffnen", args=[b.pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse("benachrichtigungen:ausblenden", args=[b.pk])).status_code, 404)

    def test_rechte(self):
        self.client.force_login(self.betriebsrat)
        self.assertEqual(self.client.get(reverse("benachrichtigungen:index")).status_code, 403)
        self.assertNotContains(self.client.get(reverse("core:dashboard")), "bn-glocke")
        self.client.force_login(self.gast)                                       # Nur Lesen: lesen, nicht ändern
        self.assertEqual(self.client.get(reverse("benachrichtigungen:index")).status_code, 200)
        self.assertEqual(self.client.post(reverse("benachrichtigungen:gelesen")).status_code, 403)
        self.assertEqual(self.client.post(reverse("benachrichtigungen:einstellungen"), {}).status_code, 403)
        self.client.force_login(self.meister)
        self.assertContains(self.client.get(reverse("core:dashboard")), "bn-glocke")
        self.assertEqual(self.client.post(reverse("benachrichtigungen:abgleich_alle")).status_code, 403)
        self.client.force_login(self.leitung)
        r = self.client.post(reverse("benachrichtigungen:abgleich_alle"))
        job = Job.objects.get(typ="benachrichtigungen.abgleich")
        self.assertRedirects(r, reverse("jobs:detail", args=[job.pk]), fetch_redirect_response=False)
        self.assertEqual(self.client.get(reverse("benachrichtigungen:protokoll"), {"alle": "1"}).status_code, 200)

    def test_einstellungen_speichern(self):
        self.client.force_login(self.produktion)
        r = self.client.get(reverse("benachrichtigungen:einstellungen"))
        codes = [q.code for q, _ in r.context["zeilen"]]
        self.assertEqual(sorted(codes), ["test_a", "test_p"])                   # test_q ohne Recht nicht angeboten
        self.client.post(reverse("benachrichtigungen:einstellungen"), {"quellen": ["test_a"], "mail": "on"})
        e = Einstellung.objects.get(benutzer=self.produktion)
        self.assertEqual((e.quellen_aus, e.nur_zugewiesen, e.mail), (["test_p"], False, True))

    def test_protokoll_ohne_fremde_personen(self):
        self.fake.daten["test_p"] = [self.hinweis(1)]
        S.abgleichen(self.produktion)
        S.alle_abgleichen(benutzer_liste=[self.produktion, self.gast])
        self.client.force_login(self.leitung)
        eintraege = list(self.client.get(reverse("benachrichtigungen:protokoll"), {"alle": "1"}).context["page_obj"])
        self.assertTrue(eintraege)
        self.assertTrue(all(p.empfaenger_id in (None, self.leitung.pk) for p in eintraege))

    def test_widget_und_abfragebudget(self):
        self.fake.daten["test_a"] = [self.hinweis(n, zustaendig=self.meister if n % 2 else None) for n in range(30)]
        S.abgleichen(self.meister)
        self.client.force_login(self.meister)
        r = self.client.get(reverse("core:dashboard_widget", args=["benachrichtigungen"]))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "30 offen")
        for url in ("/benachrichtigungen/", "/benachrichtigungen/?status=alle", "/benachrichtigungen/einstellungen/",
                    "/benachrichtigungen/protokoll/"):
            self.client.get(url)
            with CaptureQueriesContext(connection) as ctx:
                self.assertEqual(self.client.get(url).status_code, 200)
            self.assertLessEqual(len(ctx.captured_queries), BUDGET_QUERIES_LISTE, url)


class RegistrierungTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("erp_grunddaten", verbosity=0)

    def test_modul_profile_widget_und_ereignis(self):
        from apps.core.events import EREIGNISSE
        from apps.core.widgets import alle

        m = Modul.objects.get(code="benachrichtigungen")
        self.assertEqual(m.name, "Benachrichtigungen")
        self.assertEqual(list(PROFILE["Leitung"][1]["benachrichtigungen"]), ["lesen", "aendern", "freigeben"])
        self.assertEqual(list(PROFILE["Produktion"][1]["benachrichtigungen"]), ["lesen", "aendern"])
        for profil in ("Terminal", "Hallenmonitor", "Betriebsrat"):
            self.assertNotIn("benachrichtigungen", PROFILE[profil][1])
        self.assertIn(("benachrichtigungen", "mittel"), PROFIL_DASHBOARDS["Fertigungsleitung"])
        self.assertIn("benachrichtigungen", alle())
        self.assertIn("benachrichtigungen.neu", EREIGNISSE)
        self.assertTrue(Zeitplan.objects.filter(typ="benachrichtigungen.abgleich").exists())
