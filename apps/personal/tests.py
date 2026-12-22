"""Tests Personalstammdaten und Vertragsverläufe (P6 C1): Stichtagsstand und Wissensstand, Freigabe mit Nummernkreis,
Unveränderlichkeit (ORM und Datenbank-Trigger), Korrektur als neuer Stand, Mindestlohnprüfung, Abgleich mit dem
Mitarbeiterstamm, Personalunterlagen mit Aufbewahrungsfrist, Hash-Kette und ``erp_pruefen``, gesonderte Rechte,
Mitarbeiterbereich, Profile, Datenschutz (KI) und Oberfläche."""
import shutil
import tempfile
from datetime import date, timedelta
from decimal import Decimal
from io import StringIO
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db import connection, transaction
from django.db.utils import DatabaseError
from django.test import TestCase, override_settings
from django.utils import timezone

from apps.core.models import Modul
from apps.core.permissions import hat_recht
from apps.core.profile import PROFILE, standardrechte
from apps.core.rechte import modulrechte_setzen
from apps.kalkulation.models import Kostenstelle
from apps.stammdaten.models import Mitarbeiter

from . import services
from .models import (Arbeitszeitmodell, Lohngruppe, Personalakte, PersonalFehler, Personalprotokoll,
                     Personalunterlage, Team, Vertragsstand)

User = get_user_model()
ALLE = ["lesen", "anlegen", "aendern", "freigeben", "loeschen"]
MEDIA = tempfile.mkdtemp(prefix="personal_test_")  # beachtet TMPDIR


@override_settings(MEDIA_ROOT=MEDIA, ERP_MINDESTLOHN=Decimal("13.90"))
class Basis(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("erp_grunddaten", verbosity=0, stdout=StringIO())
        cls.admin = User.objects.create_superuser("chef", password="x")
        cls.hr = User.objects.create_user("hr", password="x")
        modulrechte_setzen(cls.hr, {"personal": ALLE, "personal_entgelt": ALLE, "personal_unterlagen": ALLE})
        cls.sb = User.objects.create_user("sb", password="x")  # Personal ohne Entgelt und Unterlagen
        modulrechte_setzen(cls.sb, {"personal": ["lesen", "anlegen", "aendern", "freigeben"]})
        cls.fremd = User.objects.create_user("fremd", password="x")
        modulrechte_setzen(cls.fremd, {"stammdaten": ["lesen"]})
        cls.mau = User.objects.create_user("mau", password="x")
        cls.ma = Mitarbeiter.objects.create(personalnummer="T100", vorname="Maria", nachname="Muster",
                                            stundenlohn=Decimal("14.00"), benutzer=cls.mau)
        cls.ma2 = Mitarbeiter.objects.create(personalnummer="T200", vorname="Otto", nachname="Ohne")
        cls.vz = Arbeitszeitmodell.objects.get(code="VZ40")
        cls.team = Team.objects.create(code="MON", bezeichnung="Montage")
        cls.lg = Lohngruppe.objects.create(code="LG3", bezeichnung="Facharbeiter")
        cls.ks = Kostenstelle.objects.create(nummer="4711", bezeichnung="Montage", bereich=Kostenstelle._meta
                                             .get_field("bereich").choices[0][0])

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA, ignore_errors=True)

    def setUp(self):
        cache.clear()
        self.akte = services.akte_anlegen(self.ma, {"ort": "Musterstadt"}, self.hr)

    def _stand(self, ab, *, freigeben=True, benutzer=None, **kw):
        daten = {"gueltig_ab": ab, "eintritt": date(2025, 1, 1), "wochenstunden": Decimal("40"),
                 "arbeitszeitmodell": self.vz, "team": self.team, "kostenstelle": self.ks, "lohngruppe": self.lg,
                 "entgeltart": Vertragsstand.Entgeltart.STUNDENLOHN, "stundenlohn": Decimal("15.00"),
                 "art": Vertragsstand.Art.AENDERUNG, "quelle": Vertragsstand.Quelle.ARBEITSVERTRAG}
        daten.update(kw)
        s = services.entwurf_speichern(Vertragsstand(akte=self.akte, **daten), benutzer or self.hr)
        return services.freigeben(s, benutzer or self.hr) if freigeben else s


class StichtagTests(Basis):
    def test_verlauf_gueltig_bis_und_stichtag(self):
        s1 = self._stand(date(2025, 1, 1), art=Vertragsstand.Art.EINTRITT)
        s2 = self._stand(date(2026, 1, 1), stundenlohn=Decimal("16.00"), quelle=Vertragsstand.Quelle.TARIF)
        v = services.verlauf(self.akte)
        self.assertEqual([s.pk for s in v], [s1.pk, s2.pk])
        self.assertEqual(v[0].gueltig_bis, date(2025, 12, 31))
        self.assertIsNone(v[1].gueltig_bis)
        self.assertIsNone(services.stand_am(self.akte, date(2024, 12, 31)))
        self.assertEqual(services.stand_am(self.akte, date(2025, 6, 30)).stundenlohn, Decimal("15.00"))
        self.assertEqual(services.stand_am(self.akte, date(2026, 1, 1)).stundenlohn, Decimal("16.00"))

    def test_entwurf_wirkt_nicht(self):
        self._stand(date(2025, 1, 1))
        self._stand(date(2026, 1, 1), stundenlohn=Decimal("20.00"), freigeben=False)
        self.assertEqual(services.stand_am(self.akte, date(2026, 6, 1)).stundenlohn, Decimal("15.00"))

    def test_korrektur_und_wissensstand(self):
        s1 = self._stand(date(2025, 1, 1))
        vorher = timezone.now()
        k = services.korrektur_entwurf(s1, self.hr)
        self.assertEqual(k.art, Vertragsstand.Art.KORREKTUR)
        k.stundenlohn = Decimal("15.50")
        k.quelle_text = "Tippfehler im Vertragsstand"
        services.entwurf_speichern(k, self.hr)
        k = services.freigeben(k, self.hr)
        self.assertTrue(k.nummer.startswith("PV-"))
        # aktueller Wissensstand: Korrektur gilt; der Ursprungsstand bleibt unverändert erhalten
        self.assertEqual(services.stand_am(self.akte, date(2025, 3, 1)).pk, k.pk)
        s1.refresh_from_db()
        self.assertEqual(s1.stundenlohn, Decimal("15.00"))
        # Wissensstand vor der Korrektur: ursprünglicher Stand
        self.assertEqual(services.stand_am(self.akte, date(2025, 3, 1), bekannt_am=vorher).pk, s1.pk)
        with self.assertRaises(PersonalFehler):
            services.korrektur_entwurf(s1, self.hr)  # bereits korrigiert

    def test_gleiches_gueltig_ab_nur_als_korrektur(self):
        self._stand(date(2025, 1, 1))
        with self.assertRaises(PersonalFehler):
            self._stand(date(2025, 1, 1), stundenlohn=Decimal("17.00"))

    def test_plausibilitaet(self):
        with self.assertRaises(PersonalFehler):
            self._stand(date(2024, 6, 1), freigeben=False)  # vor Eintritt
        with self.assertRaises(PersonalFehler):
            self._stand(date(2025, 2, 1), art=Vertragsstand.Art.AUSTRITT, freigeben=False)  # ohne Austrittsdatum

    def test_beschaeftigt_am_und_monatsgehalt(self):
        s = self._stand(date(2025, 1, 1), entgeltart=Vertragsstand.Entgeltart.MONATSGEHALT,
                        monatsgehalt=Decimal("3466.67"), austritt=date(2026, 6, 30))
        self.assertIsNone(s.stundenlohn)  # Stundenlohn wird bei Monatsgehalt geleert
        self.assertEqual(s.effektiver_stundenlohn, Decimal("20.00"))  # 3466,67 / (40 × 13/3)
        self.assertTrue(services.beschaeftigt_am(s, date(2026, 6, 30)))
        self.assertFalse(services.beschaeftigt_am(s, date(2026, 7, 1)))


class FreigabeUndTriggerTests(Basis):
    def test_freigabe_nummer_pruefsumme_protokoll(self):
        s = self._stand(date(2025, 1, 1))
        self.assertTrue(s.nummer.startswith("PV-"))
        self.assertEqual(s.pruefsumme, services.pruefsumme_stand(s))
        self.assertEqual(s.freigegeben_von, self.hr)
        aktionen = list(Personalprotokoll.objects.filter(akte=self.akte).values_list("aktion", flat=True))
        self.assertIn(Personalprotokoll.Aktion.FREIGEGEBEN, aktionen)
        self.assertIn(Personalprotokoll.Aktion.AKTE_ANGELEGT, aktionen)

    def test_freigegebener_stand_unveraenderlich_datenbank(self):
        s = self._stand(date(2025, 1, 1))
        for sql in ("UPDATE personal_vertragsstand SET stundenlohn = 99 WHERE id = %s",
                    "DELETE FROM personal_vertragsstand WHERE id = %s"):
            with self.subTest(sql=sql), self.assertRaises(DatabaseError), transaction.atomic():
                with connection.cursor() as cur:
                    cur.execute(sql, [s.pk])
        with self.assertRaises(PersonalFehler):
            services.entwurf_speichern(s, self.hr)

    def test_trigger_verlangt_passende_pruefsumme(self):
        s = self._stand(date(2025, 1, 1), freigeben=False)
        with self.assertRaises(DatabaseError), transaction.atomic():
            Vertragsstand.objects.filter(pk=s.pk).update(status="FREIGEGEBEN", nummer="PV-FALSCH",
                                                         pruefsumme="0" * 64)

    def test_entwurf_loeschbar_freigegeben_nicht(self):
        e = self._stand(date(2025, 1, 1), freigeben=False)
        services.entwurf_loeschen(e, self.hr)
        self.assertFalse(Vertragsstand.objects.filter(pk=e.pk).exists())
        s = self._stand(date(2025, 1, 1))
        with self.assertRaises(PersonalFehler):
            services.entwurf_loeschen(s, self.hr)

    def test_protokoll_unveraenderlich_und_kette(self):
        self._stand(date(2025, 1, 1))
        p = Personalprotokoll.objects.order_by("pk").first()
        with self.assertRaises(PersonalFehler):
            p.save()
        with self.assertRaises(PersonalFehler):
            p.delete()
        for sql in ("UPDATE personal_personalprotokoll SET grund = 'x' WHERE id = %s",
                    "DELETE FROM personal_personalprotokoll WHERE id = %s"):
            with self.subTest(sql=sql), self.assertRaises(DatabaseError), transaction.atomic():
                with connection.cursor() as cur:
                    cur.execute(sql, [p.pk])
        anzahl, fehler = services.kette_pruefen()
        self.assertGreaterEqual(anzahl, 3)
        self.assertEqual(fehler, [])

    def test_erp_pruefen_personal(self):
        from apps.core.management.commands.erp_pruefen import PFLICHT_TRIGGER

        self._stand(date(2025, 1, 1))
        for t in ("personal_vertragsstand_gobd", "personal_protokoll_unveraenderlich", "personal_unterlage_gobd"):
            self.assertIn(t, PFLICHT_TRIGGER)
        self.assertEqual(len(PFLICHT_TRIGGER), 112)
        ausgabe = StringIO()
        call_command("erp_pruefen", "--ohne-pdf", stdout=ausgabe, stderr=StringIO())
        self.assertIn("Prüfsummen/Hash-Kette Personal:", ausgabe.getvalue())
        self.assertIn("Integritätsprüfung bestanden", ausgabe.getvalue())

    def test_akte_aendern_protokolliert_vorher_nachher(self):
        services.akte_aendern(self.akte, {"ort": "Neustadt"}, self.hr, grund="Umzug")
        p = Personalprotokoll.objects.filter(aktion=Personalprotokoll.Aktion.AKTE_GEAENDERT).get()
        self.assertEqual(p.vorher, {"ort": "Musterstadt"})
        self.assertEqual(p.nachher, {"ort": "Neustadt"})
        self.assertEqual(p.grund, "Umzug")

    def test_kein_audit_log_fuer_personaldaten(self):
        from apps.core.models import AuditLog

        self._stand(date(2025, 1, 1))
        self.assertTrue(Personalprotokoll.objects.exists())
        self.assertFalse(AuditLog.objects.filter(app_label="personal")
                         .exclude(modell__in=["Team", "Arbeitszeitmodell", "Lohngruppe"]).exists())


class MindestlohnTests(Basis):
    def test_unter_mindestlohn_nur_mit_begruendung(self):
        s = self._stand(date(2025, 1, 1), stundenlohn=Decimal("13.50"), freigeben=False)
        self.assertTrue(s.unter_mindestlohn)
        self.assertIn("13.90", services.mindestlohn_hinweis(s))
        with self.assertRaises(PersonalFehler):
            services.freigeben(s, self.hr)
        s.mindestlohn_begruendung = "Langzeitarbeitsloser, erste sechs Monate (§ 22 Abs. 4 MiLoG)"
        services.entwurf_speichern(s, self.hr)
        s = services.freigeben(s, self.hr)
        self.assertEqual([x.pk for x in services.mindestlohn_unterschreitungen(date(2025, 6, 1))], [s.pk])

    @override_settings(ERP_MINDESTLOHN=Decimal("12.82"))
    def test_einstellung_wird_beachtet(self):
        s = self._stand(date(2025, 1, 1), stundenlohn=Decimal("13.50"))
        self.assertFalse(s.unter_mindestlohn)

    def test_monatsgehalt_umrechnung(self):
        s = self._stand(date(2025, 1, 1), entgeltart=Vertragsstand.Entgeltart.MONATSGEHALT,
                        monatsgehalt=Decimal("2000.00"), freigeben=False)
        self.assertEqual(s.effektiver_stundenlohn, Decimal("11.54"))
        self.assertTrue(s.unter_mindestlohn)


class AbgleichTests(Basis):
    def test_freigabe_uebertraegt_in_mitarbeiterstamm(self):
        heute = timezone.localdate()
        self._stand(date(2025, 1, 1), stundenlohn=Decimal("16.25"))
        self.ma.refresh_from_db()
        self.assertEqual(self.ma.stundenlohn, Decimal("16.25"))
        self.assertEqual(self.ma.lohngruppe, "LG3")
        self.assertTrue(self.ma.aktiv)
        # Austritt in der Vergangenheit → Mitarbeiter inaktiv
        self._stand(heute - timedelta(days=10), art=Vertragsstand.Art.AUSTRITT, austritt=heute - timedelta(days=1),
                    quelle=Vertragsstand.Quelle.KUENDIGUNG, stundenlohn=Decimal("16.25"))
        self.ma.refresh_from_db()
        self.assertFalse(self.ma.aktiv)
        self.assertTrue(Personalprotokoll.objects.filter(aktion=Personalprotokoll.Aktion.ABGLEICH).exists())

    def test_monatsgehalt_laesst_stundenlohn(self):
        self._stand(date(2025, 1, 1), entgeltart=Vertragsstand.Entgeltart.MONATSGEHALT,
                    monatsgehalt=Decimal("4000.00"))
        self.ma.refresh_from_db()
        self.assertEqual(self.ma.stundenlohn, Decimal("14.00"))

    def test_ohne_entgeltrecht_bleibt_entgelt_vom_vorgaenger(self):
        self._stand(date(2025, 1, 1), stundenlohn=Decimal("15.00"))
        s = Vertragsstand(akte=self.akte, gueltig_ab=date(2026, 1, 1), eintritt=date(2025, 1, 1),
                          wochenstunden=Decimal("30"), stundenlohn=Decimal("99.00"))
        services.entwurf_speichern(s, self.sb, darf_entgelt_aendern=False)
        self.assertEqual(s.stundenlohn, Decimal("15.00"))
        self.assertEqual(s.lohngruppe, self.lg)


class UnterlagenTests(Basis):
    def _datei(self, inhalt=b"%PDF-1.4 Vertrag"):
        return SimpleUploadedFile("vertrag.pdf", inhalt, content_type="application/pdf")

    def test_hochladen_nummer_sha_und_unveraenderlich(self):
        u = services.unterlage_hochladen(self.akte, self._datei(), kategorie="VERTRAG", titel="Arbeitsvertrag",
                                         benutzer=self.hr)
        self.assertTrue(u.nummer.startswith("PU-"))
        self.assertEqual(len(u.sha256), 64)
        with self.assertRaises(DatabaseError), transaction.atomic():
            Personalunterlage.objects.filter(pk=u.pk).update(titel="anders")
        with self.assertRaises(PersonalFehler):
            services.unterlage_loeschen(u, self.hr)  # unbefristet aufzubewahren
        with self.assertRaises(DatabaseError), transaction.atomic():
            Personalunterlage.objects.filter(pk=u.pk).delete()
        with self.assertRaises(PersonalFehler):
            services.unterlage_aendern(u, {"aufbewahren_bis": timezone.localdate() - timedelta(days=1)}, self.hr)

    def test_loeschen_nach_ablauf_der_aufbewahrung(self):
        u = services.unterlage_hochladen(self.akte, self._datei(), kategorie="SONSTIGES", titel="Alt",
                                         benutzer=self.hr, aufbewahren_bis=timezone.localdate())
        with self.assertRaises(PersonalFehler):
            services.unterlage_loeschen(u, self.hr)
        # Datenbank verweigert das Löschen auch dann, wenn die Anwendung (Stichtag morgen) es zuließe
        morgen = timezone.localdate() + timedelta(days=1)
        with mock.patch("apps.personal.services.timezone.localdate", return_value=morgen):
            with self.assertRaises(DatabaseError), transaction.atomic():
                services.unterlage_loeschen(u, self.hr)
        # abgelaufene Frist (Altbestand, direkt angelegt) → löschbar, Löschung protokolliert
        alt = Personalunterlage.objects.create(akte=self.akte, nummer="PU-ALT-1", kategorie="SONSTIGES", titel="Alt",
                                               datei="2020/alt.pdf", dateiname="alt.pdf", sha256="a" * 64,
                                               aufbewahren_bis=timezone.localdate() - timedelta(days=1))
        services.unterlage_loeschen(alt, self.hr)
        self.assertFalse(Personalunterlage.objects.filter(pk=alt.pk).exists())
        self.assertTrue(Personalprotokoll.objects.filter(aktion=Personalprotokoll.Aktion.UNTERLAGE_GELOESCHT,
                                                         objekt="PU-ALT-1").exists())

    def test_fristen(self):
        heute = timezone.localdate()
        self._stand(date(2025, 1, 1), befristet_bis=heute + timedelta(days=20))
        services.unterlage_hochladen(self.akte, self._datei(), kategorie="AUFENTHALT", titel="Arbeitserlaubnis",
                                     benutzer=self.hr, frist=heute + timedelta(days=5))
        arten = [e["art"] for e in services.fristen()]
        self.assertIn("Befristung endet", arten)
        self.assertTrue(any(a.startswith("Unterlage") for a in arten))
        self.assertEqual([e["art"] for e in services.fristen(mit_unterlagen=False)], ["Befristung endet"])


class RechteUndOberflaecheTests(Basis):
    def test_ohne_recht_kein_zugriff(self):
        self.client.force_login(self.fremd)
        for url in ("/personal/", f"/personal/akten/{self.akte.pk}/", "/personal/unterlagen/", "/personal/fristen/",
                    "/personal/protokoll/", "/personal/lohngruppen/"):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 403)

    def test_entgelt_nur_mit_recht_sichtbar(self):
        self._stand(date(2025, 1, 1), stundenlohn=Decimal("17.35"))
        self.client.force_login(self.hr)
        r = self.client.get(f"/personal/akten/{self.akte.pk}/")
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "17,35")
        self.client.force_login(self.sb)
        r = self.client.get(f"/personal/akten/{self.akte.pk}/")
        self.assertEqual(r.status_code, 200)
        self.assertNotContains(r, "17,35")
        self.assertNotContains(r, "17.35")
        r = self.client.get("/personal/protokoll/")
        self.assertEqual(r.status_code, 200)
        self.assertNotContains(r, "17.35")
        self.assertEqual(self.client.get("/personal/unterlagen/").status_code, 403)
        self.assertEqual(self.client.get("/personal/lohngruppen/").status_code, 403)

    def test_stichtag_in_der_oberflaeche(self):
        self._stand(date(2025, 1, 1), taetigkeit="Monteur")
        self._stand(date(2026, 1, 1), taetigkeit="Vorarbeiter")
        self.client.force_login(self.hr)
        r = self.client.get(f"/personal/akten/{self.akte.pk}/?datum=2025-06-01")
        self.assertEqual(r.context["stand"].taetigkeit, "Monteur")
        r = self.client.get(f"/personal/akten/{self.akte.pk}/?datum=2026-06-01")
        self.assertEqual(r.context["stand"].taetigkeit, "Vorarbeiter")

    def test_stand_anlegen_und_freigeben_ueber_formular(self):
        self.client.force_login(self.hr)
        r = self.client.get(f"/personal/akten/{self.akte.pk}/stand/neu/")
        self.assertEqual(r.status_code, 200)
        daten = {"gueltig_ab": "2025-01-01", "art": "EINTRITT", "quelle": "ARBEITSVERTRAG", "quelle_text": "AV",
                 "beschaeftigungsart": "VOLLZEIT", "eintritt": "2025-01-01", "wochenstunden": "40",
                 "arbeitszeitmodell": self.vz.pk, "team": self.team.pk, "kostenstelle": self.ks.pk,
                 "taetigkeit": "Monteur", "lohngruppe": self.lg.pk, "entgeltart": "STUNDENLOHN",
                 "stundenlohn": "15,00", "freigeben": "1"}
        r = self.client.post(f"/personal/akten/{self.akte.pk}/stand/neu/", daten)
        self.assertEqual(r.status_code, 302, getattr(r, "context", None) and r.context["form"].errors)
        s = self.akte.vertragsstaende.get()
        self.assertEqual(s.status, Vertragsstand.Status.FREIGEGEBEN)
        self.assertEqual(self.client.get(f"/personal/staende/{s.pk}/").status_code, 200)
        self.assertEqual(self.client.get(f"/personal/staende/{s.pk}/bearbeiten/").status_code, 404)

    def test_seiten_rendern(self):
        self._stand(date(2025, 1, 1))
        services.unterlage_hochladen(self.akte, SimpleUploadedFile("a.pdf", b"x"), kategorie="VERTRAG", titel="AV",
                                     benutzer=self.hr, frist=timezone.localdate())
        self.client.force_login(self.admin)
        for url in ("/personal/", "/personal/?datum=2025-03-01", f"/personal/akten/{self.akte.pk}/",
                    f"/personal/akten/{self.akte.pk}/bearbeiten/", "/personal/akten/neu/", "/personal/unterlagen/",
                    "/personal/fristen/", "/personal/protokoll/", f"/personal/protokoll/?akte={self.akte.pk}",
                    "/personal/teams/", "/personal/arbeitszeitmodelle/", "/personal/lohngruppen/", "/personal/meine/",
                    f"/personal/akten/{self.akte.pk}/unterlage/neu/", "/"):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)

    def test_download_protokolliert(self):
        u = services.unterlage_hochladen(self.akte, SimpleUploadedFile("a.pdf", b"inhalt"), kategorie="VERTRAG",
                                         titel="AV", benutzer=self.hr)
        self.client.force_login(self.hr)
        r = self.client.get(f"/personal/unterlagen/{u.pk}/datei/")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(b"".join(r.streaming_content), b"inhalt")
        self.assertTrue(Personalprotokoll.objects.filter(aktion=Personalprotokoll.Aktion.UNTERLAGE_ABGERUFEN,
                                                         benutzer=self.hr).exists())
        self.client.force_login(self.sb)
        self.assertEqual(self.client.get(f"/personal/unterlagen/{u.pk}/datei/").status_code, 403)

    def test_meine_daten_nur_eigene(self):
        self._stand(date(2025, 1, 1), taetigkeit="Monteurin")
        frei = services.unterlage_hochladen(self.akte, SimpleUploadedFile("a.pdf", b"a"), kategorie="VERTRAG",
                                            titel="Mein Vertrag", benutzer=self.hr, fuer_mitarbeiter=True)
        intern = services.unterlage_hochladen(self.akte, SimpleUploadedFile("b.pdf", b"b"), kategorie="ABMAHNUNG",
                                              titel="Intern", benutzer=self.hr)
        self.client.force_login(self.mau)
        r = self.client.get("/personal/meine/")
        self.assertContains(r, "Monteurin")
        self.assertContains(r, "Mein Vertrag")
        self.assertNotContains(r, "Intern")
        self.assertEqual(self.client.get(f"/personal/meine/unterlagen/{frei.pk}/").status_code, 200)
        self.assertEqual(self.client.get(f"/personal/meine/unterlagen/{intern.pk}/").status_code, 404)
        self.assertEqual(self.client.get("/personal/").status_code, 403)
        self.client.force_login(self.fremd)  # ohne Mitarbeiterzuordnung
        self.assertEqual(self.client.get("/personal/meine/").status_code, 200)
        self.assertEqual(self.client.get(f"/personal/meine/unterlagen/{frei.pk}/").status_code, 404)

    def test_akte_anlegen_ueber_formular(self):
        self.client.force_login(self.hr)
        r = self.client.post("/personal/akten/neu/", {"mitarbeiter": self.ma2.pk, "land": "DE", "ort": "Hof"})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(Personalakte.objects.get(mitarbeiter=self.ma2).ort, "Hof")


class ProfilUndDatenschutzTests(Basis):
    def test_module_registriert(self):
        for code in ("personal", "personal_entgelt", "personal_unterlagen"):
            self.assertTrue(Modul.objects.filter(code=code).exists(), code)

    def test_profile(self):
        codes = list(Modul.objects.values_list("code", flat=True))
        nur_lesen = standardrechte("Nur Lesen", codes)
        for code in ("personal", "personal_entgelt", "personal_unterlagen"):
            self.assertNotIn(code, nur_lesen)
        hr = standardrechte("Personalverwaltung", codes)
        self.assertEqual(set(hr["personal_unterlagen"]), set(ALLE))
        leitung = standardrechte("Leitung", codes)
        self.assertEqual(leitung["personal_entgelt"], ["lesen"])
        self.assertEqual(leitung["personal_unterlagen"], [])
        self.assertIn("Personalverwaltung", PROFILE)
        self.assertNotIn("personal", standardrechte("Betriebsrat", codes))

    def test_admin_hat_alles(self):
        for code in ("personal", "personal_entgelt", "personal_unterlagen"):
            self.assertTrue(hat_recht(self.admin, code, "loeschen"))

    def test_personaldaten_nur_lokal_und_nicht_im_assistenten(self):
        from apps.assistent import quellen
        from apps.ki.kategorien import KATEGORIEN

        personal = next(k for k in KATEGORIEN if k.code == "PERSONAL")
        self.assertTrue(personal.nur_lokal)
        quelltext = open(quellen.__file__, encoding="utf-8").read()
        self.assertNotIn("apps.personal", quelltext)
