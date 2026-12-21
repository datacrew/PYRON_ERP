"""Tests Qualifikationsmatrix und Unterweisungen (P6 C2): Gültigkeitsstatus mit Vorlauf, Korrektur und Widerruf als
neue Nachweise, Unveränderlichkeit (Service und Datenbank-Trigger), Schulungsabschluss erzeugt Nachweise,
Hash-Kette und ``erp_pruefen``, anonyme Abdeckung (Hallenmonitor ohne Namen), Terminal-Hinweis, Rechte,
„Meine Qualifikationen", Profile und Oberfläche."""
import shutil
import tempfile
from datetime import date, timedelta
from io import StringIO
from types import SimpleNamespace
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db import connection, transaction
from django.db.utils import DatabaseError
from django.template.loader import render_to_string
from django.test import RequestFactory, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.core.profile import standardrechte
from apps.core.rechte import modulrechte_setzen
from apps.stammdaten.models import Arbeitsplatz, Mitarbeiter

from . import services
from .models import (Anforderung, Nachweis, Qualifikation, QualifikationFehler, Qualifikationsprotokoll, Schulung,
                     Teilnahme)

User = get_user_model()
ALLE = ["lesen", "anlegen", "aendern", "freigeben", "loeschen"]
MEDIA = tempfile.mkdtemp(prefix="quali_test_")  # beachtet TMPDIR


@override_settings(MEDIA_ROOT=MEDIA)
class Basis(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("erp_grunddaten", verbosity=0, stdout=StringIO())
        cls.pv = User.objects.create_user("pv", password="x")
        modulrechte_setzen(cls.pv, {"qualifikationen": ALLE})
        cls.leser = User.objects.create_user("leser", password="x")
        modulrechte_setzen(cls.leser, {"qualifikationen": ["lesen"]})
        cls.fremd = User.objects.create_user("fremd", password="x")
        modulrechte_setzen(cls.fremd, {"stammdaten": ["lesen"]})
        cls.mau = User.objects.create_user("mau", password="x")
        cls.ma = Mitarbeiter.objects.create(personalnummer="Q100", vorname="Maria", nachname="Muster",
                                            benutzer=cls.mau)
        cls.ma2 = Mitarbeiter.objects.create(personalnummer="Q200", vorname="Otto", nachname="Ohnename")
        cls.ap = Arbeitsplatz.objects.create(code="STAP-1", bezeichnung="Staplerplatz")
        cls.stapler = Qualifikation.objects.get(code="STAPLER")       # unbefristet (Beispielkatalog)
        cls.uw = Qualifikation.objects.get(code="UW-STAPLER")         # 12 Monate
        cls.anf = Anforderung.objects.create(arbeitsplatz=cls.ap, qualifikation=cls.uw, mindestanzahl=2)
        Anforderung.objects.create(arbeitsplatz=cls.ap, qualifikation=cls.stapler, mindestanzahl=1)

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA, ignore_errors=True)

    def _nachweis(self, ma=None, q=None, ab=None, bis="auto", *, freigeben=True, **kw):
        q = q or self.uw
        ab = ab or timezone.localdate() - timedelta(days=10)
        if bis == "auto":
            bis = services.gueltig_bis_vorschlag(q, ab)
        n = Nachweis(mitarbeiter=ma or self.ma, qualifikation=q, erworben_am=ab, gueltig_ab=ab, gueltig_bis=bis,
                     quelle=Nachweis.Quelle.EXTERN, quelle_text="Testbescheinigung", **kw)
        n = services.entwurf_speichern(n, self.pv)
        return services.freigeben(n, self.pv) if freigeben else n

    def _status(self, ma, q, stichtag=None):
        zr = services.zeitraeume([ma.pk], [q.pk])
        return services.status_am(zr.get((ma.pk, q.pk), []), stichtag or timezone.localdate(), q.vorlauf_tage)


class KatalogTests(Basis):
    def test_grunddaten_nummernkreise_und_beispielkatalog(self):
        from apps.core.models import Nummernkreis

        self.assertTrue(Nummernkreis.objects.filter(code="QUALINACHWEIS", praefix="QN-").exists())
        self.assertTrue(Nummernkreis.objects.filter(code="SCHULUNG", praefix="SCH-").exists())
        self.assertIsNone(self.stapler.gueltigkeit_monate)
        self.assertEqual(self.uw.gueltigkeit_monate, 12)

    def test_gueltig_bis_vorschlag_monatsende(self):
        self.assertEqual(services.gueltig_bis_vorschlag(self.uw, date(2026, 1, 31)), date(2027, 1, 30))
        self.assertEqual(services.monate_addieren(date(2024, 1, 31), 1), date(2024, 2, 29))
        self.assertIsNone(services.gueltig_bis_vorschlag(self.stapler, date(2026, 1, 1)))


class StatusTests(Basis):
    def test_fehlt_gueltig_laeuft_ab_abgelaufen(self):
        heute = timezone.localdate()
        self.assertEqual(self._status(self.ma, self.uw)["code"], services.FEHLT)
        n = self._nachweis(ab=heute - timedelta(days=300), bis=heute + timedelta(days=65))
        self.assertTrue(n.nummer.startswith("QN-"))
        self.assertEqual(self._status(self.ma, self.uw)["code"], services.GUELTIG)
        # UW-STAPLER: Vorlauf 30 Tage → 25 Tage vor Ablauf „läuft ab“
        self.assertEqual(self._status(self.ma, self.uw, heute + timedelta(days=40))["code"], services.LAEUFT_AB)
        self.assertEqual(self._status(self.ma, self.uw, heute + timedelta(days=66))["code"], services.ABGELAUFEN)
        # vor Beginn der Gültigkeit: fehlt
        self.assertEqual(self._status(self.ma, self.uw, heute - timedelta(days=301))["code"], services.FEHLT)

    def test_unbefristet_und_verlaengerung_ueberlappend(self):
        heute = timezone.localdate()
        self._nachweis(q=self.stapler, bis=None)
        self.assertEqual(self._status(self.ma, self.stapler, heute + timedelta(days=5000))["code"], services.GUELTIG)
        self._nachweis(ab=heute - timedelta(days=360), bis=heute + timedelta(days=5))
        self.assertEqual(self._status(self.ma, self.uw)["code"], services.LAEUFT_AB)
        self._nachweis(ab=heute - timedelta(days=1))  # Verlängerung: neuer Nachweis, alter bleibt erhalten
        s = self._status(self.ma, self.uw)
        self.assertEqual(s["code"], services.GUELTIG)
        self.assertEqual(Nachweis.objects.filter(mitarbeiter=self.ma, qualifikation=self.uw).count(), 2)

    def test_entwurf_zaehlt_nicht(self):
        self._nachweis(freigeben=False)
        self.assertEqual(self._status(self.ma, self.uw)["code"], services.FEHLT)

    def test_fristen_und_dashboard(self):
        heute = timezone.localdate()
        self._nachweis(ab=heute - timedelta(days=360), bis=heute + timedelta(days=5))
        self._nachweis(ma=self.ma2, ab=heute - timedelta(days=400), bis=heute - timedelta(days=3))
        eintraege = services.fristen()
        self.assertEqual([e["code"] for e in eintraege], [services.ABGELAUFEN, services.LAEUFT_AB])
        self.assertEqual(eintraege[0]["tage_abs"], 3)
        from .views import dashboard_hinweise

        req = RequestFactory().get("/")
        req.user = self.pv
        texte = " ".join(h["text"] for h in dashboard_hinweise(req))
        self.assertIn("1 Qualifikationsnachweis(e) abgelaufen", texte)
        self.assertIn("unter der Mindestanzahl", texte)
        req.user = self.fremd
        self.assertEqual(dashboard_hinweise(req), [])

    def test_matrix_zeilen_pflicht_erfuellt(self):
        self._nachweis(q=self.stapler, bis=None)
        self._nachweis()
        spalten = services.matrix_spalten(self.ap)
        self.assertEqual({q.code for q, _ in spalten}, {"STAPLER", "UW-STAPLER"})
        zeilen = services.matrix_zeilen([self.ma, self.ma2], spalten, timezone.localdate())
        self.assertTrue(zeilen[0]["erfuellt"])
        self.assertFalse(zeilen[1]["erfuellt"])


class KorrekturWiderrufTests(Basis):
    def test_korrektur_ersetzt_original_bleibt(self):
        heute = timezone.localdate()
        alt = self._nachweis(ab=heute - timedelta(days=30), bis=heute - timedelta(days=1))
        self.assertEqual(self._status(self.ma, self.uw)["code"], services.ABGELAUFEN)
        k = services.folge_entwurf(alt, Nachweis.Art.KORREKTUR, self.pv)
        k.gueltig_bis = heute + timedelta(days=300)
        with self.assertRaises(QualifikationFehler):  # Korrekturgrund fehlt
            services.freigeben(services.entwurf_speichern(k, self.pv), self.pv)
        k.refresh_from_db()
        k.gueltig_bis = heute + timedelta(days=300)
        k.quelle_text = "Tippfehler im Ablaufdatum"
        services.freigeben(services.entwurf_speichern(k, self.pv), self.pv)
        self.assertEqual(self._status(self.ma, self.uw)["code"], services.GUELTIG)
        alt.refresh_from_db()
        self.assertEqual(alt.gueltig_bis, heute - timedelta(days=1))  # historischer Nachweis unverändert
        with self.assertRaises(QualifikationFehler):
            services.folge_entwurf(alt, Nachweis.Art.WIDERRUF, self.pv)  # bereits korrigiert

    def test_widerruf_kuerzt_gueltigkeit(self):
        heute = timezone.localdate()
        alt = self._nachweis(q=self.stapler, bis=None, ab=heute - timedelta(days=100))
        w = services.folge_entwurf(alt, Nachweis.Art.WIDERRUF, self.pv)
        w.quelle_text = "Fahrerlaubnis entzogen"
        services.freigeben(services.entwurf_speichern(w, self.pv), self.pv)
        self.assertEqual(self._status(self.ma, self.stapler)["code"], services.ABGELAUFEN)
        # bis zum Vortag des Widerrufs einsetzbar (wegen des Vorlaufs als „läuft ab“)
        self.assertTrue(services.ist_einsetzbar(self._status(self.ma, self.stapler, heute - timedelta(days=1))))

    def test_freigegeben_unveraenderlich_service(self):
        n = self._nachweis()
        n.bemerkung = "nachträglich"
        with self.assertRaises(QualifikationFehler):
            services.entwurf_speichern(n, self.pv)
        with self.assertRaises(QualifikationFehler):
            services.entwurf_loeschen(n, self.pv)

    def test_entwurf_loeschen_und_pruefungen(self):
        n = self._nachweis(freigeben=False)
        services.entwurf_loeschen(n, self.pv)
        self.assertFalse(Nachweis.objects.filter(pk=n.pk).exists())
        with self.assertRaises(QualifikationFehler):
            self._nachweis(ab=timezone.localdate() + timedelta(days=3), freigeben=False)  # Erwerb in der Zukunft


class TriggerTests(Basis):
    def _sql(self, sql, params):
        with self.assertRaises(DatabaseError), transaction.atomic(), connection.cursor() as c:
            c.execute(sql, params)

    def test_nachweis_trigger(self):
        n = self._nachweis()
        self._sql("UPDATE qualifikationen_nachweis SET gueltig_bis = NULL WHERE id = %s", [n.pk])
        self._sql("DELETE FROM qualifikationen_nachweis WHERE id = %s", [n.pk])
        # Freigabe mit falscher Prüfsumme wird von der Datenbank abgewiesen
        e = self._nachweis(ma=self.ma2, freigeben=False)
        self._sql("UPDATE qualifikationen_nachweis SET status = 'FREIGEGEBEN', nummer = 'QN-X', pruefsumme = %s "
                  "WHERE id = %s", ["0" * 64, e.pk])
        # Prüfsumme im Service entspricht der Trigger-Berechnung
        self.assertEqual(services.pruefsumme_nachweis(n), n.pruefsumme)

    def test_schulung_teilnahme_protokoll_trigger(self):
        s = services.schulung_speichern(Schulung(qualifikation=self.uw, titel="UW", termin=timezone.localdate()),
                                        [self.ma], self.pv)
        services.schulung_abschliessen(s, {s.teilnahmen.get().pk: Teilnahme.Ergebnis.ERFOLGREICH}, self.pv)
        self._sql("UPDATE qualifikationen_schulung SET titel = 'x' WHERE id = %s", [s.pk])
        self._sql("DELETE FROM qualifikationen_teilnahme WHERE schulung_id = %s", [s.pk])
        self._sql("INSERT INTO qualifikationen_teilnahme (schulung_id, mitarbeiter_id, ergebnis, bemerkung) "
                  "VALUES (%s, %s, 'ANGEMELDET', '')", [s.pk, self.ma2.pk])
        p = Qualifikationsprotokoll.objects.first()
        self._sql("UPDATE qualifikationen_qualifikationsprotokoll SET grund = 'x' WHERE id = %s", [p.pk])
        self._sql("DELETE FROM qualifikationen_qualifikationsprotokoll WHERE id = %s", [p.pk])
        with self.assertRaises(QualifikationFehler):
            p.delete()

    def test_erp_pruefen_kennt_trigger_und_kette(self):
        from apps.core.management.commands.erp_pruefen import PFLICHT_TRIGGER

        for name in ("qualifikationen_nachweis_gobd", "qualifikationen_schulung_gobd",
                     "qualifikationen_teilnahme_gobd", "qualifikationen_protokoll_unveraenderlich"):
            self.assertIn(name, PFLICHT_TRIGGER)
        self._nachweis()
        anzahl, fehler = services.integritaet_pruefen()
        self.assertGreaterEqual(anzahl, 3)
        self.assertEqual(fehler, [])
        out = StringIO()
        call_command("erp_pruefen", "--ohne-pdf", stdout=out)
        self.assertIn("Prüfsummen/Hash-Kette Qualifikationen", out.getvalue())

    def test_kette_erkennt_manipulation(self):
        self._nachweis()
        p = Qualifikationsprotokoll.objects.order_by("pk").first()
        with connection.cursor() as c:
            c.execute("SET CONSTRAINTS ALL IMMEDIATE")  # offene FK-Prüfungen vor ALTER TABLE abschließen
            c.execute("ALTER TABLE qualifikationen_qualifikationsprotokoll DISABLE TRIGGER "
                      "qualifikationen_protokoll_unveraenderlich")
            c.execute("UPDATE qualifikationen_qualifikationsprotokoll SET grund = 'manipuliert' WHERE id = %s",
                      [p.pk])
            c.execute("ALTER TABLE qualifikationen_qualifikationsprotokoll ENABLE TRIGGER "
                      "qualifikationen_protokoll_unveraenderlich")
        _, fehler = services.kette_pruefen()
        self.assertTrue(any("Prüfsumme abweichend" in f for f in fehler))


class SchulungTests(Basis):
    def test_planen_abschliessen_erzeugt_nachweise(self):
        heute = timezone.localdate()
        s = services.schulung_speichern(Schulung(qualifikation=self.uw, titel="Jahresunterweisung", termin=heute),
                                        [self.ma, self.ma2], self.pv)
        self.assertTrue(s.nummer.startswith("SCH-"))
        self.assertEqual(services.geplante_teilnahmen([self.ma.pk])[(self.ma.pk, self.uw.pk)], heute)
        t1, t2 = s.teilnahmen.order_by("mitarbeiter__personalnummer")
        with self.assertRaises(QualifikationFehler):  # Ergebnis fehlt
            services.schulung_abschliessen(s, {t1.pk: Teilnahme.Ergebnis.ERFOLGREICH}, self.pv)
        anzahl = services.schulung_abschliessen(
            s, {t1.pk: Teilnahme.Ergebnis.ERFOLGREICH, t2.pk: Teilnahme.Ergebnis.NICHT_ERSCHIENEN}, self.pv)
        self.assertEqual(anzahl, 1)
        t1.refresh_from_db()
        n = t1.nachweis
        self.assertEqual((n.quelle, n.schulung_id, n.gueltig_ab), (Nachweis.Quelle.SCHULUNG, s.pk, heute))
        self.assertEqual(n.gueltig_bis, services.gueltig_bis_vorschlag(self.uw, heute))
        self.assertEqual(self._status(self.ma, self.uw)["code"], services.GUELTIG)
        self.assertEqual(self._status(self.ma2, self.uw)["code"], services.FEHLT)
        s.refresh_from_db()
        with self.assertRaises(QualifikationFehler):
            services.schulung_speichern(s, [self.ma], self.pv)
        with self.assertRaises(QualifikationFehler):
            services.schulung_absagen(s, "zu spät", self.pv)

    def test_kein_abschluss_vor_termin_absage_mit_grund(self):
        s = services.schulung_speichern(Schulung(qualifikation=self.uw, titel="UW",
                                                 termin=timezone.localdate() + timedelta(days=7)), [self.ma], self.pv)
        with self.assertRaises(QualifikationFehler):
            services.schulung_abschliessen(s, {s.teilnahmen.get().pk: Teilnahme.Ergebnis.ERFOLGREICH}, self.pv)
        services.schulung_speichern(s, [self.ma2], self.pv)  # Teilnehmer bis zum Abschluss änderbar
        self.assertEqual(list(s.teilnahmen.values_list("mitarbeiter_id", flat=True)), [self.ma2.pk])
        with self.assertRaises(QualifikationFehler):
            services.schulung_absagen(s, " ", self.pv)
        services.schulung_absagen(s, "Referent erkrankt", self.pv)
        s.refresh_from_db()
        self.assertEqual(s.status, Schulung.Status.ABGESAGT)
        aktionen = list(Qualifikationsprotokoll.objects.order_by("pk").values_list("aktion", flat=True))
        self.assertEqual(aktionen, ["SCHULUNG_ANGELEGT", "SCHULUNG_GEAENDERT", "SCHULUNG_ABGESAGT"])


class AbdeckungTests(Basis):
    def test_ampel_und_widget_ohne_namen(self):
        heute = timezone.localdate()
        self._nachweis(q=self.stapler, bis=None)
        self._nachweis(ab=heute - timedelta(days=360), bis=heute + timedelta(days=5))
        self._nachweis(ma=self.ma2)
        zeilen = {z["anforderung"].qualifikation.code: z for z in services.abdeckung([self.ap.pk])}
        self.assertEqual(zeilen["UW-STAPLER"]["ampel"], "knapp")      # 2 von 2, einer läuft bald ab
        self.assertEqual(zeilen["STAPLER"]["ampel"], "ok")
        self.assertEqual(services.abdeckung([self.ap.pk], heute + timedelta(days=10))[1]["ampel"], "unterdeckt")

        from apps.hallenmonitor import widgets as W

        w = W.alle()["qualifikationsabdeckung"]
        self.assertEqual(w.module, ())
        k = W.MonitorKontext(monitor=None, linie=None, arbeitsplatz_ids=[self.ap.pk], horizont_tage=7)
        daten = w.daten(k, w.standard_einstellungen())
        self.assertEqual(len(daten["zeilen"]), 1)
        html = render_to_string(w.template, {**daten, "k": k})
        self.assertIn("STAP-1", html)
        self.assertIn("knapp", html)
        for name in ("Muster", "Ohnename", "Q100", "Q200"):
            self.assertNotIn(name, html)

    def test_terminal_hinweis_fuer_buchende_person(self):
        from apps.produktion import services as prod

        self.assertEqual(len(services.hinweise_fuer(self.ma, self.ap.pk)), 2)  # beide Pflichten fehlen
        self._nachweis(q=self.stapler, bis=None)
        self._nachweis()
        self.assertEqual(services.hinweise_fuer(self.ma, self.ap.pk), [])
        st = SimpleNamespace(arbeitsgang=SimpleNamespace(arbeitsplatz_id=self.ap.pk))
        with mock.patch.object(prod, "offene_stempelung", return_value=st):
            self.assertEqual(prod.qualifikations_hinweise(self.ma), [])
            self.assertEqual(len(prod.qualifikations_hinweise(self.ma2)), 2)
        with mock.patch.object(prod, "offene_stempelung", side_effect=RuntimeError("kaputt")):
            self.assertEqual(prod.qualifikations_hinweise(self.ma2), [])  # Hinweis stört die Buchung nie
        with mock.patch.object(prod, "offene_stempelung", return_value=None):
            self.assertEqual(prod.qualifikations_hinweise(self.ma2), [])

    def test_terminal_zeigt_hinweis(self):
        from apps.produktion import services as prod

        term = User.objects.create_user("term", password="x")
        modulrechte_setzen(term, {"bde": ["lesen", "anlegen"]})
        self.client.force_login(term)
        st = SimpleNamespace(arbeitsgang=SimpleNamespace(arbeitsplatz_id=self.ap.pk))
        with mock.patch.object(prod, "terminal_buchen", return_value=(self.ma2, "gestartet")), \
                mock.patch.object(prod, "offene_stempelung", return_value=st), \
                mock.patch.object(prod, "arbzg_hinweise", return_value=[]):
            r = self.client.post(reverse("produktion:terminal"), {"kennung": "Q200", "code": "X"})
        self.assertContains(r, "quali-hinweis", count=2)
        self.assertContains(r, "kein gültiger Nachweis")


class OberflaecheTests(Basis):
    def test_rechte(self):
        self.client.force_login(self.fremd)
        for name in ("index", "abdeckung", "fristen", "nachweise", "schulungen", "katalog_liste"):
            self.assertEqual(self.client.get(reverse(f"qualifikationen:{name}")).status_code, 403, name)
        self.client.force_login(self.leser)
        self.assertEqual(self.client.get(reverse("qualifikationen:protokoll")).status_code, 403)
        self.assertEqual(self.client.get(reverse("qualifikationen:nachweis_neu")).status_code, 403)
        self.assertEqual(self.client.get(reverse("qualifikationen:index")).status_code, 200)

    def test_seiten_rendern(self):
        n = self._nachweis()
        e = self._nachweis(ma=self.ma2, freigeben=False)
        s = services.schulung_speichern(Schulung(qualifikation=self.uw, titel="UW", termin=timezone.localdate()),
                                        [self.ma, self.ma2], self.pv)
        self.client.force_login(self.pv)
        urls = [reverse("qualifikationen:index"), reverse("qualifikationen:index") + f"?arbeitsplatz={self.ap.pk}",
                reverse("qualifikationen:abdeckung"), reverse("qualifikationen:fristen") + "?tage=400",
                reverse("qualifikationen:mitarbeiter", args=[self.ma.pk]), reverse("qualifikationen:nachweise"),
                reverse("qualifikationen:nachweis_neu") + f"?mitarbeiter={self.ma.pk}&qualifikation={self.uw.pk}",
                reverse("qualifikationen:nachweis", args=[n.pk]), reverse("qualifikationen:nachweis", args=[e.pk]),
                reverse("qualifikationen:nachweis_bearbeiten", args=[e.pk]), reverse("qualifikationen:schulungen"),
                reverse("qualifikationen:schulung_neu") + f"?qualifikation={self.uw.pk}&mitarbeiter={self.ma.pk},",
                reverse("qualifikationen:schulung", args=[s.pk]),
                reverse("qualifikationen:schulung_bearbeiten", args=[s.pk]),
                reverse("qualifikationen:schulung_liste", args=[s.pk]),
                reverse("qualifikationen:schulung_abschliessen", args=[s.pk]), reverse("qualifikationen:protokoll"),
                reverse("qualifikationen:katalog_liste"), reverse("qualifikationen:anforderungen_liste"),
                reverse("qualifikationen:meine")]
        for url in urls:
            self.assertEqual(self.client.get(url).status_code, 200, url)
        r = self.client.get(reverse("qualifikationen:index"))
        self.assertContains(r, "Muster")
        r = self.client.get(reverse("qualifikationen:schulung_liste", args=[s.pk]))
        self.assertContains(r, "Unterschrift")

    def test_nachweis_anlegen_mit_datei_und_freigabe(self):
        self.client.force_login(self.pv)
        heute = timezone.localdate()
        r = self.client.post(reverse("qualifikationen:nachweis_neu"), {
            "mitarbeiter": self.ma.pk, "qualifikation": self.uw.pk, "quelle": "EXTERN", "quelle_text": "DEKRA 4711",
            "erworben_am": heute.isoformat(), "gueltig_ab": heute.isoformat(), "gueltig_bis": "", "bemerkung": "",
            "datei": SimpleUploadedFile("schein.pdf", b"%PDF-1.4 test", content_type="application/pdf"),
            "freigeben": "1"})
        n = Nachweis.objects.get(mitarbeiter=self.ma)
        self.assertRedirects(r, reverse("qualifikationen:nachweis", args=[n.pk]))
        self.assertEqual(n.status, Nachweis.Status.FREIGEGEBEN)
        self.assertEqual(n.gueltig_bis, services.gueltig_bis_vorschlag(self.uw, heute))  # Standard-Gültigkeit
        self.assertEqual(len(n.sha256), 64)
        r = self.client.get(reverse("qualifikationen:nachweis_datei", args=[n.pk]))
        self.assertEqual(b"".join(r.streaming_content), b"%PDF-1.4 test")
        self.assertTrue(Qualifikationsprotokoll.objects.filter(aktion="NACHWEIS_ABGERUFEN").exists())
        # Bearbeiten freigegebener Nachweise leitet um
        r = self.client.get(reverse("qualifikationen:nachweis_bearbeiten", args=[n.pk]))
        self.assertRedirects(r, reverse("qualifikationen:nachweis", args=[n.pk]))
        # Korrektur über die Oberfläche
        r = self.client.post(reverse("qualifikationen:nachweis_korrektur", args=[n.pk]))
        k = Nachweis.objects.get(korrektur_von=n)
        self.assertRedirects(r, reverse("qualifikationen:nachweis_bearbeiten", args=[k.pk]))

    def test_schulung_ueber_oberflaeche_abschliessen(self):
        self.client.force_login(self.pv)
        heute = timezone.localdate()
        r = self.client.post(reverse("qualifikationen:schulung_neu"), {
            "qualifikation": self.uw.pk, "titel": "Unterweisung Stapler", "termin": heute.isoformat(),
            "dauer_stunden": "1", "ort": "Halle 1", "referent": "Meister", "inhalt": "", "bemerkung": "",
            "teilnehmer": [self.ma.pk, self.ma2.pk]})
        s = Schulung.objects.get()
        self.assertRedirects(r, reverse("qualifikationen:schulung", args=[s.pk]))
        t1, t2 = s.teilnahmen.order_by("mitarbeiter__personalnummer")
        r = self.client.post(reverse("qualifikationen:schulung_abschliessen", args=[s.pk]), {
            f"ergebnis_{t1.pk}": "ERFOLGREICH", f"ergebnis_{t2.pk}": "NICHT_BESTANDEN"})
        self.assertRedirects(r, reverse("qualifikationen:schulung", args=[s.pk]))
        self.assertEqual(Nachweis.objects.filter(schulung=s, status="FREIGEGEBEN").count(), 1)

    def test_meine_nur_eigene_daten(self):
        n = self._nachweis()
        fremd_n = self._nachweis(ma=self.ma2)
        self.client.force_login(self.mau)  # ohne Modulrecht
        r = self.client.get(reverse("qualifikationen:meine"))
        self.assertContains(r, self.uw.bezeichnung)
        self.assertContains(r, n.nummer)
        self.assertNotContains(r, fremd_n.nummer)
        self.assertEqual(self.client.get(reverse("qualifikationen:meine_datei", args=[fremd_n.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse("qualifikationen:index")).status_code, 403)
        self.client.force_login(self.fremd)  # ohne Mitarbeiterzuordnung
        self.assertEqual(self.client.get(reverse("qualifikationen:meine")).status_code, 200)


class ProfilTests(TestCase):
    def test_standardprofile(self):
        module = ["qualifikationen", "produktion", "stammdaten"]
        self.assertEqual(standardrechte("Personalverwaltung", module)["qualifikationen"], ALLE)
        self.assertEqual(standardrechte("Fertigungsleitung", module)["qualifikationen"],
                         ["lesen", "anlegen", "aendern", "freigeben"])
        self.assertNotIn("qualifikationen", standardrechte("Nur Lesen", module))
        self.assertNotIn("qualifikationen", standardrechte("Produktion", module))
        self.assertNotIn("qualifikationen", standardrechte("Hallenmonitor", module))
