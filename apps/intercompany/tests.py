"""Tests Intercompany-Buchhaltung (P4 Feature 13)."""
import io
import json
from datetime import date, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db import DatabaseError, connection, transaction
from django.db.models import Sum
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from apps.core.models import Rolle
from apps.core.performance import BUDGET_QUERIES_LISTE

from . import services
from .models import Gesellschaft, ICAbstimmung, ICFehler, ICProtokoll, ICVerrechnung

F, V = ICVerrechnung.Richtung.FORDERUNG, ICVerrechnung.Richtung.VERBINDLICHKEIT
A = ICVerrechnung.Art


class Basis(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("erp_grunddaten", verbosity=0)
        from apps.fibu import services as fibu
        from apps.stammdaten.models import Geschaeftspartner

        for jahr in (timezone.localdate().year - 1, timezone.localdate().year):
            fibu.geschaeftsjahr_anlegen(jahr)

        U = get_user_model()
        cls.admin = U.objects.create_superuser("ic_admin", "ica@example.invalid", "geheim12345")

        def benutzer(name, rolle=None):
            u = U.objects.create_user(name, f"{name}@example.invalid", "geheim12345")
            if rolle:
                Rolle.objects.get(name=rolle).benutzer.add(u)
            return u

        cls.buchhaltung = benutzer("ic_bh", "Buchhaltung")
        cls.leitung = benutzer("ic_leitung", "Leitung")
        cls.vertrieb = benutzer("ic_vertrieb", "Vertrieb")
        cls.eigene = services.eigene_gesellschaft()
        cls.tochter = services.gesellschaft_speichern(Gesellschaft(
            kuerzel="TOCHTER", name="Tochter GmbH", land="DE", partner=Geschaeftspartner.objects.create(
                name="Tochter GmbH", ist_kunde=True, ist_lieferant=True)), cls.admin)
        cls.eu = services.gesellschaft_speichern(Gesellschaft(
            kuerzel="JV-AT", name="Gemeinschaft AT GmbH", land="AT", beteiligung_prozent=Decimal("50"),
            konsolidierung=Gesellschaft.Konsolidierung.QUOTE, partner=Geschaeftspartner.objects.create(
                name="Gemeinschaft AT GmbH", ist_kunde=True, ist_lieferant=True)), cls.admin)

    def verrechnung(self, ges=None, richtung=F, art=A.LEISTUNG, netto="1000.00", datum=None, buchen=True, **werte):
        ges = ges or self.tochter
        v = ICVerrechnung(gesellschaft=ges, richtung=richtung, art=art, datum=datum or timezone.localdate(),
                          text=werte.pop("text", "Leistung"), gegenkonto=services.vorschlag_konto(ges, richtung, art),
                          steuerschluessel=werte.pop("steuer", services.vorschlag_steuer(ges, richtung, art)),
                          betrag_netto=Decimal(netto), **werte)
        v = services.verrechnung_speichern(v, self.admin)
        return services.buchen(v, self.admin) if buchen else v

    def partnerdatei(self, fmt, absender="TOCHTER", empfaenger=None, **inhalt):
        """Austauschdatei, wie sie die PYRON-Installation der Partnergesellschaft erzeugen würde."""
        daten = {"format": fmt, "version": services.FORMAT_VERSION, "erstellt_am": timezone.now().isoformat(),
                 "absender": {"kuerzel": absender, "name": "Partner"},
                 "empfaenger": {"kuerzel": empfaenger or self.eigene.kuerzel, "name": self.eigene.name}, **inhalt}
        daten["pruefsumme"] = services._pruefsumme(daten)
        return json.dumps(daten).encode("utf-8")


class StammdatenTests(Basis):
    def test_eigene_gesellschaft_und_konten(self):
        self.assertTrue(self.eigene.ist_eigene)
        self.assertEqual(Gesellschaft.objects.filter(ist_eigene=True).count(), 1)
        self.assertEqual(services.eigene_gesellschaft().pk, self.eigene.pk)
        self.tochter.refresh_from_db()
        self.assertIsNotNone(self.tochter.forderungskonto)
        self.assertIsNotNone(self.tochter.verbindlichkeitskonto)
        self.assertNotEqual(self.tochter.forderungskonto_id, self.eu.forderungskonto_id)
        self.assertTrue(ICProtokoll.objects.filter(gesellschaft=self.tochter, aktion=ICProtokoll.Aktion.ANGELEGT)
                        .exists())

    def test_validierung(self):
        from django.core.exceptions import ValidationError

        with self.assertRaises(ValidationError):  # verbundene Gesellschaft ohne Geschäftspartner
            Gesellschaft(kuerzel="X1", name="X").full_clean()
        with self.assertRaises(ValidationError):  # Beteiligungsquote > 100
            Gesellschaft(kuerzel="X2", name="X", partner=self.tochter.partner, beteiligung_prozent=Decimal("120")
                         ).full_clean()

    def test_steuervorschlaege(self):
        self.assertEqual(services.vorschlag_steuer(self.tochter, F, A.LEISTUNG), "U19")
        self.assertEqual(services.vorschlag_steuer(self.tochter, V, A.LEISTUNG), "V19")
        self.assertEqual(services.vorschlag_steuer(self.tochter, F, A.DARLEHEN), "")
        self.assertEqual(services.vorschlag_steuer(self.eu, F, A.WARE), "IGL")
        self.assertEqual(services.vorschlag_steuer(self.eu, V, A.LEISTUNG), "RC19")
        self.tochter.organschaft = True
        self.assertEqual(services.vorschlag_steuer(self.tochter, F, A.LEISTUNG), "")


class BuchungTests(Basis):
    def test_forderung_buchen_und_stornieren(self):
        v = self.verrechnung(netto="1000.00")
        self.assertEqual(v.status, ICVerrechnung.Status.GEBUCHT)
        self.assertTrue(v.nummer.startswith("IC-"))
        self.assertEqual(v.betrag_steuer, Decimal("190.00"))
        self.assertEqual(v.betrag_brutto, Decimal("1190.00"))
        zeilen = v.buchung.zeilen.all()
        self.assertEqual(zeilen.aggregate(s=Sum("soll"))["s"], zeilen.aggregate(h=Sum("haben"))["h"])
        self.assertEqual(services.saldo_eigen(self.tochter), Decimal("1190.00"))
        s = services.stornieren(v, self.admin, "Doppelt erfasst")
        self.assertEqual(s.status, ICVerrechnung.Status.STORNIERT)
        self.assertIsNotNone(s.storno_buchung)
        self.assertEqual(services.saldo_eigen(self.tochter), Decimal("0.00"))
        with self.assertRaises(ICFehler):
            services.stornieren(s, self.admin, "nochmal")

    def test_verbindlichkeit_negativer_saldo(self):
        self.verrechnung(richtung=V, netto="500.00")
        self.assertEqual(services.saldo_eigen(self.tochter), Decimal("-595.00"))

    def test_entwurf_ohne_nummer_und_loeschbar(self):
        v = self.verrechnung(buchen=False)
        self.assertIsNone(v.nummer)
        services.entwurf_loeschen(v, self.admin)
        self.assertFalse(ICVerrechnung.objects.filter(pk=v.pk).exists())

    def test_eigene_gesellschaft_und_nullbetrag_abgelehnt(self):
        with self.assertRaises(ICFehler):
            services.verrechnung_speichern(ICVerrechnung(
                gesellschaft=self.eigene, text="x", betrag_netto=Decimal("1"),
                gegenkonto=services.vorschlag_konto(self.tochter, F, A.LEISTUNG)), self.admin)
        with self.assertRaises(ICFehler):
            self.verrechnung(netto="0", buchen=False)


class GoBDTests(Basis):
    def test_modellschutz(self):
        v = self.verrechnung()
        v.text = "geändert"
        with self.assertRaises(ICFehler):
            v.save()
        with self.assertRaises(ICFehler):
            v.delete()

    def test_datenbanktrigger(self):
        if connection.vendor != "postgresql":
            self.skipTest("Trigger nur unter PostgreSQL")
        v = self.verrechnung()
        with self.assertRaises(DatabaseError), transaction.atomic():
            ICVerrechnung.objects.filter(pk=v.pk).update(betrag_netto=Decimal("1.00"))
        with self.assertRaises(DatabaseError), transaction.atomic():
            ICVerrechnung.objects.filter(pk=v.pk).delete()
        with self.assertRaises(DatabaseError), transaction.atomic():
            ICProtokoll.objects.all().update(text="x")
        with self.assertRaises(DatabaseError), transaction.atomic():
            ICProtokoll.objects.all().delete()
        a = services.abstimmung_anlegen(self.tochter, timezone.localdate(), self.admin)
        services.partnersaldo_erfassen(a, -a.saldo_eigen, self.admin)
        a = services.abschliessen(a, self.admin)
        with self.assertRaises(DatabaseError), transaction.atomic():
            ICAbstimmung.objects.filter(pk=a.pk).update(begruendung="nachträglich")
        # Storno bleibt erlaubt (Statuswechsel mit unverändertem Buchungsinhalt)
        self.assertEqual(services.stornieren(v, self.admin, "Test").status, ICVerrechnung.Status.STORNIERT)


class AustauschTests(Basis):
    def test_export_enthaelt_pruefsumme(self):
        v = self.verrechnung()
        name, inhalt = services.beleg_export([v], self.admin)
        daten = json.loads(inhalt)
        self.assertIn("TOCHTER", name)
        self.assertEqual(daten["empfaenger"]["kuerzel"], "TOCHTER")
        summe = daten.pop("pruefsumme")
        self.assertEqual(summe, services._pruefsumme(daten))
        with self.assertRaises(ICFehler):  # Entwürfe werden nicht exportiert
            services.beleg_export([self.verrechnung(buchen=False)], self.admin)

    def test_import_gespiegelt_und_dubletten(self):
        datei = self.partnerdatei(services.FORMAT_BELEG, belege=[
            {"nummer": "IC-T-1", "datum": "2026-11-15", "richtung": "FORDERUNG", "art": "UMLAGE",
             "text": "Umlage IT", "netto": "2000.00", "steuer": "380.00", "brutto": "2380.00"}])
        erg = services.beleg_import(datei, self.admin)
        self.assertEqual(len(erg["angelegt"]), 1)
        v = erg["angelegt"][0]
        self.assertEqual(v.richtung, V)  # Partner-Forderung = unsere Verbindlichkeit
        self.assertEqual(v.herkunft, ICVerrechnung.Herkunft.IMPORT)
        self.assertEqual(v.fremdreferenz, "IC-T-1")
        self.assertEqual(v.betrag_brutto, Decimal("2380.00"))
        self.assertEqual(v.hinweis, "")
        erneut = services.beleg_import(datei, self.admin)
        self.assertEqual(erneut["dubletten"], ["IC-T-1"])
        self.assertEqual(erneut["angelegt"], [])

    def test_import_abgelehnt(self):
        gut = json.loads(self.partnerdatei(services.FORMAT_BELEG, belege=[{"nummer": "1", "netto": "1"}]))
        gut["belege"][0]["netto"] = "999"  # nach der Prüfsumme verändert
        for datei in [json.dumps(gut).encode(), b"kein json",
                      self.partnerdatei(services.FORMAT_SALDO, belege=[]),
                      self.partnerdatei(services.FORMAT_BELEG, empfaenger="FREMD", belege=[{"nummer": "1"}]),
                      self.partnerdatei(services.FORMAT_BELEG, absender="UNBEKANNT", belege=[{"nummer": "1"}])]:
            with self.subTest(datei=datei[:40]), self.assertRaises(ICFehler):
                services.beleg_import(datei, self.admin)
        self.assertFalse(ICVerrechnung.objects.exists())


class AbstimmungTests(Basis):
    def test_abgestimmt_und_versiegelt(self):
        v = self.verrechnung()
        stichtag = timezone.localdate()
        a = services.abstimmung_anlegen(self.tochter, stichtag, self.admin)
        self.assertEqual(a.saldo_eigen, Decimal("1190.00"))
        with self.assertRaises(ICFehler):  # ohne Partnersaldo
            services.abschliessen(a, self.admin)
        services.partnersaldo_erfassen(a, Decimal("-1190.00"), self.admin,
                                       belege=[{"nummer": "ER-1", "fremdreferenz": v.nummer, "betrag": "-1190.00"}])
        self.assertEqual(a.differenz, Decimal("0.00"))
        analyse = services.differenzanalyse(a)
        self.assertEqual(len(analyse["paare"]), 1)
        a = services.abschliessen(a, self.admin)
        self.assertEqual(a.ergebnis, ICAbstimmung.Ergebnis.ABGESTIMMT)
        self.assertTrue(services.siegel_pruefen(a))
        with self.assertRaises(ICFehler):
            services.partnersaldo_erfassen(a, Decimal("0"), self.admin)
        with self.assertRaises(ICFehler):
            services.abstimmung_anlegen(self.tochter, stichtag, self.admin)

    def test_differenz_braucht_begruendung(self):
        self.verrechnung(netto="1000.00")
        b = self.verrechnung(netto="500.00")
        a = services.abstimmung_anlegen(self.tochter, timezone.localdate(), self.admin)
        services.partnersaldo_erfassen(a, Decimal("-1190.00"), self.admin, belege=[])
        self.assertEqual(a.differenz, Decimal("595.00"))
        analyse = services.differenzanalyse(a)
        self.assertIn(b.nummer, [e["nummer"] for e in analyse["nur_eigen"]])
        with self.assertRaises(ICFehler):
            services.abschliessen(a, self.admin)
        a = services.abschliessen(a, self.admin, "Rechnung beim Partner noch nicht erfasst")
        self.assertEqual(a.ergebnis, ICAbstimmung.Ergebnis.DIFFERENZ)

    def test_saldenbestaetigung_import_legt_abstimmung_an(self):
        self.verrechnung(netto="100.00")
        stichtag = timezone.localdate()
        a = services.saldenbestaetigung_import(self.partnerdatei(
            services.FORMAT_SALDO, stichtag=stichtag.isoformat(), saldo="-119.00", belege=[]), self.admin)
        self.assertEqual(a.partner_quelle, ICAbstimmung.Quelle.IMPORT)
        self.assertEqual(a.differenz, Decimal("0.00"))
        name, inhalt = services.saldenbestaetigung_export(a, self.admin)
        self.assertEqual(json.loads(inhalt)["saldo"], "119.00")


class EliminierungTests(Basis):
    def test_quoten(self):
        heute = timezone.localdate()
        self.verrechnung(netto="1000.00")                       # Tochter, voll
        self.verrechnung(ges=self.eu, art=A.WARE, netto="400.00")  # JV, 50 %, igL ohne Steuer
        storniert = self.verrechnung(netto="300.00")
        services.stornieren(storniert, self.admin, "Fehler")
        e = services.eliminierungsliste(heute.replace(day=1) - timedelta(days=40), heute)
        z = {r["gesellschaft"].kuerzel: r for r in e["zeilen"]}
        self.assertEqual(z["TOCHTER"]["innenumsatz"], Decimal("1000.00"))
        self.assertEqual(z["TOCHTER"]["zu_eliminieren_schulden"], Decimal("1190.00"))
        self.assertEqual(z["JV-AT"]["zu_eliminieren_ergebnis"], Decimal("200.00"))
        self.assertEqual(e["summe"]["innenumsatz"], Decimal("1400.00"))


class OberflaecheTests(Basis):
    def test_alle_seiten_rendern(self):
        v = self.verrechnung()
        entwurf = self.verrechnung(buchen=False)
        a = services.abstimmung_anlegen(self.tochter, timezone.localdate(), self.admin)
        self.client.force_login(self.admin)
        for url in [reverse("intercompany:index"), reverse("intercompany:gesellschaften"),
                    reverse("intercompany:gesellschaft_neu"),
                    reverse("intercompany:gesellschaft_bearbeiten", args=[self.tochter.pk]),
                    reverse("intercompany:verrechnungen"), reverse("intercompany:verrechnungen") + "?status=ENTWURF",
                    reverse("intercompany:verrechnung_neu"), reverse("intercompany:verrechnung", args=[v.pk]),
                    reverse("intercompany:verrechnung_bearbeiten", args=[entwurf.pk]),
                    reverse("intercompany:austausch"), reverse("intercompany:abstimmungen"),
                    reverse("intercompany:abstimmung", args=[a.pk]),
                    reverse("intercompany:eliminierung"), reverse("intercompany:protokoll")]:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)

    def test_rechte(self):
        self.client.force_login(self.vertrieb)
        self.assertEqual(self.client.get(reverse("intercompany:index")).status_code, 403)
        v = self.verrechnung(buchen=False)
        self.client.force_login(self.leitung)  # lesen + freigeben, aber nicht anlegen
        self.assertEqual(self.client.get(reverse("intercompany:index")).status_code, 200)
        self.assertEqual(self.client.get(reverse("intercompany:verrechnung_neu")).status_code, 403)
        self.client.post(reverse("intercompany:verrechnung_aktion", args=[v.pk, "buchen"]))
        v.refresh_from_db()
        self.assertEqual(v.status, ICVerrechnung.Status.GEBUCHT)

    def test_erfassen_buchen_exportieren_ueber_oberflaeche(self):
        self.client.force_login(self.buchhaltung)
        r = self.client.post(reverse("intercompany:verrechnung_neu"), {
            "gesellschaft": self.tochter.pk, "richtung": F, "art": A.UMLAGE, "datum": timezone.localdate().isoformat(),
            "text": "Umlage Q4", "betrag_netto": "250,00", "steuerschluessel": "*", "gegenkonto": "",
            "kostenstelle": ""})
        self.assertEqual(r.status_code, 302, getattr(r, "context", None) and r.context.get("form").errors)
        v = ICVerrechnung.objects.get(text="Umlage Q4")
        self.assertEqual(v.steuerschluessel, "U19")
        self.client.post(reverse("intercompany:verrechnung_aktion", args=[v.pk, "buchen"]))
        v.refresh_from_db()
        self.assertEqual(v.status, ICVerrechnung.Status.GEBUCHT)
        r = self.client.post(reverse("intercompany:austausch"), {
            "modus": "export", "gesellschaft": self.tochter.pk, "von": v.datum.isoformat(),
            "bis": v.datum.isoformat()})
        self.assertEqual(r.status_code, 200)
        self.assertIn("attachment", r["Content-Disposition"])
        datei = SimpleUploadedFile("partner.json", self.partnerdatei(services.FORMAT_BELEG, belege=[
            {"nummer": "P-9", "datum": v.datum.isoformat(), "richtung": "VERBINDLICHKEIT", "art": "LEISTUNG",
             "text": "Gegenbuchung", "netto": "10.00", "brutto": "11.90"}]), content_type="application/json")
        r = self.client.post(reverse("intercompany:austausch"), {"modus": "import", "datei": datei})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(ICVerrechnung.objects.get(fremdreferenz="P-9").richtung, F)

    def test_abstimmung_ueber_oberflaeche(self):
        self.verrechnung(netto="100.00")
        a = services.abstimmung_anlegen(self.tochter, timezone.localdate(), self.admin)
        self.client.force_login(self.buchhaltung)
        self.client.post(reverse("intercompany:abstimmung_aktion", args=[a.pk, "partnersaldo"]),
                         {"saldo_partner": "-119,00"})
        self.client.post(reverse("intercompany:abstimmung_aktion", args=[a.pk, "abschliessen"]), {"begruendung": ""})
        a.refresh_from_db()
        self.assertEqual(a.status, ICAbstimmung.Status.ABGESCHLOSSEN)
        r = self.client.post(reverse("intercompany:abstimmung_aktion", args=[a.pk, "export"]))
        self.assertIn("attachment", r["Content-Disposition"])


class QueryBudgetTests(Basis):
    def test_listen_konstant(self):
        self.client.force_login(self.admin)

        def messen(url):
            with CaptureQueriesContext(connection) as ctx:
                self.assertEqual(self.client.get(url).status_code, 200)
            return len(ctx.captured_queries)

        urls = [reverse("intercompany:index"), reverse("intercompany:gesellschaften"),
                reverse("intercompany:verrechnungen"), reverse("intercompany:abstimmungen"),
                reverse("intercompany:eliminierung"), reverse("intercompany:protokoll"),
                "/api/v1/intercompany/verrechnungen/", "/api/v1/intercompany/salden/"]
        self.verrechnung()
        vorher = {u: messen(u) for u in urls}
        for i in range(8):
            self.verrechnung(ges=self.eu if i % 2 else self.tochter, netto=f"{100 + i}.00")
            self.verrechnung(buchen=False, netto="5.00")
        services.abstimmung_anlegen(self.tochter, timezone.localdate(), self.admin)
        services.abstimmung_anlegen(self.eu, timezone.localdate(), self.admin)
        for u in urls:
            with self.subTest(url=u):
                n = messen(u)
                self.assertLessEqual(n, BUDGET_QUERIES_LISTE)
                self.assertLessEqual(n, vorher[u] + 1)


class ApiTests(Basis):
    def test_ablauf(self):
        self.client.force_login(self.buchhaltung)
        basis = "/api/v1/intercompany/"
        r = self.client.post(basis + "verrechnungen/", {
            "gesellschaft": self.tochter.pk, "richtung": F, "art": A.LEISTUNG, "datum": timezone.localdate().isoformat(),
            "text": "API-Leistung", "betrag_netto": "100.00"}, content_type="application/json")
        self.assertEqual(r.status_code, 201, r.content)
        pk = r.json()["id"]
        r = self.client.post(f"{basis}verrechnungen/{pk}/buchen/")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["status"], "GEBUCHT")
        r = self.client.patch(f"{basis}verrechnungen/{pk}/", {"text": "x"}, content_type="application/json")
        self.assertEqual(r.status_code, 409)  # gebucht → unveränderbar (GoBD)
        r = self.client.get(basis + "salden/")
        self.assertEqual(r.status_code, 200)
        self.assertIn("TOCHTER", r.content.decode())
        self.assertEqual(self.client.get(basis + "eliminierung/").status_code, 200)
        r = self.client.post(basis + "verrechnungen/import/", {"inhalt": json.loads(self.partnerdatei(
            services.FORMAT_BELEG, belege=[{"nummer": "A-1", "datum": "2026-11-01", "richtung": "FORDERUNG",
                                            "art": "MIETE", "netto": "50.00", "brutto": "59.50"}]))},
            content_type="application/json")
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(len(r.json()["angelegt"]), 1)
        r = self.client.post(basis + "abstimmungen/", {"gesellschaft": self.tochter.pk,
                                                       "stichtag": timezone.localdate().isoformat()},
                             content_type="application/json")
        self.assertEqual(r.status_code, 201, r.content)
        apk = r.json()["id"]
        r = self.client.post(f"{basis}abstimmungen/{apk}/partnersaldo/", {"saldo_partner": "-119.00"},
                             content_type="application/json")
        self.assertEqual(r.json()["differenz"], "0.00")
        r = self.client.post(f"{basis}abstimmungen/{apk}/abschliessen/", {"begruendung": ""},
                             content_type="application/json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(r.json()["siegel_gueltig"])
        self.assertEqual(self.client.get(basis + "protokoll/").status_code, 200)

    def test_rechte(self):
        self.client.force_login(self.vertrieb)
        self.assertEqual(self.client.get("/api/v1/intercompany/verrechnungen/").status_code, 403)
        self.client.force_login(self.leitung)
        self.assertEqual(self.client.get("/api/v1/intercompany/verrechnungen/").status_code, 200)
        r = self.client.post("/api/v1/intercompany/verrechnungen/", {}, content_type="application/json")
        self.assertEqual(r.status_code, 403)


class WidgetBerichtDemoTests(Basis):
    def test_widget(self):
        from django.test import RequestFactory

        from apps.core import widgets

        self.verrechnung()
        w = widgets.holen("intercompany_salden")
        self.assertTrue(w.erlaubt(self.leitung))
        self.assertFalse(w.erlaubt(self.vertrieb))
        anfrage = RequestFactory().get("/")
        anfrage.user = self.leitung
        karte = widgets.rendern(widgets.WidgetKontext(request=anfrage, user=self.leitung),
                                {"widget": w, "groesse": "mittel"})
        self.assertFalse(karte["fehler"], karte["html"])
        self.assertIn("IC-Forderungen", karte["html"])

    def test_berichte(self):
        from apps.reporting import registry

        self.verrechnung()
        heute = timezone.localdate()
        f = {"stichtag": heute, "von": date(heute.year, 1, 1), "bis": heute}
        for code in ["intercompany.salden", "intercompany.eliminierung", "intercompany.verrechnungen"]:
            with self.subTest(code=code):
                erg = registry.holen(code).ausfuehren(f)
                self.assertTrue(erg["zeilen"])
        self.client.force_login(self.buchhaltung)
        r = self.client.get(reverse("reporting:bericht", args=["intercompany.salden"]))
        self.assertEqual(r.status_code, 200)

    def test_demodaten(self):
        Gesellschaft.objects.filter(ist_eigene=False).update(aktiv=False)
        # Demodaten legen den Konzernkreis nur an, wenn noch keine verbundene Gesellschaft existiert
        call_command("erp_demodaten", stdout=io.StringIO())
        self.assertFalse(Gesellschaft.objects.filter(kuerzel="MW-SVC").exists())


class DemoNeuTests(TestCase):
    def test_demodaten_konzernkreis(self):
        call_command("erp_demodaten", stdout=io.StringIO())
        self.assertEqual(Gesellschaft.objects.filter(ist_eigene=False).count(), 2)
        self.assertEqual(ICVerrechnung.objects.filter(status=ICVerrechnung.Status.GEBUCHT).count(), 4)
        self.assertTrue(ICAbstimmung.objects.filter(ergebnis=ICAbstimmung.Ergebnis.ABGESTIMMT).exists())
        offen = ICAbstimmung.objects.get(status=ICAbstimmung.Status.OFFEN)
        self.assertEqual(offen.differenz, Decimal("2500.00"))
        call_command("erp_demodaten", stdout=io.StringIO())  # idempotent
        self.assertEqual(ICVerrechnung.objects.count(), 5)
