"""Tests Kapazitätsplanung (Feature 8): Feiertage, Kalender, Terminierung, Umplanung, Auslastung, Plan/Ist,
Seiten, Rechte, Query-Budget, REST-API, Job, Widget, Bericht, Befehl."""
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from types import SimpleNamespace
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from apps.jobs.models import Job
from apps.stammdaten.models import Arbeitsplatz, Artikel, Mitarbeiter, Schichtmodell

from . import kalender as K
from . import planung
from . import services as fs
from .models import Ausfallzeit, Belegung, Betriebskalender, FAArbeitsgang, Fertigungsauftrag, ProduktionFehler, \
    Stempelung, Umplanung

User = get_user_model()
B = Betriebskalender.Art
MONTAG = date(2027, 3, 1)  # Montag ohne Feiertag in der Nähe (Ostern 2027: 28.03.)


def lokal(tag, hh=0, mm=0):
    return timezone.make_aware(datetime.combine(tag, time(hh, mm)), timezone.get_current_timezone())


JETZT = lokal(MONTAG, 0, 0)


class FeiertageTests(TestCase):
    def test_ostersonntag(self):
        self.assertEqual(K.ostersonntag(2024), date(2024, 3, 31))
        self.assertEqual(K.ostersonntag(2025), date(2025, 4, 20))
        self.assertEqual(K.ostersonntag(2027), date(2027, 3, 28))
        self.assertEqual(K.ostersonntag(2038), date(2038, 4, 25))

    def test_feiertage_je_land(self):
        by = K.feiertage(2027, "BY")
        self.assertEqual(len(by), 13)
        self.assertEqual(by[date(2027, 3, 26)], "Karfreitag")
        self.assertEqual(by[date(2027, 5, 27)], "Fronleichnam")
        self.assertIn(date(2027, 8, 15), by)
        self.assertNotIn(date(2027, 8, 15), K.feiertage(2027, "BY-EV"))
        self.assertIn(date(2027, 8, 8), K.feiertage(2027, "BY-A"))
        self.assertEqual(len(K.feiertage(2027, "BW")), 12)
        hh = K.feiertage(2027, "HH")
        self.assertEqual(len(hh), 10)
        self.assertIn(date(2027, 10, 31), hh)
        sn = K.feiertage(2027, "sn")
        self.assertEqual(sn[date(2027, 11, 17)], "Buß- und Bettag")
        with self.assertRaises(ValueError):
            K.feiertage(2027, "XX")

    @override_settings(ERP_FEIERTAGE_LAND="HH")
    def test_standardland_aus_einstellung(self):
        self.assertEqual(len(K.feiertage(2027)), 10)

    def test_uebernehmen_ist_idempotent_und_laesst_eigene_eintraege(self):
        Betriebskalender.objects.create(datum=date(2027, 12, 24), art=B.BETRIEBSRUHE, bezeichnung="Heiligabend")
        Betriebskalender.objects.create(datum=date(2027, 1, 1), art=B.ARBEITSTAG, bezeichnung="Inventur",
                                        stunden=4)
        self.assertEqual(K.feiertage_uebernehmen(2027, "BY"), 12)
        self.assertEqual(K.feiertage_uebernehmen(2027, "BY"), 0)
        self.assertEqual(Betriebskalender.objects.get(datum=date(2027, 1, 1)).art, B.ARBEITSTAG)

    def test_befehl_erp_feiertage(self):
        call_command("erp_feiertage", jahr=[2030, 2031], land="HH", verbosity=0)
        self.assertEqual(Betriebskalender.objects.filter(datum__year=2030).count(), 10)
        self.assertEqual(Betriebskalender.objects.filter(datum__year=2031).count(), 10)

    def test_migration_legt_standardschicht_an(self):
        sm = Schichtmodell.objects.get(standard=True)
        self.assertEqual(sm.wochenstunden, Decimal(40))
        self.assertEqual(sm.stunden(5), 0)


class KalenderTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.ap = Arbeitsplatz.objects.create(code="KAP-1", bezeichnung="Testplatz")

    def test_kapazitaet_mit_kalender_ausfall_anzahl_effizienz(self):
        di, mi, do, fr, sa = (MONTAG + timedelta(days=i) for i in range(1, 6))
        Betriebskalender.objects.create(datum=di, art=B.FEIERTAG, bezeichnung="Test-Feiertag")
        Betriebskalender.objects.create(datum=sa, art=B.ARBEITSTAG, bezeichnung="Sonderschicht", stunden=5)
        Ausfallzeit.objects.create(arbeitsplatz=self.ap, von=mi, bis=mi)
        Ausfallzeit.objects.create(arbeitsplatz=self.ap, von=do, bis=do, stunden_je_tag=2)
        kal = K.Kalender([self.ap])
        self.assertEqual(kal.minuten(self.ap, MONTAG), 480)
        self.assertEqual(kal.minuten(self.ap, di), 0)
        self.assertEqual(kal.minuten(self.ap, mi), 0)
        self.assertEqual(kal.minuten(self.ap, do), 360)
        self.assertEqual(kal.minuten(self.ap, fr), 480)
        self.assertEqual(kal.minuten(self.ap, sa), 300)
        self.assertEqual(kal.minuten(self.ap, sa + timedelta(days=1)), 0)
        self.assertEqual(kal.summe(self.ap, MONTAG, sa + timedelta(days=1)), 480 + 360 + 480 + 300)
        self.assertEqual(kal.uhrzeit(self.ap, MONTAG, Decimal("0.5")), lokal(MONTAG, 10))

    def test_anzahl_effizienz_und_eigenes_schichtmodell(self):
        sm = Schichtmodell.objects.create(code="2S", bezeichnung="Zwei Schichten", mo=16, di=16, mi=16, do=16,
                                          fr=16, beginn=time(5, 0))
        ap = Arbeitsplatz.objects.create(code="KAP-2", bezeichnung="Doppelt", schichtmodell=sm, anzahl=2,
                                         effizienz=Decimal("50"))
        kal = K.Kalender([ap])
        self.assertEqual(kal.minuten(ap, MONTAG), 960)
        self.assertEqual(kal.schicht(ap, MONTAG)[0], lokal(MONTAG, 5))

    def test_konstante_abfragen(self):
        kal = K.Kalender([self.ap])
        with CaptureQueriesContext(connection) as q:
            kal.summe(self.ap, MONTAG, MONTAG + timedelta(days=200))
        self.assertLessEqual(len(q), 2)


@mock.patch("django.utils.timezone.now", return_value=JETZT)
class TerminierungTests(TestCase):
    """Testplatz Mo–Fr 8 h ab 06:00; Auftrag mit zwei Arbeitsgängen à 240 min (= je ½ Tag)."""

    @classmethod
    def setUpTestData(cls):
        call_command("erp_demodaten", verbosity=0)
        cls.admin = User.objects.get(username="admin")
        cls.prod = User.objects.get(username="produktion")
        cls.ap = Arbeitsplatz.objects.create(code="KAP-1", bezeichnung="Testplatz")
        cls.ap2 = Arbeitsplatz.objects.create(code="KAP-2", bezeichnung="Ausweichplatz")

    def _fa(self, termin=None, ags=2, minuten=240, freigeben=True):
        with mock.patch("django.utils.timezone.now", return_value=JETZT):
            fa = fs.fa_anlegen(Artikel.objects.get(artikelnummer="F-5000"), 10, benutzer=self.prod, termin=termin)
            if not freigeben:
                return fa
            fa, _ = fs.freigeben(fa, self.prod)
        fa.arbeitsgaenge.filter(position__gt=ags * 10).delete()
        fa.arbeitsgaenge.update(arbeitsplatz=self.ap, ruestzeit_min=0, stueckzeit_min=Decimal(minuten) / 10)
        return fa

    def _ags(self, fa):
        return list(fa.arbeitsgaenge.order_by("position"))

    # ------------------------------------------------ vorwärts / rückwärts
    def test_vorwaerts_begrenzt(self, _now):
        fa = self._fa(termin=MONTAG + timedelta(days=4))
        r = planung.terminieren(fa, planung.VORWAERTS, True, benutzer=self.prod)
        a, b = self._ags(fa)
        self.assertEqual((a.plan_start, a.plan_ende), (lokal(MONTAG, 6), lokal(MONTAG, 10)))
        self.assertEqual((b.plan_start, b.plan_ende), (lokal(MONTAG, 10), lokal(MONTAG, 14)))
        self.assertEqual(r["plan_ende"], lokal(MONTAG, 14))
        self.assertFalse(r["gefaehrdet"])
        fa.refresh_from_db()
        self.assertEqual(fa.terminierung, "vorwärts, begrenzt")
        self.assertEqual(Belegung.objects.filter(arbeitsgang__auftrag=fa).count(), 2)

        # Montag ist damit voll (06–14 Uhr); der zweite Auftrag (2 × 600 min) folgt ab Dienstag über drei Tage
        fa2 = self._fa(minuten=600)
        planung.terminieren(fa2, planung.VORWAERTS, True)
        c, d = self._ags(fa2)
        dienstag, mittwoch, donnerstag = (MONTAG + timedelta(days=i) for i in (1, 2, 3))
        self.assertEqual((c.plan_start, c.plan_ende), (lokal(dienstag, 6), lokal(mittwoch, 8)))
        self.assertEqual((d.plan_start, d.plan_ende), (lokal(mittwoch, 8), lokal(donnerstag, 10)))
        self.assertEqual(sorted(Belegung.objects.filter(arbeitsgang=c).values_list("minuten", flat=True)),
                         [Decimal(120), Decimal(480)])

        # erneutes Terminieren ersetzt die Belegungen (keine Doppelbelastung)
        planung.terminieren(fa, planung.VORWAERTS, True)
        self.assertEqual(Belegung.objects.filter(arbeitsgang__auftrag=fa).count(), 2)

    def test_unbegrenzt_ignoriert_andere_belegungen(self, _now):
        planung.terminieren(self._fa(), planung.VORWAERTS, True)
        fa2 = self._fa()
        planung.terminieren(fa2, planung.VORWAERTS, False)
        self.assertEqual(self._ags(fa2)[0].plan_start, lokal(MONTAG, 6))
        a = planung.auslastung(MONTAG, MONTAG)
        z = next(z for z in a["zeilen"] if z["arbeitsplatz"] == self.ap)
        self.assertEqual(z["zellen"][0]["prozent"], Decimal(200))
        self.assertEqual(z["stufe"], "ueber")
        self.assertEqual(z["ueberlast_tage"], 1)

    def test_nicht_begrenzter_arbeitsplatz(self, _now):
        Arbeitsplatz.objects.filter(pk=self.ap.pk).update(kapazitaet_begrenzt=False)
        planung.terminieren(self._fa(), planung.VORWAERTS, True)
        fa2 = self._fa()
        planung.terminieren(fa2, planung.VORWAERTS, True)
        self.assertEqual(self._ags(fa2)[0].plan_start, lokal(MONTAG, 6))

    def test_feiertag_und_starttermin_werden_beachtet(self, _now):
        Betriebskalender.objects.create(datum=MONTAG, art=B.FEIERTAG, bezeichnung="Test")
        fa = self._fa()
        planung.terminieren(fa, planung.VORWAERTS, True)
        self.assertEqual(self._ags(fa)[0].plan_start, lokal(MONTAG + timedelta(days=1), 6))
        fa.starttermin = MONTAG + timedelta(days=3)
        fa.save(update_fields=["starttermin"])
        planung.terminieren(fa, planung.VORWAERTS, True)
        self.assertEqual(self._ags(fa)[0].plan_start, lokal(MONTAG + timedelta(days=3), 6))

    def test_rueckwaerts(self, _now):
        freitag = MONTAG + timedelta(days=4)
        fa = self._fa(termin=freitag)
        r = planung.terminieren(fa, planung.RUECKWAERTS, True)
        a, b = self._ags(fa)
        self.assertEqual(b.plan_ende, lokal(freitag, 14))
        self.assertEqual(a.plan_start, lokal(freitag, 6))
        self.assertFalse(r["ausweich"])
        self.assertEqual(r["richtung"], planung.RUECKWAERTS)

    def test_rueckwaerts_nicht_haltbar_weicht_auf_vorwaerts_aus(self, _now):
        fa = self._fa(termin=MONTAG - timedelta(days=3))
        r = planung.terminieren(fa, planung.RUECKWAERTS, True)
        self.assertTrue(r["ausweich"])
        self.assertTrue(r["gefaehrdet"])
        self.assertIn("nicht haltbar", r["hinweis"])
        self.assertEqual(r["plan_start"], lokal(MONTAG, 6))
        fa.refresh_from_db()
        self.assertTrue(fa.termin_gefaehrdet)
        self.assertIn("Ausweich", fa.terminierung)

    def test_gefaehrdet_und_fehlerfaelle(self, _now):
        fa = self._fa(termin=MONTAG, minuten=480)
        r = planung.terminieren(fa, planung.VORWAERTS, True)
        self.assertTrue(r["gefaehrdet"])
        self.assertIn("nach dem Endtermin", r["hinweis"])
        with self.assertRaisesMessage(ProduktionFehler, "Endtermin"):
            planung.terminieren(self._fa(), planung.RUECKWAERTS, True)
        with self.assertRaisesMessage(ProduktionFehler, "offene"):
            planung.terminieren(self._fa(freigeben=False), planung.VORWAERTS, True)
        with self.assertRaises(ProduktionFehler):
            planung.terminieren(fa, "seitwaerts", True)

    @override_settings(ERP_KAPAZITAET_HORIZONT_TAGE=10)
    def test_kein_kapazitaet_im_horizont(self, _now):
        Ausfallzeit.objects.create(arbeitsplatz=self.ap, von=MONTAG, bis=MONTAG + timedelta(days=60))
        with self.assertRaisesMessage(ProduktionFehler, "Planungshorizont"):
            planung.terminieren(self._fa(), planung.VORWAERTS, True)

    def test_neuplanung_nach_endtermin_und_fehler_sammeln(self, _now):
        spaet = self._fa(termin=MONTAG + timedelta(days=10))
        frueh = self._fa(termin=MONTAG + timedelta(days=2))
        ohne = self._fa()
        ohne.arbeitsgaenge.all().delete()
        erg = planung.neuplanung([spaet, frueh, ohne])
        self.assertEqual((erg["auftraege"], erg["geplant"]), (3, 2))
        self.assertEqual(len(erg["fehler"]), 1)
        self.assertIn(ohne.nummer, erg["fehler"][0])
        self.assertEqual(self._ags(frueh)[0].plan_start, lokal(MONTAG, 6))
        self.assertEqual(self._ags(spaet)[0].plan_start, lokal(MONTAG + timedelta(days=1), 6))

    # ------------------------------------------------ Umplanung / Fixierung
    def test_umplanen_fixiert_protokolliert_und_zieht_nach(self, _now):
        fa = self._fa()
        planung.terminieren(fa, planung.VORWAERTS, True)
        a, b = self._ags(fa)
        donnerstag = MONTAG + timedelta(days=3)
        planung.umplanen(a, lokal(donnerstag, 6), self.ap2, "Material kommt später", benutzer=self.prod)
        a, b = self._ags(fa)
        self.assertTrue(a.plan_fixiert)
        self.assertEqual(a.arbeitsplatz, self.ap2)
        self.assertEqual(a.plan_start, lokal(donnerstag, 6))
        self.assertEqual(b.plan_start, lokal(donnerstag, 10))
        u = Umplanung.objects.get(arbeitsgang=a)
        self.assertEqual((u.alt_start, u.neu_start, u.grund), (lokal(MONTAG, 6), lokal(donnerstag, 6),
                                                               "Material kommt später"))
        self.assertEqual((u.alt_arbeitsplatz, u.neu_arbeitsplatz, u.benutzer), (self.ap, self.ap2, self.prod))
        # Neuplanung lässt den fixierten Arbeitsgang stehen
        planung.neuplanung()
        a, b = self._ags(fa)
        self.assertEqual(a.plan_start, lokal(donnerstag, 6))
        self.assertGreaterEqual(b.plan_start, a.plan_ende)
        # Protokoll ist unveränderbar (GoBD)
        u.grund = "geändert"
        with self.assertRaises(ProduktionFehler):
            u.save()
        with self.assertRaises(ProduktionFehler):
            u.delete()

    def test_umplanen_pruefungen(self, _now):
        fa = self._fa()
        planung.terminieren(fa, planung.VORWAERTS, True)
        a = self._ags(fa)[0]
        with self.assertRaisesMessage(ProduktionFehler, "Grund"):
            planung.umplanen(a, lokal(MONTAG, 8), grund="  ")
        with self.assertRaisesMessage(ProduktionFehler, "Vergangenheit"):
            planung.umplanen(a, JETZT - timedelta(hours=1), grund="x")
        FAArbeitsgang.objects.filter(pk=a.pk).update(status=FAArbeitsgang.Status.LAEUFT)
        with self.assertRaisesMessage(ProduktionFehler, "nicht begonnenen"):
            planung.umplanen(a, lokal(MONTAG, 8), self.ap2, grund="x")
        Arbeitsplatz.objects.filter(pk=self.ap2.pk).update(aktiv=False)
        FAArbeitsgang.objects.filter(pk=a.pk).update(status=FAArbeitsgang.Status.OFFEN)
        with self.assertRaisesMessage(ProduktionFehler, "nicht aktiv"):
            planung.umplanen(a, lokal(MONTAG, 8), Arbeitsplatz.objects.get(pk=self.ap2.pk), grund="x")
        self.assertFalse(Umplanung.objects.exists())

    # ------------------------------------------------ Auswertung
    def test_auslastung_stufen_und_kw_raster(self, _now):
        fa = self._fa(minuten=210)  # 420 von 480 min = 87,5 % → „hoch"
        planung.terminieren(fa, planung.VORWAERTS, True)
        a = planung.auslastung(MONTAG, MONTAG + timedelta(days=13), arbeitsplaetze=[self.ap])
        z = a["zeilen"][0]
        self.assertEqual(len(z["zellen"]), 14)
        self.assertEqual(z["zellen"][0]["prozent"], Decimal("87.5"))
        self.assertEqual(z["zellen"][0]["stufe"], "hoch")
        self.assertEqual(z["zellen"][1]["stufe"], "")
        self.assertEqual(z["kapazitaet"], Decimal(10 * 480))
        # Belastung an einem Tag ohne Kapazität gilt als Überlast
        Ausfallzeit.objects.create(arbeitsplatz=self.ap, von=MONTAG, bis=MONTAG)
        z = planung.auslastung(MONTAG, MONTAG, arbeitsplaetze=[self.ap])["zeilen"][0]
        self.assertEqual(z["zellen"][0]["stufe"], "ueber")
        kw = planung.auslastung(MONTAG, MONTAG + timedelta(days=13), "kw", [self.ap])
        self.assertEqual([s["label"] for s in kw["spalten"]], ["KW 09/2027", "KW 10/2027"])
        self.assertEqual(kw["zeilen"][0]["zellen"][1]["kapazitaet"], Decimal(5 * 480))

    def test_erledigte_und_abgeschlossene_binden_keine_kapazitaet(self, _now):
        fa = self._fa()
        planung.terminieren(fa, planung.VORWAERTS, True)
        FAArbeitsgang.objects.filter(auftrag=fa, position=10).update(status=FAArbeitsgang.Status.ERLEDIGT)
        z = planung.auslastung(MONTAG, MONTAG, arbeitsplaetze=[self.ap])["zeilen"][0]
        self.assertEqual(z["belastung"], Decimal(240))
        Fertigungsauftrag.objects.filter(pk=fa.pk).update(status=Fertigungsauftrag.Status.ABGESCHLOSSEN)
        z = planung.auslastung(MONTAG, MONTAG, arbeitsplaetze=[self.ap])["zeilen"][0]
        self.assertEqual(z["belastung"], 0)

    def test_plan_ist_aus_stempelzeiten(self, _now):
        fa = self._fa()
        planung.terminieren(fa, planung.VORWAERTS, True)
        a = self._ags(fa)[0]
        ma = Mitarbeiter.objects.create(personalnummer="K9001", vorname="Plan", nachname="Ist")
        Stempelung.objects.create(mitarbeiter=ma, arbeitsgang=a, beginn=lokal(MONTAG, 6), ende=lokal(MONTAG, 7))
        Stempelung.objects.create(mitarbeiter=ma, arbeitsgang=a, beginn=lokal(MONTAG, 8), ende=lokal(MONTAG, 8, 30))
        with self.assertNumQueries(2):
            pi = planung.plan_ist(fa)
        z = pi["zeilen"][0]
        self.assertEqual((z["soll"], z["ist"], z["abweichung"]), (Decimal(240), Decimal(90), Decimal(-150)))
        self.assertEqual(z["prozent"], Decimal("37.5"))
        self.assertEqual(z["ist_beginn"], lokal(MONTAG, 6))
        self.assertEqual((pi["soll"], pi["ist"]), (Decimal(480), Decimal(90)))

    # ------------------------------------------------ Seiten, Rechte, Query-Budget
    def test_seiten_und_aktionen(self, _now):
        self.client.force_login(self.prod)
        fa = self._fa(termin=MONTAG + timedelta(days=4))
        for name in ("produktion:kapazitaet", "produktion:plantafel", "produktion:betriebskalender",
                     "produktion:schichtmodell_liste", "produktion:ausfallzeit_liste", "produktion:index"):
            self.assertEqual(self.client.get(reverse(name)).status_code, 200, name)
        self.assertEqual(self.client.get(reverse("produktion:kapazitaet"), {"raster": "kw"}).status_code, 200)
        r = self.client.post(reverse("produktion:terminieren", args=[fa.pk]),
                             {"richtung": "rueckwaerts", "begrenzt": "1"})
        self.assertRedirects(r, reverse("produktion:detail", args=[fa.pk]), fetch_redirect_response=False)
        fa.refresh_from_db()
        self.assertTrue(fa.terminierung.startswith("rückwärts"))
        detail = self.client.get(reverse("produktion:detail", args=[fa.pk]))
        self.assertContains(detail, "Plan/Ist")
        a = self._ags(fa)[0]
        self.assertEqual(self.client.get(reverse("produktion:umplanen", args=[a.pk])).status_code, 200)
        r = self.client.post(reverse("produktion:umplanen", args=[a.pk]),
                             {"neu_start": "2027-03-03T06:00", "arbeitsplatz": self.ap.pk, "fixieren": "on",
                              "grund": ""})
        self.assertEqual(r.status_code, 200)  # Pflichtfeld Grund → Fehler am Feld
        r = self.client.post(reverse("produktion:umplanen", args=[a.pk]),
                             {"neu_start": "2027-03-03T06:00", "arbeitsplatz": self.ap.pk, "fixieren": "on",
                              "grund": "Kunde wünscht später", "weiter": "https://boese.example/"})
        self.assertRedirects(r, reverse("produktion:detail", args=[fa.pk]), fetch_redirect_response=False)
        self.assertEqual(Umplanung.objects.filter(arbeitsgang=a).count(), 1)
        r = self.client.post(reverse("produktion:feiertage_uebernehmen"), {"jahr": 2027})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(Betriebskalender.objects.filter(datum__year=2027).count(), 13)

    def test_neuplanung_direkt_und_als_job(self, _now):
        self.client.force_login(self.prod)
        fa = self._fa()
        r = self.client.post(reverse("produktion:neuplanung"), {"richtung": "vorwaerts", "begrenzt": "1"})
        self.assertRedirects(r, reverse("produktion:kapazitaet"), fetch_redirect_response=False)
        fa.refresh_from_db()
        self.assertIsNotNone(fa.plan_ende)
        with override_settings(ERP_KAPAZITAET_JOB_AB=1):
            r = self.client.post(reverse("produktion:neuplanung"), {"richtung": "vorwaerts", "begrenzt": "1"})
        job = Job.objects.get(typ="produktion.neuplanung")
        self.assertRedirects(r, reverse("jobs:detail", args=[job.pk]), fetch_redirect_response=False)

    def test_job_funktion(self, _now):
        from .jobtypen import neuplanung as job_neuplanung
        from apps.jobs.registry import JobFehler

        fa = self._fa()
        meldungen = []
        k = SimpleNamespace(benutzer=self.prod, parameter={"richtung": "vorwaerts", "begrenzt": True},
                            fortschritt=lambda p, t="": meldungen.append(p))
        erg = job_neuplanung(k)
        self.assertGreaterEqual(erg["geplant"], 1)
        self.assertIn("Aufträgen terminiert", erg["meldung"])
        self.assertEqual(meldungen[-1], 100)
        fa.refresh_from_db()
        self.assertIsNotNone(fa.plan_start)
        ohne = User.objects.create_user("ohne_recht", password="x")
        with self.assertRaises(JobFehler):
            job_neuplanung(SimpleNamespace(benutzer=ohne, parameter={}, fortschritt=lambda *a: None))

    def test_rechte(self, _now):
        ohne = User.objects.create_user("ohne_recht", password="x")
        self.client.force_login(ohne)
        fa = self._fa()
        for url in (reverse("produktion:kapazitaet"), reverse("produktion:plantafel"),
                    reverse("produktion:betriebskalender")):
            self.assertEqual(self.client.get(url).status_code, 403, url)
        self.assertEqual(self.client.post(reverse("produktion:neuplanung")).status_code, 403)
        self.assertEqual(self.client.post(reverse("produktion:terminieren", args=[fa.pk]),
                                          {"richtung": "vorwaerts", "begrenzt": "1"}).status_code, 403)
        c = APIClient()
        c.force_authenticate(ohne)
        self.assertEqual(c.get("/api/v1/kapazitaet/auslastung/").status_code, 403)
        self.assertEqual(c.get("/api/v1/arbeitsgaenge/").status_code, 403)

    def test_query_budget_konstant(self, _now):
        self.client.force_login(self.admin)
        planung.terminieren(self._fa(), planung.VORWAERTS, True)
        urls = [reverse("produktion:kapazitaet"), reverse("produktion:plantafel") + "?von=2027-03-01"]
        vorher = []
        for url in urls:
            self.client.get(url)  # Caches (Rechte, Module) aufwärmen
            with CaptureQueriesContext(connection) as q:
                self.assertEqual(self.client.get(url).status_code, 200)
            vorher.append(len(q))
        for i in range(5):
            Arbeitsplatz.objects.create(code=f"KAP-X{i}", bezeichnung="Zusatz")
            planung.terminieren(self._fa(), planung.VORWAERTS, True)
        for url, n in zip(urls, vorher):
            with CaptureQueriesContext(connection) as q:
                self.client.get(url)
            self.assertLessEqual(len(q), 15, url)
            self.assertEqual(len(q), n, url)

    def test_widget_und_bericht(self, _now):
        planung.terminieren(self._fa(), planung.VORWAERTS, True)
        self.client.force_login(self.admin)
        r = self.client.get(reverse("core:dashboard_widget", args=["kapazitaetsauslastung"]))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "KAP-1")
        c = APIClient()
        c.force_authenticate(self.admin)
        r = c.get("/api/v1/berichte/produktion.auslastung/", {"von": "2027-03-01", "bis": "2027-03-07"})
        self.assertEqual(r.status_code, 200, r.content[:300])
        zeile = next(z for z in r.data["zeilen"] if z.get("arbeitsplatz", "").startswith("KAP-1"))
        self.assertEqual(Decimal(str(zeile["kapazitaet"])), Decimal(40))
        self.assertEqual(Decimal(str(zeile["geplant"])), Decimal(8))

    # ------------------------------------------------ REST-API
    def test_api(self, _now):
        c = APIClient()
        c.force_authenticate(self.prod)
        fa = self._fa(termin=MONTAG + timedelta(days=4))
        r = c.post(f"/api/v1/fertigungsauftraege/{fa.pk}/terminieren/", {"richtung": "rueckwaerts"}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(r.data["auftrag"], fa.nummer)
        self.assertFalse(r.data["ausweich"])
        r = c.get(f"/api/v1/fertigungsauftraege/{fa.pk}/")
        self.assertIsNotNone(r.data["plan_ende"])
        self.assertFalse(r.data["termin_gefaehrdet"])
        self.assertIsNotNone(r.data["arbeitsgaenge"][0]["plan_start"])
        r = c.get(f"/api/v1/fertigungsauftraege/{fa.pk}/plan-ist/")
        self.assertEqual((r.status_code, r.data["soll"]), (200, "480.0"))

        r = c.get("/api/v1/kapazitaet/auslastung/", {"von": "2027-03-01", "bis": "2027-03-05",
                                                     "arbeitsplatz": self.ap.pk})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(r.data["zeilen"]), 1)
        self.assertEqual(r.data["zeilen"][0]["zellen"][4]["belastung"], "480.0")
        for falsch in ({"von": "gestern"}, {"raster": "monat"}, {"von": "2027-03-05", "bis": "2027-03-01"},
                       {"von": "2027-01-01", "bis": "2028-12-31"}):
            self.assertEqual(c.get("/api/v1/kapazitaet/auslastung/", falsch).status_code, 400, falsch)

        a = self._ags(fa)[0]
        r = c.get("/api/v1/arbeitsgaenge/", {"auftrag": fa.pk, "geplant": "ja"})
        self.assertEqual(r.data["count"], 2)
        r = c.post(f"/api/v1/arbeitsgaenge/{a.pk}/umplanen/", {"neu_start": lokal(MONTAG, 6).isoformat(),
                                                              "grund": "x"}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertTrue(r.data["plan_fixiert"])
        r = c.post(f"/api/v1/arbeitsgaenge/{a.pk}/umplanen/",
                   {"neu_start": (JETZT - timedelta(days=1)).isoformat(), "grund": "x"}, format="json")
        self.assertEqual(r.status_code, 409)
        self.assertEqual(c.post(f"/api/v1/arbeitsgaenge/{a.pk}/umplanen/",
                                {"neu_start": lokal(MONTAG, 6).isoformat()}, format="json").status_code, 400)
        self.assertEqual(len(c.get(f"/api/v1/arbeitsgaenge/{a.pk}/umplanungen/").data), 1)

        r = c.post("/api/v1/fertigungsauftraege/neuplanung/", {}, format="json")
        self.assertEqual(r.status_code, 200)
        r = c.post("/api/v1/fertigungsauftraege/neuplanung/", {"hintergrund": True}, format="json")
        self.assertEqual(r.status_code, 202)
        self.assertTrue(Job.objects.filter(pk=r.data["job"]).exists())

    def test_api_stammdaten_kapazitaet(self, _now):
        c = APIClient()
        c.force_authenticate(self.admin)
        r = c.post("/api/v1/kapazitaet/schichtmodelle/", {"code": "SA", "bezeichnung": "Mit Samstag", "sa": "6"},
                   format="json")
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual(r.data["wochenstunden"], "46.00")
        self.assertEqual(c.post("/api/v1/kapazitaet/schichtmodelle/", {"code": "X", "bezeichnung": "x",
                                                                       "mo": "25"}, format="json").status_code, 400)
        self.assertEqual(c.post("/api/v1/kapazitaet/schichtmodelle/", {"code": "Y", "bezeichnung": "y",
                                                                       "standard": True},
                                format="json").status_code, 400)
        std = Schichtmodell.objects.get(standard=True)
        self.assertEqual(c.delete(f"/api/v1/kapazitaet/schichtmodelle/{std.pk}/").status_code, 409)
        sm = Schichtmodell.objects.get(code="SA")
        Arbeitsplatz.objects.filter(pk=self.ap.pk).update(schichtmodell=sm)
        self.assertEqual(c.delete(f"/api/v1/kapazitaet/schichtmodelle/{sm.pk}/").status_code, 409)

        r = c.post("/api/v1/kapazitaet/kalender/", {"datum": "2027-03-06", "art": "ARBEITSTAG",
                                                     "bezeichnung": "Sonderschicht"}, format="json")
        self.assertEqual(r.status_code, 400)
        r = c.post("/api/v1/kapazitaet/kalender/", {"datum": "2027-03-06", "art": "ARBEITSTAG", "stunden": "6",
                                                     "bezeichnung": "Sonderschicht"}, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        K.feiertage_uebernehmen(2027, "BY")
        self.assertEqual(c.get("/api/v1/kapazitaet/kalender/", {"jahr": 2027, "art": "FEIERTAG"}).data["count"], 13)

        r = c.post("/api/v1/kapazitaet/ausfallzeiten/", {"arbeitsplatz": self.ap.pk, "von": "2027-03-10",
                                                          "bis": "2027-03-09"}, format="json")
        self.assertEqual(r.status_code, 400)
        r = c.post("/api/v1/kapazitaet/ausfallzeiten/", {"arbeitsplatz": self.ap.pk, "von": "2027-03-08",
                                                          "bis": "2027-03-09", "stunden_je_tag": "2"}, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual(c.get("/api/v1/kapazitaet/ausfallzeiten/", {"datum_von": "2027-03-09"}).data["count"], 1)
        self.assertEqual(c.get("/api/v1/kapazitaet/ausfallzeiten/", {"datum_von": "2027-03-10"}).data["count"], 0)
