"""Tests Gefahrgut (P5 E4): 1000-Punkte-Berechnung mit festen Erwartungswerten (ADR 1.1.3.6), Plausibilitäten der
Gefahrgutdaten, CSV-Import mit Fehlerzeilen, SDB-Versionen und Warnung bei veraltetem SDB (Übersicht, Lieferschein,
Job), Pflichtangaben im Beförderungspapier (ADR 5.4.1) mit Prüfsummen, GoBD-Trigger, Versandsperre im Paketversand,
Gefahrgutetiketten, Rechte (403), REST-API und Query-Budget. Netzwerkzugriffe finden nicht statt."""
import io
import tempfile
from datetime import date, timedelta
from decimal import Decimal
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db import DatabaseError, connection, transaction
from django.forms.models import model_to_dict
from django.test import SimpleTestCase, TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from apps.core.models import Rolle
from apps.jobs import queue
from apps.jobs.models import Job, Zeitplan
from apps.stammdaten.models import Artikel, Geschaeftspartner
from apps.vertrieb import services as VS

from . import services as S
from .models import (FAKTOREN, ArtikelGefahrgut, Befoerderungspapier, DienstleisterFreigabe, GGFehler, GGProtokoll,
                     Sicherheitsdatenblatt, UNNummer, sha256)

D = Decimal
API = "/api/v1/gefahrgut"


def _pdf():
    from pypdf import PdfWriter

    w = PdfWriter()
    w.add_blank_page(width=595, height=842)
    puffer = io.BytesIO()
    w.write(puffer)
    return puffer.getvalue()


# ---------------------------------------------------------------- 1000-Punkte-Berechnung (ohne Datenbank)

class PunkteTests(SimpleTestCase):
    def test_faktoren_adr_1_1_3_6_4(self):
        self.assertEqual(FAKTOREN, {0: None, 1: D(50), 2: D(3), 3: D(1), 4: D(0)})

    def test_kategorie_1_zehn_kg_500_punkte_freigestellt(self):
        e = S.punkte_berechnen([{"kategorie": 1, "menge": D("10")}])
        self.assertEqual((e.punkte, e.freistellung, e.kategorie0), (D("500"), True, False))
        self.assertEqual(e.je_kategorie, {1: D("10")})

    def test_gemischt_mit_lq_600_punkte(self):
        e = S.punkte_berechnen([{"kategorie": 2, "menge": D("100")}, {"kategorie": 3, "menge": D("300")},
                                {"kategorie": 1, "menge": D("4"), "lq": True, "brutto_kg": D("12.5")},
                                {"kategorie": 2, "menge": D("1"), "eq": True}])
        self.assertEqual(e.punkte, D("600"))
        self.assertTrue(e.freistellung)
        self.assertEqual((e.lq_brutto_kg, e.lq_positionen, e.eq_positionen), (D("12.5"), 1, 1))
        self.assertEqual(e.je_kategorie, {2: D("100"), 3: D("300")})
        self.assertIn("600 Punkte ≤ 1000", e.text)

    def test_grenze_genau_1000_und_darueber(self):
        self.assertTrue(S.punkte_berechnen([{"kategorie": 1, "menge": D("20")}]).freistellung)      # 1000
        e = S.punkte_berechnen([{"kategorie": 1, "menge": D("25")}])
        self.assertEqual((e.punkte, e.freistellung), (D("1250"), False))
        self.assertIn("keine Freistellung", e.text)
        e = S.punkte_berechnen([{"kategorie": 2, "menge": D("334")}])                                  # 1002
        self.assertEqual((e.punkte, e.freistellung), (D("1002"), False))

    def test_kategorie_0_unbegrenzt_und_kategorie_4_null(self):
        e = S.punkte_berechnen([{"kategorie": 0, "menge": D("0.5")}, {"kategorie": 3, "menge": D("10")}])
        self.assertEqual((e.punkte, e.kategorie0, e.freistellung), (None, True, False))
        e = S.punkte_berechnen([{"kategorie": 4, "menge": D("50000")}])
        self.assertEqual((e.punkte, e.freistellung), (D("0"), True))

    def test_nur_lq_zaehlt_nicht_und_lq_fahrzeug_ab_8_t(self):
        e = S.punkte_berechnen([{"kategorie": 2, "menge": D("900"), "lq": True, "brutto_kg": D("8000.001")}])
        self.assertEqual((e.punkte, e.freistellung, bool(e.nur_freigestellt)), (D("0"), False, True))
        self.assertTrue(e.lq_fahrzeug_kennzeichnung)
        self.assertFalse(S.punkte_berechnen([{"kategorie": 2, "menge": 1, "lq": True, "brutto_kg": 8000}])
                         .lq_fahrzeug_kennzeichnung)

    def test_unbekannte_kategorie(self):
        with self.assertRaises(GGFehler):
            S.punkte_berechnen([{"kategorie": 7, "menge": 1}])


# ---------------------------------------------------------------- Basis mit Demodaten

class Basis(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("erp_demodaten", verbosity=0)
        U = get_user_model()
        cls.admin = U.objects.get(username="admin")
        cls.vt = U.objects.get(username="vertrieb")

        def benutzer(name, rolle=None):
            u = U.objects.create_user(name, password="x", email=f"{name}@example.de")
            if rolle:
                u.groups.add(Rolle.objects.get(name=rolle))
            return u

        cls.gg = benutzer("gg_beauftragter", "Gefahrgutbeauftragter")
        cls.lagerist = benutzer("gg_lager", "Lagerist")
        cls.vertrieb = benutzer("gg_vertrieb", "Vertrieb")
        cls.ohne = benutzer("gg_ohne")
        cls.mueller = Geschaeftspartner.objects.get(name="Müller Maschinenbau GmbH")
        cls.f5000 = Artikel.objects.get(artikelnummer="F-5000")
        from apps.paketversand.models import Versanddienstleister

        cls.dhl = Versanddienstleister.objects.get(code="DHL")
        cls.heute = timezone.localdate()

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        einstellungen = override_settings(MEDIA_ROOT=tmp.name, ERP_VERSAND_ADAPTER="auto")
        einstellungen.enable()
        self.addCleanup(einstellungen.disable)
        netz = mock.patch("requests.request", side_effect=AssertionError("Netzwerkzugriff im Test"))
        netz.start()
        self.addCleanup(netz.stop)

    def gefahrgut(self, artikel=None, un="1203", **kw):
        g = ArtikelGefahrgut(artikel=artikel or self.f5000)
        g.von_un_eintrag(UNNummer.objects.get(un_nummer=un, variante=""))
        g.menge_je_einheit = kw.pop("menge_je_einheit", D("5"))
        g.verpackung = kw.pop("verpackung", "Kanister 3H1")
        for k, v in kw.items():
            setattr(g, k, v)
        return S.artikel_speichern(g, benutzer=self.gg)

    def lieferung(self, menge=20, artikel=None):
        a = VS.auftrag_bestaetigen(VS.auftrag_anlegen(self.mueller, [{"artikel": artikel or self.f5000,
                                                                       "menge": menge}], self.vt), self.vt)
        return VS.lieferung_anlegen(a, benutzer=self.admin)

    def sdb(self, artikel=None, version="1.0", ausgabedatum=None, **kw):
        return S.sdb_anlegen(artikel or self.f5000, _pdf(), "sdb.pdf", version=version,
                             ausgabedatum=ausgabedatum or self.heute - timedelta(days=30), benutzer=self.gg, **kw)

    def assertDbFehler(self, funktion):
        with self.assertRaises(DatabaseError), transaction.atomic():
            funktion()


# ---------------------------------------------------------------- Stammdaten, Plausibilität, CSV-Import

class StammdatenTests(Basis):
    def test_un_nummer_vierstellig_und_klasse_geprueft(self):
        for un in ("12A4", "123", "12345", ""):
            u = UNNummer(un_nummer=un, benennung="TEST", klasse="3")
            with self.subTest(un), self.assertRaises(ValidationError):
                u.full_clean()
        with self.assertRaises(ValidationError):
            UNNummer(un_nummer="1234", benennung="TEST", klasse="10").full_clean()
        self.assertEqual(S.un_normalisieren("UN 1203"), "1203")
        with self.assertRaises(GGFehler):
            S.un_normalisieren("UN12")

    def test_grunddaten_un_eintraege_vorhanden(self):
        self.assertGreaterEqual(UNNummer.objects.filter(aktiv=True).count(), 10)
        b = UNNummer.objects.get(un_nummer="1203")
        self.assertEqual((b.klasse, b.verpackungsgruppe, b.tunnelcode, b.befoerderungskategorie), ("3", "II", "D/E", 2))
        self.assertEqual(UNNummer.objects.get(un_nummer="1051").muster_text, "6.1 (3)")

    def test_artikel_gefahrgut_befoerderungstext_und_plausibilitaet(self):
        g = self.gefahrgut()
        self.assertEqual(g.befoerderungstext, "UN 1203 BENZIN, 3, II, (D/E), UMWELTGEFÄHRDEND")
        self.assertEqual((g.lq_text, g.eq_code, g.faktor()), ("1 Liter", "E2", D(3)))
        self.assertTrue(GGProtokoll.objects.filter(aktion=GGProtokoll.Aktion.ARTIKEL, bezug="F-5000").exists())
        g.lq = True                                              # 5 L > LQ-Grenze 1 L
        with self.assertRaises(ValidationError) as cm:
            S.artikel_speichern(g)
        self.assertIn("menge_je_einheit", cm.exception.message_dict)
        g.menge_je_einheit, g.eq = D("1"), True
        with self.assertRaises(ValidationError) as cm:
            S.artikel_speichern(g)
        self.assertIn("eq", cm.exception.message_dict)
        nag = ArtikelGefahrgut(artikel=Artikel.objects.exclude(pk=self.f5000.pk).first())
        nag.von_un_eintrag(UNNummer.objects.get(un_nummer="1993"))
        with self.assertRaises(ValidationError) as cm:
            S.artikel_speichern(nag)
        self.assertIn("technische_benennung", cm.exception.message_dict)
        nag.technische_benennung = "enthält Xylol"
        self.assertIn("(enthält Xylol)", S.artikel_speichern(nag).befoerderungstext)

    def test_csv_import_mit_fehlerzeilen(self):
        csv = ("un_nummer;benennung;klasse;verpackungsgruppe;tunnelcode;befoerderungskategorie;lq_grenze;eq_code\n"
               "UN 2056;tetrahydrofuran;3;II;D/E;2;1;E2\n"
               "1203;BENZIN;3;II;D/E;2;1,0;E2\n"
               "12;KAPUTT;3;;;2;;\n"
               "2057;FALSCHE KLASSE;12;III;E;3;5;E1\n"
               "2058;KATEGORIE;3;II;D/E;x;;\n").encode("cp1252")
        erg = S.un_csv_importieren(csv, benutzer=self.gg)
        self.assertEqual((erg.angelegt, erg.aktualisiert), (1, 1))
        self.assertEqual([nr for nr, _ in erg.fehler], [4, 5, 6])
        self.assertIn("Beförderungskategorie", erg.fehler[2][1])
        self.assertEqual(UNNummer.objects.get(un_nummer="2056").benennung, "TETRAHYDROFURAN")
        self.assertTrue(GGProtokoll.objects.filter(aktion=GGProtokoll.Aktion.IMPORT).exists())
        with self.assertRaises(GGFehler):
            S.un_csv_importieren(b"spalte_a;spalte_b\n1;2\n")


# ---------------------------------------------------------------- Sicherheitsdatenblätter

class SDBTests(Basis):
    def test_versionen_status_und_maßgebliche_version(self):
        g = self.gefahrgut()
        self.assertEqual(S.sdb_status()[0].status, "FEHLT")
        alt = self.sdb(version="1.0", ausgabedatum=date(2020, 1, 15))
        self.assertEqual(alt.pruefen_bis, date(2023, 1, 15))             # Standard 36 Monate
        self.assertTrue(alt.veraltet())
        self.assertEqual(S.sdb_status()[0].status, "VERALTET")
        self.assertEqual(len(alt.sha256), 64)
        self.assertEqual(alt.dokument.status, "ABGELEGT")
        daten, _ = S.sdb_datei(alt)
        self.assertTrue(daten.startswith(b"%PDF"))
        neu = self.sdb(version="2.0", ausgabedatum=self.heute - timedelta(days=10), ueberpruefung_monate=12)
        st = S.sdb_status()[0]
        self.assertEqual((st.status, st.sdb), ("OK", neu))
        self.assertEqual(list(Sicherheitsdatenblatt.objects.aktuell().filter(artikel=g.artikel)), [neu])
        bald = self.sdb(version="3.0", ausgabedatum=self.heute - timedelta(days=5),
                        gueltig_bis=self.heute + timedelta(days=10))
        st = S.sdb_status()[0]
        self.assertEqual((st.status, st.sdb, st.warnung), ("BALD", bald, False))

    def test_fachliche_pruefungen(self):
        with self.assertRaisesMessage(GGFehler, "PDF"):
            S.sdb_anlegen(self.f5000, b"x", "sdb.docx", version="1", ausgabedatum=self.heute)
        with self.assertRaisesMessage(GGFehler, "Zukunft"):
            self.sdb(ausgabedatum=self.heute + timedelta(days=1))
        self.sdb(version="1.0")
        with self.assertRaisesMessage(GGFehler, "bereits erfasst"):
            self.sdb(version="1.0")
        self.sdb(version="1.0", sprache="en")                            # andere Sprache erlaubt

    def test_warnung_uebersicht_lieferschein_und_job(self):
        self.gefahrgut()
        self.sdb(ausgabedatum=date(2019, 5, 1))
        lf = self.lieferung()
        self.client.force_login(self.admin)
        r = self.client.get(reverse("gefahrgut:index"))
        self.assertContains(r, "F-5000")
        self.assertContains(r, "veraltet")
        r = self.client.get(reverse("vertrieb:lieferschein", args=[lf.pk]))
        self.assertContains(r, "Gefahrgut:")
        self.assertContains(r, "SDB veraltet: F-5000")
        r = self.client.get(reverse("gefahrgut:sdb") + "?status=WARNUNG")
        self.assertContains(r, "F-5000")
        # Job über den Standard-Zeitplan
        queue.standard_zeitplaene_anlegen()
        zp = Zeitplan.objects.get(typ="gefahrgut.sdb_pruefung")
        job, _ = queue.einreihen("gefahrgut.sdb_pruefung", zeitplan=zp)
        with mock.patch("apps.gefahrgut.services._mail_senden", return_value=True) as mail, \
                mock.patch("apps.core.events.veroeffentlichen") as ereignis:
            queue.sofort_ausfuehren(job)
        job.refresh_from_db()
        self.assertEqual(job.status, Job.Status.ERLEDIGT, job.fehler)
        self.assertEqual(mail.call_count, 1)
        self.assertEqual(ereignis.call_args.args[0], "gefahrgut.sdb_veraltet")
        p = GGProtokoll.objects.filter(aktion=GGProtokoll.Aktion.SDB_PRUEFUNG).latest("pk")
        self.assertIn("1 mit veraltetem/fehlendem SDB", p.text)
        self.assertIn(self.gg, S.empfaenger_pflege())
        self.assertNotIn(self.vertrieb, S.empfaenger_pflege())

    def test_job_manuell_nur_mit_pflegerecht(self):
        job, _ = queue.einreihen("gefahrgut.sdb_pruefung", benutzer=self.vertrieb)
        queue.sofort_ausfuehren(job)
        job.refresh_from_db()
        self.assertNotEqual(job.status, Job.Status.ERLEDIGT)
        job, _ = queue.einreihen("gefahrgut.sdb_pruefung", benutzer=self.gg)
        queue.sofort_ausfuehren(job)
        job.refresh_from_db()
        self.assertEqual(job.status, Job.Status.ERLEDIGT, job.fehler)


# ---------------------------------------------------------------- Prüfung, Pflichtangaben, Beförderungspapier

class PapierTests(Basis):
    def test_pruefung_lieferschein_punkte_und_pflichtangaben(self):
        self.gefahrgut()
        lf = self.lieferung(menge=20)                                    # 20 × 5 L = 100 L Kat. 2 → 300 Punkte
        p = S.lieferung_pruefen(lf)
        self.assertTrue(p.hat_gefahrgut)
        self.assertEqual(p.fehler, [])
        self.assertEqual((p.ergebnis.punkte, p.ergebnis.freistellung), (D("300"), True))
        pos = p.positionen[0]
        self.assertEqual((pos.menge, pos.punkte, pos.anzahl), (D("100.000"), D("300.000"), D("20")))
        self.assertTrue(any("SDB fehlt" in w for w in p.warnungen))

    def test_fehlende_pflichtangaben_verhindern_papier(self):
        self.gefahrgut(tunnelcode="", verpackungsgruppe="")
        lf = self.lieferung()
        p = S.lieferung_pruefen(lf)
        self.assertFalse(p.ok)
        self.assertTrue(any("Tunnelbeschränkungscode" in f for f in p.fehler))
        self.assertTrue(any("Verpackungsgruppe" in f for f in p.fehler))
        with self.assertRaisesMessage(GGFehler, "Pflichtangaben fehlen"):
            S.papier_erzeugen(lf, benutzer=self.lagerist)
        self.assertFalse(Befoerderungspapier.objects.exists())

    def test_papier_pflichtangaben_adr_5_4_1_pruefsummen_und_lieferschein_unveraendert(self):
        self.gefahrgut()
        lf = self.lieferung(menge=40)                                    # 200 L Kat. 2 → 600 Punkte
        vorher = (model_to_dict(lf), model_to_dict(lf.beleg))
        papier = S.papier_erzeugen(lf, benutzer=self.lagerist)
        lf.refresh_from_db()
        lf.beleg.refresh_from_db()
        self.assertEqual((model_to_dict(lf), model_to_dict(lf.beleg)), vorher)
        self.assertRegex(papier.nummer, rf"^GG-{self.heute.year}-\d{{5}}$")
        self.assertTrue(papier.inhalt_ok)
        self.assertEqual(papier.inhalt_sha256, sha256(papier.inhalt))
        d = papier.daten
        pos = d["positionen"][0]
        self.assertEqual(pos["text"], "UN 1203 BENZIN, 3, II, (D/E), UMWELTGEFÄHRDEND")
        self.assertEqual((pos["un_nummer"], pos["benennung"], pos["muster"], pos["verpackungsgruppe"],
                          pos["tunnelcode"], pos["menge"], pos["einheit"]),
                         ("1203", "BENZIN", "3", "II", "D/E", "200", "L"))
        self.assertEqual(d["je_kategorie"], {"2": "200"})
        self.assertEqual((d["punkte"], d["freistellung"], papier.punkte), ("600", True, D("600")))
        self.assertEqual(d["empfaenger"]["name"], lf.name)
        self.assertTrue(d["absender"]["name"] and d["absender"]["ort"])
        self.assertEqual(d["lieferschein"], lf.nummer)
        self.assertEqual(d["adr_stand"], "ADR 2025")
        pdf, name = S.papier_pdf(papier)
        self.assertTrue(pdf.startswith(b"%PDF"))
        self.assertEqual(name, f"{papier.nummer}.pdf")
        self.assertEqual(papier.dokument.status, "ABGELEGT")
        # nur ein gültiges Papier je Lieferschein, nach Storno neues möglich
        with self.assertRaisesMessage(GGFehler, "bereits"):
            S.papier_erzeugen(lf)
        with self.assertRaisesMessage(GGFehler, "Stornogrund"):
            S.papier_stornieren(papier, " ")
        S.papier_stornieren(papier, "Menge geändert", benutzer=self.gg)
        neu = S.papier_erzeugen(lf)
        self.assertNotEqual(neu.nummer, papier.nummer)
        self.assertEqual(Befoerderungspapier.objects.filter(status="STORNIERT").count(), 1)

    def test_pdf_inhalt_enthaelt_pflichtangaben(self):
        from pypdf import PdfReader

        self.gefahrgut()
        papier = S.papier_erzeugen(self.lieferung())
        text = "".join(s.extract_text() for s in PdfReader(io.BytesIO(S.papier_pdf(papier)[0])).pages)
        for teil in ("UN 1203", "BENZIN", "D/E", papier.nummer, "1.1.3.6", self.mueller.name.split()[0]):
            self.assertIn(teil, text)

    def test_lq_position_zaehlt_nicht(self):
        self.gefahrgut(menge_je_einheit=D("1"), lq=True, brutto_kg_je_einheit=D("1.2"))
        p = S.lieferung_pruefen(self.lieferung(menge=30))
        self.assertEqual(p.fehler, [])
        self.assertEqual((p.ergebnis.punkte, p.ergebnis.lq_positionen, p.ergebnis.lq_brutto_kg),
                         (D("0"), 1, D("36.000")))
        self.assertIsNone(p.positionen[0].punkte)

    def test_lieferschein_ohne_gefahrgut(self):
        lf = self.lieferung()
        self.assertFalse(S.lieferung_pruefen(lf).hat_gefahrgut)
        with self.assertRaisesMessage(GGFehler, "keine Gefahrgutpositionen"):
            S.papier_erzeugen(lf)


# ---------------------------------------------------------------- GoBD-Trigger

class TriggerTests(Basis):
    def test_sdb_version_unveraenderbar(self):
        self.gefahrgut()
        s = self.sdb()
        self.assertDbFehler(lambda: Sicherheitsdatenblatt.objects.filter(pk=s.pk).update(version="9"))
        self.assertDbFehler(lambda: Sicherheitsdatenblatt.objects.filter(pk=s.pk).update(
            gueltig_bis=self.heute + timedelta(days=999)))
        self.assertDbFehler(lambda: Sicherheitsdatenblatt.objects.filter(pk=s.pk).delete())

    def test_papier_festgeschrieben_nur_storno(self):
        self.gefahrgut()
        p = S.papier_erzeugen(self.lieferung())
        q = Befoerderungspapier.objects.filter(pk=p.pk)
        self.assertDbFehler(lambda: q.update(inhalt=p.inhalt.replace("BENZIN", "WASSER")))
        self.assertDbFehler(lambda: q.update(punkte=D("1")))
        self.assertDbFehler(lambda: q.update(status="STORNIERT"))            # ohne Grund
        self.assertDbFehler(lambda: q.delete())
        self.assertDbFehler(lambda: Befoerderungspapier.objects.create(
            nummer="GG-X", lieferung=p.lieferung, inhalt="{}", inhalt_sha256="0" * 64, dokument=p.dokument,
            pdf_sha256="a" * 64))
        S.papier_stornieren(p, "Test", benutzer=self.gg)
        self.assertDbFehler(lambda: q.update(status="ARCHIVIERT"))
        self.assertDbFehler(lambda: q.update(storno_grund="anders"))

    def test_protokoll_unveraenderbar_und_erp_pruefen_kennt_trigger(self):
        from apps.core.management.commands.erp_pruefen import PFLICHT_TRIGGER

        e = S.protokollieren(GGProtokoll.Aktion.UN, "UN 1203", "Test")
        self.assertDbFehler(lambda: GGProtokoll.objects.filter(pk=e.pk).update(text="x"))
        self.assertDbFehler(lambda: GGProtokoll.objects.filter(pk=e.pk).delete())
        for t in ("gg_sdb_unveraenderlich", "gg_papier_gobd", "gg_protokoll_unveraenderlich"):
            self.assertIn(t, PFLICHT_TRIGGER)
        with connection.cursor() as c:
            c.execute("SELECT count(*) FROM pg_trigger WHERE tgname LIKE 'gg\\_%%'")
            self.assertEqual(c.fetchone()[0], 3)


# ---------------------------------------------------------------- Paketversand (E1) und Etiketten (A2)

class VersandUndEtikettenTests(Basis):
    def test_versandsperre_ohne_freigabe(self):
        from apps.paketversand import services as PV
        from apps.paketversand.models import PaketversandFehler, Versandprotokoll

        self.gefahrgut()
        self.sdb()
        lf = VS.warenausgang_buchen(self.lieferung(menge=2), self.admin)
        erg = S.versand_pruefen(lf, self.dhl)
        self.assertTrue(erg.gesperrt)
        self.assertIn("keine Freigabe für Gefahrgut", erg.meldung)
        with self.assertRaisesMessage(PaketversandFehler, "Gefahrgut"):
            PV.sendung_anlegen(lf, self.dhl, [{"gewicht_kg": "2"}], self.admin)
        self.assertTrue(Versandprotokoll.objects.filter(lieferung=lf, text__icontains="Gefahrgut").exists())
        self.assertTrue(GGProtokoll.objects.filter(aktion=GGProtokoll.Aktion.SPERRE, bezug=lf.nummer).exists())
        self.assertEqual(PV.gefahrgut_hinweis(lf, self.dhl)[0], "SPERRE")
        with override_settings(ERP_GEFAHRGUT_VERSAND_SPERRE=False):
            self.assertEqual(S.versand_pruefen(lf, self.dhl).status, "WARNUNG")
        DienstleisterFreigabe.objects.create(dienstleister=self.dhl, lq_erlaubt=True)
        self.assertTrue(S.versand_pruefen(lf, self.dhl).gesperrt)          # LQ-Freigabe reicht nicht für ADR
        DienstleisterFreigabe.objects.filter(dienstleister=self.dhl).update(gefahrgut_erlaubt=True)
        self.assertEqual(S.versand_pruefen(lf, self.dhl).status, "OK")

    def test_lq_freigabe_und_sdb_warnung(self):
        self.gefahrgut(menge_je_einheit=D("1"), lq=True)
        lf = self.lieferung(menge=2)
        DienstleisterFreigabe.objects.create(dienstleister=self.dhl, lq_erlaubt=True)
        erg = S.versand_pruefen(lf, self.dhl)
        self.assertEqual(erg.status, "WARNUNG")                            # nur SDB fehlt
        self.assertIn("Sicherheitsdatenblatt", erg.meldung)
        self.assertEqual(S.versand_pruefen(self.lieferung(artikel=Artikel.objects.exclude(
            pk=self.f5000.pk).filter(art="HANDELSWARE").first() or self.f5000, menge=1), self.dhl).status,
            "WARNUNG" if not Artikel.objects.exclude(pk=self.f5000.pk).filter(art="HANDELSWARE").exists() else "OK")

    def test_etiketten_kontext_und_standardvorlagen(self):
        from apps.etiketten import daten as ED
        from apps.etiketten.models import Etikettenvorlage, Kontext

        g = self.gefahrgut()
        d = ED.aufloesen(Kontext.GEFAHRGUT, [g.pk], self.admin)[0]
        self.assertEqual((d["un_text"], d["klasse"], d["gefahrzettel_haupt"], d["tunnelcode"]),
                         ("UN 1203", "3", "3", "D/E"))
        self.assertEqual(d["umweltgefaehrdend"], "UMWELTGEFÄHRDEND")
        namen = set(Etikettenvorlage.objects.filter(kontext=Kontext.GEFAHRGUT).values_list("name", flat=True))
        self.assertTrue({"Gefahrzettel/UN-Kennzeichnung 100 × 100", "LQ-Kennzeichen 100 × 100"} <= namen, namen)
        self.client.force_login(self.admin)
        r = self.client.get(reverse("etiketten:drucken") + f"?kontext=GEFAHRGUT&ids={g.pk}")
        self.assertEqual(r.status_code, 200)


# ---------------------------------------------------------------- Rechte

class RechteTests(Basis):
    def test_pflegen_getrennt_von_lesen(self):
        from apps.core.permissions import hat_recht

        self.assertTrue(hat_recht(self.vertrieb, "gefahrgut", "lesen"))
        self.assertFalse(hat_recht(self.vertrieb, "gefahrgut", "aendern"))
        self.assertTrue(hat_recht(self.lagerist, "gefahrgut", "anlegen"))
        self.assertFalse(hat_recht(self.lagerist, "gefahrgut", "aendern"))
        self.assertTrue(all(hat_recht(self.gg, "gefahrgut", a) for a in ("lesen", "anlegen", "aendern", "loeschen")))

    def test_oberflaeche_403(self):
        g = self.gefahrgut()
        lf = self.lieferung()
        self.client.force_login(self.vertrieb)
        for name in ("index", "un", "artikel", "sdb", "lieferscheine", "papiere", "freigaben", "protokoll"):
            with self.subTest(name):
                self.assertEqual(self.client.get(reverse(f"gefahrgut:{name}")).status_code, 200)
        for url in (reverse("gefahrgut:un_neu"), reverse("gefahrgut:artikel_neu"), reverse("gefahrgut:sdb_neu"),
                    reverse("gefahrgut:un_import"), reverse("gefahrgut:artikel_bearbeiten", args=[g.pk])):
            with self.subTest(url):
                self.assertEqual(self.client.get(url).status_code, 403)
        self.assertEqual(self.client.post(reverse("gefahrgut:index")).status_code, 403)          # SDB-Prüfung
        self.assertEqual(self.client.post(reverse("gefahrgut:pruefung", args=[lf.pk])).status_code, 403)
        self.assertEqual(self.client.post(reverse("gefahrgut:freigaben"),
                                          {"dienstleister": self.dhl.pk}).status_code, 403)
        self.client.force_login(self.ohne)
        self.assertEqual(self.client.get(reverse("gefahrgut:index")).status_code, 403)
        # Lagerist darf Papier erzeugen, aber nicht stornieren
        self.client.force_login(self.lagerist)
        r = self.client.post(reverse("gefahrgut:pruefung", args=[lf.pk]))
        papier = Befoerderungspapier.objects.get(lieferung=lf)
        self.assertRedirects(r, reverse("gefahrgut:papier", args=[papier.pk]), fetch_redirect_response=False)
        self.assertEqual(self.client.post(reverse("gefahrgut:papier", args=[papier.pk]),
                                          {"grund": "x"}).status_code, 403)
        self.assertEqual(self.client.post(reverse("gefahrgut:artikel_entfernen", args=[g.pk])).status_code, 403)

    def test_pflege_ueber_oberflaeche(self):
        self.client.force_login(self.gg)
        un = UNNummer.objects.get(un_nummer="1090")
        r = self.client.post(reverse("gefahrgut:artikel_neu"), {
            "artikel": self.f5000.pk, "un_eintrag": un.pk, "uebernehmen": "on", "menge_je_einheit": "2",
            "mengeneinheit": "L", "verpackung": "Flasche", "aktiv": "on", "befoerderungskategorie": "2"})
        self.assertEqual(r.status_code, 302, getattr(r, "context", {}) and r.context["form"].errors)
        self.assertEqual(self.f5000.gefahrgut.un_nummer, "1090")
        r = self.client.post(reverse("gefahrgut:sdb_neu"), {
            "artikel": self.f5000.pk, "datei": SimpleUploadedFile("sdb.pdf", _pdf(), "application/pdf"),
            "version": "4.1", "ausgabedatum": (self.heute - timedelta(days=3)).isoformat(), "sprache": "de"})
        self.assertEqual(r.status_code, 302)
        self.assertTrue(Sicherheitsdatenblatt.objects.filter(artikel=self.f5000, version="4.1").exists())
        r = self.client.post(reverse("gefahrgut:freigaben"), {"dienstleister": self.dhl.pk,
                                                              "gefahrgut_erlaubt": "on"})
        self.assertEqual(r.status_code, 302)
        self.assertTrue(DienstleisterFreigabe.objects.get(dienstleister=self.dhl).gefahrgut_erlaubt)
        r = self.client.post(reverse("gefahrgut:un_import"), {"datei": SimpleUploadedFile(
            "u.csv", b"un_nummer;benennung;klasse;befoerderungskategorie\n9998;TEST;3;3\n1;X;3;3\n")})
        self.assertContains(r, "Zeile")
        self.assertTrue(UNNummer.objects.filter(un_nummer="9998").exists())

    def test_hilfe_zuordnung_und_rechtefilter(self):
        from apps.core import hilfe

        hilfe.neu_laden()
        self.assertEqual(hilfe.fuer_seite(self.gg, "gefahrgut:artikel").slug, "gefahrgut")
        self.assertIn("gefahrgut", {x.slug for x in hilfe.sichtbare(self.vertrieb)})
        self.assertNotIn("gefahrgut", {x.slug for x in hilfe.sichtbare(self.ohne)})


# ---------------------------------------------------------------- REST-API und Query-Budget

class ApiTests(Basis):
    def api(self, user):
        c = APIClient()
        c.force_authenticate(user)
        return c

    def test_listen_filter_pagination_und_400(self):
        c = self.api(self.vertrieb)
        r = c.get(f"{API}/un-nummern/", {"klasse": "3", "seitengroesse": 2})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(r.json()["results"]), 2)
        self.assertGreaterEqual(r.json()["count"], 5)
        self.assertTrue(all(x["klasse"] == "3" for x in r.json()["results"]))
        self.assertEqual(c.get(f"{API}/un-nummern/", {"verpackungsgruppe": "IV"}).status_code, 400)
        self.assertIn("1203", [x["un_nummer"] for x in c.get(f"{API}/un-nummern/", {"suche": "benzin"}).json()["results"]])

    def test_rechte_403(self):
        lf = self.lieferung()
        self.gefahrgut()
        daten = {"un_nummer": "2222", "benennung": "TEST", "klasse": "3", "befoerderungskategorie": 3}
        self.assertEqual(self.api(self.vertrieb).post(f"{API}/un-nummern/", daten, format="json").status_code, 403)
        self.assertEqual(self.api(self.lagerist).post(f"{API}/un-nummern/", daten, format="json").status_code, 403)
        self.assertEqual(self.api(self.gg).post(f"{API}/un-nummern/", daten, format="json").status_code, 201)
        self.assertEqual(self.api(self.ohne).get(f"{API}/artikel/").status_code, 403)
        self.assertEqual(self.api(self.vertrieb).post(f"{API}/papiere/", {"lieferung": lf.pk},
                                                      format="json").status_code, 403)
        r = self.api(self.lagerist).post(f"{API}/papiere/", {"lieferung": lf.pk}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(self.api(self.lagerist).post(f"{API}/papiere/{r.json()['id']}/stornieren/",
                                                      {"grund": "x"}, format="json").status_code, 403)
        self.assertEqual(self.api(self.vertrieb).post(f"{API}/punkte/", {"zeilen": [{"kategorie": 1, "menge": "1"}]},
                                                      format="json").status_code, 200)

    def test_ablauf_ueber_api(self):
        c = self.api(self.gg)
        un = UNNummer.objects.get(un_nummer="1263")
        r = c.post(f"{API}/artikel/", {"artikel": self.f5000.pk, "un_eintrag": un.pk, "menge_je_einheit": "10",
                                       "verpackung": "Eimer"}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual((r.json()["befoerderungstext"], r.json()["befoerderungskategorie"]),
                         ("UN 1263 FARBE, 3, III, (D/E)", 3))
        self.assertEqual(c.post(f"{API}/artikel/", {"artikel": self.f5000.pk, "un_eintrag": un.pk},
                                format="json").status_code, 400)
        r = c.patch(f"{API}/artikel/{r.json()['id']}/", {"lq": True}, format="json")   # 10 L > LQ 5 L
        self.assertEqual(r.status_code, 400)
        self.assertIn("menge_je_einheit", r.json())
        r = c.post(f"{API}/sdb/", {"artikel": self.f5000.pk, "version": "1", "ausgabedatum": "2018-03-01",
                                   "datei": SimpleUploadedFile("s.pdf", _pdf(), "application/pdf")},
                   format="multipart")
        self.assertEqual(r.status_code, 201, r.content)
        self.assertTrue(r.json()["veraltet"])
        self.assertEqual(c.get(f"{API}/sdb/status/", {"nur_warnungen": 1}).json()[0]["status"], "VERALTET")
        self.assertEqual(c.get(f"{API}/sdb/{r.json()['id']}/datei/").status_code, 200)
        self.assertEqual(c.get(f"{API}/sdb/", {"aktuell": "ja"}).json()["count"], 1)
        lf = self.lieferung(menge=10)                                    # 100 L Kat. 3 → 100 Punkte
        r = c.get(f"{API}/lieferscheine/{lf.pk}/pruefung/")
        self.assertEqual(r.status_code, 200)
        self.assertEqual((r.json()["ok"], r.json()["ergebnis"]["punkte"], r.json()["ergebnis"]["freistellung"]),
                         (True, "100.000", True))
        self.assertIn(lf.pk, [x["id"] for x in c.get(f"{API}/lieferscheine/").json()["results"]])
        r = c.post(f"{API}/papiere/", {"lieferung": lf.pk}, format="json")
        self.assertEqual(r.status_code, 201)
        pid = r.json()["id"]
        self.assertTrue(r.json()["inhalt_ok"])
        r = c.post(f"{API}/papiere/", {"lieferung": lf.pk}, format="json")
        self.assertEqual(r.status_code, 409)
        self.assertIn("fehler", r.json())
        self.assertEqual(c.get(f"{API}/papiere/{pid}/pdf/")["Content-Type"], "application/pdf")
        self.assertEqual(c.post(f"{API}/papiere/{pid}/stornieren/", {"grund": "Test"},
                                format="json").json()["status"], "STORNIERT")
        self.assertEqual(c.get(f"{API}/papiere/", {"status": "STORNIERT"}).json()["count"], 1)
        r = c.post(f"{API}/un-nummern/import/", {"datei": SimpleUploadedFile(
            "u.csv", b"un_nummer;benennung;klasse;befoerderungskategorie\n9997;TEST;3;3\nAB;X;3;3\n")},
            format="multipart")
        self.assertEqual((r.json()["angelegt"], r.json()["fehler"][0]["zeile"]), (1, 3))
        r = c.post(f"{API}/freigaben/", {"dienstleister": self.dhl.pk, "lq_erlaubt": True}, format="json")
        self.assertEqual(r.status_code, 201)
        self.assertGreaterEqual(c.get(f"{API}/protokoll/", {"aktion": "FREIGABE"}).json()["count"], 1)
        r = c.post(f"{API}/punkte/", {"zeilen": [{"kategorie": 2, "menge": "100"}, {"kategorie": 3, "menge": "300"}]},
                   format="json")
        self.assertEqual((r.json()["punkte"], r.json()["freistellung"]), ("600.000", True))

    def test_query_budget_listen_und_api(self):
        artikel = list(Artikel.objects.order_by("pk")[:6])
        for i, a in enumerate(artikel):
            self.gefahrgut(artikel=a, un=["1203", "1090", "1263", "1170", "1789", "1824"][i])
            self.sdb(artikel=a, version="1", ausgabedatum=date(2020, 1, 1) if i % 2 else self.heute)
        for _ in range(3):
            S.papier_erzeugen(self.lieferung(menge=2, artikel=artikel[0]))
        for dl in __import__("apps.paketversand.models", fromlist=["x"]).Versanddienstleister.objects.all()[:3]:
            DienstleisterFreigabe.objects.get_or_create(dienstleister=dl)
        self.client.force_login(self.gg)
        api = self.api(self.gg)
        seiten = ("index", "un", "artikel", "sdb", "lieferscheine", "papiere", "freigaben", "protokoll")
        urls = [reverse(f"gefahrgut:{n}") for n in seiten]
        urls.append(reverse("gefahrgut:sdb_versionen", args=[artikel[0].pk]))
        api_urls = [f"{API}/{n}/" for n in ("un-nummern", "artikel", "sdb", "lieferscheine", "papiere", "freigaben",
                                            "protokoll", "sdb/status")]
        for url in urls + api_urls:
            client = api if url.startswith("/api/") else self.client
            client.get(url)                                              # Caches (Rechte/Menü) aufwärmen
            with self.subTest(url), CaptureQueriesContext(connection) as ctx:
                self.assertEqual(client.get(url).status_code, 200)
            self.assertLessEqual(len(ctx), 15, f"{url}: {len(ctx)} Queries")

