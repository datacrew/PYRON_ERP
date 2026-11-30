"""Tests zu Feature 17 „Datenbank-Performance“: Lastdaten-Generator, Query-Budgets, Indizes und Caching."""
from io import StringIO

from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.test import TestCase, override_settings

from apps.belege.models import Beleg
from apps.fibu.models import Buchung
from apps.lager.models import Lagerbewegung
from apps.stammdaten.models import Artikel, Geschaeftspartner


def _trigger_aktiv():
    with connection.cursor() as cur:
        cur.execute("SELECT tgname, tgenabled FROM pg_trigger WHERE tgname IN ('belege_beleg_gobd', "
                    "'belege_position_gobd', 'fibu_buchung_gobd', 'fibu_zeile_gobd', 'lager_bewegung_unveraenderlich')")
        return dict(cur.fetchall())


class LastdatenTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("erp_grunddaten", verbosity=0)

    def _lauf(self, *args):
        with override_settings(DEBUG=True):
            call_command("erzeuge_lastdaten", *args, stdout=StringIO())

    def test_erzeugen_idempotent_und_aufraeumbar(self):
        vorher = Beleg.objects.count(), Buchung.objects.count(), Lagerbewegung.objects.count()
        self._lauf("--faktor", "0.002")
        self.assertEqual(Beleg.objects.filter(nummer__startswith="LAST-").count(), 200)
        self.assertEqual(Artikel.objects.filter(artikelnummer__startswith="LAST-").count(), 40)
        self.assertEqual(Geschaeftspartner.objects.filter(nummer__startswith="LAST-").count(), 10)
        self.assertEqual(Lagerbewegung.objects.filter(quelle="lastdaten").count(), 1000)
        self.assertEqual(Buchung.objects.filter(quelle="lastdaten").count(), 400)
        # zweiter Lauf ersetzt statt zu verdoppeln
        self._lauf("--faktor", "0.002")
        self.assertEqual(Beleg.objects.filter(nummer__startswith="LAST-").count(), 200)
        # Aufräumen entfernt alles Gekennzeichnete, echte Daten bleiben unberührt
        self._lauf("--aufraeumen")
        self.assertEqual((Beleg.objects.count(), Buchung.objects.count(), Lagerbewegung.objects.count()), vorher)
        self.assertFalse(Artikel.objects.filter(artikelnummer__startswith="LAST-").exists())
        # GoBD-Trigger sind nach dem Lauf wieder aktiv ('O' = origin/aktiv)
        self.assertEqual(set(_trigger_aktiv().values()), {"O"})

    def test_verweigert_produktivbetrieb(self):
        with override_settings(DEBUG=False), self.assertRaisesMessage(CommandError, "nur in Entwicklungs"):
            call_command("erzeuge_lastdaten", "--faktor", "0.001", stdout=StringIO())
        self.assertFalse(Beleg.objects.filter(nummer__startswith="LAST-").exists())
