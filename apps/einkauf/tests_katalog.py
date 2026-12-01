"""Tests Lieferantenkatalog (Feature 6): Modell, Staffelpreis, Gültigkeit, Import, Bestellmaske, API, Rechte."""
from datetime import date, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from apps.einkauf import katalog, katalog_import
from apps.einkauf.models import Lieferantenartikel
from apps.stammdaten.models import Artikel, Geschaeftspartner


class KatalogBasis(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("erp_demodaten", verbosity=0)
        User = get_user_model()
        cls.einkauf = User.objects.get(username="einkauf")
        cls.gast = User.objects.get(username="gast")
        cls.lager = User.objects.get(username="lager")
        cls.vertrieb = User.objects.get(username="vertrieb")
        cls.schmidt = Geschaeftspartner.objects.get(name="Stahlhandel Schmidt GmbH")
        cls.r1010 = Artikel.objects.get(artikelnummer="R-1010")
        cls.r1000 = Artikel.objects.get(artikelnummer="R-1000")


class KatalogImportTests(KatalogBasis):
    def csv(self, text):
        return text.replace("\n", "\r\n")

    def test_import_mit_staffeln_und_vorgaenger(self):
        alt = katalog.eintrag_fuer(self.schmidt, self.r1010)
        ab = date.today() + timedelta(days=30)
        text = ("artikelnummer;lieferanten_artikelnummer;preis;ab_menge;mindestmenge;lieferzeit_tage;gueltig_ab\n"
                f"R-1010;SH-C45-20;4,90;;50;12;{ab:%d.%m.%Y}\n"
                f"R-1010;SH-C45-20;4,60;1.000;50;12;{ab:%d.%m.%Y}\n")
        erg = katalog_import.importieren(self.csv(text), self.schmidt)
        self.assertEqual((erg.neu, erg.geaendert, erg.beendet, erg.fehler), (1, 0, 1, []))
        alt.refresh_from_db()
        self.assertEqual(alt.gueltig_bis, ab - timedelta(days=1))
        neu = Lieferantenartikel.objects.get(lieferant=self.schmidt, artikel=self.r1010, gueltig_ab=ab)
        self.assertEqual(neu.einkaufspreis, Decimal("4.90"))
        self.assertEqual(neu.lieferzeit_tage, 12)
        self.assertEqual(neu.staffelpreis_bestelleinheit(Decimal("1000")), Decimal("4.60"))
        self.assertEqual(katalog.eintrag_fuer(self.schmidt, self.r1010, ab), neu)
        self.assertEqual(katalog.eintrag_fuer(self.schmidt, self.r1010), alt)

    def test_import_fehlerfaelle_deutsch(self):
        text = ("artikelnummer;preis;ab_menge;gueltig_ab\n"
                "GIBTSNICHT;1,00;;\n"
                "R-1000;abc;;\n"
                "R-1010;5,00;;31.02.2027\n"
                "R-1020;0,07;;\n"
                "R-1020;0,06;;\n")
        erg = katalog_import.analysieren(text, self.schmidt)
        meldungen = " | ".join(t for _, t in erg.fehler)
        self.assertIn("Artikel „GIBTSNICHT“ nicht gefunden", meldungen)
        self.assertIn("keine gültige Zahl", meldungen)
        self.assertIn("kein gültiges Datum", meldungen)
        self.assertIn("Grundpreis für R-1020 ist doppelt", meldungen)
        self.assertEqual([z for z, _ in erg.fehler], [2, 3, 4, 6])
        self.assertEqual(erg.gueltige, [])
        bericht = katalog_import.fehlerbericht_csv(erg).decode("utf-8-sig")
        self.assertIn("Zeile;Fehler", bericht)

    def test_kopfzeile_und_kodierung(self):
        with self.assertRaisesMessage(katalog_import.ImportFehler, "Kopfzeile unvollständig"):
            katalog_import.analysieren("foo;bar\n1;2\n", self.schmidt)
        with self.assertRaisesMessage(katalog_import.ImportFehler, "leer"):
            katalog_import.analysieren("", self.schmidt)
        self.assertEqual(katalog_import.dekodieren("Größe".encode("cp1252")), "Größe")
        self.assertEqual(katalog_import.zahl("1.234,50", "Preis"), Decimal("1234.50"))
        self.assertEqual(katalog_import.zahl("1234.5", "Preis"), Decimal("1234.5"))

    def test_ueberschneidung_ohne_stichtag_wird_gemeldet(self):
        # vorhandener offener Eintrag ohne gueltig_ab + neue Zeile ohne gueltig_ab = derselbe Eintrag (Änderung)
        erg = katalog_import.importieren("artikelnummer;preis\nR-1010;4,70\n", self.schmidt)
        self.assertEqual((erg.neu, erg.geaendert), (0, 1))
        self.assertEqual(katalog.eintrag_fuer(self.schmidt, self.r1010).einkaufspreis, Decimal("4.70"))
        # Staffeln bleiben ohne Spalte ab_menge erhalten
        self.assertTrue(katalog.eintrag_fuer(self.schmidt, self.r1010).staffeln.exists())

    def test_web_vorschau_und_uebernahme(self):
        self.client.force_login(self.einkauf)
        datei = SimpleUploadedFile("preise.csv", "artikelnummer;preis\nR-1010;4,75\nXX;1\n".encode("utf-8"))
        r = self.client.post(reverse("einkauf:katalog_import"), {"lieferant": self.schmidt.pk, "datei": datei})
        self.assertContains(r, "Fehlerbericht")
        self.assertContains(r, "Artikel „XX“ nicht gefunden")
        kennung = r.context["kennung"]
        self.assertTrue(kennung)
        self.assertEqual(katalog.eintrag_fuer(self.schmidt, self.r1010).einkaufspreis, Decimal("4.8000"))
        r = self.client.post(reverse("einkauf:katalog_import"), {"lieferant": self.schmidt.pk, "kennung": kennung})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(katalog.eintrag_fuer(self.schmidt, self.r1010).einkaufspreis, Decimal("4.75"))
        # Kennung ist verbraucht bzw. fremde Kennung wird abgewiesen
        r = self.client.post(reverse("einkauf:katalog_import"), {"lieferant": self.schmidt.pk, "kennung": kennung},
                             follow=True)
        self.assertContains(r, "nicht mehr vorhanden")

    def test_import_ueber_job_queue(self):
        from apps.jobs import queue
        from apps.jobs.models import Job
        self.client.force_login(self.einkauf)
        datei = SimpleUploadedFile("preise.csv", "artikelnummer;preis\nR-1010;4,65\n".encode("utf-8"))
        r = self.client.post(reverse("einkauf:katalog_import"),
                             {"lieferant": self.schmidt.pk, "datei": datei, "hintergrund": "on"})
        self.assertEqual(r.status_code, 302)
        job = Job.objects.get(typ="einkauf.katalogimport")
        queue.sofort_ausfuehren(job)
        job.refresh_from_db()
        self.assertIn("1 geändert", job.ergebnis["meldung"])
        self.assertEqual(katalog.eintrag_fuer(self.schmidt, self.r1010).einkaufspreis, Decimal("4.65"))

    def test_import_rechte(self):
        for benutzer in (self.gast, self.lager, self.vertrieb):
            self.client.force_login(benutzer)
            self.assertEqual(self.client.get(reverse("einkauf:katalog_import")).status_code, 403)


class BestellmaskeTests(KatalogBasis):
    def formular(self, positionen, **kopf):
        daten = {"typ": "BESTELLUNG", "lieferant": self.schmidt.pk, "datum": date.today().isoformat(),
                 "pos-TOTAL_FORMS": str(max(len(positionen), 1)), "pos-INITIAL_FORMS": "0",
                 "pos-MIN_NUM_FORMS": "0", "pos-MAX_NUM_FORMS": "1000", **kopf}
        for i, pos in enumerate(positionen):
            for k, v in pos.items():
                daten[f"pos-{i}-{k}"] = v
        return daten

    def test_uebernahme_staffelpreis_termin_und_hinweis(self):
        from apps.einkauf.models import Bestellung
        self.client.force_login(self.einkauf)
        r = self.client.post(reverse("einkauf:neu"), self.formular([
            {"artikel": self.r1010.pk, "menge": "1.200"},           # Staffel ab 1000 → 4,50
            {"artikel": self.r1000.pk, "menge": "100"},             # unter Mindestmenge 500
        ]), follow=True)
        b = Bestellung.objects.latest("pk")
        p1, p2 = b.positionen.order_by("position")
        self.assertEqual((p1.einzelpreis, p1.lieferanten_artikelnummer, p1.einheit),
                         (Decimal("4.5000"), "SH-C45-20", "m"))
        self.assertEqual(p1.liefertermin, date.today() + timedelta(days=10))
        self.assertEqual(p2.einzelpreis, Decimal("1.1500"))
        self.assertContains(r, "Mindestbestellmenge 500 kg unterschritten")

    def test_manueller_preis_und_kopftermin_bleiben(self):
        from apps.einkauf.models import Bestellung
        self.client.force_login(self.einkauf)
        termin = (date.today() + timedelta(days=3)).isoformat()
        self.client.post(reverse("einkauf:neu"), self.formular(
            [{"artikel": self.r1010.pk, "menge": "1500", "einzelpreis": "4,99", "lieferanten_artikelnummer": "X"}],
            liefertermin=termin))
        p = Bestellung.objects.latest("pk").positionen.get()
        self.assertEqual((p.einzelpreis, p.lieferanten_artikelnummer, p.liefertermin), (Decimal("4.99"), "X", None))

    def test_mengenaenderung_ermittelt_staffelpreis_neu(self):
        from apps.einkauf.models import Bestellung
        self.client.force_login(self.einkauf)
        self.client.post(reverse("einkauf:neu"), self.formular([{"artikel": self.r1010.pk, "menge": "100"}]))
        b = Bestellung.objects.latest("pk")
        p = b.positionen.get()
        self.assertEqual(p.einzelpreis, Decimal("4.8000"))
        r = self.client.get(reverse("einkauf:bearbeiten", args=[b.pk]))
        formset = r.context["formset"]
        daten = self.formular([], **{"datum": b.datum.isoformat()})
        daten.update({"pos-TOTAL_FORMS": "1", "pos-INITIAL_FORMS": "1"})
        for feld in formset.forms[0].fields:
            wert = formset.forms[0][feld].value()
            if wert is not None and feld != "DELETE":
                daten[f"pos-0-{feld}"] = wert
        daten["pos-0-menge"] = "2500"
        r = self.client.post(reverse("einkauf:bearbeiten", args=[b.pk]), daten)
        self.assertEqual(r.status_code, 302)
        p.refresh_from_db()
        self.assertEqual(p.einzelpreis, Decimal("4.3500"))        # Staffel ab 2000

    def test_festgeschriebene_bestellung_bleibt_unveraendert(self):
        from apps.einkauf import services
        from apps.einkauf.models import Bestellung
        self.client.force_login(self.einkauf)
        self.client.post(reverse("einkauf:neu"), self.formular([{"artikel": self.r1010.pk, "menge": "100"}]))
        b = services.freigeben(Bestellung.objects.latest("pk"), self.einkauf)
        katalog.staffeln_setzen(katalog.eintrag_fuer(self.schmidt, self.r1010), [(Decimal("1"), Decimal("3.00"))])
        r = self.client.get(reverse("einkauf:bearbeiten", args=[b.pk]))
        self.assertEqual(r.status_code, 302)                          # nicht mehr bearbeitbar
        self.assertEqual(b.positionen.get().einzelpreis, Decimal("4.8000"))
        b.refresh_from_db()
        self.assertEqual(b.summe_netto, Decimal("480.00"))

    def test_json_suche_und_vorschlag(self):
        self.client.force_login(self.einkauf)
        r = self.client.get(reverse("einkauf:katalog_suche"), {"lieferant": self.schmidt.pk, "q": "C45"}).json()
        self.assertEqual([t["artikelnummer"] for t in r["treffer"]], ["R-1010"])
        r = self.client.get(reverse("einkauf:katalog_vorschlag"),
                            {"lieferant": self.schmidt.pk, "artikel": self.r1010.pk, "menge": "2.000"}).json()
        self.assertTrue(r["gefunden"])
        self.assertEqual((r["einzelpreis"], r["lieferanten_artikelnummer"]), ("4,3500", "SH-C45-20"))
        self.assertEqual(r["liefertermin"], (date.today() + timedelta(days=10)).isoformat())
        r = self.client.get(reverse("einkauf:katalog_vorschlag"),
                            {"lieferant": self.schmidt.pk, "artikel": self.r1010.pk}).json()
        self.assertEqual(r["menge"], "50,000")                        # Mindestmenge als Vorschlag
        r = self.client.get(reverse("einkauf:katalog_suche")).json()
        self.assertIn("zuerst einen Lieferanten", r["meldung"])
        self.client.force_login(self.vertrieb)
        self.assertEqual(self.client.get(reverse("einkauf:katalog_suche")).status_code, 403)


class KatalogApiTests(KatalogBasis):
    URL = "/api/v1/einkauf/lieferantenartikel/"

    def test_liste_filter_suche_sortierung(self):
        self.client.force_login(self.lager)                       # nur Leserecht
        r = self.client.get(self.URL, {"lieferant": self.schmidt.pk, "sortierung": "-artikelnummer"})
        self.assertEqual(r.status_code, 200)
        daten = r.json()
        self.assertIn("seiten", daten)
        nummern = [e["artikelnummer"] for e in daten["results"]]
        self.assertEqual(nummern, sorted(nummern, reverse=True))
        self.assertTrue(all(e["lieferant"] == self.schmidt.pk for e in daten["results"]))
        r = self.client.get(self.URL, {"q": "SH-C45"}).json()
        self.assertEqual([e["artikelnummer"] for e in r["results"]], ["R-1010"])
        self.assertEqual(len(r["results"][0]["staffeln"]), 2)
        r = self.client.get(self.URL, {"hauptlieferant": "ja", "gueltig_am": date.today().isoformat()})
        self.assertEqual(r.status_code, 200)
        r = self.client.get(self.URL, {"gueltig_am": "31.12.2026", "sortierung": "foo"})
        self.assertEqual(r.status_code, 400)
        self.assertIn("JJJJ-MM-TT", r.json()["gueltig_am"][0])
        self.assertIn("nicht möglich", r.json()["sortierung"][0])

    def test_anlegen_aendern_und_validierung(self):
        self.client.force_login(self.einkauf)
        r1020 = Artikel.objects.get(artikelnummer="R-1020")
        daten = {"lieferant": self.schmidt.pk, "artikel": r1020.pk, "lieferanten_artikelnummer": "SH-M8",
                 "einkaufspreis": "7.00", "preiseinheit": "100", "lieferzeit_tage": 4, "hauptlieferant": True,
                 "staffeln": [{"ab_menge": "1000", "preis": "6.50"}]}
        r = self.client.post(self.URL, daten, content_type="application/json")
        self.assertEqual(r.status_code, 201, r.content)
        neu = Lieferantenartikel.objects.get(pk=r.json()["id"])
        self.assertEqual(neu.preis_je_lagereinheit(Decimal("2000")), Decimal("0.0650"))
        self.assertEqual(katalog.hauptlieferant(r1020), self.schmidt)      # Becker verliert das Kennzeichen
        # Überschneidung, doppelte Staffel, Faktor 0 → 400 mit deutschen Meldungen
        r = self.client.post(self.URL, {**daten, "staffeln": []}, content_type="application/json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("überschneidendem", str(r.json()))
        r = self.client.patch(f"{self.URL}{neu.pk}/", {"umrechnungsfaktor": "0", "staffeln": [
            {"ab_menge": "5", "preis": "1"}, {"ab_menge": "5", "preis": "2"}]}, content_type="application/json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("umrechnungsfaktor", r.json())
        self.assertIn("staffeln", r.json())
        r = self.client.patch(f"{self.URL}{neu.pk}/", {"einkaufspreis": "6.80"}, content_type="application/json")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(neu.staffeln.count(), 1)                  # ohne „staffeln“ bleiben sie erhalten

    def test_preis_aktion(self):
        self.client.force_login(self.einkauf)
        e = katalog.eintrag_fuer(self.schmidt, self.r1010)
        r = self.client.get(f"{self.URL}{e.pk}/preis/", {"menge": "1500"}).json()
        self.assertEqual(Decimal(r["einzelpreis"]), Decimal("4.50"))
        self.assertEqual(r["liefertermin"], (date.today() + timedelta(days=10)).isoformat())
        r = self.client.get(f"{self.URL}{e.pk}/preis/", {"menge": "10"}).json()
        self.assertTrue(any("Mindestbestellmenge" in h for h in r["hinweise"]))
        self.assertEqual(self.client.get(f"{self.URL}{e.pk}/preis/", {"menge": "x"}).status_code, 400)

    def test_bestellung_per_api_uebernimmt_katalog(self):
        from apps.lager.models import Lagerort
        self.client.force_login(self.einkauf)
        r = self.client.post("/api/v1/bestellungen/", {
            "typ": "BESTELLUNG", "lieferant": self.schmidt.pk, "lieferort": Lagerort.objects.get(code="RL").pk,
            "positionen": [{"artikel": self.r1010.pk, "menge": "2000"}]}, content_type="application/json")
        self.assertEqual(r.status_code, 201, r.content)
        pos = r.json()["positionen"][0]
        self.assertEqual((Decimal(pos["einzelpreis"]), pos["lieferanten_artikelnummer"]),
                         (Decimal("4.35"), "SH-C45-20"))

    def test_rechte(self):
        e = katalog.eintrag_fuer(self.schmidt, self.r1010)
        self.client.force_login(self.vertrieb)                    # kein Einkaufsrecht
        self.assertEqual(self.client.get(self.URL).status_code, 403)
        self.assertEqual(self.client.get(f"{self.URL}{e.pk}/preis/").status_code, 403)
        for benutzer in (self.gast, self.lager):                  # nur lesen
            self.client.force_login(benutzer)
            self.assertEqual(self.client.get(self.URL).status_code, 200)
            self.assertEqual(self.client.patch(f"{self.URL}{e.pk}/", {"einkaufspreis": "1"},
                                               content_type="application/json").status_code, 403)
            self.assertEqual(self.client.delete(f"{self.URL}{e.pk}/").status_code, 403)
        self.client.logout()
        self.assertIn(self.client.get(self.URL).status_code, (401, 403))


class KatalogModellTests(KatalogBasis):
    def test_demodaten_und_uebernahme_aus_bestand(self):
        from apps.einkauf.models import BestellPosition
        from apps.lager.models import ArtikelLager
        self.assertEqual(Lieferantenartikel.objects.count(), 5)
        self.assertEqual(katalog.hauptlieferant(self.r1010), self.schmidt)
        # erneute Übernahme ist idempotent (verlustfrei, keine Dubletten)
        self.assertEqual(katalog.aus_bestand_uebernehmen(Lieferantenartikel, ArtikelLager, BestellPosition), 0)
        Lieferantenartikel.objects.all().delete()
        self.assertEqual(katalog.aus_bestand_uebernehmen(Lieferantenartikel, ArtikelLager, BestellPosition), 5)
        e = Lieferantenartikel.objects.get(lieferant=self.schmidt, artikel=self.r1010)
        self.assertEqual((e.einkaufspreis, e.lieferzeit_tage, e.hauptlieferant), (Decimal("4.8000"), 10, True))

    def test_staffelpreis_und_umrechnung(self):
        e = katalog.eintrag_fuer(self.schmidt, self.r1010)
        self.assertEqual(e.staffelpreis_bestelleinheit(Decimal("999")), Decimal("4.80"))
        self.assertEqual(e.staffelpreis_bestelleinheit(Decimal("1000")), Decimal("4.50"))
        self.assertEqual(e.staffelpreis_bestelleinheit(Decimal("5000")), Decimal("4.35"))
        # Karton à 25 m, Preis je 2 Kartons: 100 € → 2 € je m
        e.bestelleinheit, e.umrechnungsfaktor, e.preiseinheit, e.einkaufspreis = "KAR", Decimal(25), Decimal(2), 100
        e.save()
        katalog.staffeln_setzen(e, [(Decimal(10), Decimal(90))])           # ab 10 Kartons
        self.assertEqual(e.in_bestelleinheit(Decimal(250)), Decimal(10))
        self.assertEqual(e.preis_je_lagereinheit(Decimal(100)), Decimal("2.0000"))
        self.assertEqual(e.preis_je_lagereinheit(Decimal(250)), Decimal("1.8000"))
        v = katalog.vorschlag(e, Decimal(100))
        self.assertTrue(any("1 KAR = 25 m" in h for h in v["hinweise"]))

    def test_gueltigkeit_und_juengster_eintrag(self):
        heute = date.today()
        alt = katalog.eintrag_fuer(self.schmidt, self.r1010)
        alt.gueltig_bis = heute + timedelta(days=9)
        alt.save()
        neu = Lieferantenartikel.objects.create(lieferant=self.schmidt, artikel=self.r1010, einkaufspreis=5,
                                                gueltig_ab=heute + timedelta(days=10))
        self.assertEqual(katalog.eintrag_fuer(self.schmidt, self.r1010, heute), alt)
        self.assertEqual(katalog.eintrag_fuer(self.schmidt, self.r1010, heute + timedelta(days=10)), neu)
        self.assertEqual(neu.gueltigkeit_text, "künftig")
        alt.aktiv = False
        alt.save()
        self.assertIsNone(katalog.eintrag_fuer(self.schmidt, self.r1010, heute))
        self.assertEqual(alt.gueltigkeit_text, "inaktiv")
        probe = Lieferantenartikel(lieferant=self.schmidt, artikel=self.r1010, gueltig_ab=heute + timedelta(days=20))
        self.assertEqual(katalog.ueberschneidung(probe), neu)

    def test_vorschlag_mindestmenge_und_verpackungseinheit(self):
        becker = Geschaeftspartner.objects.get(name="Normteile Becker KG")
        e = katalog.eintrag_fuer(becker, Artikel.objects.get(artikelnummer="R-1020"))
        v = katalog.vorschlag(e)
        self.assertEqual(v["vorschlagsmenge"], Decimal(1000))
        v = katalog.vorschlag(e, Decimal(1200))
        self.assertTrue(any("Vielfachen von 500" in h and "1500" in h for h in v["hinweise"]))
        self.assertEqual(v["liefertermin"], date.today() + timedelta(days=5))

    def test_bestellvorschlag_nutzt_hauptlieferant(self):
        from apps.einkauf import services
        from apps.lager.models import ArtikelLager
        vorschlaege = services.bestellvorschlaege()
        self.assertTrue(vorschlaege)
        artikel = vorschlaege[0]["artikel"]
        ArtikelLager.objects.filter(artikel=artikel).update(bevorzugter_lieferant=None)
        Lieferantenartikel.objects.filter(artikel=artikel).delete()
        self.assertIsNone(next(v for v in services.bestellvorschlaege() if v["artikel"] == artikel)["lieferant"])
        Lieferantenartikel.objects.create(lieferant=self.schmidt, artikel=artikel, einkaufspreis=1,
                                          hauptlieferant=True)
        self.assertEqual(next(v for v in services.bestellvorschlaege() if v["artikel"] == artikel)["lieferant"],
                         self.schmidt)


class KatalogVerwaltungTests(KatalogBasis):
    def test_liste_formular_und_links(self):
        self.client.force_login(self.einkauf)
        r = self.client.get(reverse("einkauf:katalog_liste"), {"q": "C45", "status": "gueltig"})
        self.assertContains(r, "SH-C45-20")
        e = katalog.eintrag_fuer(self.schmidt, self.r1010)
        self.assertEqual(self.client.get(reverse("einkauf:katalog_bearbeiten", args=[e.pk])).status_code, 200)
        r = self.client.get(reverse("einkauf:katalog_neu"), {"artikel": self.r1010.pk})
        self.assertEqual(r.status_code, 200)

    def test_ueberschneidung_im_formular_deutsch(self):
        self.client.force_login(self.einkauf)
        r = self.client.post(reverse("einkauf:katalog_neu"), {
            "lieferant": self.schmidt.pk, "artikel": self.r1010.pk, "einkaufspreis": "5,00", "waehrung": "EUR",
            "preiseinheit": "1", "umrechnungsfaktor": "1", "mindestmenge": "0", "verpackungseinheit": "0",
            "lieferzeit_tage": "0", "aktiv": "on", "staffel-TOTAL_FORMS": "0", "staffel-INITIAL_FORMS": "0",
            "staffel-MIN_NUM_FORMS": "0", "staffel-MAX_NUM_FORMS": "1000"})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "bereits einen Eintrag im Zeitraum")

    def test_rechte_verwaltung(self):
        e = katalog.eintrag_fuer(self.schmidt, self.r1010)
        self.client.force_login(self.vertrieb)
        self.assertEqual(self.client.get(reverse("einkauf:katalog_liste")).status_code, 403)
        self.client.force_login(self.gast)
        self.assertEqual(self.client.get(reverse("einkauf:katalog_liste")).status_code, 200)
        self.assertEqual(self.client.get(reverse("einkauf:katalog_neu")).status_code, 403)
        self.assertEqual(self.client.post(reverse("einkauf:katalog_bearbeiten", args=[e.pk]), {}).status_code, 403)
        self.assertEqual(self.client.post(reverse("einkauf:katalog_loeschen", args=[e.pk])).status_code, 403)
        self.assertTrue(Lieferantenartikel.objects.filter(pk=e.pk).exists())
