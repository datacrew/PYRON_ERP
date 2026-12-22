"""Tests Audit- und Datenqualitäts-Cockpit (P6 D4): Prüfregeln mit echten Daten, Abgleich (neu, behoben, wieder,
akzeptiert bleibt), Fehlerisolation, Abnahme (jeder Befund mit Ursache und auflösbarem Verweis), Bündelung von
erp_pruefen (Trigger, Hash-Ketten), Datenbank-Trigger, Sichtbarkeit und Rechte, Bearbeitung über die Oberfläche,
Job/Zeitplan, Abfragebudget und Registrierung."""
from decimal import Decimal
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import connection, transaction
from django.db.utils import DatabaseError
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import resolve, reverse
from django.utils import timezone

from apps.core.models import Mandant, Modul
from apps.core.performance import BUDGET_QUERIES_LISTE
from apps.core.permissions import hat_recht
from apps.core.profile import PROFILE
from apps.jobs import queue
from apps.jobs.models import Job, Worker, Zeitplan
from apps.stammdaten.models import Adresse, Arbeitsplatz, Artikel, Geschaeftspartner

from . import regeln as R
from . import services as S
from .models import Befund, Bereich, DQFehler, Lauf, Protokoll, Status

User = get_user_model()

# Bestehende Prüffunktionen der GoBD-Module (werden in den Tests mit einem Fehler simuliert)
KETTEN = {
    "kette_fibu": "apps.fibu.services.kette_pruefen",
    "kette_zeiterfassung": "apps.zeiterfassung.services.kette_pruefen",
    "kette_sicherheit": "apps.core.sicherheit.kette_pruefen",
    "pruefsummen_schichtbuch": "apps.schichtbuch.services.integritaet_pruefen",
    "pruefsummen_personal": "apps.personal.services.integritaet_pruefen",
    "pruefsummen_qualifikationen": "apps.qualifikationen.services.integritaet_pruefen",
    "pruefsummen_schichtplanung": "apps.schichtplanung.services.integritaet_pruefen",
    "pruefsummen_lohnvorbereitung": "apps.lohnvorbereitung.services.integritaet_pruefen",
    "pruefsummen_materialbereitstellung": "apps.materialbereitstellung.services.integritaet_pruefen",
}


class Basis(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("erp_demodaten", verbosity=0)
        cls.admin = User.objects.get(username="admin")
        cls.leitung = User.objects.get(username="leitung")
        cls.meister = User.objects.get(username="meister")        # Fertigungsleitung
        cls.produktion = User.objects.get(username="produktion")
        cls.gast = User.objects.get(username="gast")              # Nur Lesen
        cls.terminal = User.objects.get(username="terminal")

    def befunde(self, regel):
        return Befund.objects.filter(regel=regel)

    def aktive(self, regel):
        return set(self.befunde(regel).filter(status__in=(Status.OFFEN, Status.IN_BEARBEITUNG))
                   .values_list("schluessel", flat=True))

    def artikel(self, art=Artikel.Art.ROHSTOFF, **werte):
        vorlage = Artikel.objects.filter(aktiv=True).first()
        n = Artikel.objects.count() + 1
        return Artikel.objects.create(artikelnummer=f"DQ-{n:04d}", bezeichnung=f"DQ-Testartikel {n}", art=art,
                                      einheit=vorlage.einheit, steuersatz=vorlage.steuersatz,
                                      **{"einkaufspreis": 5, "verkaufspreis": 9, **werte})

    def partner(self, name="DQ Testpartner GmbH", land="DE", **werte):
        p = Geschaeftspartner.objects.create(name=name, **{"ist_kunde": True, **werte})
        if land:
            Adresse.objects.create(partner=p, strasse="Teststraße 1", plz="12345", ort="Teststadt", land=land)
        return p


class RegelTests(Basis):
    """Jede Regel mit echten Daten: Mangel herstellen → Treffer, Mangel beheben → kein Treffer."""

    def codes(self, regel):
        return {t.schluessel for t in R.REGELN[regel].funktion()}

    def test_artikel_preise(self):
        roh = self.artikel(einkaufspreis=0)
        fertig = self.artikel(Artikel.Art.FERTIGARTIKEL, verkaufspreis=0)
        werkzeug = self.artikel(Artikel.Art.WERKZEUG, einkaufspreis=0, verkaufspreis=0)   # keine Preispflicht
        self.assertIn(str(roh.pk), self.codes("artikel_ohne_ek"))
        self.assertIn(str(fertig.pk), self.codes("artikel_ohne_vk"))
        self.assertNotIn(str(werkzeug.pk), self.codes("artikel_ohne_ek") | self.codes("artikel_ohne_vk"))
        Artikel.objects.filter(pk=roh.pk).update(aktiv=False)
        self.assertNotIn(str(roh.pk), self.codes("artikel_ohne_ek"))                     # inaktive ignoriert

    def test_erzeugnis_ohne_stueckliste_und_arbeitsplan(self):
        neu = self.artikel(Artikel.Art.FERTIGARTIKEL)
        self.assertIn(str(neu.pk), self.codes("erzeugnis_ohne_stueckliste"))
        self.assertIn(str(neu.pk), self.codes("erzeugnis_ohne_arbeitsplan"))
        roh = self.artikel()
        self.assertNotIn(str(roh.pk), self.codes("erzeugnis_ohne_stueckliste"))

    def test_ean_doppelt_gewicht_und_zolltarif(self):
        a = self.artikel(ean="4006381333931")
        b = self.artikel(ean="4006381333931")
        treffer = {t.schluessel: t for t in R.REGELN["artikel_ean_doppelt"].funktion()}
        self.assertTrue({str(a.pk), str(b.pk)} <= set(treffer))
        self.assertIn(b.artikelnummer, treffer[str(a.pk)].ursache)
        g = self.artikel(gewicht_kg=Decimal("1.000"), nettogewicht_kg=Decimal("1.500"))
        self.assertIn(str(g.pk), self.codes("artikel_gewicht_widerspruch"))
        cn = self.artikel(ursprungsland="CN")
        fr = self.artikel(ursprungsland="FR")
        self.assertIn(str(cn.pk), self.codes("artikel_ursprung_ohne_zolltarif"))
        self.assertNotIn(str(fr.pk), self.codes("artikel_ursprung_ohne_zolltarif"))

    def test_partnerregeln(self):
        ohne = self.partner(name="DQ Ohne Adresse", land="")
        self.assertIn(str(ohne.pk), self.codes("partner_ohne_adresse"))
        kunde = self.partner(name="DQ Kunde")
        self.assertIn(str(kunde.pk), self.codes("kunde_ohne_zahlungsbedingung"))
        lief = self.partner(name="DQ Lieferant", ist_kunde=False, ist_lieferant=True)
        self.assertIn(str(lief.pk), self.codes("lieferant_ohne_iban"))
        Geschaeftspartner.objects.filter(pk=lief.pk).update(iban="DE89370400440532013000")
        self.assertNotIn(str(lief.pk), self.codes("lieferant_ohne_iban"))
        eu = self.partner(name="DQ Client SARL", land="FR")
        inland = self.partner(name="DQ Inland")
        self.assertIn(str(eu.pk), self.codes("kunde_eu_ohne_ustid"))
        self.assertNotIn(str(inland.pk), self.codes("kunde_eu_ohne_ustid"))
        Geschaeftspartner.objects.filter(pk=eu.pk).update(ust_id="FR40303265045")
        self.assertNotIn(str(eu.pk), self.codes("kunde_eu_ohne_ustid"))

    def test_dublette_und_arbeitsplatz(self):
        a = self.partner(name="Doppel Metall GmbH")
        b = self.partner(name="DOPPEL METALL GMBH")
        self.assertTrue({str(a.pk), str(b.pk)} <= self.codes("partner_name_doppelt"))
        ap = Arbeitsplatz.objects.create(code="DQ-AP", bezeichnung="DQ Arbeitsplatz", stundensatz=0)
        self.assertIn(str(ap.pk), self.codes("arbeitsplatz_ohne_kostensatz"))

    def test_einstellungen(self):
        m = Mandant.aktuell()
        self.assertFalse(self.codes("mandant_unvollstaendig") & {"iban", "steuer"})
        Mandant.objects.filter(pk=m.pk).update(iban="", ust_id="", steuernummer="")
        self.assertTrue({"iban", "steuer"} <= self.codes("mandant_unvollstaendig"))
        from apps.core.management.commands import erp_grunddaten

        self.assertEqual(self.codes("nummernkreis_fehlt"), set())
        with mock.patch.object(erp_grunddaten, "NUMMERNKREISE",
                               list(erp_grunddaten.NUMMERNKREISE) + [("DQ_TEST", "Testkreis", "T-", False, 4)]):
            self.assertEqual(self.codes("nummernkreis_fehlt"), {"DQ_TEST"})
        self.assertEqual(self.codes("kein_versandpostfach"), {"standard"})      # Demodaten ohne Versandpostfach

    def test_worker(self):
        Zeitplan.objects.update(aktiv=False)
        self.assertEqual(self.codes("worker_inaktiv"), set())                    # keine Zeitpläne → kein Befund
        queue.standard_zeitplaene_anlegen()
        Zeitplan.objects.update(aktiv=True)
        self.assertEqual(self.codes("worker_inaktiv"), {"worker"})
        w = Worker.objects.create(name="dq-test")
        self.assertEqual(self.codes("worker_inaktiv"), set())
        Worker.objects.filter(pk=w.pk).update(heartbeat_am=timezone.now() - timezone.timedelta(minutes=30))
        self.assertEqual(self.codes("worker_inaktiv"), {"worker"})


class IntegritaetTests(Basis):
    """Bündelung von erp_pruefen: Pflicht-Trigger und Hash-Ketten."""

    def test_trigger_vollstaendig_fehlt_und_deaktiviert(self):
        from apps.core.management.commands import erp_pruefen

        self.assertEqual(len(erp_pruefen.PFLICHT_TRIGGER), 115)
        self.assertEqual(list(R.REGELN["gobd_trigger"].funktion()), [])
        with mock.patch.dict(erp_pruefen.PFLICHT_TRIGGER, {"dq_test_fehlt": "datenqualitaet_lauf"}):
            treffer = list(R.REGELN["gobd_trigger"].funktion())
        self.assertEqual([t.schluessel for t in treffer], ["dq_test_fehlt"])
        self.assertIn("fehlt", treffer[0].ursache)
        self.assertIn("datenqualitaet_lauf", treffer[0].objekt_text)
        with connection.cursor() as c:
            c.execute("ALTER TABLE datenqualitaet_lauf DISABLE TRIGGER dq_lauf_unveraenderlich")
        try:
            treffer = list(R.REGELN["gobd_trigger"].funktion())
        finally:
            with connection.cursor() as c:
                c.execute("ALTER TABLE datenqualitaet_lauf ENABLE TRIGGER dq_lauf_unveraenderlich")
        self.assertEqual([t.schluessel for t in treffer], ["dq_lauf_unveraenderlich"])
        self.assertIn("deaktiviert", treffer[0].ursache)

    def test_ketten_ohne_fehler_auf_demodaten(self):
        lauf = S.pruefen(codes=["kette_belege", *KETTEN])
        self.assertEqual(lauf.fehler, [])
        self.assertEqual(lauf.regeln, 1 + len(KETTEN))
        self.assertFalse(Befund.objects.filter(bereich=Bereich.INTEGRITAET).exists())

    def test_kettenfehler_wird_befund_mit_stabilem_schluessel(self):
        with mock.patch(KETTEN["kette_fibu"], return_value=(3, ["Buchung 7: Prüfsumme abweichend."])):
            S.pruefen(codes=["kette_fibu"])
            S.pruefen(codes=["kette_fibu"])
        b = Befund.objects.get(regel="kette_fibu")
        self.assertEqual((b.bereich, b.stufe, b.quellmodul), (Bereich.INTEGRITAET, "danger", "fibu"))
        self.assertIn("Buchung 7", b.ursache)
        self.assertEqual(b.url, reverse("fibu:kette"))
        S.pruefen(codes=["kette_fibu"])                                           # Fehler weg → behoben
        b.refresh_from_db()
        self.assertEqual(b.status, Status.BEHOBEN)

    @override_settings(ERP_DQ_INTEGRITAET=False)
    def test_integritaet_abschaltbar_trigger_bleibt(self):
        lauf = S.pruefen()
        self.assertEqual(lauf.regeln, len(R.REGELN) - 1 - len(KETTEN))
        self.assertTrue(R.REGELN["gobd_trigger"].aktiv)


class AbgleichTests(Basis):
    def test_neu_behoben_wieder_und_protokoll(self):
        a = self.artikel(einkaufspreis=0)
        lauf = S.pruefen(benutzer=self.admin, codes=["artikel_ohne_ek"])
        b = Befund.objects.get(schluessel=f"artikel_ohne_ek:{a.pk}")
        self.assertEqual((lauf.neu, b.status, b.bereich, b.quellmodul), (1, Status.OFFEN, Bereich.STAMMDATEN,
                                                                         "stammdaten"))
        Artikel.objects.filter(pk=a.pk).update(einkaufspreis=3)
        lauf = S.pruefen(codes=["artikel_ohne_ek"])
        b.refresh_from_db()
        self.assertEqual((lauf.behoben, b.status), (1, Status.BEHOBEN))
        self.assertIsNotNone(b.behoben_am)
        Artikel.objects.filter(pk=a.pk).update(einkaufspreis=0)
        lauf = S.pruefen(codes=["artikel_ohne_ek"])
        b.refresh_from_db()
        self.assertEqual((lauf.wieder, b.status, b.behoben_am), (1, Status.OFFEN, None))
        self.assertEqual(list(b.protokoll.order_by("pk").values_list("aktion", flat=True)),
                         [Protokoll.Aktion.NEU, Protokoll.Aktion.BEHOBEN, Protokoll.Aktion.WIEDER])
        self.assertEqual(Lauf.objects.count(), 3)

    def test_akzeptiert_bleibt_und_fortschreiben(self):
        a = self.artikel(einkaufspreis=0)
        S.pruefen(codes=["artikel_ohne_ek"])
        b = Befund.objects.get(schluessel=f"artikel_ohne_ek:{a.pk}")
        S.status_setzen(b, Status.AKZEPTIERT, self.leitung, "Muster ohne Wert")
        Artikel.objects.filter(pk=a.pk).update(bezeichnung="Umbenannt")
        lauf = S.pruefen(codes=["artikel_ohne_ek"])
        b.refresh_from_db()
        self.assertEqual((b.status, lauf.neu, lauf.wieder), (Status.AKZEPTIERT, 0, 0))
        self.assertIn("Umbenannt", b.objekt_text)                                 # Verweistext fortgeschrieben
        Artikel.objects.filter(pk=a.pk).update(einkaufspreis=1)
        S.pruefen(codes=["artikel_ohne_ek"])
        b.refresh_from_db()
        self.assertEqual(b.status, Status.BEHOBEN)

    def test_fehlerisolation(self):
        a = self.artikel(einkaufspreis=0)
        S.pruefen(codes=["artikel_ohne_ek", "artikel_ohne_vk"])
        b = Befund.objects.get(schluessel=f"artikel_ohne_ek:{a.pk}")

        def kaputt():
            raise RuntimeError("Regel defekt")
            yield  # pragma: no cover

        regel = R.REGELN["artikel_ohne_ek"]
        with mock.patch.dict(R.REGELN, {"artikel_ohne_ek": R.Regel(**{**regel.__dict__, "funktion": kaputt})}):
            lauf = S.pruefen()
        b.refresh_from_db()
        self.assertEqual(b.status, Status.OFFEN)                                  # nicht fälschlich behoben
        self.assertEqual(len(lauf.fehler), 1)
        self.assertIn("Regel defekt", lauf.fehler[0])
        self.assertIn("fehlgeschlagen", S.lauf_meldung(lauf))
        self.assertEqual(lauf.regeln, len(R.REGELN) - 1)

    def test_entfallene_regel_wird_geschlossen(self):
        alt = Befund.objects.create(regel="entfallen", schluessel="entfallen:1", bereich=Bereich.STAMMDATEN,
                                    quellmodul="stammdaten", titel="Alt", ursache="Alt")
        S.pruefen(codes=["artikel_ohne_ek"])
        alt.refresh_from_db()
        self.assertEqual(alt.status, Status.OFFEN)                                # Teillauf schließt nichts Fremdes
        S.pruefen()
        alt.refresh_from_db()
        self.assertEqual(alt.status, Status.BEHOBEN)

    def test_ereignis(self):
        with mock.patch.object(S, "veroeffentlichen") as ev:
            lauf = S.pruefen(codes=["kein_versandpostfach"])
        ev.assert_called_once_with("datenqualitaet.pruefung_abgeschlossen", lauf=lauf, neu=1, offen=lauf.offen)


class AbnahmeTests(Basis):
    """Abnahme D4: Jeder Hinweis enthält Ursache und Verweis auf die betroffene Stelle – für alle Regeln mit echten
    Daten (Integritätsfehler simuliert, da die Demodaten intakt sind)."""

    def test_alle_regeln_liefern_ursache_und_verweis(self):
        self.artikel(einkaufspreis=0)
        self.artikel(Artikel.Art.FERTIGARTIKEL, verkaufspreis=0, ean="4006381333931")
        self.artikel(ean="4006381333931", gewicht_kg=Decimal("1"), nettogewicht_kg=Decimal("2"), ursprungsland="CN")
        self.partner(name="DQ Ohne Adresse", land="", ist_kunde=False, ist_lieferant=True)
        self.partner(name="DQ Client SARL", land="FR")
        self.partner(name="dq client sarl")
        Arbeitsplatz.objects.create(code="DQ-AP", bezeichnung="DQ Arbeitsplatz", stundensatz=0)
        Mandant.objects.filter(pk=Mandant.aktuell().pk).update(iban="")
        queue.standard_zeitplaene_anlegen()
        Zeitplan.objects.update(aktiv=True)
        from apps.core.management.commands import erp_grunddaten, erp_pruefen

        patches = [mock.patch(p, return_value=(1, [f"{c}: Prüfsumme abweichend."])) for c, p in KETTEN.items()]
        patches += [mock.patch.object(R, "_belege_kette_ohne_pdf", return_value=["RE-1: Verkettung unterbrochen."]),
                    mock.patch.dict(erp_pruefen.PFLICHT_TRIGGER, {"dq_test_fehlt": "datenqualitaet_lauf"}),
                    mock.patch.object(erp_grunddaten, "NUMMERNKREISE",
                                      list(erp_grunddaten.NUMMERNKREISE) + [("DQ_TEST", "Testkreis", "T-", False, 4)])]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        lauf = S.pruefen()
        self.assertEqual(lauf.fehler, [])
        self.assertEqual(set(Befund.objects.values_list("regel", flat=True)), set(R.REGELN))   # alle Regeln
        for b in Befund.objects.all():
            with self.subTest(befund=b.schluessel):
                self.assertGreater(len(b.ursache), 30)
                self.assertTrue(b.objekt_text)
                if b.regel == "gobd_trigger":
                    self.assertIn("Trigger", b.objekt_text)                       # Stelle = Tabelle und Trigger
                    continue
                self.assertTrue(b.url.startswith("/"), b.url)
                resolve(b.url.split("?")[0])                                      # Verweis auflösbar
        self.client.force_login(self.admin)
        for b in Befund.objects.exclude(url="")[:40]:
            r = self.client.get(reverse("datenqualitaet:befund", args=[b.pk]))
            self.assertContains(r, b.ursache[:40])
            self.assertContains(r, f'href="{b.url}"')


class TriggerTests(Basis):
    def test_lauf_und_protokoll_unveraenderlich(self):
        lauf = S.pruefen(codes=["kein_versandpostfach"])
        p = Protokoll.objects.first()
        for obj in (lauf, p):
            with self.assertRaises(DQFehler):
                obj.save()
            with self.assertRaises(DQFehler):
                obj.delete()
        for modell, pk, feld in ((Lauf, lauf.pk, {"neu": 99}), (Protokoll, p.pk, {"text": "x"})):
            with self.assertRaises(DatabaseError), transaction.atomic():
                modell.objects.filter(pk=pk).update(**feld)
            with self.assertRaises(DatabaseError), transaction.atomic():
                modell.objects.filter(pk=pk).delete()

    def test_befund_schluessel_fest_kein_loeschen(self):
        S.pruefen(codes=["kein_versandpostfach"])
        b = Befund.objects.get()
        for felder in ({"regel": "anders"}, {"schluessel": "anders:1"},
                       {"erstmals_am": timezone.now() - timezone.timedelta(days=3)}):
            with self.assertRaises(DatabaseError), transaction.atomic():
                Befund.objects.filter(pk=b.pk).update(**felder)
        with self.assertRaises(DatabaseError), transaction.atomic():
            with connection.cursor() as c:
                c.execute("DELETE FROM datenqualitaet_befund WHERE id = %s", [b.pk])
        Befund.objects.filter(pk=b.pk).update(notiz="änderbar", status=Status.IN_BEARBEITUNG)
        with connection.cursor() as c:
            c.execute("SELECT count(*) FROM pg_trigger WHERE tgname IN ('dq_protokoll_unveraenderlich', "
                      "'dq_lauf_unveraenderlich', 'dq_befund_schutz')")
            self.assertEqual(c.fetchone()[0], 3)


class SichtbarkeitTests(Basis):
    def setUp(self):
        Arbeitsplatz.objects.create(code="DQ-AP", bezeichnung="DQ Arbeitsplatz", stundensatz=0)
        with mock.patch(KETTEN["kette_fibu"], return_value=(1, ["Buchung 1: Prüfsumme abweichend."])):
            S.pruefen()
        self.stamm = Befund.objects.get(regel="arbeitsplatz_ohne_kostensatz")
        self.integ = Befund.objects.get(regel="kette_fibu")

    def test_rechte_und_filter(self):
        self.assertTrue(S.darf_integritaet(self.admin))
        self.assertTrue(S.darf_integritaet(self.leitung))
        self.assertFalse(S.darf_integritaet(self.meister))
        self.assertIn(self.stamm, S.befunde_fuer(self.meister))
        self.assertNotIn(self.integ, S.befunde_fuer(self.meister))
        self.assertIn(self.integ, S.befunde_fuer(self.leitung))
        self.assertFalse(hat_recht(self.produktion, S.MODUL, "lesen"))
        self.assertFalse(hat_recht(self.terminal, S.MODUL, "lesen"))
        self.assertTrue(hat_recht(self.gast, S.MODUL, "lesen"))
        self.assertFalse(hat_recht(self.gast, S.MODUL, "aendern"))

    def test_seiten_403_404(self):
        self.client.force_login(self.terminal)
        self.assertEqual(self.client.get(reverse("datenqualitaet:index")).status_code, 403)
        self.client.force_login(self.meister)
        self.assertEqual(self.client.get(reverse("datenqualitaet:befund", args=[self.integ.pk])).status_code, 404)
        r = self.client.get(reverse("datenqualitaet:index"))
        self.assertContains(r, "DQ-AP")
        self.assertNotContains(r, "Buchung 1")
        r = self.client.get(reverse("datenqualitaet:regeln"))
        self.assertNotContains(r, "Hash-Kette Fibu")
        self.client.force_login(self.gast)
        self.assertEqual(self.client.get(reverse("datenqualitaet:befund", args=[self.stamm.pk])).status_code, 200)
        r = self.client.post(reverse("datenqualitaet:befund_aktion", args=[self.stamm.pk]), {"aktion": "uebernehmen"})
        self.assertEqual(r.status_code, 403)
        self.assertEqual(self.client.post(reverse("datenqualitaet:pruefen")).status_code, 403)

    def test_alle_seiten_fuer_profile(self):
        urls = [reverse("datenqualitaet:" + n) for n in ("index", "regeln", "laeufe", "protokoll")]
        urls += [reverse("datenqualitaet:index") + f"?status=alle&bereich=STAMMDATEN&stufe=info&zustaendig=keiner&q=DQ",
                 reverse("datenqualitaet:befund", args=[self.stamm.pk])]
        for u in (self.admin, self.leitung, self.meister, self.gast):
            self.client.force_login(u)
            for url in urls:
                with self.subTest(benutzer=u.username, url=url):
                    self.assertEqual(self.client.get(url).status_code, 200)


class BearbeitungTests(Basis):
    def setUp(self):
        Arbeitsplatz.objects.create(code="DQ-AP", bezeichnung="DQ Arbeitsplatz", stundensatz=0)
        S.pruefen(codes=["arbeitsplatz_ohne_kostensatz"])
        self.b = Befund.objects.get(regel="arbeitsplatz_ohne_kostensatz")
        self.url = reverse("datenqualitaet:befund_aktion", args=[self.b.pk])

    def test_uebernehmen_zuweisen_notiz(self):
        self.client.force_login(self.meister)
        self.client.post(self.url, {"aktion": "uebernehmen"})
        self.b.refresh_from_db()
        self.assertEqual((self.b.status, self.b.zustaendig), (Status.IN_BEARBEITUNG, self.meister))
        r = self.client.post(self.url, {"aktion": "zuweisen", "zustaendig": self.produktion.pk}, follow=True)
        self.assertContains(r, "darf diesen Befund nicht bearbeiten")
        self.b.refresh_from_db()
        self.assertEqual(self.b.zustaendig, self.meister)
        self.client.post(self.url, {"aktion": "zuweisen", "zustaendig": self.leitung.pk})
        self.client.post(self.url, {"aktion": "notiz", "notiz": "Kostensatz bei Controlling angefragt"})
        self.b.refresh_from_db()
        self.assertEqual((self.b.zustaendig, self.b.notiz), (self.leitung, "Kostensatz bei Controlling angefragt"))
        self.assertIn(self.leitung, S.moegliche_zustaendige(self.b))
        self.assertNotIn(self.produktion, S.moegliche_zustaendige(self.b))
        self.assertEqual(list(self.b.protokoll.order_by("pk").values_list("aktion", flat=True)),
                         ["NEU", "ZUWEISUNG", "STATUS", "ZUWEISUNG", "NOTIZ"])
        r = self.client.get(reverse("datenqualitaet:protokoll"))
        self.assertContains(r, "Kostensatz bei Controlling")

    def test_akzeptieren_nur_mit_freigabe_und_begruendung(self):
        self.client.force_login(self.meister)
        r = self.client.post(self.url, {"aktion": "status", "status": Status.AKZEPTIERT, "text": "egal"})
        self.assertEqual(r.status_code, 403)
        self.client.force_login(self.leitung)
        r = self.client.post(self.url, {"aktion": "status", "status": Status.AKZEPTIERT}, follow=True)
        self.assertContains(r, "Bitte begründen")
        self.b.refresh_from_db()
        self.assertEqual(self.b.status, Status.OFFEN)
        r = self.client.post(self.url, {"aktion": "status", "status": Status.BEHOBEN}, follow=True)
        self.assertContains(r, "Erneut prüfen")
        self.client.post(self.url, {"aktion": "status", "status": Status.AKZEPTIERT, "text": "Fremdleistung"})
        self.b.refresh_from_db()
        self.assertEqual(self.b.status, Status.AKZEPTIERT)
        self.assertEqual(self.b.protokoll.filter(aktion="STATUS").get().text, "Fremdleistung")

    def test_erneut_pruefen(self):
        self.client.force_login(self.meister)
        r = self.client.post(self.url, {"aktion": "erneut"}, follow=True)
        self.assertContains(r, "weiterhin")
        Arbeitsplatz.objects.filter(code="DQ-AP").update(stundensatz=55)
        r = self.client.post(self.url, {"aktion": "erneut"}, follow=True)
        self.assertContains(r, "Behoben")
        self.b.refresh_from_db()
        self.assertEqual(self.b.status, Status.BEHOBEN)
        with self.assertRaises(DQFehler):
            S.status_setzen(self.b, Status.OFFEN, self.meister)

    def test_jetzt_pruefen_ohne_und_mit_worker(self):
        self.client.force_login(self.leitung)
        r = self.client.post(reverse("datenqualitaet:pruefen"), follow=True)
        self.assertContains(r, "Prüfung abgeschlossen")
        self.assertEqual(Lauf.objects.count(), 2)
        Worker.objects.create(name="dq-test")
        r = self.client.post(reverse("datenqualitaet:pruefen"))
        job = Job.objects.get(typ="datenqualitaet.pruefung")
        self.assertRedirects(r, reverse("jobs:detail", args=[job.pk]), fetch_redirect_response=False)


class JobTests(Basis):
    def test_job_zeitplan_und_rechte(self):
        queue.standard_zeitplaene_anlegen()
        zp = Zeitplan.objects.get(typ="datenqualitaet.pruefung")
        self.assertEqual((zp.aktiv, zp.intervall_minuten), (True, 1440))
        job, _ = queue.einreihen("datenqualitaet.pruefung", benutzer=None)
        queue.sofort_ausfuehren(job)
        job.refresh_from_db()
        self.assertNotEqual(job.status, Job.Status.ERLEDIGT)                     # ohne Benutzer nur per Zeitplan
        job, _ = queue.einreihen("datenqualitaet.pruefung", benutzer=self.gast)
        queue.sofort_ausfuehren(job)
        job.refresh_from_db()
        self.assertNotEqual(job.status, Job.Status.ERLEDIGT)                     # nur lesen
        job, _ = queue.einreihen("datenqualitaet.pruefung", zeitplan=zp)
        queue.sofort_ausfuehren(job)
        job.refresh_from_db()
        self.assertEqual(job.status, Job.Status.ERLEDIGT, job.fehler)
        self.assertEqual(job.ergebnis["fehler"], [])
        self.assertIsNone(Lauf.objects.get(pk=job.ergebnis["lauf"]).benutzer)
        job, _ = queue.einreihen("datenqualitaet.pruefung", benutzer=self.meister)
        queue.sofort_ausfuehren(job)
        job.refresh_from_db()
        self.assertEqual(job.status, Job.Status.ERLEDIGT, job.fehler)

    def test_abfragebudget(self):
        for i in range(30):
            Arbeitsplatz.objects.create(code=f"DQ-{i}", bezeichnung=f"DQ {i}", stundensatz=0)
        S.pruefen()
        b = Befund.objects.filter(regel="arbeitsplatz_ohne_kostensatz").first()
        S.uebernehmen(b, self.meister)
        self.client.force_login(self.leitung)
        for url in [reverse("datenqualitaet:" + n) for n in ("index", "regeln", "laeufe", "protokoll")]:
            self.client.get(url)
            with CaptureQueriesContext(connection) as ctx:
                self.assertEqual(self.client.get(url).status_code, 200)
            self.assertLessEqual(len(ctx.captured_queries), BUDGET_QUERIES_LISTE, url)


class RegistrierungTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("erp_grunddaten", verbosity=0)

    def test_modul_profile_zeitplan_ereignis(self):
        from apps.core.events import EREIGNISSE
        from apps.jobs import registry

        m = Modul.objects.get(code="datenqualitaet")
        self.assertEqual(m.name, "Datenqualität")
        self.assertEqual(list(PROFILE["Leitung"][1]["datenqualitaet"]), ["lesen", "aendern", "freigeben"])
        self.assertEqual(list(PROFILE["Fertigungsleitung"][1]["datenqualitaet"]), ["lesen", "aendern"])
        for profil in ("Terminal", "Hallenmonitor", "Betriebsrat", "Produktion"):
            self.assertNotIn("datenqualitaet", PROFILE[profil][1])
        self.assertIn("datenqualitaet.pruefung_abgeschlossen", EREIGNISSE)
        self.assertIn("datenqualitaet.pruefung", registry.alle())
        self.assertTrue(Zeitplan.objects.filter(typ="datenqualitaet.pruefung", aktiv=True).exists())
        self.assertEqual(len(R.REGELN), 28)
        self.assertEqual({r.bereich for r in R.REGELN.values()}, set(Bereich.values))
