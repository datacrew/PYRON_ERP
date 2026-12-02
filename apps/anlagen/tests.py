"""Tests Anlagen & Investitionsplanung (P3 Feature 2): AfA-Berechnung (linear, degressiv mit Wechsel, GWG,
Sammelposten, Übernahme), AfA-Lauf mit Nachholung und Storno, Abgang, GoBD-Trigger, Investitionsworkflow mit
Vier-Augen-Prinzip, Anlagenspiegel/Budget, Rechte, Oberfläche, API, Berichte, Widget und Query-Budget."""
from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.db import connection, transaction
from django.db.utils import InternalError
from django.test import SimpleTestCase, TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from apps.core.models import Rolle
from apps.core.performance import BUDGET_QUERIES_LISTE
from apps.fibu import services as fibu

from . import afa, auswertung, services
from .models import AfaLauf, AfaPosition, Anlage, Anlagenklasse, AnlagenFehler, Anlagenprotokoll, Investition, Methode

D = Decimal
HEUTE = timezone.localdate()


def monat_vor(d, n=1):
    for _ in range(n):
        d = (d.replace(day=1) - timedelta(days=1)).replace(day=1)
    return d.replace(day=1)


VM = monat_vor(HEUTE)          # Vormonat – letzter buchbarer Monat
VVM = monat_vor(HEUTE, 2)
A0 = monat_vor(HEUTE, 3)       # Anschaffung drei Monate vor dem aktuellen Monat


def probe(**kw):
    werte = dict(anschaffungskosten=D("12000"), anschaffungsdatum=date(2026, 3, 15), methode="LINEAR",
                 nutzungsdauer_monate=60, degressiv_satz=None, uebernahme_bis=None, afa_uebernahme=D("0"),
                 abgangsdatum=None, afa_bis=None)
    werte.update(kw)
    return SimpleNamespace(**werte)


# ---------------------------------------------------------------- AfA-Berechnung (ohne Datenbank)

class AfaBerechnungTests(SimpleTestCase):
    def test_linear_pro_rata_monatsgenau(self):
        p = afa.plan(probe())
        self.assertEqual(len(p), 60)
        self.assertEqual((p[0].jahr, p[0].monat, p[0].betrag), (2026, 3, D("200.00")))
        self.assertEqual(afa.jahreswerte(probe())[2026], D("2000.00"))   # März–Dezember = 10 Monate
        self.assertEqual(sum(r.betrag for r in p), D("12000.00"))

    def test_rundung_geht_exakt_auf(self):
        p = afa.plan(probe(anschaffungskosten=D("1000"), nutzungsdauer_monate=36))
        self.assertEqual(sum(r.betrag for r in p), D("1000.00"))
        self.assertEqual({r.betrag for r in p}, {D("27.78"), D("27.77")})

    @override_settings(ERP_ANLAGEN_ERINNERUNGSWERT=1)
    def test_erinnerungswert(self):
        p = afa.plan(probe())
        self.assertEqual(sum(r.betrag for r in p), D("11999.00"))

    def test_degressiv_mit_wechsel_zu_linear(self):
        a = probe(anschaffungskosten=D("100000"), anschaffungsdatum=date(2025, 7, 10), methode="DEGRESSIV",
                  nutzungsdauer_monate=120, degressiv_satz=D("30"))
        werte = afa.jahreswerte(a)
        self.assertEqual(werte[2025], D("15000.00"))       # 30 % × 6/12
        self.assertEqual(werte[2026], D("25500.00"))       # 30 % von 85.000
        p = afa.plan(a)
        self.assertEqual(sum(r.betrag for r in p), D("100000.00"))
        self.assertEqual(p[-1].index, afa.mi(date(2025, 7, 1)) + 119)
        # nach dem Wechsel gleichbleibende lineare Raten
        letzte = [r.betrag for r in p[-12:]]
        self.assertLessEqual(max(letzte) - min(letzte), D("0.01"))
        self.assertLess(werte[2034], werte[2026])

    def test_degressiv_hoechstsaetze(self):
        self.assertEqual(afa.degressiv_hoechstsatz(date(2026, 1, 5), 60), D("30.00"))     # 3 × 20 % → max. 30 %
        self.assertEqual(afa.degressiv_hoechstsatz(date(2025, 8, 1), 180), D("20.00"))    # 3 × 6,67 %
        self.assertEqual(afa.degressiv_hoechstsatz(date(2024, 6, 1), 120), D("20.00"))    # 2 × 10 %
        self.assertIsNone(afa.degressiv_hoechstsatz(date(2028, 1, 1), 120))
        self.assertIsNone(afa.degressiv_hoechstsatz(date(2023, 6, 1), 120))

    def test_gwg_und_sammelposten(self):
        p = afa.plan(probe(anschaffungskosten=D("749"), methode="GWG", nutzungsdauer_monate=0))
        self.assertEqual([(r.jahr, r.monat, r.betrag) for r in p], [(2026, 3, D("749.00"))])
        p = afa.plan(probe(anschaffungskosten=D("600"), anschaffungsdatum=date(2026, 5, 2), methode="SAMMELPOSTEN"))
        self.assertEqual([(r.jahr, r.monat, r.betrag) for r in p], [(j, 12, D("120.00")) for j in range(2026, 2031)])

    def test_uebernahme_aus_altsystem(self):
        a = probe(anschaffungskosten=D("42000"), anschaffungsdatum=date(2024, 5, 6), nutzungsdauer_monate=72,
                  uebernahme_bis=date(2025, 12, 31), afa_uebernahme=D("11666.67"))
        p = afa.plan(a)
        self.assertEqual((p[0].jahr, p[0].monat), (2026, 1))
        self.assertEqual(len(p), 52)
        self.assertEqual(sum(r.betrag for r in p), D("30333.33"))
        # Nutzungsdauer bei Übernahme schon abgelaufen → Restbuchwert sofort
        p = afa.plan(probe(anschaffungsdatum=date(2015, 1, 1), uebernahme_bis=date(2025, 12, 31),
                           afa_uebernahme=D("11000")))
        self.assertEqual([(r.jahr, r.monat, r.betrag) for r in p], [(2026, 1, D("1000.00"))])

    def test_abgang_und_faellig(self):
        self.assertEqual(len(afa.plan(probe(abgangsdatum=date(2026, 5, 31)))), 3)
        a = probe(afa_bis=date(2026, 4, 30))
        self.assertEqual([r.monat for r in afa.faellig(a, afa.mi(date(2026, 6, 1)))], [5, 6])

    def test_plausibilitaet(self):
        felder = lambda **kw: [f for f, _ in afa.pruefen(probe(**kw))]  # noqa: E731
        self.assertEqual(felder(), [])
        self.assertIn("methode", felder(methode="GWG", anschaffungskosten=D("801")))
        self.assertIn("methode", felder(methode="SAMMELPOSTEN", anschaffungskosten=D("1200")))
        self.assertIn("nutzungsdauer_monate", felder(nutzungsdauer_monate=0))
        self.assertIn("methode", felder(methode="DEGRESSIV", anschaffungsdatum=date(2028, 2, 1), degressiv_satz=D("20")))
        self.assertIn("degressiv_satz", felder(methode="DEGRESSIV", degressiv_satz=D("35")))
        self.assertIn("uebernahme_bis", felder(afa_uebernahme=D("100")))
        self.assertIn("uebernahme_bis", felder(uebernahme_bis=date(2026, 1, 31)))
        self.assertIn("anschaffungskosten", felder(anschaffungskosten=D("0")))

    @override_settings(ERP_ANLAGEN_DEGRESSIV_FREI=True)
    def test_degressiv_frei(self):
        self.assertEqual(afa.pruefen(probe(methode="DEGRESSIV", anschaffungsdatum=date(2028, 2, 1),
                                           degressiv_satz=D("20"))), [])


# ---------------------------------------------------------------- Basis mit Datenbank

class Basis(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("erp_grunddaten", verbosity=0)
        for jahr in {A0.year, VM.year, HEUTE.year}:
            fibu.geschaeftsjahr_anlegen(jahr)
        U = get_user_model()
        cls.admin = U.objects.create_superuser("anl_admin", "a@example.invalid", "geheim12345")

        def benutzer(name, rolle):
            u = U.objects.create_user(name, f"{name}@example.invalid", "geheim12345")
            Rolle.objects.get(name=rolle).benutzer.add(u)
            return u

        cls.buchhaltung = benutzer("anl_buchhaltung", "Buchhaltung")
        cls.leitung = benutzer("anl_leitung", "Leitung")
        cls.vertrieb = benutzer("anl_vertrieb", "Vertrieb")
        cls.gast = benutzer("anl_gast", "Nur Lesen")
        cls.k = {k.code: k for k in Anlagenklasse.objects.select_related("bestandskonto", "afa_konto")}

    def anlage(self, **kw):
        kw.setdefault("klasse", self.k["MASCHINEN"])
        kw.setdefault("bezeichnung", "Testmaschine")
        kw.setdefault("anschaffungsdatum", A0.replace(day=15))
        kw.setdefault("anschaffungskosten", D("12000.00"))
        kw.setdefault("nutzungsdauer_monate", 60)
        return services.anlage_anlegen(self.buchhaltung, **kw)

    def investition(self, **kw):
        kw.setdefault("titel", "Testinvestition")
        kw.setdefault("jahr", HEUTE.year)
        kw.setdefault("planbetrag", D("10000.00"))
        kw.setdefault("kostenstelle", "1000")
        kw.setdefault("klasse", self.k["MASCHINEN"])
        return services.investition_anlegen(self.buchhaltung, **kw)


# ---------------------------------------------------------------- Grunddaten / Anlegen

class AnlegenTests(Basis):
    def test_standardklassen_und_konten(self):
        self.assertEqual(set(self.k), {"SOFTWARE", "MASCHINEN", "PKW", "BGA", "EDV", "BUERO", "GWG", "SAMMEL"})
        self.assertEqual((self.k["MASCHINEN"].bestandskonto.nummer, self.k["MASCHINEN"].nutzungsdauer_monate),
                         ("0210", 120))
        self.assertEqual(self.k["SOFTWARE"].afa_konto.nummer, "4822")
        self.assertEqual(services.grunddaten_anlegen(), 0)        # idempotent

    def test_vorbelegung_aus_klasse_und_gwg_automatik(self):
        a = self.anlage(nutzungsdauer_monate=0, anschaffungskosten=D("900"), klasse=self.k["BGA"])
        self.assertEqual((a.methode, a.nutzungsdauer_monate, a.bestandskonto.nummer), (Methode.LINEAR, 120, "0400"))
        self.assertTrue(a.inventarnummer.startswith("ANL-"))
        g = self.anlage(anschaffungskosten=D("800.00"), klasse=self.k["EDV"])
        self.assertEqual((g.methode, g.nutzungsdauer_monate), (Methode.GWG, 0))
        self.assertEqual(services.afa_konto(g).nummer, "4855")
        s = self.anlage(anschaffungskosten=D("600"), klasse=self.k["SAMMEL"], methode=Methode.SAMMELPOSTEN)
        self.assertEqual((s.nutzungsdauer_monate, services.afa_konto(s).nummer), (60, "4862"))
        self.assertTrue(Anlagenprotokoll.objects.filter(anlage=a, aktion=Anlagenprotokoll.Aktion.ANGELEGT).exists())

    def test_degressiv_satz_automatisch(self):
        a = self.anlage(methode=Methode.DEGRESSIV, anschaffungsdatum=date(2026, 1, 10), nutzungsdauer_monate=120)
        self.assertEqual(a.degressiv_satz, D("30.00"))

    def test_validierung(self):
        with self.assertRaises(ValidationError):
            services.anlage_anlegen(self.buchhaltung, bezeichnung="ohne Klasse", anschaffungsdatum=A0,
                                    anschaffungskosten=D("100"))
        with self.assertRaises(ValidationError) as cm:
            self.anlage(methode=Methode.GWG, anschaffungskosten=D("5000"))
        self.assertIn("methode", cm.exception.message_dict)

    def test_uebernahme_altanlage(self):
        a = self.anlage(klasse=self.k["PKW"], anschaffungsdatum=date(2020, 1, 1), nutzungsdauer_monate=72,
                        anschaffungskosten=D("36000"), uebernahme_bis=date(2023, 12, 15), afa_uebernahme=D("24000"))
        self.assertEqual((a.afa_bis, a.afa_kumuliert, a.buchwert), (date(2023, 12, 31), D("24000.00"), D("12000.00")))


# ---------------------------------------------------------------- AfA-Lauf

class AfaLaufTests(Basis):
    def test_buchung_mit_nachholung(self):
        a = self.anlage()
        zeilen = services.vorschau(VM.year, VM.month)
        self.assertEqual([(z.anlage, z.monate, z.betrag) for z in zeilen], [(a, 3, D("600.00"))])
        lauf = services.afa_buchen(VM.year, VM.month, self.buchhaltung)
        self.assertEqual((lauf.summe, lauf.anzahl, lauf.status), (D("600.00"), 1, AfaLauf.Status.GEBUCHT))
        b = lauf.buchung
        self.assertEqual(b.belegdatum, afa.monatsende(VM.year, VM.month))
        soll = {z.konto.nummer: z.soll for z in b.zeilen.all() if z.soll}
        haben = {z.konto.nummer: z.haben for z in b.zeilen.all() if z.haben}
        self.assertEqual((soll, haben), ({"4830": D("600.00")}, {"0210": D("600.00")}))
        a.refresh_from_db()
        self.assertEqual((a.afa_bis, a.afa_kumuliert, a.buchwert),
                         (afa.monatsende(VM.year, VM.month), D("600.00"), D("11400.00")))
        p = lauf.positionen.get()
        self.assertEqual((p.von, p.betrag, p.buchwert_nachher), (A0, D("600.00"), D("11400.00")))
        self.assertEqual(services.vorschau(VM.year, VM.month), [])
        with self.assertRaisesMessage(AnlagenFehler, "bereits"):
            services.afa_buchen(VM.year, VM.month, self.buchhaltung)

    def test_gruppierung_je_kontenpaar_und_gwg(self):
        self.anlage()
        self.anlage(anschaffungskosten=D("500"), klasse=self.k["EDV"])
        lauf = services.afa_buchen(VM.year, VM.month, self.buchhaltung)
        self.assertEqual(lauf.summe, D("1100.00"))
        self.assertEqual(lauf.buchung.zeilen.count(), 4)
        self.assertEqual(lauf.buchung.zeilen.filter(konto__nummer="4855").get().soll, D("500.00"))

    def test_keine_zukunft_kein_leerlauf(self):
        n = HEUTE.replace(day=28) + timedelta(days=5)  # erster Tag im Folgemonat
        with self.assertRaisesMessage(AnlagenFehler, "zukünftigen"):
            services.afa_buchen(n.year, n.month, self.buchhaltung)
        with self.assertRaisesMessage(AnlagenFehler, "keine AfA fällig"):
            services.afa_buchen(VM.year, VM.month, self.buchhaltung)

    def test_storno_nur_letzter_lauf(self):
        a = self.anlage()
        l1 = services.afa_buchen(VVM.year, VVM.month, self.buchhaltung)
        l2 = services.afa_buchen(VM.year, VM.month, self.buchhaltung)
        self.assertEqual((l1.summe, l2.summe), (D("400.00"), D("200.00")))
        with self.assertRaisesMessage(AnlagenFehler, "letzte"):
            services.afa_stornieren(l1, self.buchhaltung, grund="Test")
        with self.assertRaisesMessage(AnlagenFehler, "Stornogrund"):
            services.afa_stornieren(l2, self.buchhaltung)
        services.afa_stornieren(l2, self.buchhaltung, grund="Falscher Monat")
        l2.refresh_from_db()
        a.refresh_from_db()
        self.assertEqual((l2.status, a.afa_kumuliert, a.afa_bis),
                         (AfaLauf.Status.STORNIERT, D("400.00"), afa.monatsende(VVM.year, VVM.month)))
        self.assertIsNotNone(l2.storno_buchung)
        with self.assertRaisesMessage(AnlagenFehler, "bereits storniert"):
            services.afa_stornieren(l2, self.buchhaltung, grund="x")
        services.afa_stornieren(l1, self.buchhaltung, grund="Neu rechnen")
        a.refresh_from_db()
        self.assertEqual((a.afa_kumuliert, a.afa_bis), (D("0.00"), None))
        # nach Storno erneut buchbar
        self.assertEqual(services.afa_buchen(VM.year, VM.month, self.buchhaltung).summe, D("600.00"))

    def test_faelliger_monat(self):
        self.assertEqual(services.faelliger_monat(HEUTE), (VM.year, VM.month))
        self.anlage()
        services.afa_buchen(VM.year, VM.month, self.buchhaltung)
        self.assertIsNone(services.faelliger_monat(HEUTE))

    def test_bewertungsfelder_nach_afa_gesperrt(self):
        a = self.anlage()
        services.anlage_bearbeiten(a, {"anschaffungskosten": D("12600.00")}, self.buchhaltung)
        a.refresh_from_db()
        self.assertEqual(a.anschaffungskosten, D("12600.00"))
        services.afa_buchen(VM.year, VM.month, self.buchhaltung)
        with self.assertRaisesMessage(AnlagenFehler, "gesperrt"):
            services.anlage_bearbeiten(a, {"anschaffungskosten": D("13000.00")}, self.buchhaltung)
        services.anlage_bearbeiten(a, {"standort": "Halle 2"}, self.buchhaltung)
        a.refresh_from_db()
        self.assertEqual(a.standort, "Halle 2")


# ---------------------------------------------------------------- Abgang

class AbgangTests(Basis):
    def test_abgang_mit_storno(self):
        a = self.anlage()
        datum = VM.replace(day=15)
        self.assertEqual(services.abgang_vorschau(a, datum), (D("600.00"), D("11400.00")))
        services.abgang_buchen(a, datum, Anlage.Abgangsart.VERKAUF, D("9000"), self.buchhaltung, bemerkung="Käufer X")
        a.refresh_from_db()
        self.assertEqual((a.status, a.abgang_afa, a.abgang_restbuchwert, a.erloes, a.buchwert),
                         (Anlage.Status.ABGEGANGEN, D("600.00"), D("11400.00"), D("9000.00"), D("0.00")))
        zeilen = {(z.konto.nummer, z.soll, z.haben) for z in a.abgang_buchung.zeilen.all()}
        self.assertIn(("2310", D("11400.00"), D("0.00")), zeilen)
        self.assertIn(("4830", D("600.00"), D("0.00")), zeilen)
        self.assertEqual(services.vorschau(VM.year, VM.month), [])
        with self.assertRaisesMessage(AnlagenFehler, "bereits abgegangen"):
            services.abgang_buchen(a, datum, Anlage.Abgangsart.VERKAUF)
        with self.assertRaisesMessage(AnlagenFehler, "Stornogrund"):
            services.abgang_stornieren(a, self.buchhaltung)
        services.abgang_stornieren(a, self.buchhaltung, grund="Verkauf geplatzt")
        a.refresh_from_db()
        self.assertEqual((a.status, a.afa_kumuliert, a.afa_bis, a.abgang_buchung), (Anlage.Status.AKTIV, D("0.00"),
                                                                                     None, None))

    def test_abgang_pruefungen(self):
        a = self.anlage()
        services.afa_buchen(VM.year, VM.month, self.buchhaltung)
        with self.assertRaisesMessage(AnlagenFehler, "bereits bis"):
            services.abgang_buchen(a, VVM.replace(day=10), Anlage.Abgangsart.VERSCHROTTUNG)
        with self.assertRaisesMessage(AnlagenFehler, "Zukunft"):
            services.abgang_buchen(a, HEUTE + timedelta(days=1), Anlage.Abgangsart.VERSCHROTTUNG)
        with self.assertRaisesMessage(AnlagenFehler, "vor der Anschaffung"):
            services.abgang_buchen(a, A0 - timedelta(days=1), Anlage.Abgangsart.VERSCHROTTUNG)
        # AfA-Lauf mit abgegangener Anlage nicht stornierbar
        services.abgang_buchen(a, HEUTE, Anlage.Abgangsart.VERSCHROTTUNG)
        with self.assertRaisesMessage(AnlagenFehler, "abgegangen"):
            services.afa_stornieren(AfaLauf.objects.get(), self.buchhaltung, grund="x")

    def test_sammelposten_kein_einzelabgang(self):
        s = self.anlage(anschaffungskosten=D("600"), klasse=self.k["SAMMEL"], methode=Methode.SAMMELPOSTEN)
        with self.assertRaisesMessage(AnlagenFehler, "Sammelposten"):
            services.abgang_buchen(s, HEUTE, Anlage.Abgangsart.VERSCHROTTUNG)


# ---------------------------------------------------------------- GoBD

class GoBDTests(Basis):
    def test_trigger(self):
        self.anlage()
        lauf = services.afa_buchen(VM.year, VM.month, self.buchhaltung)
        pos = AfaPosition.objects.get()
        prot = Anlagenprotokoll.objects.first()
        for sql, pk in [("UPDATE anlagen_afaposition SET betrag = 0 WHERE id = %s", pos.pk),
                        ("DELETE FROM anlagen_afaposition WHERE id = %s", pos.pk),
                        ("UPDATE anlagen_anlagenprotokoll SET text = 'x' WHERE id = %s", prot.pk),
                        ("DELETE FROM anlagen_anlagenprotokoll WHERE id = %s", prot.pk),
                        ("UPDATE anlagen_afalauf SET summe = 1 WHERE id = %s", lauf.pk),
                        ("DELETE FROM anlagen_afalauf WHERE id = %s", lauf.pk)]:
            with self.subTest(sql=sql), self.assertRaises(InternalError), transaction.atomic():
                with connection.cursor() as cur:
                    cur.execute(sql, [pk])
        services.afa_stornieren(lauf, self.buchhaltung, grund="Test")
        with self.assertRaises(InternalError), transaction.atomic():
            with connection.cursor() as cur:
                cur.execute("UPDATE anlagen_afalauf SET status = 'GEBUCHT' WHERE id = %s", [lauf.pk])


# ---------------------------------------------------------------- Investitionen

class InvestitionTests(Basis):
    def test_workflow_mit_vier_augen(self):
        inv = self.investition()
        self.assertTrue(inv.nummer.startswith(f"IP-{HEUTE.year}-"))
        with self.assertRaisesMessage(AnlagenFehler, "Vier-Augen"):
            services.investition_status(inv, "genehmigen", self.buchhaltung)
        with self.assertRaisesMessage(AnlagenFehler, "genehmigte"):
            self.anlage(investition=inv)
        services.investition_status(inv, "genehmigen", self.leitung)
        inv.refresh_from_db()
        self.assertEqual((inv.status, inv.genehmigt_von), (Investition.Status.GENEHMIGT, self.leitung))
        with self.assertRaisesMessage(AnlagenFehler, "Geplant"):
            services.investition_bearbeiten(inv, {"planbetrag": D("1")}, self.buchhaltung)
        with self.assertRaisesMessage(AnlagenFehler, "Grund"):
            services.investition_status(inv, "zurueckstellen", self.leitung)
        with self.assertRaisesMessage(AnlagenFehler, "Anlage"):
            services.investition_status(inv, "aktivieren", self.buchhaltung)
        services.investition_status(inv, "bestellt", self.buchhaltung)
        a = self.anlage(investition=inv)
        inv.refresh_from_db()
        self.assertEqual(inv.status, Investition.Status.AKTIVIERT)
        self.assertEqual(services.investitionen_mit_ist(Investition.objects.filter(pk=inv.pk)).get().ist,
                         a.anschaffungskosten)
        with self.assertRaises(AnlagenFehler):
            services.investition_status(inv, "verwerfen", self.leitung, grund="x")

    def test_zurueckstellen_verwerfen_wiederaufnehmen(self):
        inv = self.investition()
        services.investition_status(inv, "genehmigen", self.leitung)
        services.investition_status(inv, "zurueckstellen", self.leitung, grund="Budget")
        inv.refresh_from_db()
        self.assertEqual((inv.status, inv.genehmigt_von), (Investition.Status.GEPLANT, None))
        services.investition_bearbeiten(inv, {"planbetrag": D("8000")}, self.buchhaltung)
        services.investition_status(inv, "verwerfen", self.leitung, grund="nicht nötig")
        services.investition_status(inv, "wiederaufnehmen", self.leitung)
        inv.refresh_from_db()
        self.assertEqual((inv.status, inv.planbetrag), (Investition.Status.GEPLANT, D("8000.00")))
        self.assertEqual(inv.protokoll.filter(aktion=Anlagenprotokoll.Aktion.STATUS).count(), 4)

    @override_settings(ERP_ANLAGEN_VIER_AUGEN=False)
    def test_ohne_vier_augen(self):
        inv = self.investition()
        self.assertEqual(services.investition_status(inv, "genehmigen", self.buchhaltung).status,
                         Investition.Status.GENEHMIGT)

    def test_validierung(self):
        with self.assertRaises(ValidationError):
            self.investition(planbetrag=D("0"))
        with self.assertRaises(ValidationError):
            self.investition(jahr=1990)

    def test_budget_spiegel_und_plan_afa(self):
        inv = self.investition()
        self.investition(kostenstelle="2000", planbetrag=D("5000"))
        verworfen = self.investition(kostenstelle="2000", planbetrag=D("99999"))
        services.investition_status(verworfen, "verwerfen", self.leitung, grund="x")
        services.investition_status(inv, "genehmigen", self.leitung)
        self.anlage(investition=inv)
        budget = {z["kostenstelle"]: z for z in auswertung.budget_je_kostenstelle(HEUTE.year)}
        self.assertEqual((budget["1000"]["plan"], budget["1000"]["genehmigt"], budget["1000"]["ist"],
                          budget["1000"]["rest"], budget["1000"]["ueberschritten"]),
                         (D("10000.00"), D("10000.00"), D("12000.00"), D("-2000.00"), True))
        self.assertEqual((budget["2000"]["plan"], budget["2000"]["genehmigt"], budget["2000"]["anzahl"]),
                         (D("5000.00"), D("0.00"), 1))
        services.afa_buchen(VM.year, VM.month, self.buchhaltung)
        zeilen, summe = auswertung.anlagenspiegel(VM.year)
        self.assertEqual((summe["ak_ende"], summe["kum_ende"], summe["bw_ende"], summe["anzahl"]),
                         (D("12000.00"), D("600.00"), D("11400.00"), 1))
        self.assertEqual(zeilen[0]["klasse"], self.k["MASCHINEN"])
        nj = HEUTE.year + 1
        self.investition(jahr=nj, monat=1, planbetrag=D("12000"))
        # 1.200 € aus der neuen Investition + 500 € aus der offenen Investition KS 2000 (5.000 €/120 Monate × 12)
        self.assertEqual(auswertung.plan_afa(nj, 1), [{"jahr": nj, "betrag": D("1700.00")}])

    def test_spiegel_abgang_und_uebernahme(self):
        j = HEUTE.year
        alt = self.anlage(klasse=self.k["PKW"], anschaffungsdatum=date(j - 3, 1, 1), anschaffungskosten=D("36000"),
                          nutzungsdauer_monate=72, uebernahme_bis=date(j - 1, 12, 31), afa_uebernahme=D("18000"))
        services.abgang_buchen(alt, VM.replace(day=10), Anlage.Abgangsart.VERKAUF, benutzer=self.buchhaltung)
        _, s = auswertung.anlagenspiegel(j)
        monate = VM.month
        afa_jahr = D("500.00") * monate
        self.assertEqual((s["ak_anfang"], s["abgang"], s["ak_ende"], s["kum_anfang"], s["afa_jahr"], s["afa_abgang"],
                          s["kum_ende"], s["bw_anfang"], s["bw_ende"]),
                         (D("36000.00"), D("36000.00"), D("0.00"), D("18000.00"), afa_jahr, D("18000.00") + afa_jahr,
                          D("0.00"), D("18000.00"), D("0.00")))


# ---------------------------------------------------------------- Oberfläche und Rechte

class OberflaecheTests(Basis):
    def test_seiten(self):
        a = self.anlage()
        lauf = services.afa_buchen(VM.year, VM.month, self.buchhaltung)
        inv = self.investition()
        self.client.force_login(self.buchhaltung)
        for url in [reverse("anlagen:index"), reverse("anlagen:index") + "?status=alle&q=Test&klasse=1",
                    reverse("anlagen:anlage_neu"), reverse("anlagen:anlage_neu") + f"?investition={inv.pk}",
                    reverse("anlagen:anlage", args=[a.pk]), reverse("anlagen:anlage_bearbeiten", args=[a.pk]),
                    reverse("anlagen:afa"), reverse("anlagen:afa") + f"?jahr={VM.year}&monat={VM.month}",
                    reverse("anlagen:afa_lauf", args=[lauf.pk]), reverse("anlagen:spiegel"),
                    reverse("anlagen:spiegel") + f"?jahr={VM.year}", reverse("anlagen:klassen"),
                    reverse("anlagen:investitionen"), reverse("anlagen:investitionen") + "?status=GEPLANT",
                    reverse("anlagen:investition_neu"), reverse("anlagen:investition", args=[inv.pk]),
                    reverse("anlagen:investition_bearbeiten", args=[inv.pk])]:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)
        self.assertContains(self.client.get(reverse("anlagen:anlage", args=[a.pk])), a.inventarnummer)

    def test_anlegen_afa_abgang_per_formular(self):
        self.client.force_login(self.buchhaltung)
        r = self.client.post(reverse("anlagen:anlage_neu"), {
            "bezeichnung": "Formularmaschine", "klasse": self.k["MASCHINEN"].pk, "anschaffungsdatum": A0.isoformat(),
            "anschaffungskosten": "12000", "nutzungsdauer_monate": "60", "methode": ""})
        a = Anlage.objects.get(bezeichnung="Formularmaschine")
        self.assertRedirects(r, reverse("anlagen:anlage", args=[a.pk]))
        self.assertEqual((a.methode, a.nutzungsdauer_monate), (Methode.LINEAR, 60))
        r = self.client.post(reverse("anlagen:anlage_neu"), {"bezeichnung": "Fehler", "klasse": self.k["EDV"].pk,
                                                             "anschaffungsdatum": A0.isoformat(),
                                                             "anschaffungskosten": "5000", "methode": "GWG"})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "GWG")
        r = self.client.post(reverse("anlagen:afa_buchen"), {"jahr": VM.year, "monat": VM.month})
        lauf = AfaLauf.objects.get()
        self.assertRedirects(r, reverse("anlagen:afa_lauf", args=[lauf.pk]))
        self.client.post(reverse("anlagen:afa_storno", args=[lauf.pk]), {"grund": "Formulartest"})
        lauf.refresh_from_db()
        self.assertEqual(lauf.status, AfaLauf.Status.STORNIERT)
        self.client.post(reverse("anlagen:anlage_abgang", args=[a.pk]), {
            "datum": HEUTE.isoformat(), "abgangsart": "VERSCHROTTUNG", "erloes": ""})
        a.refresh_from_db()
        self.assertEqual(a.status, Anlage.Status.ABGEGANGEN)
        self.client.post(reverse("anlagen:abgang_storno", args=[a.pk]), {"grund": "Irrtum"})
        a.refresh_from_db()
        self.assertEqual(a.status, Anlage.Status.AKTIV)
        self.assertEqual(self.client.get(reverse("anlagen:afa_buchen")).status_code, 405)

    def test_investition_per_formular(self):
        self.client.force_login(self.buchhaltung)
        r = self.client.post(reverse("anlagen:investition_neu"), {
            "titel": "Neue Presse", "jahr": HEUTE.year + 1, "kostenstelle": "1000", "planbetrag": "50000",
            "prioritaet": "1", "klasse": self.k["MASCHINEN"].pk})
        inv = Investition.objects.get(titel="Neue Presse")
        self.assertRedirects(r, reverse("anlagen:investition", args=[inv.pk]))
        self.client.post(reverse("anlagen:investition_aktion", args=[inv.pk, "genehmigen"]))
        inv.refresh_from_db()
        self.assertEqual(inv.status, Investition.Status.GEPLANT)           # Vier-Augen
        self.client.force_login(self.leitung)
        self.client.post(reverse("anlagen:investition_aktion", args=[inv.pk, "genehmigen"]))
        inv.refresh_from_db()
        self.assertEqual(inv.status, Investition.Status.GENEHMIGT)
        self.client.post(reverse("anlagen:investition_aktion", args=[inv.pk, "gibtsnicht"]))

    def test_rechte_navigation(self):
        self.client.force_login(self.vertrieb)
        self.assertEqual(self.client.get(reverse("anlagen:index")).status_code, 403)
        self.assertNotContains(self.client.get("/"), reverse("anlagen:index"))
        self.client.force_login(self.gast)
        r = self.client.get(reverse("anlagen:index"))
        self.assertEqual(r.status_code, 200)
        self.assertNotContains(r, reverse("anlagen:anlage_neu"))
        self.assertEqual(self.client.get(reverse("anlagen:anlage_neu")).status_code, 403)
        self.assertEqual(self.client.post(reverse("anlagen:afa_buchen"), {"jahr": VM.year, "monat": VM.month})
                         .status_code, 403)
        self.client.force_login(self.leitung)                              # Leitung: lesen + freigeben
        self.assertEqual(self.client.get(reverse("anlagen:anlage_neu")).status_code, 403)

    def test_freigaben_suche_widget_berichte(self):
        from apps.reporting import registry
        from apps.reporting.filter import bereinigen

        a = self.anlage(bezeichnung="Abkantpresse Suche")
        inv = self.investition(titel="Genehmigungsfall")
        services.afa_buchen(VM.year, VM.month, self.buchhaltung)
        self.client.force_login(self.leitung)
        self.assertContains(self.client.get(reverse("core:freigaben")), inv.nummer)
        self.assertContains(self.client.get(reverse("core:suche") + "?q=Abkantpresse"), a.inventarnummer)
        r = self.client.get(reverse("core:dashboard_widget", args=["anlagen"]))
        self.assertContains(r, "1 zur Genehmigung")
        self.client.force_login(self.vertrieb)
        self.assertNotContains(self.client.get(reverse("core:suche") + "?q=Abkantpresse"), a.inventarnummer)
        for code, params, erwartet in [
                ("anlagen.spiegel", {"bis": f"{VM.year}-12-31"}, D("600.00")),
                ("anlagen.investitionsplan", {"von": f"{HEUTE.year}-01-01", "bis": f"{HEUTE.year}-12-31"}, None),
                ("anlagen.afa_vorschau", {"stichtag": HEUTE.isoformat()}, None)]:
            b = registry.holen(code)
            werte, fehler = bereinigen(b, params)
            self.assertIsNone(fehler, code)
            zeilen = b.ausfuehren(werte)["zeilen"]
            if erwartet is not None:
                self.assertEqual(zeilen[0]["kum_ende"], erwartet)
            elif code == "anlagen.investitionsplan":
                self.assertEqual([z["nummer"] for z in zeilen], [inv.nummer])
            else:
                self.assertEqual([z["inventarnummer"] for z in zeilen],
                                 [a.inventarnummer] if HEUTE.month != VM.month else [])

    def test_er_button(self):
        from apps.fibu.models import Eingangsrechnung
        from apps.stammdaten.models import Geschaeftspartner

        lieferant = Geschaeftspartner.objects.create(name="Anlagenlieferant", ist_lieferant=True)
        er = Eingangsrechnung.objects.create(nummer="ER-ANL-1", lieferant=lieferant, rechnungsnummer="R1",
                                             rechnungsdatum=A0, eingangsdatum=A0, summe_netto=D("2400"))
        Eingangsrechnung.objects.filter(pk=er.pk).update(status=Eingangsrechnung.Status.GEBUCHT)
        self.client.force_login(self.buchhaltung)
        r = self.client.get(reverse("fibu:er", args=[er.pk]))
        self.assertContains(r, "Als Anlage aktivieren")
        r = self.client.get(reverse("anlagen:anlage_neu") + f"?eingangsrechnung={er.pk}")
        self.assertContains(r, "2.400,00")
        a = services.anlage_anlegen(self.buchhaltung, klasse=self.k["BGA"], bezeichnung="Regal", eingangsrechnung=er)
        self.assertEqual((a.lieferant, a.anschaffungsdatum, a.anschaffungskosten), (lieferant, A0, D("2400.00")))
        self.client.force_login(self.leitung)
        self.assertNotContains(self.client.get(reverse("fibu:er", args=[er.pk])), "Als Anlage aktivieren")


# ---------------------------------------------------------------- REST-API

class ApiTests(Basis):
    def setUp(self):
        self.api = APIClient()
        self.api.force_authenticate(self.buchhaltung)

    def test_anlage_anlegen_plan_abgang(self):
        r = self.api.post("/api/v1/anlagen/anlagen/", {"bezeichnung": "API", "klasse": self.k["MASCHINEN"].pk,
                                                       "anschaffungsdatum": A0.isoformat(),
                                                       "anschaffungskosten": "12000.00", "nutzungsdauer_monate": 60},
                          format="json")
        self.assertEqual(r.status_code, 201, r.content)
        pk = r.json()["id"]
        self.assertEqual((r.json()["methode"], r.json()["buchwert"]), ("LINEAR", "12000.00"))
        plan = self.api.get(f"/api/v1/anlagen/anlagen/{pk}/afa-plan/").json()
        self.assertEqual(sum(D(z["afa"]) for z in plan), D("12000.00"))
        self.assertEqual(self.api.post("/api/v1/anlagen/anlagen/", {"bezeichnung": "x"}, format="json").status_code,
                         400)
        self.assertEqual(self.api.post("/api/v1/anlagen/anlagen/", {
            "bezeichnung": "x", "klasse": self.k["EDV"].pk, "anschaffungsdatum": A0.isoformat(),
            "anschaffungskosten": "5000", "methode": "GWG"}, format="json").status_code, 400)
        r = self.api.patch(f"/api/v1/anlagen/anlagen/{pk}/", {"standort": "Halle 9"}, format="json")
        self.assertEqual(r.json()["standort"], "Halle 9")
        self.assertEqual(self.api.put(f"/api/v1/anlagen/anlagen/{pk}/", {}, format="json").status_code, 405)
        r = self.api.post(f"/api/v1/anlagen/anlagen/{pk}/abgang/", {"datum": HEUTE.isoformat(),
                                                                     "abgangsart": "VERKAUF", "erloes": "100"},
                          format="json")
        self.assertEqual((r.status_code, r.json()["status"]), (200, "ABGEGANGEN"))
        self.assertEqual(self.api.post(f"/api/v1/anlagen/anlagen/{pk}/abgang/", {
            "datum": HEUTE.isoformat(), "abgangsart": "VERKAUF"}, format="json").status_code, 409)
        self.assertEqual(self.api.post(f"/api/v1/anlagen/anlagen/{pk}/abgang-stornieren/", {}, format="json")
                         .status_code, 400)
        self.assertEqual(self.api.post(f"/api/v1/anlagen/anlagen/{pk}/abgang-stornieren/", {"grund": "Irrtum"},
                                       format="json").json()["status"], "AKTIV")
        self.assertEqual(self.api.delete(f"/api/v1/anlagen/anlagen/{pk}/").status_code, 405)

    def test_afa_lauf(self):
        self.anlage()
        self.assertEqual(self.api.get("/api/v1/anlagen/afa-laeufe/vorschau/", {"jahr": VM.year, "monat": 13})
                         .status_code, 400)
        d = self.api.get("/api/v1/anlagen/afa-laeufe/vorschau/", {"jahr": VM.year, "monat": VM.month}).json()
        self.assertEqual((d["summe"], d["anzahl"]), ("600.00", 1))
        r = self.api.post("/api/v1/anlagen/afa-laeufe/buchen/", {"jahr": VM.year, "monat": VM.month}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(len(r.json()["positionen"]), 1)
        pk = r.json()["id"]
        self.assertEqual(self.api.post("/api/v1/anlagen/afa-laeufe/buchen/", {"jahr": VM.year, "monat": VM.month},
                                       format="json").status_code, 409)
        self.assertEqual(self.api.get("/api/v1/anlagen/afa-laeufe/", {"status": "KAPUTT"}).status_code, 400)
        self.assertEqual(self.api.get(f"/api/v1/anlagen/afa-laeufe/{pk}/").json()["summe"], "600.00")
        self.assertEqual(self.api.post(f"/api/v1/anlagen/afa-laeufe/{pk}/stornieren/", {}, format="json")
                         .status_code, 400)
        self.assertEqual(self.api.post(f"/api/v1/anlagen/afa-laeufe/{pk}/stornieren/", {"grund": "API"},
                                       format="json").json()["status"], "STORNIERT")

    def test_investitionen_und_rechte(self):
        r = self.api.post("/api/v1/anlagen/investitionen/", {"titel": "API-Invest", "jahr": HEUTE.year,
                                                             "planbetrag": "5000", "kostenstelle": "1000"},
                          format="json")
        self.assertEqual(r.status_code, 201, r.content)
        pk = r.json()["id"]
        self.assertEqual(self.api.post(f"/api/v1/anlagen/investitionen/{pk}/genehmigen/").status_code, 409)
        self.assertEqual(self.api.post("/api/v1/anlagen/investitionen/", {"titel": "x", "jahr": HEUTE.year,
                                                                          "planbetrag": "0"}, format="json")
                         .status_code, 400)
        leitung = APIClient()
        leitung.force_authenticate(self.leitung)
        self.assertEqual(leitung.post(f"/api/v1/anlagen/investitionen/{pk}/genehmigen/").json()["status"], "GENEHMIGT")
        self.assertEqual(leitung.post(f"/api/v1/anlagen/investitionen/{pk}/zurueckstellen/", {}, format="json")
                         .status_code, 400)
        self.assertEqual(leitung.post("/api/v1/anlagen/investitionen/", {"titel": "L", "jahr": HEUTE.year,
                                                                         "planbetrag": "1"}, format="json")
                         .status_code, 403)
        self.assertEqual(self.api.get("/api/v1/anlagen/investitionen/", {"status": "GENEHMIGT"}).json()["count"], 1)
        self.assertEqual(len(self.api.get("/api/v1/anlagen/klassen/").json()["results"]), 8)
        vertrieb = APIClient()
        vertrieb.force_authenticate(self.vertrieb)
        self.assertEqual(vertrieb.get("/api/v1/anlagen/anlagen/").status_code, 403)
        gast = APIClient()
        gast.force_authenticate(self.gast)
        self.assertEqual(gast.get("/api/v1/anlagen/anlagen/").status_code, 200)
        self.assertEqual(gast.post("/api/v1/anlagen/afa-laeufe/buchen/", {"jahr": VM.year, "monat": VM.month},
                                   format="json").status_code, 403)


# ---------------------------------------------------------------- Query-Budget

class QueryBudgetTests(Basis):
    URLS = ["/anlagen/", "/anlagen/?status=alle", "/anlagen/afa/", "/anlagen/investitionen/", "/anlagen/klassen/",
            "/anlagen/spiegel/", "/api/v1/anlagen/anlagen/", "/api/v1/anlagen/investitionen/",
            "/api/v1/anlagen/afa-laeufe/"]

    def _messen(self):
        self.client.force_login(self.buchhaltung)
        self.client.get("/anlagen/")
        ergebnis = {}
        for url in self.URLS:
            with CaptureQueriesContext(connection) as q:
                r = self.client.get(url)
            self.assertEqual(r.status_code, 200, url)
            ergebnis[url] = len(q)
        return ergebnis

    def _daten(self, n, start):
        for i in range(start, start + n):
            inv = self.investition(titel=f"Inv {i}", kostenstelle=str(1000 + i % 3))
            services.investition_status(inv, "genehmigen", self.leitung)
            self.anlage(bezeichnung=f"Anlage {i}", investition=inv, klasse=[self.k["MASCHINEN"], self.k["BGA"]][i % 2])

    def test_konstant_bei_zwei_datenmengen(self):
        self._daten(2, 0)
        klein = self._messen()
        self._daten(25, 2)
        gross = self._messen()
        self.assertEqual(klein, gross)
        for url, n in gross.items():
            self.assertLessEqual(n, BUDGET_QUERIES_LISTE, url)
