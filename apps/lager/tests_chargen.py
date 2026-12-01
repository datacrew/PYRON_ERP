"""Tests Feature 7: Chargen- und Seriennummernverfolgung – Artikelkennzeichen, Seriennummernregeln, Qualitätssperre
mit unveränderlichem Protokoll, FEFO, Erfassung in Wareneingang/Fertigmeldung, Rückverfolgung, Rückrufliste,
Web-Seiten, Suche/Scan, Bericht und REST-API."""
from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import DatabaseError, transaction
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from apps.einkauf import services as ek
from apps.einkauf.tests import bestellung_anlegen
from apps.produktion import services as fs
from apps.produktion.models import ProduktionFehler
from apps.stammdaten.models import Artikel, Einheit, Geschaeftspartner, Steuersatz
from apps.vertrieb import services as vs
from apps.wareneingang import services as ws
from apps.wareneingang.services import WareneingangFehler

from . import chargen
from . import services as lager
from .models import Bestand, Bestandsart, Charge, ChargenProtokoll, LagerFehler, Lagerort

D = Decimal
FREI, GESPERRT = Bestandsart.FREI, Bestandsart.GESPERRT
User = get_user_model()


class ChargenBasis(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("erp_demodaten", verbosity=0)
        cls.admin = User.objects.get(username="admin")
        cls.lg = User.objects.get(username="lager")
        cls.vt = User.objects.get(username="vertrieb")
        cls.prod = User.objects.get(username="produktion")
        cls.einkauf = User.objects.get(username="einkauf")
        cls.gast = User.objects.get(username="gast")
        cls.fl = Lagerort.objects.get(code="FL")
        cls.we_ort = Lagerort.objects.get(code="WE")
        cls.mueller = Geschaeftspartner.objects.get(name="Müller Maschinenbau GmbH")
        cls.schmidt = Geschaeftspartner.objects.get(name="Stahlhandel Schmidt GmbH")
        cls.heute = timezone.localdate()

    def artikel(self, nr, **flags):
        return Artikel.objects.create(artikelnummer=nr, bezeichnung=f"Testartikel {nr}", art="FERTIGARTIKEL",
                                      einheit=Einheit.objects.get(code="Stk"),
                                      steuersatz=Steuersatz.objects.get(code="UST19"), verkaufspreis=D("10"),
                                      einkaufspreis=D("4"), **flags)

    def zugang(self, art, charge, menge, bestandsart=FREI):
        return lager.buchen(lager.Art.ZUGANG, art, menge, nach=(self.fl, None, bestandsart), charge=charge,
                            preis=D("5"))

    def auftrag(self, art, menge):
        a = vs.auftrag_anlegen(self.mueller, [{"artikel": art, "menge": menge}], self.vt)
        return vs.auftrag_bestaetigen(a, self.vt)


class StammdatenUndRegelnTests(ChargenBasis):
    def test_kennzeichen_implizieren_chargenpflicht_und_migration(self):
        self.assertTrue(self.artikel("T-SN0", seriennummernpflicht=True).chargenpflicht)
        self.assertTrue(self.artikel("T-MHD0", mhd_pflicht=True).chargenpflicht)
        self.assertFalse(self.artikel("T-OHNE").chargenpflicht)
        # vorhandene Chargen (Demodaten) bleiben normale, ungesperrte Chargen
        self.assertTrue(Charge.objects.exists())
        self.assertFalse(Charge.objects.filter(gesperrt=True).exists())
        self.assertFalse(Charge.objects.exclude(art=Charge.Art.CHARGE).exists())

    def test_seriennummern_menge_eins_und_keine_doppelten(self):
        art = self.artikel("T-SN1", seriennummernpflicht=True)
        sn = lager.charge_holen(art, "SN-0001", anlegen=True)
        self.assertEqual(sn.art, Charge.Art.SERIENNUMMER)
        with self.assertRaises(LagerFehler):
            self.zugang(art, sn, 2)
        self.zugang(art, sn, 1)
        with self.assertRaises(LagerFehler):      # dieselbe Seriennummer ein zweites Mal am Lager
            self.zugang(art, sn, 1)
        self.assertEqual(lager.seriennummern_zerlegen("A-1, A-2 A-3\nA-4;A-5"), ["A-1", "A-2", "A-3", "A-4", "A-5"])

    def test_sperre_blockiert_entnahme_und_protokolliert_unveraenderlich(self):
        art = self.artikel("T-SP", chargenpflicht=True)
        ch = Charge.objects.create(artikel=art, chargennummer="SP-1")
        self.zugang(art, ch, 10)
        self.zugang(art, ch, 5, GESPERRT)
        with self.assertRaises(LagerFehler):
            chargen.sperren(ch, "  ", self.admin)  # Grund ist Pflicht
        chargen.sperren(ch, "Reklamation Härtewert", self.admin)
        ch.refresh_from_db()
        self.assertTrue(ch.gesperrt)
        self.assertEqual(ch.status_text, "gesperrt")
        with self.assertRaises(LagerFehler):
            chargen.sperren(ch, "doppelt", self.admin)
        with self.assertRaises(LagerFehler):
            lager.buchen(lager.Art.ABGANG, art, 1, von=(self.fl, None, FREI), charge=ch)
        with self.assertRaises(LagerFehler):
            lager.buchen(lager.Art.UMBUCHUNG, art, 1, von=(self.fl, None, GESPERRT), nach=(self.fl, None, FREI),
                         charge=ch)
        # erlaubt: Abgang aus dem Sperrbestand (Verschrottung), Umbuchung frei → gesperrt, Zugang
        lager.buchen(lager.Art.ABGANG, art, 1, von=(self.fl, None, GESPERRT), charge=ch, grund="Verschrottung")
        lager.buchen(lager.Art.UMBUCHUNG, art, 2, von=(self.fl, None, FREI), nach=(self.fl, None, GESPERRT),
                     charge=ch)
        self.zugang(art, ch, 1)
        p = ch.protokoll.get()
        self.assertEqual((p.aktion, p.benutzer), (ChargenProtokoll.Aktion.GESPERRT, self.admin))
        p.grund = "geändert"
        with self.assertRaises(LagerFehler):
            p.save()
        with self.assertRaises(DatabaseError), transaction.atomic():
            ChargenProtokoll.objects.filter(pk=p.pk).update(grund="geändert")
        with self.assertRaises(DatabaseError), transaction.atomic():
            ChargenProtokoll.objects.filter(pk=p.pk).delete()
        chargen.entsperren(ch, "Nachprüfung in Ordnung", self.admin)
        lager.buchen(lager.Art.ABGANG, art, 1, von=(self.fl, None, FREI), charge=ch)
        self.assertEqual(list(ch.protokoll.values_list("aktion", flat=True).order_by("pk")),
                         ["GESPERRT", "ENTSPERRT"])

    def test_materialentnahme_ohne_gesperrte_chargen(self):
        art = self.artikel("T-ME", chargenpflicht=True)
        a = Charge.objects.create(artikel=art, chargennummer="ME-A", mhd=self.heute + timedelta(days=50))
        b = Charge.objects.create(artikel=art, chargennummer="ME-B", mhd=self.heute + timedelta(days=5))
        self.zugang(art, a, 3)
        self.zugang(art, b, 3)
        self.assertEqual([x.charge.chargennummer for x in fs.entnahme_bestaende(art)], ["ME-B", "ME-A"])  # FEFO
        chargen.sperren(b, "QS", self.admin)
        self.assertEqual([x.charge.chargennummer for x in fs.entnahme_bestaende(art)], ["ME-A"])


class FefoVertriebTests(ChargenBasis):
    def test_fefo_mit_mindestrestlaufzeit_und_sperre(self):
        art = self.artikel("T-FEFO", mhd_pflicht=True, mindestrestlaufzeit_tage=30)
        for nr, tage in (("ABGELAUFEN", -1), ("KURZ", 10), ("LANG", 200), ("MITTEL", 60), ("GESP", 40)):
            ch = Charge.objects.create(artikel=art, chargennummer=nr, mhd=self.heute + timedelta(days=tage))
            self.zugang(art, ch, 5)
        chargen.sperren(Charge.objects.get(artikel=art, chargennummer="GESP"), "Labor", self.admin)
        lf = vs.warenausgang_buchen(vs.lieferung_anlegen(self.auftrag(art, 7), None, self.lg), self.lg)
        zeilen = sorted((lp.charge.chargennummer, lp.menge) for lp in lf.positionen.all())
        self.assertEqual(zeilen, [("LANG", D(2)), ("MITTEL", D(5))])
        self.assertIn("nicht berücksichtigt", chargen.ausgeschlossen_hinweis(Bestand.objects.filter(artikel=art), art))
        # vorgegebene gesperrte bzw. abgelaufene Charge wird abgelehnt
        for nr in ("GESP", "ABGELAUFEN"):
            lf2 = vs.lieferung_anlegen(self.auftrag(art, 1), None, self.lg)
            lf2.positionen.update(charge=Charge.objects.get(artikel=art, chargennummer=nr))
            with self.assertRaises(vs.VertriebFehler):
                vs.warenausgang_buchen(lf2, self.lg)


class ErfassungTests(ChargenBasis):
    def _we(self, artikelnummer, menge, **zeile):
        b = ek.freigeben(bestellung_anlegen(self.schmidt, [(artikelnummer, str(menge), "4.00")]), self.einkauf)
        return ws.buchen(b, [dict(bestellposition=b.positionen.get(), menge=str(menge), **zeile)],
                         lieferschein_nr="LS-SN", lagerort=self.we_ort, benutzer=self.lg)

    def test_wareneingang_seriennummern_und_mhd_pflicht(self):
        self.artikel("T-WESN", seriennummernpflicht=True)
        with self.assertRaises(WareneingangFehler):          # 2 Nummern für 3 Stück
            self._we("T-WESN", 3, chargennummer="S-1, S-2")
        we = self._we("T-WESN", 3, chargennummer="S-1 S-2\nS-3")
        self.assertEqual(we.positionen.count(), 3)
        for nr in ("S-1", "S-2", "S-3"):
            c = Charge.objects.get(artikel__artikelnummer="T-WESN", chargennummer=nr)
            self.assertEqual(c.art, Charge.Art.SERIENNUMMER)
            self.assertEqual(sum(Bestand.objects.filter(charge=c).values_list("menge", flat=True)), D(1))
        self.artikel("T-WEMHD", mhd_pflicht=True)
        with self.assertRaises(WareneingangFehler):
            self._we("T-WEMHD", 5, chargennummer="M-1")
        self._we("T-WEMHD", 5, chargennummer="M-1", mhd=self.heute + timedelta(days=90))
        self.assertEqual(Charge.objects.get(chargennummer="M-1").mhd, self.heute + timedelta(days=90))

    def test_fertigmeldung_seriennummern_und_mhd(self):
        h = Artikel.objects.get(artikelnummer="H-2000")
        h.seriennummernpflicht = True
        h.save()
        fa, _ = fs.freigeben(fs.fa_anlegen(h, 5, benutzer=self.prod), self.prod)
        with self.assertRaises(ProduktionFehler):              # 2 Nummern für 3 Stück
            fs.fertigmelden(fa, 3, lagerort=self.fl, chargennummer="X-1 X-2", benutzer=self.prod)
        fm = fs.fertigmelden(fa, 2, lagerort=self.fl, chargennummer="X-1, X-2", benutzer=self.prod)
        self.assertEqual(sorted(m.charge.chargennummer for m in fm.meldungen), ["X-1", "X-2"])
        auto = fs.fertigmelden(fa, 3, lagerort=self.fl, benutzer=self.prod)   # Nummern aus dem Nummernkreis
        self.assertEqual(len(auto.meldungen), 3)
        self.assertTrue(all(m.charge.art == Charge.Art.SERIENNUMMER and m.menge == 1 for m in auto.meldungen))

        h.seriennummernpflicht, h.mhd_pflicht = False, True
        h.save()
        fa2, _ = fs.freigeben(fs.fa_anlegen(h, 2, benutzer=self.prod), self.prod)
        with self.assertRaises(ProduktionFehler):
            fs.fertigmelden(fa2, 2, lagerort=self.fl, chargennummer="MH-1", benutzer=self.prod)
        fm2 = fs.fertigmelden(fa2, 2, lagerort=self.fl, chargennummer="MH-1", mhd=self.heute + timedelta(days=30),
                              benutzer=self.prod)
        self.assertEqual(fm2.charge.mhd, self.heute + timedelta(days=30))


class RueckverfolgungTests(ChargenBasis):
    """Lieferant → Wareneingang (R-1000, RT-1) → Materialentnahme → Fertigung H-2000 (HT-1) → Lieferschein Kunde."""

    def setUp(self):
        b = ek.freigeben(bestellung_anlegen(self.schmidt, [("R-1000", "10", "2.00")]), self.einkauf)
        self.we = ws.buchen(b, [dict(bestellposition=b.positionen.get(), menge="10", chargennummer="RT-1",
                                     lieferantencharge="LC-77")],
                            lieferschein_nr="LS-RT", lagerort=self.we_ort, benutzer=self.lg)
        self.rt = Charge.objects.get(artikel__artikelnummer="R-1000", chargennummer="RT-1")
        for best in Bestand.objects.filter(charge=self.rt, menge__gt=0):
            if (best.lagerort_id, best.bestandsart) != (self.fl.pk, FREI):
                lager.buchen(lager.Art.UMBUCHUNG, best.artikel, best.menge,
                             von=(best.lagerort, best.lagerplatz, best.bestandsart), nach=(self.fl, None, FREI),
                             charge=self.rt)
        h = Artikel.objects.get(artikelnummer="H-2000")
        h.verkaufspreis = D("12")
        h.save()
        self.fa, _ = fs.freigeben(fs.fa_anlegen(h, 5, benutzer=self.prod), self.prod)
        m = self.fa.materialien.get()
        bestand = fs.entnahme_bestaende(m.artikel).filter(charge=self.rt).first()
        fs.material_entnehmen(self.fa, m, D("3.6"), bestand=bestand, benutzer=self.prod)
        fs.fertigmelden(self.fa, 5, lagerort=self.fl, chargennummer="HT-1", benutzer=self.prod)
        self.ht = Charge.objects.get(artikel=h, chargennummer="HT-1")
        self.lf = vs.lieferung_anlegen(self.auftrag(h, 2), None, self.lg)
        self.lf.positionen.update(charge=self.ht)
        self.lf = vs.warenausgang_buchen(self.lf, self.lg)

    @staticmethod
    def text(zeilen):
        return "\n".join(f"{z['text']} {z['hinweis']}" for z in zeilen)

    def test_vorwaerts_rueckwaerts_und_rueckruf(self):
        vor = self.text(chargen.vorwaerts(self.rt))
        for erwartet in (self.fa.nummer, "HT-1", self.lf.nummer, self.mueller.name, "Lagerbestand"):
            self.assertIn(erwartet, vor)
        rueck = self.text(chargen.rueckwaerts(self.ht))
        for erwartet in (self.fa.nummer, "RT-1", self.we.nummer, self.schmidt.name, "LC-77"):
            self.assertIn(erwartet, rueck)
        daten = chargen.rueckruf(self.rt)
        self.assertEqual(daten["anzahl_kunden"], 1)
        self.assertEqual([k["lieferschein"] for k in daten["kunden"]], [self.lf.nummer])
        self.assertEqual({c.chargennummer for c in daten["chargen"]}, {"RT-1", "HT-1"})
        csv = chargen.rueckruf_csv(daten)
        self.assertTrue(csv.startswith("\ufeffTyp;"))
        self.assertIn(self.lf.nummer, csv)
        # stornierter Lieferschein fällt aus der Rückrufliste (Gegenbuchung, nichts gelöscht)
        vs.lieferung_stornieren(self.lf, self.lg, "Testrückruf")
        self.assertEqual(chargen.rueckruf(self.rt)["anzahl_kunden"], 0)

    def test_seiten_rechte_suche_und_bericht(self):
        self.client.force_login(self.admin)
        r = self.client.get(reverse("lager:charge_detail", args=[self.rt.pk]))
        self.assertContains(r, "RT-1")
        self.assertContains(r, self.lf.nummer)
        self.assertContains(r, "tabelle-karten")
        url = reverse("lager:charge_rueckruf", args=[self.rt.pk])
        self.assertContains(self.client.get(url), self.mueller.name)
        self.assertEqual(self.client.get(url + "?format=csv")["Content-Type"], "text/csv; charset=utf-8")
        pdf = self.client.get(url + "?format=pdf")
        self.assertEqual(pdf["Content-Type"], "application/pdf")
        self.assertTrue(pdf.content.startswith(b"%PDF"))
        # Scan: exakter Chargencode springt auf die Detailseite
        r = self.client.get(reverse("core:suche"), {"q": "RT-1", "scan": "1"})
        self.assertRedirects(r, reverse("lager:charge_detail", args=[self.rt.pk]), fetch_redirect_response=False)
        # Sperren über die Detailseite, ohne Recht abgelehnt
        sperre = reverse("lager:charge_sperre", args=[self.rt.pk])
        self.client.force_login(self.gast)
        self.assertIn(self.client.post(sperre, {"grund": "x"}).status_code, (302, 403))
        self.rt.refresh_from_db()
        self.assertFalse(self.rt.gesperrt)
        self.client.force_login(self.admin)
        self.client.post(sperre, {"grund": "Rückruf Lieferant"})
        self.rt.refresh_from_db()
        self.assertTrue(self.rt.gesperrt)
        r = self.client.get(reverse("reporting:bericht", args=["lager.gesperrte_chargen"]))
        self.assertContains(r, "Rückruf Lieferant")
        self.client.post(sperre, {"aktion": "entsperren", "grund": "Entwarnung"})
        self.rt.refresh_from_db()
        self.assertFalse(self.rt.gesperrt)

    def test_api(self):
        api = APIClient()
        api.force_authenticate(self.admin)
        basis = f"/api/v1/chargen/{self.rt.pk}/"
        self.assertEqual(api.post(basis + "sperren/", {}, format="json").status_code, 400)
        r = api.post(basis + "sperren/", {"grund": "API-Sperre"}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(r.data["gesperrt"])
        self.assertEqual(api.post(basis + "sperren/", {"grund": "nochmal"}, format="json").status_code, 409)
        ids = [c["id"] for c in api.get("/api/v1/chargen/", {"gesperrt": "ja"}).data["results"]]
        self.assertEqual(ids, [self.rt.pk])
        self.assertEqual(api.get("/api/v1/chargen/", {"gesperrt": "vielleicht"}).status_code, 400)
        # Sperrstatus ist per PATCH nicht änderbar
        api.patch(basis, {"gesperrt": False}, format="json")
        self.rt.refresh_from_db()
        self.assertTrue(self.rt.gesperrt)
        self.assertEqual(api.post(basis + "entsperren/", {"grund": "ok"}, format="json").status_code, 200)
        r = api.get(basis + "rueckverfolgung/")
        self.assertEqual(r.status_code, 200)
        self.assertIn(self.ht.pk, [z["charge"] for z in r.data["vorwaerts"]])
        r = api.get(basis + "rueckruf/")
        self.assertEqual((r.data["anzahl_kunden"], r.data["kunden"][0]["lieferschein"]), (1, self.lf.nummer))
        self.assertEqual(api.get(basis + "rueckruf/", {"als": "csv"})["Content-Type"], "text/csv; charset=utf-8")
        api.force_authenticate(self.gast)
        self.assertEqual(api.post(basis + "sperren/", {"grund": "x"}, format="json").status_code, 403)
