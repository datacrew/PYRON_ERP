"""Tests Produktions-Dashboards (P6 A2): Konfiguration, Freigabe/Versionen/Vorschau, Vorlagen, zwei unabhängige
Linien, Rechte und Datensichtbarkeit, Fehlerisolation, Datenstand, Datenschutz, Kennzahlen aus der Bibliothek,
Abfragebudget und Oberfläche."""
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal
from unittest import mock

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.cache import cache
from django.core.management import call_command
from django.db import connection
from django.http import QueryDict
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from apps.core.rechte import modulrechte_setzen
from apps.kennzahlen import registry as kennzahlen
from apps.kennzahlen.filter import KennzahlFilter
from apps.produktion import services as fs
from apps.produktion.models import FAArbeitsgang, FAMaterial, Fertigungsauftrag, Rueckmeldung
from apps.stammdaten.models import Arbeitsplatz, Artikel, Mitarbeiter

from . import konfiguration, services, widgets
from .models import Arbeitsanweisung, HallenmonitorFehler, Monitor, MonitorVersion, Produktionslinie, Vorlage

User = get_user_model()


class Basis(TestCase):
    """Demodaten + zwei Produktionslinien: L1 (DR-1, MP-3, SP-1 – hier laufen die Demo-Aufträge) und
    L2 (EP-63, TS-2, EG-1 – ohne laufende Arbeitsgänge)."""

    @classmethod
    def setUpTestData(cls):
        call_command("erp_demodaten", verbosity=0)
        cls.meister = User.objects.get(username="meister")      # Fertigungsleitung: alle Rechte
        cls.prod = User.objects.get(username="produktion")
        cls.ap = {a.code: a for a in Arbeitsplatz.objects.all()}
        cls.l1 = Produktionslinie.objects.create(code="L1", bezeichnung="Linie 1", pruefmittel_standort="Halle 1")
        cls.l1.arbeitsplaetze.set([cls.ap["DR-1"], cls.ap["MP-3"], cls.ap["SP-1"]])
        cls.l2 = Produktionslinie.objects.create(code="L2", bezeichnung="Linie 2")
        cls.l2.arbeitsplaetze.set([cls.ap["EP-63"], cls.ap["TS-2"], cls.ap["EG-1"]])
        cls.m1 = services.monitor_anlegen("linie-1", "Monitor Linie 1", cls.l1, user=cls.meister)
        services.freigeben(cls.m1, cls.meister)
        cls.m2 = services.monitor_anlegen("linie-2", "Monitor Linie 2", cls.l2, user=cls.meister)
        konf = konfiguration.standard()
        konf.update(spalten=2, aktualisierung_s=120)
        konf["widgets"] = [w for w in konf["widgets"] if w["code"] in ("laufender_auftrag", "naechste_auftraege")]
        services.entwurf_speichern(cls.m2, konf, cls.meister)
        services.freigeben(cls.m2, cls.meister)

    def setUp(self):
        cache.clear()
        self.m1.refresh_from_db()
        self.m2.refresh_from_db()

    def _benutzer(self, name, rechte):
        u = User.objects.create_user(name, password="x")
        modulrechte_setzen(u, rechte)
        return u

    def _als(self, user):
        self.client.force_login(user)


class KonfigurationTests(Basis):
    def test_standard_ist_gueltig(self):
        konf, fehler = konfiguration.normalisieren(konfiguration.standard(), self.l1)
        self.assertEqual(fehler, [])
        self.assertEqual([w["code"] for w in konf["widgets"]], [c for c, _ in konfiguration.STANDARD_WIDGETS])

    def test_grenzen_und_fehler_deutsch(self):
        roh = {"aktualisierung_s": 5, "spalten": "x", "horizont_tage": 61,
               "widgets": [{"code": "gibtsnicht"}, {"code": "laufender_auftrag", "breite": 9,
                                                    "einstellungen": {"anzahl": 999, "unbekannt": 1}},
                           {"code": "laufender_auftrag"}]}
        konf, fehler = konfiguration.normalisieren(roh, self.l1)
        self.assertEqual((konf["aktualisierung_s"], konf["spalten"], konf["horizont_tage"]), (60, 3, 7))
        text = " ".join(fehler)
        for teil in ("zwischen 15 und 3600", "keine ganze Zahl", "zwischen 1 und 60", "Unbekanntes Widget",
                     "Anzahl Zeilen"):
            self.assertIn(teil, text)
        self.assertEqual(len(konf["widgets"]), 1)                       # doppelt → einmal
        self.assertEqual(konf["widgets"][0]["breite"], 3)               # auf Spaltenzahl begrenzt
        self.assertEqual(konf["widgets"][0]["einstellungen"], {"anzahl": 4, "warnung_ausschuss_prozent": 5})

    def test_arbeitsplatzfilter_nur_eigene_linie(self):
        roh = {**konfiguration.standard(), "arbeitsplaetze": [self.ap["DR-1"].pk, self.ap["EG-1"].pk, "x"]}
        konf, fehler = konfiguration.normalisieren(roh, self.l1)
        self.assertEqual(konf["arbeitsplaetze"], [self.ap["DR-1"].pk])
        self.assertTrue(any("nur Arbeitsplätze der Produktionslinie" in f for f in fehler))
        self.assertTrue(any("ungültiger Wert" in f for f in fehler))
        with self.assertRaises(HallenmonitorFehler):
            services.entwurf_speichern(self.m1, roh)

    def test_parameter_typen(self):
        w = widgets.holen("kennzahlen")
        e, fehler = w.einstellungen_normalisieren({"kennzahlen": ["termintreue", "xyz"], "schwelle_ausschuss": "2,5"})
        self.assertTrue(fehler)
        self.assertEqual(e["kennzahlen"], ["auftragsfortschritt", "ausschussquote", "termintreue"])   # Standard
        self.assertEqual(e["schwelle_ausschuss"], 2.5)
        m = widgets.holen("materialhinweise")
        self.assertTrue(m.einstellungen_normalisieren({"nur_fehlteile": "on"})[0]["nur_fehlteile"])

    def test_aus_formular(self):
        q = QueryDict(mutable=True)
        q.update({"aktualisierung_s": "30", "spalten": "2", "horizont_tage": "3",
                  "w-naechste_auftraege-aktiv": "on", "w-naechste_auftraege-position": "1",
                  "w-naechste_auftraege-breite": "1", "w-naechste_auftraege-p-anzahl": "3",
                  "w-laufender_auftrag-aktiv": "on", "w-laufender_auftrag-position": "2",
                  "w-laufender_auftrag-breite": "2", "w-laufender_auftrag-p-anzahl": "2",
                  "w-laufender_auftrag-p-warnung_ausschuss_prozent": "7,5",
                  "w-materialhinweise-p-anzahl": "3"})                       # nicht aktiv → nicht übernommen
        q.setlist("arbeitsplaetze", [str(self.ap["SP-1"].pk)])
        konf, fehler = konfiguration.normalisieren(konfiguration.aus_formular(q), self.l1)
        self.assertEqual(fehler, [])
        self.assertEqual([w["code"] for w in konf["widgets"]], ["naechste_auftraege", "laufender_auftrag"])
        self.assertEqual(konf["widgets"][1]["einstellungen"]["warnung_ausschuss_prozent"], 7.5)
        self.assertEqual((konf["aktualisierung_s"], konf["spalten"], konf["arbeitsplaetze"]),
                         (30, 2, [self.ap["SP-1"].pk]))


class FreigabeTests(Basis):
    def test_freigabe_versionen_und_unveraenderlich(self):
        self.assertEqual(self.m1.version, 1)
        with self.assertRaisesMessage(HallenmonitorFehler, "entspricht bereits"):
            services.freigeben(self.m1, self.meister)
        konf = dict(self.m1.entwurf, aktualisierung_s=300)
        services.entwurf_speichern(self.m1, konf, self.meister)
        self.assertTrue(self.m1.hat_entwurf)
        services.freigeben(self.m1, self.meister, "Intervall 5 min")
        self.m1.refresh_from_db()
        self.assertEqual((self.m1.version, self.m1.konfiguration["aktualisierung_s"]), (2, 300))
        v = self.m1.versionen.get(version=2)
        self.assertEqual((v.kommentar, v.freigegeben_von), ("Intervall 5 min", self.meister))
        v.kommentar = "geändert"
        with self.assertRaises(HallenmonitorFehler):
            v.save()
        with self.assertRaises(HallenmonitorFehler):
            v.delete()

    def test_vorschau_zeigt_entwurf_anzeige_die_freigabe(self):
        konf = dict(self.m1.entwurf)
        konf["widgets"] = [w for w in konf["widgets"] if w["code"] == "naechste_auftraege"]
        services.entwurf_speichern(self.m1, konf, self.meister)
        anzeige = services.anzeigen(self.m1, self.meister)
        vorschau = services.anzeigen(self.m1, self.meister, vorschau=True)
        self.assertGreater(len(anzeige["karten"]), 1)
        self.assertEqual([c["code"] for c in vorschau["karten"]], ["naechste_auftraege"])
        self._als(self.meister)
        r = self.client.get("/hallenmonitor/monitore/linie-1/vorschau/")
        self.assertContains(r, "Vorschau des Entwurfs")
        self.assertNotContains(r, "Laufende Aufträge")
        r = self.client.get("/hallenmonitor/anzeige/linie-1/")
        self.assertContains(r, "Laufende Aufträge")
        # UI-Modernisierung Punkt 4: Bildschirm wach halten (Wake Lock) und Vollbild-Knopf
        self.assertContains(r, "data-erp-wachhalten")
        self.assertContains(r, "data-erp-vollbild")
        self.assertContains(r, "js/erp-browser.js")
        # verwerfen → zurück zur freigegebenen Fassung
        self.client.post("/hallenmonitor/monitore/linie-1/verwerfen/")
        self.m1.refresh_from_db()
        self.assertFalse(self.m1.hat_entwurf)
        self.assertEqual(self.m1.version, 1)

    def test_wiederherstellen_als_neue_version(self):
        v1 = self.m1.konfiguration
        services.entwurf_speichern(self.m1, dict(v1, spalten=1), self.meister)
        services.freigeben(self.m1, self.meister)
        self._als(self.meister)
        r = self.client.post("/hallenmonitor/monitore/linie-1/wiederherstellen/1/")
        self.assertRedirects(r, "/hallenmonitor/monitore/linie-1/bearbeiten/")
        self.m1.refresh_from_db()
        self.assertEqual(self.m1.version, 3)
        self.assertEqual(self.m1.konfiguration["spalten"], v1["spalten"])
        self.assertEqual(self.m1.versionen.get(version=3).kommentar, "Wiederhergestellt aus Version 1")
        self.assertEqual(MonitorVersion.objects.filter(monitor=self.m1).count(), 3)
        with self.assertRaises(HallenmonitorFehler):
            services.wiederherstellen(self.m1, 99)

    def test_nicht_freigegeben_und_inaktiv(self):
        neu = services.monitor_anlegen("linie-1b", "Neu", self.l1)
        self._als(self.prod)
        self.assertContains(self.client.get("/hallenmonitor/anzeige/linie-1b/"), "noch nicht freigegeben")
        r = self.client.get("/hallenmonitor/anzeige/linie-1b/daten/")
        self.assertEqual(r.status_code, 404)
        self.assertIn("nicht (mehr) freigegeben", r.json()["meldung"])
        Monitor.objects.filter(pk=self.m1.pk).update(aktiv=False)
        self.assertContains(self.client.get("/hallenmonitor/anzeige/linie-1/"), "deaktiviert")
        self.assertEqual(neu.version, 0)

    def test_vorlagen(self):
        vorlage = services.als_vorlage_speichern(self.m2, "Kompakt L2", user=self.meister)
        self.assertEqual(vorlage.linie, self.l2)
        neu = services.monitor_anlegen("linie-2b", "Zweiter Monitor L2", self.l2, vorlage)
        self.assertEqual([w["code"] for w in neu.entwurf["widgets"]], ["laufender_auftrag", "naechste_auftraege"])
        with self.assertRaisesMessage(HallenmonitorFehler, "anderen Produktionslinie"):
            services.monitor_anlegen("linie-1c", "Falsch", self.l1, vorlage)
        alle = services.als_vorlage_speichern(self.m1, "Standard alle", nur_diese_linie=False)
        self.assertIsNone(alle.linie)
        self.assertEqual(alle.konfiguration["arbeitsplaetze"], [])
        self.assertEqual(services.monitor_anlegen("linie-2c", "Aus allgemeiner Vorlage", self.l2, alle).entwurf,
                         alle.konfiguration)
        # Oberfläche: Formular lehnt Vorlage einer fremden Linie ab
        self._als(self.meister)
        r = self.client.post("/hallenmonitor/monitore/neu/", {"code": "x-1", "bezeichnung": "X", "linie": self.l1.pk,
                                                              "vorlage": vorlage.pk})
        self.assertEqual(r.status_code, 200)
        self.assertFalse(Monitor.objects.filter(code="x-1").exists())


class LinienTests(Basis):
    def test_zwei_linien_unabhaengig(self):
        self.assertNotEqual(self.m1.konfiguration, self.m2.konfiguration)
        # Arbeitsgang ohne Rückmeldung an L2 laufen lassen
        fa, _ = fs.freigeben(fs.fa_anlegen(Artikel.objects.get(artikelnummer="F-5000"), 10, benutzer=self.prod),
                             self.prod)
        FAArbeitsgang.objects.filter(auftrag=fa).update(arbeitsplatz=self.ap["EG-1"])
        FAArbeitsgang.objects.filter(auftrag=fa, position=10).update(status=FAArbeitsgang.Status.LAEUFT)
        laufende_l1 = set(FAArbeitsgang.objects.filter(
            arbeitsplatz__in=self.l1.arbeitsplaetze.all(), status=FAArbeitsgang.Status.LAEUFT,
            auftrag__status__in=Fertigungsauftrag.OFFENE_STATI).values_list("auftrag__nummer", flat=True))
        self.assertTrue(laufende_l1)
        self._als(self.prod)
        r2 = self.client.get("/hallenmonitor/anzeige/linie-2/")
        html2 = r2.content.decode()
        self.assertIn(fa.nummer, html2)
        self.assertIn("Noch keine Rückmeldung", html2)                  # fehlende Daten: „–“, nicht 0 %
        self.assertNotIn("0 %", html2)
        for nummer in laufende_l1:
            self.assertNotIn(nummer, html2)
        self.assertNotIn("Materialhinweise", html2)                      # nicht in der L2-Konfiguration
        html1 = self.client.get("/hallenmonitor/anzeige/linie-1/").content.decode()
        self.assertNotIn(fa.nummer, html1)
        for nummer in laufende_l1:
            self.assertIn(nummer, html1)

    def test_arbeitsplatzfilter_innerhalb_der_linie(self):
        konf = dict(self.m1.entwurf, arbeitsplaetze=[self.ap["SP-1"].pk])
        services.entwurf_speichern(self.m1, konf)
        daten = services.anzeigen(self.m1, self.meister, vorschau=True)
        self.assertEqual(daten["kontext"].arbeitsplatz_ids, [self.ap["SP-1"].pk])
        html = "".join(c["html"] for c in daten["karten"] if c["code"] == "laufender_auftrag")
        self.assertIn("SP-1", html)
        self.assertNotIn("DR-1", html)

    def test_linie_ohne_arbeitsplaetze(self):
        leer = Produktionslinie.objects.create(code="L0", bezeichnung="Leer")
        m = services.monitor_anlegen("leer", "Leer", leer)
        services.freigeben(m)
        daten = services.anzeigen(m, self.meister)
        self.assertTrue(daten["ohne_arbeitsplaetze"])
        self.assertEqual(daten["fehler"], 0)


class RechteTests(Basis):
    def test_ohne_recht(self):
        lager = User.objects.get(username="lager")
        self._als(lager)
        for url in ("/hallenmonitor/", "/hallenmonitor/anzeige/linie-1/", "/hallenmonitor/linien/"):
            self.assertEqual(self.client.get(url).status_code, 403, url)
        r = self.client.get("/hallenmonitor/anzeige/linie-1/daten/")
        self.assertEqual(r.status_code, 403)
        self.assertIn("Keine Berechtigung", r.json()["meldung"])
        self.client.logout()
        self.assertEqual(self.client.get("/hallenmonitor/anzeige/linie-1/").status_code, 302)
        r = self.client.get("/hallenmonitor/anzeige/linie-1/daten/")
        self.assertEqual(r.status_code, 401)
        self.assertIn("Sitzung abgelaufen", r.json()["meldung"])

    def test_lesen_aendern_freigeben_getrennt(self):
        self._als(self.prod)                                             # Produktion: nur lesen
        self.assertEqual(self.client.get("/hallenmonitor/anzeige/linie-1/").status_code, 200)
        self.assertEqual(self.client.get("/hallenmonitor/monitore/linie-1/bearbeiten/").status_code, 403)
        self.assertEqual(self.client.get("/hallenmonitor/monitore/linie-1/vorschau/").status_code, 403)
        self.assertEqual(self.client.post("/hallenmonitor/monitore/linie-1/freigeben/").status_code, 403)
        av = User.objects.create_user("av", password="x")
        av.groups.add(Group.objects.get(name="Arbeitsvorbereitung"))
        self._als(av)                                                    # Arbeitsvorbereitung: bearbeiten, nicht freigeben
        r = self.client.get("/hallenmonitor/monitore/linie-1/bearbeiten/")
        self.assertEqual(r.status_code, 200)
        self.assertNotContains(r, "/hallenmonitor/monitore/linie-1/freigeben/")
        self.assertEqual(self.client.post("/hallenmonitor/monitore/linie-1/freigeben/").status_code, 403)
        self.assertEqual(self.client.post("/hallenmonitor/monitore/linie-1/wiederherstellen/1/").status_code, 403)

    def test_bearbeiten_und_freigeben_ueber_oberflaeche(self):
        self._als(self.meister)
        r = self.client.get("/hallenmonitor/monitore/linie-1/bearbeiten/")
        self.assertContains(r, "Laufende Aufträge")
        daten = {"bezeichnung": "Monitor Linie 1", "aktiv": "on", "aktualisierung_s": "30", "spalten": "2",
                 "horizont_tage": "5", "w-wartung-aktiv": "on", "w-wartung-position": "1",
                 "w-wartung-breite": "2", "w-wartung-p-anzahl": "3", "weiter": "vorschau"}
        r = self.client.post("/hallenmonitor/monitore/linie-1/bearbeiten/", daten)
        self.assertRedirects(r, "/hallenmonitor/monitore/linie-1/vorschau/")
        self.m1.refresh_from_db()
        self.assertEqual([w["code"] for w in self.m1.entwurf["widgets"]], ["wartung"])
        self.assertEqual(self.m1.konfiguration["aktualisierung_s"], 60)  # Anzeige unverändert bis zur Freigabe
        r = self.client.post("/hallenmonitor/monitore/linie-1/bearbeiten/", {**daten, "spalten": "9"})
        self.assertContains(r, "zwischen 1 und 4", status_code=400)
        self.client.post("/hallenmonitor/monitore/linie-1/freigeben/", {"kommentar": "nur Wartung"})
        self.m1.refresh_from_db()
        self.assertEqual((self.m1.version, self.m1.konfiguration["aktualisierung_s"]), (2, 30))

    def test_widget_ohne_quellrecht_ausgeblendet(self):
        u = self._benutzer("nurprod", {"hallenmonitor": ["lesen"], "produktion": ["lesen"]})
        self._als(u)
        r = self.client.get("/hallenmonitor/anzeige/linie-1/")
        self.assertEqual(r.status_code, 200)
        for titel in ("Wartung und Störungen", "Fällige Prüfungen", "Materialhinweise"):
            self.assertNotContains(r, titel)
        self.assertContains(r, "Laufende Aufträge")
        self.assertContains(r, "fehlendes Leserecht auf das Quellmodul")
        self.assertContains(r, "4 Anzeige(n) ausgeblendet")    # Material, Kennzahlen, Prüfungen, Wartung
        self.assertNotContains(r, 'data-widget="kennzahlen"')
        self.assertContains(r, 'data-widget="arbeitsanweisungen"')

    def test_profil_hallenmonitor_und_menue(self):
        from apps.core.models import Modul
        from apps.core.permissions import hat_recht

        self.assertTrue(Modul.objects.get(code="hallenmonitor").aktiv)
        kiosk = User.objects.create_user("kiosk", password="x")
        kiosk.groups.add(Group.objects.get(name="Hallenmonitor"))
        for modul in ("hallenmonitor", "produktion", "kennzahlen", "lager", "instandhaltung", "pruefmittel"):
            self.assertTrue(hat_recht(kiosk, modul), modul)
        self.assertFalse(hat_recht(kiosk, "hallenmonitor", "aendern"))
        self.assertFalse(hat_recht(kiosk, "verwaltung"))
        self._als(kiosk)
        r = self.client.get("/hallenmonitor/anzeige/linie-1/")
        self.assertEqual(r.status_code, 200)
        self.assertNotContains(r, "hm-fehler text-danger")
        self._als(self.meister)
        self.assertContains(self.client.get("/"), "/hallenmonitor/")


class AnzeigeTests(Basis):
    def test_datenstand_und_aktualisierung(self):
        self._als(self.prod)
        r = self.client.get("/hallenmonitor/anzeige/linie-1/")
        for text in ("Abgefragt:", "Datenstand:", "Aktualisierung fehlgeschlagen",
                     'var url = "/hallenmonitor/anzeige/linie'):
            self.assertContains(r, text)
        self.assertIn("no-cache", r.headers.get("Cache-Control", "") + r.headers.get("Expires", "no-cache"))
        d = self.client.get("/hallenmonitor/anzeige/linie-1/daten/").json()
        self.assertEqual((d["version"], d["aktualisierung_s"], d["fehler"]), (1, 60, 0))
        self.assertIsNotNone(d["datenstand"])                            # jüngster angezeigter Datensatz
        self.assertRegex(d["abgefragt"], r"^\d\d\.\d\d\.\d{4} \d\d:\d\d:\d\d$")
        self.assertContains(r, f'id="hm-datenstand">{d["datenstand"]}<')
        self.assertIn("Laufende Aufträge", d["html"])

    def test_fehlerhaftes_widget_isoliert(self):
        def kaputt(k, e):
            raise RuntimeError("Datenbank weg")

        defekt = replace(widgets.holen("naechste_auftraege"), daten=kaputt)
        with mock.patch.dict(widgets._REGISTRY, {"naechste_auftraege": defekt}), \
                self.assertLogs("erp.hallenmonitor", "ERROR"):
            self._als(self.prod)
            d = self.client.get("/hallenmonitor/anzeige/linie-1/daten/").json()
        self.assertEqual(d["fehler"], 1)
        self.assertIn("konnte nicht geladen werden", d["html"])
        self.assertIn("Laufende Aufträge", d["html"])
        self.assertNotIn("Datenbank weg", d["html"])

    def test_keine_personenbezogenen_daten(self):
        from apps.instandhaltung.models import Stoermeldung

        Stoermeldung.objects.create(nummer="ST-T-1", beschreibung="Spindel blockiert", arbeitsplatz=self.ap["DR-1"],
                                    stillstand=True, gemeldet_von=self.meister)
        namen = set()
        for ma in Mitarbeiter.objects.all():
            namen |= {ma.nachname, f"{ma.vorname} {ma.nachname}", ma.personalnummer}
        namen |= {self.meister.get_full_name(), self.meister.last_name}
        self.assertTrue(Rueckmeldung.objects.filter(mitarbeiter__isnull=False,
                                                    arbeitsgang__arbeitsplatz__in=self.l1.arbeitsplaetze.all())
                        .exists())
        self._als(User.objects.get(username="admin"))
        html = self.client.get("/hallenmonitor/anzeige/linie-1/").content.decode()
        self.assertIn("Spindel blockiert", html)
        self.assertIn("Stillstand", html)
        for name in namen:
            self.assertNotIn(name, html, name)
        self.assertNotIn("Leistungsgrad", html)

    def test_materialhinweis_fehlteil(self):
        fa = Fertigungsauftrag.objects.filter(arbeitsgaenge__arbeitsplatz__in=self.l1.arbeitsplaetze.all(),
                                              arbeitsgaenge__status=FAArbeitsgang.Status.LAEUFT).first()
        material = Artikel.objects.get(artikelnummer="R-1020")
        FAMaterial.objects.create(auftrag=fa, position=990, artikel=material, soll_menge=Decimal("9999999"))
        daten = services.anzeigen(self.m1, self.meister)
        html = next(c["html"] for c in daten["karten"] if c["code"] == "materialhinweise")
        self.assertIn("R-1020", html)
        self.assertIn(fa.nummer, html)

    def test_arbeitsanweisung_gueltigkeit(self):
        heute = timezone.localdate()
        Arbeitsanweisung.objects.create(titel="Schutzbrille tragen", text="Pflicht an DR-1", linie=self.l1,
                                        wichtig=True)
        Arbeitsanweisung.objects.create(titel="Abgelaufen", text="alt", linie=self.l1,
                                        gueltig_bis=heute - timedelta(days=1))
        Arbeitsanweisung.objects.create(titel="Andere Linie", text="x", linie=self.l2)
        Arbeitsanweisung.objects.create(titel="Platzbezogen", text="x", arbeitsplatz=self.ap["SP-1"])
        daten = services.anzeigen(self.m1, self.meister)
        html = next(c["html"] for c in daten["karten"] if c["code"] == "arbeitsanweisungen")
        self.assertIn("Schutzbrille tragen", html)
        self.assertIn("Platzbezogen", html)
        self.assertNotIn("Abgelaufen", html)
        self.assertNotIn("Andere Linie", html)

    def test_pruefungen_nach_standort(self):
        from apps.pruefmittel.models import Pruefmittel

        heute = timezone.localdate()
        Pruefmittel.objects.create(nummer="PM-T1", bezeichnung="Messschieber", standort="Halle 1 / DR-1",
                                   naechste_faelligkeit=heute - timedelta(days=2))
        Pruefmittel.objects.create(nummer="PM-T2", bezeichnung="Lehre fern", standort="Halle 1",
                                   naechste_faelligkeit=heute + timedelta(days=300))
        Pruefmittel.objects.create(nummer="PM-T3", bezeichnung="Andere Halle", standort="Halle 2",
                                   naechste_faelligkeit=heute - timedelta(days=2))
        daten = services.anzeigen(self.m1, self.meister)
        html = next(c["html"] for c in daten["karten"] if c["code"] == "pruefungen")
        self.assertIn("PM-T1", html)
        self.assertIn("überfällig", html)
        self.assertNotIn("PM-T2", html)
        self.assertNotIn("PM-T3", html)
        # Linie ohne Standort → Hinweis statt leerer Liste
        konf = dict(self.m2.konfiguration)
        konf["widgets"] = konf["widgets"] + [{"code": "pruefungen", "breite": 1, "einstellungen": {}}]
        services.entwurf_speichern(self.m2, konf)
        daten = services.anzeigen(self.m2, self.meister, vorschau=True)
        html = next(c["html"] for c in daten["karten"] if c["code"] == "pruefungen")
        self.assertIn("kein Prüfmittel-Standort", html)

    def test_kennzahlen_aus_bibliothek(self):
        from .standard_widgets import kennzahlen_widget

        konf, _ = konfiguration.normalisieren(self.m1.konfiguration)
        k = services.kontext_bauen(self.m1, konf, self.meister)
        e = next(w["einstellungen"] for w in konf["widgets"] if w["code"] == "kennzahlen")
        ergebnis = kennzahlen_widget(k, e)
        self.assertEqual([kz.schluessel for kz in ergebnis["spalten"]], e["kennzahlen"])
        self.assertEqual(len(ergebnis["zeilen"]), 3)
        for (pk, code, _), zeile in zip(k.arbeitsplaetze, ergebnis["zeilen"]):
            self.assertEqual(zeile["code"], code)
            for wert in zeile["werte"]:
                direkt = kennzahlen.berechnen(wert["k"].schluessel,
                                              KennzahlFilter.standard(k.heute, tage=e["zeitraum_tage"],
                                                                      arbeitsplatz=pk))
                self.assertEqual((wert["e"].wert, wert["e"].status), (direkt.wert, direkt.status))
                if not wert["e"].anzeigbar:
                    self.assertFalse(wert["verletzt"])

    def test_abfragebudget(self):
        """Abnahme: ≤ 15 Queries je Aufruf von Hallenmonitor und Aktualisierung (nach dem ersten Aufruf)."""
        self._als(self.prod)
        for url in ("/hallenmonitor/anzeige/linie-1/", "/hallenmonitor/anzeige/linie-1/daten/",
                    "/hallenmonitor/"):
            self.client.get(url)
            with CaptureQueriesContext(connection) as ctx:
                r = self.client.get(url)
            self.assertEqual(r.status_code, 200)
            self.assertLessEqual(len(ctx), 15, f"{url}: {len(ctx)} Queries")


class OberflaecheTests(Basis):
    def test_seiten_erreichbar(self):
        self._als(self.meister)
        for url in ("/hallenmonitor/", "/hallenmonitor/linien/", "/hallenmonitor/linien/neu/",
                    f"/hallenmonitor/linien/{self.l1.pk}/", "/hallenmonitor/vorlagen/",
                    "/hallenmonitor/anweisungen/", "/hallenmonitor/anweisungen/neu/", "/hallenmonitor/monitore/neu/",
                    "/hallenmonitor/monitore/linie-1/bearbeiten/", "/hallenmonitor/monitore/linie-1/vorschau/",
                    "/hallenmonitor/monitore/linie-1/vorschau-daten/", "/hallenmonitor/monitore/linie-1/loeschen/"):
            self.assertEqual(self.client.get(url).status_code, 200, url)

    def test_monitor_anlegen_als_vorlage_loeschen(self):
        self._als(self.meister)
        r = self.client.post("/hallenmonitor/monitore/neu/", {"code": "linie-2-b", "bezeichnung": "L2 Halle Süd",
                                                              "linie": self.l2.pk})
        self.assertRedirects(r, "/hallenmonitor/monitore/linie-2-b/bearbeiten/")
        self.client.post("/hallenmonitor/monitore/linie-2-b/als-vorlage/", {"bezeichnung": "Süd"})
        self.assertTrue(Vorlage.objects.filter(bezeichnung="Süd", linie=self.l2).exists())
        r = self.client.post("/hallenmonitor/monitore/linie-2-b/loeschen/")
        self.assertRedirects(r, "/hallenmonitor/")
        self.assertFalse(Monitor.objects.filter(code="linie-2-b").exists())

    def test_eigenes_widget_registrieren(self):
        """Neue Widgets lassen sich wie in docs/Dashboards.md beschrieben ergänzen."""
        w = widgets.MonitorWidget(code="test_hallo", titel="Hallo", template="hallenmonitor/widgets/_leer.html",
                                  daten=lambda k, e: {"text": f"Hallo {k.linie.code} x{e['n']}"},
                                  module=("produktion",), parameter=(widgets.Parameter("n", "N", standard=2),))
        with mock.patch.dict(widgets._REGISTRY, {"test_hallo": w}):
            konf, fehler = konfiguration.normalisieren(
                {"widgets": [{"code": "test_hallo", "einstellungen": {"n": "3"}}]}, self.l1)
            self.assertEqual(fehler, [])
            services.entwurf_speichern(self.m1, konf)
            daten = services.anzeigen(self.m1, self.prod, vorschau=True)
        self.assertIn("Hallo L1 x3", daten["karten"][0]["html"])
