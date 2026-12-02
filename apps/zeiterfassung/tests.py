"""Tests Zeiterfassungs-Compliance (P4 Feature 11)."""
from datetime import date, datetime, timedelta

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import DatabaseError, connection, transaction
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from apps.core.models import Rolle
from apps.core.performance import BUDGET_QUERIES_LISTE

from . import arbzg, services
from .models import Betriebsvereinbarung, Loeschlauf, Regel, Verstoss, ZeitFehler, Zeitkorrektur, Zugriff

TZ = timezone.get_current_timezone()


def zeit(tag, stunde, minute=0):
    return timezone.make_aware(datetime.combine(tag, datetime.min.time()).replace(hour=stunde, minute=minute), TZ)


def letzter_wochentag(wochentag, vor_tagen=7):
    """Ein Datum in der Vergangenheit mit dem gewünschten Wochentag (0 = Montag)."""
    tag = timezone.localdate() - timedelta(days=vor_tagen)
    while tag.weekday() != wochentag:
        tag -= timedelta(days=1)
    return tag


class Basis(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("erp_grunddaten", verbosity=0)
        from apps.stammdaten.models import Mitarbeiter

        U = get_user_model()
        cls.admin = U.objects.create_superuser("ze_admin", "zea@example.invalid", "geheim12345")

        def benutzer(name, rolle=None):
            u = U.objects.create_user(name, f"{name}@example.invalid", "geheim12345")
            if rolle:
                Rolle.objects.get(name=rolle).benutzer.add(u)
            return u

        cls.leitung = benutzer("ze_leitung", "Leitung")
        cls.betriebsrat = benutzer("ze_br", "Betriebsrat")
        cls.fertigung = benutzer("ze_fl", "Fertigungsleitung")
        cls.ohne = benutzer("ze_ohne")
        cls.ma = [Mitarbeiter.objects.create(personalnummer=f"Z{i}", vorname="Vor", nachname=f"Name{i}",
                                             lohngruppe="LG2" if i < 4 else "LG5") for i in range(6)]
        cls.ma[0].benutzer = cls.ohne
        cls.ma[0].save()

    def anwesenheit(self, ma, tag, von, bis, von_min=0, bis_min=0):
        from apps.produktion.models import Anwesenheit

        return Anwesenheit.objects.create(mitarbeiter=ma, kommen=zeit(tag, von, von_min),
                                          gehen=zeit(tag, bis, bis_min))

    def bv(self, **werte):
        daten = {"bezeichnung": "BV Arbeitszeit", "gueltig_ab": date(2020, 1, 1), "mindestgruppe": 3}
        daten.update(werte)
        bv = Betriebsvereinbarung.objects.create(**daten)
        return services.bv_in_kraft_setzen(bv, self.admin)


class OberflaecheTests(Basis):
    def test_alle_seiten_rendern(self):
        bv = self.bv(leistungsprofile=True)
        tag = letzter_wochentag(1)
        a = self.anwesenheit(self.ma[1], tag, 6, 17)
        services.anwesenheit_korrigieren(a, kommen=zeit(tag, 6), gehen=zeit(tag, 17, 30), grund="Test",
                                         benutzer=self.admin)
        services.pruefung_ausfuehren(tag, tag, self.admin)
        v = Verstoss.objects.first()
        self.client.force_login(self.admin)
        z = "?zweck=ARBZG"
        urls = [reverse("zeiterfassung:index"), reverse("zeiterfassung:export_csv"),
                reverse("zeiterfassung:verstoesse"), reverse("zeiterfassung:verstoesse") + z,
                reverse("zeiterfassung:mitarbeiter", args=[self.ma[1].pk]),
                reverse("zeiterfassung:mitarbeiter", args=[self.ma[1].pk]) + z,
                reverse("zeiterfassung:leistungsprofil", args=[self.ma[1].pk]),
                reverse("zeiterfassung:korrekturen") + z + "&kette=1",
                reverse("zeiterfassung:anwesenheit_korrigieren", args=[a.pk]),
                reverse("zeiterfassung:anwesenheit_nachtragen", args=[self.ma[1].pk]),
                reverse("zeiterfassung:meine_zeiten"), reverse("zeiterfassung:vereinbarungen"),
                reverse("zeiterfassung:vereinbarung_neu"), reverse("zeiterfassung:vereinbarung_neu") + f"?vorlage={bv.pk}",
                reverse("zeiterfassung:vereinbarung", args=[bv.pk]), reverse("zeiterfassung:zugriffe"),
                reverse("zeiterfassung:loeschlaeufe"), reverse("zeiterfassung:loeschlaeufe") + "?vorschau=1"]
        for url in urls:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)
        self.assertIsNotNone(v)
        self.client.force_login(self.ohne)
        antwort = self.client.get(reverse("zeiterfassung:meine_zeiten"))
        self.assertContains(antwort, "Arbeitstage")
        self.assertContains(antwort, "Meine Arbeitszeiten")
