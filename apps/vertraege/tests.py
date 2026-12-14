"""Tests Vertragsverwaltung mit Fristen (P5 E9): Datums- und Fristberechnung, Lebenszyklus (Entwurf → Aktiv →
Gekündigt → Beendet, Storno), Versionshistorie mit Hashkette, Fristenüberwachung als Job mit einmaliger
Erinnerung, Freigabe über Workflows, GoBD-Trigger, DMS-Verknüpfung, Rechte, Oberfläche, REST-API, PDF, Hilfe,
Demodaten und Query-Budget. Schnelles Setup ohne Demodaten: Grunddaten, ein Kunde, ein Lieferant."""
import shutil
import tempfile
from datetime import date, timedelta
from decimal import Decimal
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db import DatabaseError, connection, transaction
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from apps.core.models import Rolle
from apps.jobs import queue
from apps.jobs.models import Job, Zeitplan
from apps.stammdaten.models import Geschaeftspartner

from . import services as S
from .models import (Vertrag, Vertragsart, VertragDokument, VertragFehler, Vertragsfrist, VertragProtokoll,
                     VertragVersion)
from .prozesse import PROZESS

D = Decimal
St = Vertrag.Status
FA = Vertragsfrist.Art
TEMP_MEDIA = tempfile.mkdtemp(prefix="vt_test_")


def tearDownModule():
    shutil.rmtree(TEMP_MEDIA, ignore_errors=True)


def mini_pdf():
    from apps.dms import testdaten

    return testdaten.pdf()


@override_settings(MEDIA_ROOT=TEMP_MEDIA)
class Basis(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("erp_grunddaten", verbosity=0)
        U = get_user_model()

        def benutzer(name, rolle=None):
            u = U.objects.create_user(name, password="x", email=f"{name}@pyron.test")
            if rolle:
                u.groups.add(Rolle.objects.get(name=rolle))
            return u

        cls.vv = benutzer("vt_vv", "Vertragsverwaltung")
        cls.einkauf = benutzer("vt_einkauf", "Sachbearbeiter Einkauf")
        cls.leitung = benutzer("vt_leitung", "Leitung")
        cls.leser = benutzer("vt_leser", "Nur Lesen")
        cls.gast = benutzer("vt_gast")
        cls.kunde = Geschaeftspartner.objects.create(name="Kunde Vertrag GmbH", ist_kunde=True)
        cls.lieferant = Geschaeftspartner.objects.create(name="Wartung Service AG", ist_lieferant=True)
        cls.art = Vertragsart.objects.get(code="WARTUNG")
        cls.heute = timezone.localdate()

    def vertrag(self, freigeben=False, **kw):
        daten = {"titel": "Wartung Presse", "typ": "LIEFERANT", "art": self.art, "partner": self.lieferant,
                 "beginn": self.heute - timedelta(days=30), "laufzeit_monate": 12, "kuendigungsfrist_wert": 3,
                 "kuendigungsfrist_einheit": "MONATE", "automatische_verlaengerung": True,
                 "verlaengerung_monate": 12, "wert": D("100.00"), "zahlungsrhythmus": "MONATLICH",
                 "verantwortlich": self.vv, "erinnerung_tage": 30}
        daten.update(kw)
        v = S.vertrag_anlegen(benutzer=self.vv, **daten)
        if freigeben:
            v = S.freigeben(v, self.vv)
        return v

    def assertDbFehler(self, funktion):
        with self.assertRaises(DatabaseError), transaction.atomic():
            funktion()


class DatumTests(TestCase):
    def test_monate_und_laufzeitende(self):
        self.assertEqual(S.monate_addieren(date(2026, 1, 31), 1), date(2026, 2, 28))
        self.assertEqual(S.monate_addieren(date(2026, 11, 15), 3), date(2027, 2, 15))
        self.assertEqual(S.monate_addieren(date(2026, 3, 31), -1), date(2026, 2, 28))
        self.assertEqual(S.ende_aus_laufzeit(date(2026, 1, 1), 12), date(2026, 12, 31))
        self.assertEqual(S.ende_aus_laufzeit(date(2026, 4, 15), 24), date(2028, 4, 14))

    def test_frist_abziehen_monatsletzter_und_einheiten(self):
        self.assertEqual(S.frist_abziehen(date(2026, 12, 31), 3, "MONATE"), date(2026, 9, 30))
        self.assertEqual(S.frist_abziehen(date(2026, 6, 30), 3, "MONATE"), date(2026, 3, 31))
        self.assertEqual(S.frist_abziehen(date(2027, 3, 31), 1, "MONATE"), date(2027, 2, 28))
        self.assertEqual(S.frist_abziehen(date(2026, 6, 15), 1, "MONATE"), date(2026, 5, 15))
        self.assertEqual(S.frist_abziehen(date(2026, 6, 30), 6, "WOCHEN"), date(2026, 5, 19))
        self.assertEqual(S.frist_abziehen(date(2026, 6, 30), 10, "TAGE"), date(2026, 6, 20))

    def test_periodenende(self):
        d = date(2026, 5, 10)
        self.assertEqual(S.periodenende(d, "JEDERZEIT"), d)
        self.assertEqual(S.periodenende(d, "MONATSENDE"), date(2026, 5, 31))
        self.assertEqual(S.periodenende(d, "QUARTALSENDE"), date(2026, 6, 30))
        self.assertEqual(S.periodenende(d, "HALBJAHRESENDE"), date(2026, 6, 30))
        self.assertEqual(S.periodenende(d, "JAHRESENDE"), date(2026, 12, 31))

    def test_kuendigungstermin(self):
        befristet = Vertrag(beginn=date(2026, 1, 1), ende=date(2026, 12, 31), kuendigungsfrist_wert=3,
                            kuendigungsfrist_einheit="MONATE", automatische_verlaengerung=True,
                            verlaengerung_monate=12)
        self.assertEqual(S.kuendigungstermin(befristet, date(2026, 9, 30)), (date(2026, 12, 31), date(2026, 9, 30)))
        # Kündigungstag verpasst → nächste Laufzeit
        self.assertEqual(S.kuendigungstermin(befristet, date(2026, 10, 1)), (date(2027, 12, 31), date(2027, 9, 30)))
        unbefristet = Vertrag(beginn=date(2026, 1, 1), kuendigungsfrist_wert=3, kuendigungsfrist_einheit="MONATE",
                              kuendigung_ausrichtung="QUARTALSENDE")
        self.assertEqual(S.kuendigungstermin(unbefristet, date(2026, 2, 10)), (date(2026, 6, 30), date(2026, 3, 31)))
        unbefristet.mindestlaufzeit_monate = 24
        self.assertEqual(S.kuendigungstermin(unbefristet, date(2026, 2, 10))[0], date(2027, 12, 31))


class LebenszyklusTests(Basis):
    def test_anlegen_nummer_version_fristen(self):
        v = self.vertrag()
        self.assertTrue(v.nummer.startswith(f"V-{self.heute.year}-"), v.nummer)
        self.assertEqual((v.status, v.version), (St.ENTWURF, 1))
        self.assertEqual(v.ende, S.ende_aus_laufzeit(v.beginn, 12))
        self.assertEqual(v.jahreswert, D("1200.00"))
        arten = {f.art: f for f in v.fristen.all()}
        self.assertEqual(set(arten), {FA.KUENDIGUNG, FA.VERLAENGERUNG})
        k = arten[FA.KUENDIGUNG]
        self.assertEqual(k.datum, S.frist_abziehen(v.ende, 3, "MONATE"))
        self.assertEqual(k.erinnern_ab, k.datum - timedelta(days=30))
        self.assertEqual(arten[FA.VERLAENGERUNG].datum, v.ende)
        self.assertTrue(VertragProtokoll.objects.filter(vertrag=v, aktion="ANGELEGT").exists())
        self.assertEqual(S.vertrag_anlegen(benutzer=self.vv, titel="Zweiter", typ="SONSTIG", art=self.art,
                                           partner_text="Vermieter", beginn=self.heute).nummer[-4:],
                         f"{int(v.nummer[-4:]) + 1:04d}")

    def test_pflichtangaben_und_partnerrolle(self):
        with self.assertRaisesMessage(VertragFehler, "nicht als Kunde"):
            self.vertrag(typ="KUNDE")                                   # Lieferant als Kunde
        with self.assertRaisesMessage(VertragFehler, "Geschäftspartner"):
            self.vertrag(partner=None)
        with self.assertRaisesMessage(VertragFehler, "Laufzeitende"):
            self.vertrag(laufzeit_monate=None)                          # Verlängerungsautomatik ohne Ende
        with self.assertRaisesMessage(VertragFehler, "ISO-Code"):
            self.vertrag(waehrung="EURO")
        with self.assertRaisesMessage(VertragFehler, "negativ"):
            self.vertrag(wert=D("-1"))
        with self.assertRaisesMessage(VertragFehler, "zu groß"):
            self.vertrag(wert=D("1e13"))
        with self.assertRaisesMessage(VertragFehler, "vor dem Vertragsbeginn"):
            self.vertrag(ende=self.heute - timedelta(days=60), laufzeit_monate=None)
        self.assertEqual(Vertrag.objects.count(), 0)

    def test_aendern_schreibt_version_mit_aenderungen(self):
        v = self.vertrag()
        v = S.vertrag_aendern(v, {"wert": D("150.00"), "titel": "Wartung Presse 2"}, benutzer=self.vv,
                              anlass="Nachtrag 1")
        self.assertEqual(v.version, 2)
        ver = v.versionen.get(version=2)
        self.assertEqual(ver.anlass, "Nachtrag 1")
        self.assertEqual({a["feld"]: (a["alt"], a["neu"]) for a in ver.aenderungen},
                         {"wert": ("100.00", "150.00"), "titel": ("Wartung Presse", "Wartung Presse 2")})
        self.assertIn(("wert", "100.00", "150.00"), S.vergleich(v.versionen.get(version=1), ver))
        self.assertEqual(S.vertrag_aendern(v, {"wert": D("150")}).version, 2)        # ohne Änderung keine Version
        with self.assertRaises(VertragFehler):
            S.vertrag_aendern(v, {"status": "AKTIV"})
        # Erstlaufzeit im Entwurf geändert → Ende neu berechnet, Fristen folgen
        v = S.vertrag_aendern(v, {"laufzeit_monate": 24}, benutzer=self.vv)
        self.assertEqual(v.ende, S.ende_aus_laufzeit(v.beginn, 24))
        self.assertEqual(v.fristen.get(art=FA.VERLAENGERUNG).datum, v.ende)
        self.assertEqual(S.versionen_pruefen(v), [])

    def test_freigabe_kuendigung_beendigung(self):
        v = self.vertrag(freigeben=True)
        self.assertEqual(v.status, St.AKTIV)
        self.assertTrue(v.nachweis_ok)
        self.assertIn(v.nummer, v.nachweis)
        with self.assertRaises(VertragFehler):
            S.freigeben(v, self.vv)
        with self.assertRaisesMessage(VertragFehler, "storniert"):
            S.stornieren(v, "falsch", benutzer=self.vv)
        with self.assertRaisesMessage(VertragFehler, "Vertragstyp"):
            S.vertrag_aendern(v, {"typ": "SONSTIG"})
        termin, _letzter = S.kuendigungstermin(v, self.heute)
        with self.assertRaisesMessage(VertragFehler, "frühestens"):
            S.kuendigen(v, zum=termin - timedelta(days=10), benutzer=self.vv)
        v = S.kuendigen(v, durch="PARTNER", grund="Kostensenkung", benutzer=self.vv)
        self.assertEqual((v.status, v.kuendigung_zum, v.gekuendigt_am), (St.GEKUENDIGT, termin, self.heute))
        self.assertEqual(list(v.fristen.filter(erledigt=False).values_list("art", flat=True)), [FA.ENDE])
        with self.assertRaises(VertragFehler):
            S.verlaengern(v, 12)
        v = S.beenden(v, benutzer=self.vv)
        self.assertEqual((v.status, v.beendet_am), (St.BEENDET, termin))
        self.assertFalse(v.fristen.filter(erledigt=False).exists())
        with self.assertRaises(VertragFehler):
            S.vertrag_aendern(v, {"titel": "x"})
        with self.assertRaises(VertragFehler):
            S.frist_anlegen(v, datum=self.heute, bezeichnung="x")
        aktionen = list(VertragProtokoll.objects.filter(vertrag=v).order_by("pk").values_list("aktion", flat=True))
        self.assertEqual(aktionen, ["ANGELEGT", "FREIGEGEBEN", "GEKUENDIGT", "BEENDET"])
        self.assertEqual(v.version, 4)
        self.assertEqual(S.versionen_pruefen(v), [])

    def test_einvernehmliche_aufhebung_und_storno(self):
        v = self.vertrag(freigeben=True)
        v = S.kuendigen(v, durch="EINVERNEHMLICH", zum=self.heute + timedelta(days=5), benutzer=self.vv)
        self.assertEqual(v.kuendigung_zum, self.heute + timedelta(days=5))
        e = self.vertrag(titel="Entwurf")
        with self.assertRaisesMessage(VertragFehler, "Stornogrund"):
            S.stornieren(e, " ", benutzer=self.vv)
        e = S.stornieren(e, "doppelt erfasst", benutzer=self.vv)
        self.assertEqual(e.status, St.STORNIERT)
        self.assertFalse(e.fristen.exists())
        with self.assertRaises(VertragFehler):
            S.dokument_hochladen(e, mini_pdf(), "v.pdf", benutzer=self.vv)

    def test_verlaengern_und_unbefristet_mit_mindestlaufzeit(self):
        v = self.vertrag(freigeben=True)
        alt = v.ende
        v = S.verlaengern(v, 6, benutzer=self.vv)
        self.assertEqual(v.ende, S.ende_aus_laufzeit(alt + timedelta(days=1), 6))
        self.assertEqual(v.versionen.get(version=v.version).aenderungen[0]["alt"], alt.isoformat())
        u = self.vertrag(titel="Miete", typ="SONSTIG", partner=None, partner_text="Vermieter KG", laufzeit_monate=None,
                         automatische_verlaengerung=False, mindestlaufzeit_monate=60, beginn=self.heute.replace(day=1),
                         kuendigung_ausrichtung="QUARTALSENDE", wiedervorlage=self.heute + timedelta(days=5),
                         wiedervorlage_text="Index prüfen")
        self.assertIsNone(u.ende)
        arten = dict(u.fristen.values_list("art", "datum"))
        self.assertEqual(arten[FA.WIEDERVORLAGE], self.heute + timedelta(days=5))
        min_ende = S.periodenende(S.ende_aus_laufzeit(u.beginn, 60), "QUARTALSENDE")
        self.assertEqual(arten[FA.MINDESTLAUFZEIT], S.frist_abziehen(min_ende, 3, "MONATE"))
        with self.assertRaisesMessage(VertragFehler, "Unbefristete"):
            S.verlaengern(S.freigeben(u, self.vv), 12)

    def test_manuelle_fristen_bleiben_erledigte_kommen_nicht_wieder(self):
        v = self.vertrag(freigeben=True)
        f = S.frist_anlegen(v, datum=self.heute + timedelta(days=40), bezeichnung="Preisgespräch",
                            benutzer=self.vv)
        self.assertEqual(f.erinnern_ab, f.datum - timedelta(days=30))
        with self.assertRaises(VertragFehler):
            S.frist_anlegen(v, datum=self.heute, bezeichnung="x", art=FA.KUENDIGUNG)
        with self.assertRaisesMessage(VertragFehler, "nach der Frist"):
            S.frist_anlegen(v, datum=self.heute, bezeichnung="x", erinnern_ab=self.heute + timedelta(days=1))
        k = v.fristen.get(art=FA.KUENDIGUNG)
        S.frist_erledigen(k, benutzer=self.vv, bemerkung="Verlängerung gewollt")
        with self.assertRaisesMessage(VertragFehler, "bereits erledigt"):
            S.frist_erledigen(k, benutzer=self.vv)
        S.fristen_berechnen(v)
        S.vertrag_aendern(v, {"erinnerung_tage": 45}, benutzer=self.vv)
        self.assertEqual(v.fristen.filter(art=FA.KUENDIGUNG).count(), 1)          # erledigte nicht neu angelegt
        self.assertTrue(Vertragsfrist.objects.filter(pk=f.pk).exists())             # manuelle bleibt
        vl = v.fristen.get(art=FA.VERLAENGERUNG)
        self.assertEqual(vl.erinnern_ab, vl.datum - timedelta(days=45))


class FristenueberwachungTests(Basis):
    def test_automatische_verlaengerung_und_beendigung(self):
        auto = self.vertrag(freigeben=True, beginn=self.heute - timedelta(days=800))      # zwei Laufzeiten vorbei
        fest = self.vertrag(freigeben=True, titel="Fest", automatische_verlaengerung=False,
                            beginn=self.heute - timedelta(days=400))
        gek = self.vertrag(freigeben=True, titel="Aufhebung")
        S.kuendigen(gek, durch="EINVERNEHMLICH", zum=self.heute - timedelta(days=1), am=self.heute - timedelta(days=2),
                    benutzer=self.vv)
        erg = S.fristen_pruefen(benutzer=self.vv)
        self.assertEqual(erg.geprueft, 3)
        auto.refresh_from_db()
        self.assertGreaterEqual(auto.ende, self.heute)
        self.assertEqual(erg.verlaengert, [f"{auto.nummer} bis {auto.ende:%d.%m.%Y}"])
        self.assertEqual(VertragProtokoll.objects.filter(vertrag=auto, aktion="VERLAENGERT").count(), 2)
        self.assertEqual(sorted(erg.beendet), sorted([fest.nummer, gek.nummer]))
        fest.refresh_from_db()
        gek.refresh_from_db()
        self.assertEqual((fest.status, fest.beendet_am), (St.BEENDET, fest.ende))
        self.assertEqual((gek.status, gek.beendet_am), (St.BEENDET, self.heute - timedelta(days=1)))
        self.assertIn("1 automatisch verlängert, 2 beendet", erg.meldung)
        self.assertTrue(VertragProtokoll.objects.filter(aktion="PRUEFLAUF", vertrag=None).exists())

    def test_erinnerung_einmalig_per_mail_und_ereignis(self):
        # Kündigungstag in 10 Tagen, Vorlauf 30 Tage → fällig
        ende = S.monate_addieren(self.heute + timedelta(days=10), 3)
        v = self.vertrag(freigeben=True, ende=ende, beginn=ende - timedelta(days=365), laufzeit_monate=None)
        spaeter = self.vertrag(freigeben=True, titel="Später", beginn=self.heute)
        with mock.patch("apps.vertraege.services.mail_aktiv", return_value=True), \
                mock.patch("apps.vertraege.services._mail_senden") as mail, \
                mock.patch("apps.vertraege.services.veroeffentlichen") as ereignis, \
                self.captureOnCommitCallbacks(execute=True):
            erg = S.fristen_pruefen()
        self.assertEqual(len(erg.erinnert), 1, erg.erinnert)
        self.assertEqual(erg.mails, 1)
        self.assertEqual(mail.call_count, 1)
        adresse, betreff, text = mail.call_args.args
        self.assertEqual(adresse, self.vv.email)
        self.assertIn("Vertragsfristen: 1 Termin", betreff)
        self.assertIn(v.nummer, text)
        self.assertNotIn(spaeter.nummer, text)
        self.assertEqual(ereignis.call_args.args[0], "vertraege.frist_faellig")
        f = v.fristen.get(art=FA.KUENDIGUNG)
        self.assertIsNotNone(f.erinnert_am)
        self.assertEqual(f.ampel(self.heute), "bald")
        with mock.patch("apps.vertraege.services.mail_aktiv", return_value=True), \
                mock.patch("apps.vertraege.services._mail_senden") as mail, \
                self.captureOnCommitCallbacks(execute=True):
            erg = S.fristen_pruefen()
        self.assertEqual((erg.erinnert, erg.mails, mail.call_count), ([], 0, 0))           # nur einmal
        self.assertEqual(VertragProtokoll.objects.filter(vertrag=v, aktion="ERINNERT").count(), 1)
        k = S.kennzahlen(self.heute)
        self.assertEqual((k["aktiv"], k["fristen_bald"], k["fristen_ueberfaellig"]), (2, 1, 0))
        self.assertEqual(k["jahreswert_lieferanten"], D("2400.00"))

    def test_ohne_postfach_keine_mail(self):
        self.assertFalse(S.mail_aktiv())
        with override_settings(ERP_VERTRAEGE_MAIL=False):
            self.assertFalse(S.mail_aktiv())

    def test_job_ueber_zeitplan_und_rechtepruefung(self):
        auto = self.vertrag(freigeben=True, beginn=self.heute - timedelta(days=400))
        queue.standard_zeitplaene_anlegen()
        zp = Zeitplan.objects.get(typ="vertraege.fristen")
        self.assertTrue(zp.aktiv)
        job, _ = queue.einreihen("vertraege.fristen", benutzer=None)
        queue.sofort_ausfuehren(job)
        job.refresh_from_db()
        self.assertNotEqual(job.status, Job.Status.ERLEDIGT)                     # ohne Benutzer nur per Zeitplan
        job, _ = queue.einreihen("vertraege.fristen", benutzer=self.leser)
        queue.sofort_ausfuehren(job)
        job.refresh_from_db()
        self.assertNotEqual(job.status, Job.Status.ERLEDIGT)                     # Nur Lesen darf nicht ändern
        auto.refresh_from_db()
        self.assertLess(auto.ende, self.heute)
        job, _ = queue.einreihen("vertraege.fristen", zeitplan=zp)
        queue.sofort_ausfuehren(job)
        job.refresh_from_db()
        self.assertEqual(job.status, Job.Status.ERLEDIGT, job.fehler)
        self.assertEqual(len(job.ergebnis["verlaengert"]), 1)
        auto.refresh_from_db()
        self.assertGreaterEqual(auto.ende, self.heute)


class WorkflowTests(Basis):
    def test_freigabe_nur_nach_genehmigtem_workflow(self):
        from apps.workflows import services as wf
        from apps.workflows.models import Definitionsschritt, Genehmigerart, Workflowdefinition

        d = Workflowdefinition.objects.create(name="Verträge ab 1.000 €", prozess=PROZESS, betrag_ab=D("1000"))
        Definitionsschritt.objects.create(definition=d, reihenfolge=10, name="Leitung", art=Genehmigerart.BENUTZER,
                                          benutzer=self.leitung)
        klein = self.vertrag(titel="Klein", wert=D("50.00"))                     # Jahreswert 600 € → frei
        self.assertEqual(S.freigeben(klein, self.vv).status, St.AKTIV)
        v = self.vertrag()                                                         # Jahreswert 1.200 €
        with self.assertRaisesMessage(VertragFehler, "Freigabe erforderlich"):
            S.freigeben(v, self.vv)
        instanz = wf.starten(v, PROZESS, self.vv)
        with self.assertRaisesMessage(VertragFehler, "Freigabe läuft"):
            S.freigeben(v, self.vv)
        schritt = instanz.schritte.get(status="OFFEN")
        with self.captureOnCommitCallbacks(execute=True):
            wf.entscheiden(schritt, self.leitung, True, "passt")
        v.refresh_from_db()
        self.assertEqual(v.status, St.AKTIV)                                      # automatisch ausgeführt
        instanz.refresh_from_db()
        self.assertIsNotNone(instanz.ausgefuehrt_am)


class GobdTests(Basis):
    def test_trigger_schuetzen_vertrag_versionen_protokoll(self):
        v = self.vertrag(freigeben=True)
        self.assertDbFehler(lambda: Vertrag.objects.filter(pk=v.pk).delete())
        self.assertDbFehler(lambda: Vertrag.objects.filter(pk=v.pk).update(nachweis="manipuliert"))
        self.assertDbFehler(lambda: Vertrag.objects.filter(pk=v.pk).update(status="ENTWURF"))
        self.assertDbFehler(lambda: Vertrag.objects.filter(pk=v.pk).update(version=1))
        ver = v.versionen.first()
        self.assertDbFehler(lambda: VertragVersion.objects.filter(pk=ver.pk).update(inhalt="{}"))
        self.assertDbFehler(lambda: VertragVersion.objects.filter(pk=ver.pk).delete())
        letzte = v.versionen.order_by("-version").first()
        self.assertDbFehler(lambda: VertragVersion.objects.create(
            vertrag=v, version=letzte.version + 1, anlass="x", inhalt="{}", vorgaenger_pruefsumme="0" * 64,
            pruefsumme="0" * 64))                                                  # Hashkette unterbrochen
        p = VertragProtokoll.objects.filter(vertrag=v).first()
        self.assertDbFehler(lambda: VertragProtokoll.objects.filter(pk=p.pk).update(text="x"))
        self.assertDbFehler(lambda: VertragProtokoll.objects.filter(pk=p.pk).delete())
        e = self.vertrag(titel="Ohne Nachweis")
        self.assertDbFehler(lambda: Vertrag.objects.filter(pk=e.pk).update(status="AKTIV"))
        b = S.beenden(v, benutzer=self.vv)
        self.assertDbFehler(lambda: Vertrag.objects.filter(pk=b.pk).update(titel="geändert"))
        Vertrag.objects.filter(pk=e.pk).update(titel="Entwurf darf")             # Entwurf bleibt änderbar

    def test_erp_pruefen_kennt_trigger(self):
        from apps.core.management.commands import erp_pruefen

        with open(erp_pruefen.__file__, encoding="utf-8") as f:
            quelltext = f.read()
        for trigger in ("vt_vertrag_gobd", "vt_version_gobd", "vt_protokoll_unveraenderlich"):
            self.assertIn(f'"{trigger}"', quelltext)
        with connection.cursor() as c:
            c.execute("SELECT tgname FROM pg_trigger WHERE tgname LIKE 'vt\\_%%'")
            vorhanden = {r[0] for r in c.fetchall()}
        self.assertTrue({"vt_vertrag_gobd", "vt_version_gobd", "vt_protokoll_unveraenderlich"} <= vorhanden,
                        vorhanden)


class DmsTests(Basis):
    def test_hochladen_verknuepfen_entfernen(self):
        from apps.dms.models import Dokument, Dokumentart

        v = self.vertrag()
        vd = S.dokument_hochladen(v, mini_pdf(), "wartungsvertrag.pdf", benutzer=self.vv)
        dok = vd.dokument
        self.assertEqual((dok.art, dok.partner_id), (Dokumentart.VERTRAG, self.lieferant.pk))
        self.assertIn(v.nummer, dok.titel)
        with self.assertRaisesMessage(VertragFehler, "bereits"):
            S.dokument_verknuepfen(v, dok, benutzer=self.vv)
        with self.assertRaises(VertragFehler):
            S.dokument_hochladen(v, b"kein pdf", "x.pdf", benutzer=self.vv)
        zweiter = self.vertrag(titel="Nachtrag")
        S.dokument_verknuepfen(zweiter, dok, benutzer=self.vv, bemerkung="gilt auch hier")
        self.assertEqual(dok.vertraege.count(), 2)
        S.dokument_entfernen(vd, benutzer=self.vv)
        self.assertFalse(VertragDokument.objects.filter(pk=vd.pk).exists())
        self.assertTrue(Dokument.objects.filter(pk=dok.pk).exists())             # DMS-Dokument bleibt
        self.assertEqual(VertragProtokoll.objects.filter(vertrag=v, aktion="DOKUMENT").count(), 2)


class OberflaecheTests(Basis):
    def test_seiten_und_rechte(self):
        v = self.vertrag(freigeben=True)
        self.client.force_login(self.vv)
        seiten = [reverse("vertraege:index"), reverse("vertraege:liste"), reverse("vertraege:liste") + "?status=alle",
                  reverse("vertraege:neu"), reverse("vertraege:detail", args=[v.pk]),
                  reverse("vertraege:bearbeiten", args=[v.pk]), reverse("vertraege:version", args=[v.pk, 1]),
                  reverse("vertraege:kalender"), reverse("vertraege:kalender") + "?ansicht=monat&monat=2027-01",
                  reverse("vertraege:arten"), reverse("vertraege:art_neu"), reverse("vertraege:protokoll")]
        for url in seiten:
            with self.subTest(url):
                self.assertEqual(self.client.get(url).status_code, 200)
        r = self.client.get(reverse("vertraege:liste"))
        self.assertContains(r, "tabelle-karten")
        self.assertContains(r, "data-label=")
        self.assertContains(r, v.nummer)
        r = self.client.get(reverse("vertraege:pdf", args=[v.pk]))
        self.assertEqual(r["Content-Type"], "application/pdf")
        self.assertTrue(r.content.startswith(b"%PDF"))
        # Leser: lesen ja, anlegen/ändern nein
        self.client.force_login(self.leser)
        self.assertEqual(self.client.get(reverse("vertraege:detail", args=[v.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse("vertraege:neu")).status_code, 403)
        self.assertEqual(self.client.post(reverse("vertraege:detail", args=[v.pk]),
                                          {"aktion": "verlaengern", "monate": "12"}).status_code, 403)
        # Einkauf: anlegen/ändern ja, freigeben nein
        self.client.force_login(self.einkauf)
        e = self.vertrag(titel="Entwurf Einkauf")
        self.assertEqual(self.client.post(reverse("vertraege:detail", args=[e.pk]),
                                          {"aktion": "freigeben"}).status_code, 403)
        self.client.force_login(self.gast)
        self.assertEqual(self.client.get(reverse("vertraege:index")).status_code, 403)

    def test_anlegen_bearbeiten_und_aktionen_per_formular(self):
        self.client.force_login(self.vv)
        daten = {"titel": "Reinigung Büro", "typ": "LIEFERANT", "art": self.art.pk, "partner": self.lieferant.pk,
                 "beginn": self.heute.isoformat(), "laufzeit_monate": "12", "kuendigungsfrist_wert": "1",
                 "kuendigungsfrist_einheit": "MONATE", "kuendigung_ausrichtung": "MONATSENDE",
                 "automatische_verlaengerung": "on", "verlaengerung_monate": "12", "wert": "1.250,00",
                 "waehrung": "EUR", "zahlungsrhythmus": "MONATLICH", "verantwortlich": self.vv.pk,
                 "erinnerung_tage": "30"}
        r = self.client.post(reverse("vertraege:neu"), daten)
        self.assertEqual(r.status_code, 302, r.content[:800])
        v = Vertrag.objects.get(titel="Reinigung Büro")
        self.assertEqual(v.wert, D("1250.00"))
        r = self.client.post(reverse("vertraege:bearbeiten", args=[v.pk]),
                             {**daten, "wert": "1.300,00", "anlass": "Preisanpassung"})
        self.assertEqual(r.status_code, 302, r.content[:800])
        v.refresh_from_db()
        self.assertEqual((v.wert, v.version), (D("1300.00"), 2))
        self.assertEqual(v.versionen.get(version=2).anlass, "Preisanpassung")
        url = reverse("vertraege:detail", args=[v.pk])
        self.client.post(url, {"aktion": "freigeben"})
        self.client.post(url, {"aktion": "frist_anlegen", "art": "WIEDERVORLAGE", "bezeichnung": "Qualität prüfen",
                               "datum": (self.heute + timedelta(days=20)).isoformat()})
        f = v.fristen.get(art="WIEDERVORLAGE")
        self.client.post(url, {"aktion": "frist_erledigen", "frist": f.pk, "bemerkung": "geprüft"})
        upload = SimpleUploadedFile("vertrag.pdf", mini_pdf(), content_type="application/pdf")
        self.client.post(url, {"aktion": "dokument_hochladen", "datei": upload, "titel": "Urkunde"})
        self.client.post(url, {"aktion": "verlaengern", "monate": "6"})
        r = self.client.post(url, {"aktion": "kuendigen", "durch": "EIGEN", "am": self.heute.isoformat()},
                             follow=True)
        self.assertContains(r, "Kündigung erfasst")
        v.refresh_from_db()
        f.refresh_from_db()
        self.assertEqual(v.status, St.GEKUENDIGT)
        self.assertTrue(f.erledigt)
        self.assertEqual(v.dokumente.get().dokument.titel, "Urkunde")
        r = self.client.post(url, {"aktion": "stornieren", "grund": "x"}, follow=True)
        self.assertContains(r, "Nur Vertragsentwürfe")                          # Fachfehler als Meldung
        r = self.client.get(url)
        self.assertContains(r, "Urkunde")
        self.assertContains(r, "Version")

    def test_hilfe_artikel_und_dashboard(self):
        from apps.core import hilfe
        from apps.vertraege.views import dashboard_hinweise

        hilfe.neu_laden()
        self.assertEqual(hilfe.fuer_seite(self.vv, "vertraege:kalender").slug, "vertraege")
        self.assertIn("vertraege", {x.slug for x in hilfe.sichtbare(self.leser)})
        self.assertNotIn("vertraege", {x.slug for x in hilfe.sichtbare(self.gast)})
        self.vertrag()
        anfrage = mock.Mock(user=self.vv)
        self.assertTrue(any("Freigabe" in h["text"] for h in dashboard_hinweise(anfrage)))
        self.assertEqual(dashboard_hinweise(mock.Mock(user=self.gast)), [])

    def test_query_budget_listen(self):
        for i in range(6):
            v = self.vertrag(titel=f"Vertrag {i}", freigeben=i % 2 == 0)
            S.frist_anlegen(v, datum=self.heute + timedelta(days=i), bezeichnung=f"Frist {i}", benutzer=self.vv)
        self.client.force_login(self.vv)
        api = APIClient()
        api.force_authenticate(self.vv)
        urls = [reverse("vertraege:index"), reverse("vertraege:liste"), reverse("vertraege:liste") + "?status=alle",
                reverse("vertraege:kalender"), reverse("vertraege:kalender") + "?ansicht=monat",
                reverse("vertraege:arten"), reverse("vertraege:protokoll"), reverse("vertraege:detail", args=[v.pk])]
        api_urls = [f"/api/v1/vertraege/{n}/" for n in ("vertraege", "fristen", "arten", "protokoll", "kennzahlen")]
        for url in urls + api_urls:
            client = api if url.startswith("/api/") else self.client
            client.get(url)                                  # Caches (Rechte/Menü) aufwärmen
            with self.subTest(url), CaptureQueriesContext(connection) as ctx:
                r = client.get(url)
            self.assertEqual(r.status_code, 200, url)
            self.assertLessEqual(len(ctx.captured_queries), 15, f"{url}: {len(ctx.captured_queries)} Queries")


class ApiTests(Basis):
    def test_crud_aktionen_und_fehler(self):
        api = APIClient()
        api.force_authenticate(self.vv)
        B = "/api/v1/vertraege/"
        r = api.post(f"{B}vertraege/", {"titel": "API-Vertrag", "typ": "KUNDE", "art": self.art.pk,
                                        "partner": self.kunde.pk, "beginn": self.heute.isoformat(),
                                        "laufzeit_monate": 24, "wert": "500.00", "zahlungsrhythmus": "QUARTAL"},
                     format="json")
        self.assertEqual(r.status_code, 201, r.content)
        pk = r.json()["id"]
        self.assertTrue(r.json()["nummer"].startswith("V-"))
        r = api.patch(f"{B}vertraege/{pk}/", {"wert": "600.00", "anlass": "API-Nachtrag"}, format="json")
        self.assertEqual((r.status_code, r.json()["version"]), (200, 2), r.content)
        self.assertEqual(api.post(f"{B}vertraege/{pk}/freigeben/").json()["status"], "AKTIV")
        r = api.post(f"{B}vertraege/{pk}/fristen/", {"art": "SONSTIG", "datum": self.heute.isoformat(),
                                                     "bezeichnung": "Audit"}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        fid = r.json()["id"]
        self.assertEqual(api.get(f"{B}fristen/?faellig=true").json()["count"], 1)
        self.assertEqual(api.post(f"{B}fristen/{fid}/erledigen/", {"bemerkung": "ok"}, format="json").status_code,
                         200)
        self.assertEqual(api.get(f"{B}fristen/?faellig=true").json()["count"], 0)
        self.assertEqual(len(api.get(f"{B}vertraege/{pk}/versionen/").json()), 3)
        r = api.post(f"{B}vertraege/{pk}/stornieren/", {"grund": "x"}, format="json")
        self.assertEqual(r.status_code, 409)
        self.assertIn("fehler", r.json())
        r = api.post(f"{B}vertraege/{pk}/kuendigen/", {"durch": "PARTNER"}, format="json")
        self.assertEqual((r.status_code, r.json()["status"]), (200, "GEKUENDIGT"), r.content)
        self.assertEqual(api.get(f"{B}vertraege/{pk}/pdf/")["Content-Type"], "application/pdf")
        self.assertEqual(api.get(f"{B}kennzahlen/").json()["gekuendigt"], 1)
        self.assertEqual(api.get(f"{B}vertraege/?status=GEKUENDIGT").json()["count"], 1)
        self.assertEqual(api.get(f"{B}vertraege/?status=KAPUTT").status_code, 400)
        # Rechte: Leser darf lesen, nicht anlegen
        api.force_authenticate(self.leser)
        self.assertEqual(api.get(f"{B}vertraege/{pk}/").status_code, 200)
        self.assertEqual(api.post(f"{B}vertraege/", {"titel": "x"}, format="json").status_code, 403)
        self.assertEqual(api.post(f"{B}vertraege/{pk}/verlaengern/", {"monate": 12}, format="json").status_code,
                         403)
        api.force_authenticate(self.gast)
        self.assertEqual(api.get(f"{B}vertraege/").status_code, 403)


class VertraulichkeitTests(Basis):
    """Vertrauliche Verträge nur für Verantwortliche, Ersteller, berechtigte Gruppen und Superuser."""

    def setUp(self):
        self.v = self.vertrag(freigeben=True, titel="Geheimer Vertrag", vertraulich=True,
                              gruppen=[Rolle.objects.get(name="Leitung")])
        S.frist_anlegen(self.v, datum=self.heute, bezeichnung="Geheime Frist")
        self.offen = self.vertrag(titel="Offener Vertrag")

    def test_sichtbarkeit_services(self):
        def sichtbar(u):
            return set(S.sichtbare_vertraege(u).values_list("titel", flat=True))
        self.assertEqual(sichtbar(self.leser), {"Offener Vertrag"})
        self.assertEqual(sichtbar(self.einkauf), {"Offener Vertrag"})
        self.assertEqual(sichtbar(self.leitung), {"Offener Vertrag", "Geheimer Vertrag"})   # Gruppe
        self.assertEqual(sichtbar(self.vv), {"Offener Vertrag", "Geheimer Vertrag"})        # Ersteller/Verantw.
        admin = get_user_model().objects.create_superuser("vt_admin", "a@pyron.test", "x")
        self.assertTrue(S.darf_sehen(admin, self.v))
        self.assertFalse(S.offene_fristen(self.heute, benutzer=self.leser).filter(vertrag=self.v).exists())
        self.assertTrue(S.offene_fristen(self.heute, benutzer=self.leitung).filter(vertrag=self.v).exists())
        self.assertEqual(S.kennzahlen(self.heute, benutzer=self.leser)["aktiv"], 0)
        self.assertEqual(S.kennzahlen(self.heute, benutzer=self.leitung)["aktiv"], 1)

    def test_gruppen_aendern_versioniert(self):
        alt = self.v.version
        v = S.vertrag_aendern(self.v, {"gruppen": []}, benutzer=self.vv)
        self.assertEqual(v.version, alt + 1)
        ver = v.versionen.get(version=v.version)
        self.assertEqual(ver.aenderungen[0]["feld"], "gruppen")
        self.assertEqual(S.versionen_pruefen(v), [])
        self.assertFalse(S.darf_sehen(self.leitung, v))
        with self.assertRaises(VertragFehler):
            S.vertrag_aendern(self.offen, {"gruppen": [Rolle.objects.get(name="Leitung")]}, benutzer=self.vv)

    def test_ui_und_api_404_fuer_unberechtigte(self):
        c = self.client
        c.force_login(self.leser)
        for url in (reverse("vertraege:detail", args=[self.v.pk]), reverse("vertraege:pdf", args=[self.v.pk]),
                    reverse("vertraege:version", args=[self.v.pk, 1])):
            self.assertEqual(c.get(url).status_code, 404, url)
        self.assertNotContains(c.get(reverse("vertraege:liste")), "Geheimer Vertrag")
        self.assertNotContains(c.get(reverse("vertraege:kalender") + "?ansicht=faellig"), "Geheime Frist")
        self.assertNotContains(c.get(reverse("vertraege:protokoll")), self.v.nummer)
        c.force_login(self.leitung)
        r = c.get(reverse("vertraege:detail", args=[self.v.pk]))
        self.assertContains(r, "vertraulich")
        self.assertContains(c.get(reverse("vertraege:liste")), "Geheimer Vertrag")
        api = APIClient()
        B = "/api/v1/vertraege/"
        api.force_authenticate(self.leser)
        self.assertEqual(api.get(f"{B}vertraege/{self.v.pk}/").status_code, 404)
        self.assertEqual(api.get(f"{B}vertraege/").json()["count"], 1)
        self.assertEqual(api.get(f"{B}fristen/?vertrag={self.v.pk}").json()["count"], 0)
        self.assertEqual(api.get(f"{B}protokoll/?vertrag={self.v.pk}").json()["count"], 0)
        api.force_authenticate(self.leitung)
        r = api.get(f"{B}vertraege/{self.v.pk}/")
        self.assertEqual((r.status_code, r.json()["vertraulich"], len(r.json()["gruppen"])), (200, True, 1))


class DemodatenTests(Basis):
    def test_demodaten_idempotent(self):
        call_command("vertraege_demodaten", verbosity=0, stdout=mock.Mock())
        call_command("vertraege_demodaten", verbosity=0, stdout=mock.Mock())
        self.assertEqual(Vertrag.objects.count(), 5)
        self.assertEqual(set(Vertrag.objects.values_list("status", flat=True)),
                         {St.AKTIV, St.GEKUENDIGT, St.ENTWURF})
        self.assertTrue(Vertragsfrist.objects.filter(art=FA.WIEDERVORLAGE).exists())
