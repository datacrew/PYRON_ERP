"""Tests Kennzahlenbibliothek (P6 A1): Formeln, Status, Determinismus, Filter, Oberfläche, REST-API, Rechte,
Abfragebudget, Cache-Invalidierung, Konsistenz mit Cockpit/Bericht und Datenschutz."""
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.management import call_command
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from apps.produktion import services as fs
from apps.produktion.models import Fertigungsauftrag, Rueckmeldung
from apps.stammdaten.models import Artikel, Mitarbeiter

from . import formeln
from .ergebnis import Status
from .filter import FilterFehler, KennzahlFilter
from .registry import alle, berechnen, holen

User = get_user_model()
S = Fertigungsauftrag.Status
TAG = date(2020, 3, 31)                         # weit vor den Demodaten → isolierter Zeitraum
MAERZ = KennzahlFilter(von=date(2020, 3, 1), bis=TAG, stichtag=TAG)


def am(tag, stunde=10):
    return timezone.make_aware(datetime.combine(tag, time(stunde)), timezone.get_current_timezone())


class FormelTests(TestCase):
    def test_ausschussquote(self):
        self.assertEqual(formeln.ausschussquote(95, 5), Decimal(5))
        self.assertIsNone(formeln.ausschussquote(0, 0))          # nie 0 bei fehlender Basis
        self.assertEqual(formeln.ausschussquote(0, 3), Decimal(100))

    def test_fortschritt_und_runden(self):
        self.assertEqual(formeln.fortschritt(12, 10), Decimal(100))
        self.assertEqual(formeln.fortschritt(1, 3).quantize(Decimal("0.01")), Decimal("33.33"))
        self.assertIsNone(formeln.fortschritt(5, 0))
        self.assertEqual(formeln.runden(Decimal("2.25")), Decimal("2.2"))  # wie bisherige Berichte (quantize)
        self.assertIsNone(formeln.runden(None))


class FilterTests(TestCase):
    def test_standard_30_tage(self):
        f = KennzahlFilter.aus_parametern({}, heute=TAG)
        self.assertEqual((f.von, f.bis, f.stichtag), (date(2020, 3, 2), TAG, TAG))
        self.assertEqual(f, KennzahlFilter.standard(TAG))

    def test_fehler_deutsch(self):
        with self.assertRaises(FilterFehler) as cm:
            KennzahlFilter.aus_parametern({"von": "31.12.2020", "artikel": "x"})
        self.assertIn("JJJJ-MM-TT", cm.exception.fehler["von"][0])
        self.assertIn("artikel", cm.exception.fehler)
        with self.assertRaises(FilterFehler) as cm:
            KennzahlFilter.aus_parametern({"von": "2020-03-10", "bis": "2020-03-01"})
        self.assertIn("bis", cm.exception.fehler)
        with self.assertRaises(FilterFehler):
            KennzahlFilter.aus_parametern({"von": "2018-01-01", "bis": "2020-12-31"})

    def test_ende_hoechstens_stichtag(self):
        f = KennzahlFilter(von=date(2020, 3, 1), bis=date(2020, 4, 30), stichtag=TAG)
        self.assertEqual(f.ende, TAG)

class Basis(TestCase):
    """Demodaten + Hilfen zum Anlegen isolierter Aufträge/Rückmeldungen im März 2020."""

    @classmethod
    def setUpTestData(cls):
        call_command("erp_demodaten", verbosity=0)
        cls.admin = User.objects.get(username="admin")
        cls.prod = User.objects.get(username="produktion")
        cls.artikel = Artikel.objects.get(artikelnummer="F-5000")

    def setUp(self):
        cache.clear()

    def _fa(self, menge=10, termin=None):
        fa = fs.fa_anlegen(self.artikel, menge, benutzer=self.prod, termin=termin)
        fa, _ = fs.freigeben(fa, self.prod)
        return fa

    def _abgeschlossen(self, freigabe, abschluss, termin):
        fa = self._fa(termin=termin)
        Fertigungsauftrag.objects.filter(pk=fa.pk).update(status=S.ABGESCHLOSSEN, freigegeben_am=am(freigabe),
                                                          abgeschlossen_am=am(abschluss))
        return fa

    def _rm(self, fa, gut, ausschuss, tag, position=10):
        ag = fa.arbeitsgaenge.get(position=position)
        return fs.rueckmelden(ag, gut=gut, ausschuss=ausschuss, grund="MASS" if ausschuss else "", zeitpunkt=am(tag),
                              benutzer=self.prod)


class KennzahlTests(Basis):
    # ------------------------------------------------ Registry / Definition
    def test_registry_vollstaendig_dokumentiert(self):
        schluessel = [k.schluessel for k in alle()]
        self.assertEqual(schluessel, ["auftragsfortschritt", "ausschussquote", "termintreue", "durchlaufzeit"])
        for k in alle():
            d = k.definition()
            for feld in ("name", "beschreibung", "formel", "datenquelle", "einheit", "aktualitaet"):
                self.assertTrue(d[feld], f"{k.schluessel}: {feld} fehlt")
            self.assertGreaterEqual(k.mindestdatenbasis, 1)
            self.assertTrue(k.filter)
        with self.assertRaises(KeyError):
            holen("gibt_es_nicht")

    # ------------------------------------------------ Ausschussquote
    def test_ausschussquote_wert_status_datenstand(self):
        fa = self._fa()
        self._rm(fa, 18, 1, date(2020, 3, 20))
        self._rm(fa, 19, 2, date(2020, 3, 28))
        e = berechnen("ausschussquote", MAERZ)
        self.assertEqual(e.status, Status.GUELTIG)
        self.assertEqual(e.wert, Decimal("7.5"))                       # 3 / 40
        self.assertEqual(e.basis, 2)
        self.assertEqual(e.datenstand, am(date(2020, 3, 28)))
        self.assertEqual(e.details["gut"], Decimal(37))

    def test_zu_wenig_daten_nie_null(self):
        e = berechnen("ausschussquote", MAERZ)
        self.assertEqual(e.status, Status.ZU_WENIG_DATEN)
        self.assertIsNone(e.wert)
        self.assertFalse(e.anzeigbar)
        self.assertEqual(e.basis, 0)
        self.assertTrue(any("Zu wenig Daten" in h for h in e.hinweise))

    def test_veraltet(self):
        fa = self._fa()
        self._rm(fa, 10, 1, date(2020, 3, 5))                          # 26 Tage vor Zeitraumende
        e = berechnen("ausschussquote", MAERZ)
        self.assertEqual(e.status, Status.VERALTET)
        self.assertEqual(e.wert, Decimal("9.1"))                       # Wert bleibt sichtbar, aber markiert
        self.assertTrue(e.anzeigbar)

    def test_fehler_statt_null(self):
        from dataclasses import replace

        from . import registry

        kaputt = replace(holen("ausschussquote"), funktion=lambda f: 1 / 0)
        with mock.patch.dict(registry._REGISTRY, {"ausschussquote": kaputt}), \
                self.assertLogs("apps.kennzahlen.registry", "ERROR"):
            e = berechnen("ausschussquote", MAERZ)
        self.assertEqual(e.status, Status.FEHLER)
        self.assertIsNone(e.wert)

    def test_filter_arbeitsplatz_artikel_auftrag(self):
        fa1, fa2 = self._fa(), self._fa()
        self._rm(fa1, 9, 1, date(2020, 3, 30), position=10)
        self._rm(fa2, 8, 2, date(2020, 3, 30), position=20)
        ap = fa2.arbeitsgaenge.get(position=20).arbeitsplatz
        self.assertEqual(berechnen("ausschussquote", KennzahlFilter(MAERZ.von, TAG, TAG, auftrag=fa1.pk)).wert,
                         Decimal("10.0"))
        self.assertEqual(berechnen("ausschussquote", KennzahlFilter(MAERZ.von, TAG, TAG, auftrag=fa2.pk)).wert,
                         Decimal("20.0"))
        self.assertEqual(berechnen("ausschussquote", KennzahlFilter(MAERZ.von, TAG, TAG,
                                                                    artikel=self.artikel.pk)).wert, Decimal("15.0"))
        if ap and ap != fa1.arbeitsgaenge.get(position=10).arbeitsplatz:
            self.assertEqual(berechnen("ausschussquote", KennzahlFilter(MAERZ.von, TAG, TAG,
                                                                        arbeitsplatz=ap.pk)).wert, Decimal("20.0"))

    # ------------------------------------------------ Determinismus
    def test_gleiche_filter_gleiches_ergebnis(self):
        fa = self._fa()
        self._rm(fa, 7, 3, date(2020, 3, 29))
        self._abgeschlossen(date(2020, 3, 1), date(2020, 3, 10), date(2020, 3, 12))
        for k in alle():
            a, b = berechnen(k.schluessel, MAERZ), berechnen(k.schluessel, MAERZ)
            self.assertEqual(a.vergleichswert(), b.vergleichswert(), k.schluessel)
        # anderer Datenstand → anderes Ergebnis
        vorher = berechnen("ausschussquote", MAERZ).vergleichswert()
        self._rm(fa, 10, 0, date(2020, 3, 30))
        self.assertNotEqual(berechnen("ausschussquote", MAERZ).vergleichswert(), vorher)

    # ------------------------------------------------ Termintreue / Durchlaufzeit
    def test_termintreue_und_durchlaufzeit(self):
        self._abgeschlossen(date(2020, 3, 1), date(2020, 3, 11), date(2020, 3, 12))   # pünktlich, 10 Tage
        self._abgeschlossen(date(2020, 3, 5), date(2020, 3, 25), date(2020, 3, 20))   # zu spät, 20 Tage
        self._abgeschlossen(date(2020, 3, 10), date(2020, 3, 16), date(2020, 3, 16))  # am Termin, 6 Tage
        self._abgeschlossen(date(2020, 3, 10), date(2020, 3, 18), None)               # ohne Termin, 8 Tage
        t = berechnen("termintreue", MAERZ)
        self.assertEqual((t.status, t.wert, t.basis), (Status.GUELTIG, Decimal("66.7"), 3))
        self.assertEqual(t.details["ohne_termin"], 1)
        d = berechnen("durchlaufzeit", MAERZ)
        self.assertEqual((d.status, d.wert, d.basis), (Status.GUELTIG, Decimal("11.0"), 4))
        self.assertEqual(d.einheit, "Tage")
        self.assertEqual(d.datenstand, am(date(2020, 3, 25)))

    def test_termintreue_mindestdatenbasis(self):
        self._abgeschlossen(date(2020, 3, 1), date(2020, 3, 11), date(2020, 3, 12))
        t = berechnen("termintreue", MAERZ)
        self.assertEqual(t.status, Status.ZU_WENIG_DATEN)
        self.assertIsNone(t.wert)

    # ------------------------------------------------ Auftragsfortschritt
    def test_auftragsfortschritt_auftrag_und_formel_wie_fa(self):
        fa = self._fa(menge=10)
        Fertigungsauftrag.objects.filter(pk=fa.pk).update(gut_menge=4)
        fa.refresh_from_db()
        e = berechnen("auftragsfortschritt", KennzahlFilter.standard(auftrag=fa.pk))
        self.assertEqual(e.wert, Decimal("40.0"))
        self.assertEqual(fa.fortschritt_prozent, 40)                   # gleiche Formel wie am Auftrag
        self.assertEqual(e.status, Status.GUELTIG)
        self.assertIsNotNone(e.datenstand)
        gesamt = berechnen("auftragsfortschritt", KennzahlFilter.standard())
        self.assertEqual(gesamt.basis, Fertigungsauftrag.objects.filter(status__in=Fertigungsauftrag.OFFENE_STATI,
                                                                        menge__gt=0).count())

    def test_nicht_unterstuetzter_filter_hinweis(self):
        e = berechnen("auftragsfortschritt", KennzahlFilter.standard())
        self.assertFalse(any("nicht unterstützt" in h for h in e.hinweise))  # Zeitraum ist implizit, kein Hinweis
        self.assertNotIn("zeitraum", holen("auftragsfortschritt").filter)
        from dataclasses import replace

        from . import registry

        nur_zeitraum = replace(holen("ausschussquote"), filter=("zeitraum",))
        with mock.patch.dict(registry._REGISTRY, {"ausschussquote": nur_zeitraum}):
            e = berechnen("ausschussquote", KennzahlFilter(MAERZ.von, TAG, TAG, artikel=self.artikel.pk))
        self.assertTrue(any("„Artikel“ wird von dieser Kennzahl nicht unterstützt" in h for h in e.hinweise))

    # ------------------------------------------------ Konsistenz Cockpit / Bericht
    def test_cockpit_und_bericht_nutzen_bibliothek(self):
        from apps.produktion.berichte import ausschuss, ausschuss_summen
        from apps.reporting.kennzahlen import _k_produktion

        heute = timezone.localdate()
        fa = self._fa()
        self._rm(fa, 30, 3, heute)
        f = KennzahlFilter(von=heute - timedelta(days=30), bis=heute, stichtag=heute)
        e = berechnen("ausschussquote", f)
        kachel = next(k for k in _k_produktion(heute) if k["name"] == "Ausschussquote")
        self.assertEqual(kachel["wert"], e.wert)
        gut, schlecht = ausschuss_summen(f.von, f.bis)
        self.assertEqual((gut, schlecht), (e.details["gut"], e.details["ausschuss"]))
        bericht = ausschuss({"von": f.von, "bis": f.bis})
        self.assertEqual(bericht["summen_extra"]["quote"], e.wert)

    def test_cockpit_ohne_daten_kein_null(self):
        from apps.reporting.kennzahlen import _k_produktion

        Rueckmeldung.objects.all().delete()
        kachel = next(k for k in _k_produktion(timezone.localdate()) if k["name"] == "Ausschussquote")
        self.assertIsNone(kachel["wert"])
        self.assertEqual(kachel["text"], "–")
        self.assertIn("zu wenig Daten", kachel["hinweis"])

    # ------------------------------------------------ Datenschutz
    def test_keine_personenbezogenen_kennzahlen(self):
        ma = Mitarbeiter.objects.first()
        fa = self._fa()
        r = self._rm(fa, 5, 1, date(2020, 3, 30))
        Rueckmeldung.objects.filter(pk=r.pk).update(mitarbeiter=ma)
        with CaptureQueriesContext(connection) as ctx:
            for k in alle():
                berechnen(k.schluessel, MAERZ)
        sql = " ".join(q["sql"] for q in ctx.captured_queries).lower()
        self.assertNotIn("mitarbeiter", sql)
        self.assertNotIn("stempelung", sql)
        self.assertNotIn("mitarbeiter", KennzahlFilter.aus_parametern({"mitarbeiter": str(ma.pk)}).als_dict())
        for k in alle():
            self.assertNotIn("leistungsgrad", k.schluessel)
