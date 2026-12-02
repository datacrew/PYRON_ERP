"""Tests Workflows / Freigabeketten (P3 Feature 10): Definitionsauswahl und Schwellen, Mehrstufigkeit, Vier-Augen,
Vertretung, Fristen/Eskalation, Freigabesperre in den Fachmodulen, Protokoll (GoBD), Oberfläche/Rechte, REST-API,
Widget, Benachrichtigung und Query-Budget."""
from datetime import timedelta
from decimal import Decimal as D

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.db import DatabaseError, connection, transaction
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from apps.core.models import Rolle
from apps.core.performance import BUDGET_QUERIES_LISTE

from . import services, sperre
from .models import (Definitionsschritt, Genehmigerart, Instanzschritt, Vertretung, WorkflowFehler,
                     Workflowdefinition, Workflowinstanz, Workflowprotokoll)

S, I, A = Instanzschritt.Status, Workflowinstanz.Status, Workflowprotokoll.Aktion
CODE = "einkauf.bestellung"


class Basis(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("erp_grunddaten", verbosity=0)
        from apps.stammdaten.models import Artikel, Einheit, Geschaeftspartner, Steuersatz

        U = get_user_model()
        cls.admin = U.objects.create_superuser("wf_admin", "wfa@example.invalid", "geheim12345")

        def benutzer(name, rolle=None):
            u = U.objects.create_user(name, f"{name}@example.invalid", "geheim12345")
            if rolle:
                Rolle.objects.get(name=rolle).benutzer.add(u)
            return u

        cls.einkauf = benutzer("wf_einkauf", "Sachbearbeiter Einkauf")
        cls.leitung = benutzer("wf_leitung", "Leitung")
        cls.chef = benutzer("wf_chef", "Leitung")
        cls.vertreter = benutzer("wf_vertreter", "Nur Lesen")
        cls.gast = benutzer("wf_gast", "Nur Lesen")
        cls.ohne = benutzer("wf_ohne")
        cls.gruppe = Group.objects.create(name="WF Controlling")
        cls.chef.groups.add(cls.gruppe)
        cls.lieferant = Geschaeftspartner.objects.create(name="WF Lieferant GmbH", ist_lieferant=True)
        cls.artikel = Artikel.objects.create(artikelnummer="WF-1", bezeichnung="Blech", einheit=Einheit.objects.first(),
                                             steuersatz=Steuersatz.objects.first())

    def bestellung(self, netto="6000", benutzer=None):
        from apps.einkauf.models import Bestellung, BestellPosition

        b = Bestellung.objects.create(lieferant=self.lieferant, erstellt_von=benutzer or self.einkauf)
        BestellPosition.objects.create(bestellung=b, artikel=self.artikel, menge=D("1"), einzelpreis=D(netto),
                                       steuersatz=D("19"))
        b.berechne_summen()
        b.save()
        return b

    def definition(self, betrag_ab=None, stufen=None, **kw):
        d = Workflowdefinition.objects.create(name=kw.pop("name", "Bestellfreigabe"), prozess=kw.pop("prozess", CODE),
                                              betrag_ab=betrag_ab, **kw)
        for i, s in enumerate(stufen or [{"art": Genehmigerart.BENUTZER, "benutzer": self.leitung}], start=1):
            Definitionsschritt.objects.create(definition=d, reihenfolge=i * 10, name=s.pop("name", f"Stufe {i}"), **s)
        return d

    def offen(self, instanz):
        return instanz.schritte.get(status=S.OFFEN)


class DefinitionTests(Basis):
    def test_ohne_definition_bleibt_alles_unveraendert(self):
        from apps.einkauf import services as ek

        b = self.bestellung("50000")
        self.assertIsNone(services.status_fuer(b))
        self.assertFalse(services.ist_pflichtig(b, CODE))
        b = ek.freigeben(b, self.einkauf)
        self.assertTrue(b.nummer.startswith("EK-"))
        # inaktive Definition und Definition ohne Stufen wirken nicht
        self.definition(aktiv=False)
        Workflowdefinition.objects.create(name="leer", prozess=CODE)
        self.assertFalse(services.ist_pflichtig(self.bestellung("50000"), CODE))

    def test_auswahl_nach_betragsschwelle(self):
        klein = self.definition(name="Ab 1.000", betrag_ab=D("1000"))
        gross = self.definition(name="Ab 10.000", betrag_ab=D("10000"))
        self.assertIsNone(services.definition_fuer(CODE, self.bestellung("500")))
        self.assertEqual(services.definition_fuer(CODE, self.bestellung("5000")), klein)
        self.assertEqual(services.definition_fuer(CODE, self.bestellung("20000")), gross)

    def test_unbekannter_prozess_wird_abgelehnt(self):
        with self.assertRaises(ValidationError):
            Workflowdefinition(name="x", prozess="gibt.es_nicht").full_clean()


class AblaufTests(Basis):
    def test_mehrstufig_mit_uebersprung_und_automatischer_ausfuehrung(self):
        self.definition(stufen=[
            {"name": "Abteilung", "art": Genehmigerart.MODULRECHT},
            {"name": "Controlling", "art": Genehmigerart.GRUPPE, "gruppe": self.gruppe},
            {"name": "Vorstand", "art": Genehmigerart.BENUTZER, "benutzer": self.admin, "betrag_ab": D("100000")}])
        b = self.bestellung("6000")
        inst = services.starten(b, CODE, self.einkauf, "dringend")
        self.assertTrue(inst.nummer.startswith("WF-"))
        self.assertEqual(list(inst.schritte.order_by("reihenfolge").values_list("status", flat=True)),
                         [S.OFFEN, S.WARTET, S.UEBERSPRUNGEN])
        # Leitung hat Einkauf „freigeben“ → zuständig für Stufe 1, Chef (Gruppe) noch nicht
        self.assertIn(self.offen(inst), services.meine_aufgaben(self.leitung))
        self.assertFalse(services.meine_aufgaben(self.ohne).exists())
        services.entscheiden(self.offen(inst), self.leitung, True, "ok")
        schritt = self.offen(inst)
        self.assertEqual(schritt.name, "Controlling")
        # Vier-Augen: Leitung darf keine zweite Stufe genehmigen (wäre ohnehin nicht zuständig)
        with self.assertRaises(WorkflowFehler):
            services.entscheiden(schritt, self.leitung, True)
        with self.captureOnCommitCallbacks(execute=True):
            services.entscheiden(schritt, self.chef, True)
        inst.refresh_from_db()
        b.refresh_from_db()
        self.assertEqual(inst.status, I.GENEHMIGT)
        self.assertIsNotNone(inst.ausgefuehrt_am)
        self.assertTrue(b.nummer.startswith("EK-"))
        self.assertEqual(b.freigegeben_von, self.chef)
        aktionen = list(inst.protokoll.order_by("zeitpunkt", "pk").values_list("aktion", flat=True))
        for a in (A.GESTARTET, A.UEBERSPRUNGEN, A.AKTIVIERT, A.GENEHMIGT, A.ABGESCHLOSSEN, A.AUSGEFUEHRT):
            self.assertIn(a, aktionen)

    def test_vier_augen_antragsteller_und_ersteller(self):
        self.definition(stufen=[{"art": Genehmigerart.MODULRECHT}])
        inst = services.starten(self.bestellung(benutzer=self.leitung), CODE, self.einkauf)
        schritt = self.offen(inst)
        for u in (self.einkauf, self.leitung):  # Antragsteller / Ersteller der Bestellung
            with self.assertRaisesMessage(WorkflowFehler, "Vier-Augen"):
                services.entscheiden(schritt, u, True)
            self.assertNotIn(schritt, services.meine_aufgaben(u))
        services.entscheiden(schritt, self.chef, True)

    def test_ablehnung_braucht_kommentar_und_beendet(self):
        self.definition(stufen=[{"art": Genehmigerart.BENUTZER, "benutzer": self.leitung},
                                {"art": Genehmigerart.BENUTZER, "benutzer": self.chef}])
        b = self.bestellung()
        inst = services.starten(b, CODE, self.einkauf)
        with self.assertRaisesMessage(WorkflowFehler, "begründen"):
            services.entscheiden(self.offen(inst), self.leitung, False, "  ")
        services.entscheiden(self.offen(inst), self.leitung, False, "Zu teuer")
        inst.refresh_from_db()
        self.assertEqual(inst.status, I.ABGELEHNT)
        self.assertEqual(inst.schritte.filter(status=S.ABGEBROCHEN).count(), 1)
        # neue Freigabe nach Ablehnung möglich
        self.assertEqual(services.starten(b, CODE, self.einkauf).status, I.LAEUFT)

    def test_doppelter_start_und_nicht_startbar(self):
        self.definition()
        b = self.bestellung()
        services.starten(b, CODE, self.einkauf)
        with self.assertRaisesMessage(WorkflowFehler, "läuft bereits"):
            services.starten(b, CODE, self.einkauf)
        with self.assertRaisesMessage(WorkflowFehler, "Kein Recht"):
            services.starten(self.bestellung(), CODE, self.gast)
        with self.assertRaisesMessage(WorkflowFehler, "keine Freigabe erforderlich"):
            self.definition(name="hoch", betrag_ab=D("999999"))
            Workflowdefinition.objects.filter(betrag_ab__isnull=True).update(aktiv=False)
            services.starten(self.bestellung("10"), CODE, self.einkauf)

    def test_abbrechen_nur_antragsteller(self):
        self.definition()
        inst = services.starten(self.bestellung(), CODE, self.einkauf)
        with self.assertRaises(WorkflowFehler):
            services.abbrechen(inst, self.gast)
        services.abbrechen(inst, self.einkauf, "doch nicht")
        inst.refresh_from_db()
        self.assertEqual(inst.status, I.ABGEBROCHEN)
        self.assertFalse(inst.schritte.filter(status=S.OFFEN).exists())

    def test_vertretung(self):
        self.definition()
        inst = services.starten(self.bestellung(), CODE, self.einkauf)
        schritt = self.offen(inst)
        self.assertFalse(services.kann_entscheiden(self.vertreter, schritt))
        heute = timezone.localdate()
        services.vertretung_anlegen(self.leitung, self.vertreter, heute, heute + timedelta(days=7), "Urlaub")
        vertreter = get_user_model().objects.get(pk=self.vertreter.pk)  # frischer Cache
        self.assertIn(schritt, services.meine_aufgaben(vertreter))
        services.entscheiden(schritt, vertreter, True, "i. V.")
        schritt.refresh_from_db()
        self.assertEqual((schritt.erledigt_von, schritt.vertretung_fuer), (vertreter, self.leitung))
        self.assertIn("Vertretung", inst.protokoll.get(aktion=A.GENEHMIGT).text)
        with self.assertRaises(WorkflowFehler):
            services.vertretung_anlegen(self.leitung, self.leitung, heute, heute)

    def test_fristen_eskalation_und_erinnerung(self):
        self.definition(stufen=[{"art": Genehmigerart.BENUTZER, "benutzer": self.leitung, "frist_stunden": 24,
                                 "eskalation_benutzer": self.chef}])
        esk = services.starten(self.bestellung(), CODE, self.einkauf)
        Workflowdefinition.objects.update(aktiv=False)
        self.definition(name="ohne Eskalation", stufen=[{"art": Genehmigerart.BENUTZER, "benutzer": self.leitung,
                                                         "frist_stunden": 24}])
        eri = services.starten(self.bestellung(), CODE, self.einkauf)
        self.assertEqual(services.fristen_pruefen(), {"eskaliert": 0, "erinnert": 0})
        spaeter = timezone.now() + timedelta(hours=25)
        self.assertEqual(services.fristen_pruefen(spaeter), {"eskaliert": 1, "erinnert": 1})
        self.assertEqual(services.fristen_pruefen(spaeter), {"eskaliert": 0, "erinnert": 0})  # nur einmal
        self.assertTrue(esk.protokoll.filter(aktion=A.ESKALIERT).exists())
        self.assertTrue(eri.protokoll.filter(aktion=A.ERINNERT).exists())
        chef = get_user_model().objects.get(pk=self.chef.pk)
        schritt = self.offen(esk)
        self.assertIn(schritt, services.meine_aufgaben(chef))
        services.entscheiden(schritt, chef, True)
        self.assertIn("Eskalation", esk.protokoll.get(aktion=A.GENEHMIGT).text)

    def test_kommando_und_auftragsart(self):
        from io import StringIO

        from apps.jobs.registry import holen

        self.assertIsNotNone(holen("workflows.eskalation"))
        out = StringIO()
        call_command("erp_workflow_fristen", stdout=out)
        self.assertIn("0", out.getvalue())


class SperreTests(Basis):
    def test_bestellung_gesperrt_bis_genehmigt(self):
        from apps.einkauf import services as ek
        from apps.einkauf.models import EinkaufFehler

        self.definition(betrag_ab=D("5000"))
        klein = ek.freigeben(self.bestellung("100"), self.einkauf)  # unter Schwelle: unverändert
        self.assertTrue(klein.nummer)
        b = self.bestellung("6000")
        with self.assertRaisesMessage(EinkaufFehler, "Freigabe erforderlich"):
            ek.freigeben(b, self.einkauf)
        inst = services.starten(b, CODE, self.einkauf)
        with self.assertRaisesMessage(EinkaufFehler, "läuft noch"):
            ek.freigeben(b, self.einkauf)
        Workflowdefinition.objects.update(automatisch_ausfuehren=False)
        services.entscheiden(self.offen(inst), self.leitung, True)
        inst.refresh_from_db()
        self.assertEqual((inst.status, inst.ausgefuehrt_am), (I.GENEHMIGT, None))
        b = ek.freigeben(b, self.einkauf)  # genehmigt → manuell erlaubt und als ausgeführt vermerkt
        self.assertTrue(b.nummer)
        inst.refresh_from_db()
        self.assertIsNotNone(inst.ausgefuehrt_am)

    def test_betragserhoehung_nach_antrag(self):
        from apps.einkauf.models import BestellPosition

        self.definition()
        b = self.bestellung("6000")
        inst = services.starten(b, CODE, self.einkauf)
        BestellPosition.objects.filter(bestellung=b).update(einzelpreis=D("9000"))
        with self.captureOnCommitCallbacks(execute=True):
            services.entscheiden(self.offen(inst), self.leitung, True)
        inst.refresh_from_db()
        self.assertIsNone(inst.ausgefuehrt_am)
        self.assertIn("erhöht", inst.ausfuehrung_fehler)
        self.assertTrue(inst.protokoll.filter(aktion=A.FEHLER).exists())
        with self.assertRaises(WorkflowFehler):
            services.ausfuehren(inst, self.einkauf)

    def test_investition(self):
        from apps.anlagen import services as an
        from apps.anlagen.models import AnlagenFehler, Investition

        inv = Investition.objects.create(nummer="INV-WF-1", titel="Presse", planbetrag=D("80000"), jahr=2027,
                                         erstellt_von=self.einkauf)
        self.definition(prozess="anlagen.investition", stufen=[{"art": Genehmigerart.BENUTZER,
                                                                "benutzer": self.chef}])
        with self.assertRaisesMessage(AnlagenFehler, "Freigabe erforderlich"):
            with transaction.atomic():
                an.investition_status(inv, "genehmigen", self.leitung)
        inst = services.starten(inv, "anlagen.investition", self.admin)
        with self.captureOnCommitCallbacks(execute=True):
            services.entscheiden(self.offen(inst), self.chef, True)
        inv.refresh_from_db()
        self.assertEqual(inv.status, Investition.Status.GENEHMIGT)

    def test_sperre_kontext(self):
        self.assertFalse(sperre.in_ausfuehrung())
        with sperre.ausfuehrung():
            self.assertTrue(sperre.in_ausfuehrung())
        self.assertFalse(sperre.in_ausfuehrung())


class ProtokollTests(Basis):
    def test_protokoll_unveraenderlich(self):
        self.definition()
        inst = services.starten(self.bestellung(), CODE, self.einkauf)
        p = inst.protokoll.first()
        p.text = "manipuliert"
        with self.assertRaises(Exception):
            p.save()
        with self.assertRaises(Exception):
            p.delete()
        for sql in ("UPDATE workflows_workflowprotokoll SET text = 'x' WHERE id = %s",
                    "DELETE FROM workflows_workflowprotokoll WHERE id = %s"):
            with self.assertRaises(DatabaseError), transaction.atomic(), connection.cursor() as cur:
                cur.execute(sql, [p.pk])
        self.assertNotEqual(Workflowprotokoll.objects.get(pk=p.pk).text, "x")


class OberflaecheTests(Basis):
    def test_meine_freigaben_genehmigen_und_ablehnen(self):
        self.definition(stufen=[{"art": Genehmigerart.BENUTZER, "benutzer": self.leitung},
                                {"art": Genehmigerart.BENUTZER, "benutzer": self.chef}])
        inst = services.starten(self.bestellung(), CODE, self.einkauf)
        self.client.force_login(self.leitung)
        r = self.client.get(reverse("workflows:index"))
        self.assertContains(r, inst.nummer)
        url = reverse("workflows:entscheiden", args=[self.offen(inst).pk])
        r = self.client.post(url, {"entscheidung": "genehmigen", "kommentar": "passt"}, follow=True)
        self.assertContains(r, "genehmigt")
        self.client.force_login(self.chef)
        r = self.client.post(reverse("workflows:entscheiden", args=[self.offen(inst).pk]),
                             {"entscheidung": "ablehnen", "kommentar": ""}, follow=True)
        self.assertContains(r, "Bitte die Ablehnung begründen")
        self.client.post(reverse("workflows:entscheiden", args=[self.offen(inst).pk]),
                         {"entscheidung": "ablehnen", "kommentar": "Budget"})
        inst.refresh_from_db()
        self.assertEqual(inst.status, I.ABGELEHNT)
        r = self.client.get(reverse("workflows:vorgang", args=[inst.pk]))
        self.assertContains(r, "Budget")

    def test_nicht_zustaendig_kann_nicht_entscheiden(self):
        self.definition()
        inst = services.starten(self.bestellung(), CODE, self.einkauf)
        self.client.force_login(self.gast)
        self.client.post(reverse("workflows:entscheiden", args=[self.offen(inst).pk]),
                         {"entscheidung": "genehmigen"})
        self.assertEqual(self.offen(inst).status, S.OFFEN)
        self.client.force_login(self.ohne)
        self.assertEqual(self.client.get(reverse("workflows:vorgang", args=[inst.pk])).status_code, 403)

    def test_anfordern_auf_detailseite(self):
        self.definition()
        b = self.bestellung()
        self.client.force_login(self.einkauf)
        r = self.client.get(reverse("einkauf:detail", args=[b.pk]))
        self.assertContains(r, "Freigabe anfordern")
        r = self.client.post(reverse("workflows:anfordern"), {"prozess": CODE, "pk": b.pk, "kommentar": "bitte"},
                             follow=True)
        self.assertContains(r, "angefordert")
        self.assertEqual(Workflowinstanz.objects.get().kommentar, "bitte")
        self.client.force_login(self.ohne)
        self.assertEqual(self.client.post(reverse("workflows:anfordern"), {"prozess": CODE, "pk": b.pk}).status_code,
                         403)

    def test_rechte_definitionen(self):
        for u, code in ((self.ohne, 403), (self.einkauf, 200), (self.leitung, 200)):
            self.client.force_login(u)
            self.assertEqual(self.client.get(reverse("workflows:definitionen")).status_code, code, u)
        self.client.force_login(self.einkauf)  # nur lesen
        self.assertEqual(self.client.get(reverse("workflows:definition_neu")).status_code, 403)
        self.client.force_login(self.ohne)  # Meine Freigaben und Vertretungen für jeden
        self.assertEqual(self.client.get(reverse("workflows:index")).status_code, 200)
        self.assertEqual(self.client.get(reverse("workflows:vertretungen")).status_code, 200)

    def test_definition_anlegen_und_loeschen(self):
        self.client.force_login(self.leitung)
        daten = {"name": "Neue Kette", "prozess": CODE, "aktiv": "on", "betrag_ab": "1000",
                 "selbstfreigabe_verboten": "on", "automatisch_ausfuehren": "on",
                 "schritte-TOTAL_FORMS": "1", "schritte-INITIAL_FORMS": "0", "schritte-MIN_NUM_FORMS": "0",
                 "schritte-MAX_NUM_FORMS": "1000", "schritte-0-reihenfolge": "10", "schritte-0-name": "Leitung",
                 "schritte-0-art": "BENUTZER", "schritte-0-benutzer": self.chef.pk, "schritte-0-frist_stunden": "48"}
        r = self.client.post(reverse("workflows:definition_neu"), daten)
        self.assertEqual(r.status_code, 302, getattr(r, "context", None) and
                         [r.context["form"].errors, r.context["formset"].errors])
        d = Workflowdefinition.objects.get(name="Neue Kette")
        self.assertEqual(d.schritte.count(), 1)
        services.starten(self.bestellung(), CODE, self.einkauf)
        self.client.post(reverse("workflows:definition_loeschen", args=[d.pk]))
        d.refresh_from_db()
        self.assertFalse(d.aktiv)  # benutzt → nur deaktiviert

    def test_vertretung_ueber_oberflaeche(self):
        self.client.force_login(self.leitung)
        heute = timezone.localdate().isoformat()
        r = self.client.post(reverse("workflows:vertretung_neu"), {"benutzer": self.leitung.pk,
                                                                   "vertreter": self.vertreter.pk, "von": heute,
                                                                   "bis": heute, "grund": "Urlaub"})
        self.assertEqual(r.status_code, 302)
        v = Vertretung.objects.get()
        self.client.force_login(self.gast)
        self.assertEqual(self.client.post(reverse("workflows:vertretung_beenden", args=[v.pk])).status_code, 403)
        self.client.force_login(self.leitung)
        self.client.post(reverse("workflows:vertretung_beenden", args=[v.pk]))
        v.refresh_from_db()
        self.assertFalse(v.aktiv)

    def test_freigaben_sammelseite_widget_und_suche(self):
        from apps.core import widgets

        self.definition()
        inst = services.starten(self.bestellung(), CODE, self.einkauf)
        self.client.force_login(self.leitung)
        self.assertContains(self.client.get(reverse("core:freigaben")), inst.nummer)
        self.assertContains(self.client.get(reverse("core:suche"), {"q": inst.nummer}), inst.nummer)
        w = widgets.holen("meine_freigaben")
        self.assertTrue(w.erlaubt(self.ohne))
        daten = widgets.daten(widgets.WidgetKontext(request=None, user=self.leitung), w)
        self.assertEqual(daten["anzahl"], 1)
        self.assertEqual(widgets.daten(widgets.WidgetKontext(request=None, user=self.ohne), w)["anzahl"], 0)

    def test_hilfe_und_menue(self):
        from apps.core import hilfe

        self.assertIsNotNone(hilfe.holen("workflows"))
        self.client.force_login(self.leitung)
        self.assertContains(self.client.get(reverse("core:dashboard")), reverse("workflows:index"))


class ApiTests(Basis):
    def api(self, user):
        c = APIClient()
        c.force_authenticate(user)
        return c

    def test_definitionen_crud_und_rechte(self):
        daten = {"name": "API-Kette", "prozess": CODE, "betrag_ab": "1000.00",
                 "schritte": [{"reihenfolge": 10, "name": "Leitung", "art": "BENUTZER", "benutzer": self.chef.pk}]}
        self.assertEqual(self.api(self.einkauf).post("/api/v1/workflows/definitionen/", daten, format="json")
                         .status_code, 403)
        self.assertEqual(self.api(self.ohne).get("/api/v1/workflows/definitionen/").status_code, 403)
        c = self.api(self.leitung)
        r = c.post("/api/v1/workflows/definitionen/", {**daten, "schritte": []}, format="json")
        self.assertEqual(r.status_code, 400)
        r = c.post("/api/v1/workflows/definitionen/", daten, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        pk = r.json()["id"]
        self.assertEqual(c.put(f"/api/v1/workflows/definitionen/{pk}/", daten, format="json").status_code, 405)
        self.assertEqual(c.patch(f"/api/v1/workflows/definitionen/{pk}/", {"aktiv": False}, format="json")
                         .status_code, 200)
        Workflowdefinition.objects.filter(pk=pk).update(aktiv=True)
        services.starten(self.bestellung(), CODE, self.einkauf)
        self.assertEqual(c.delete(f"/api/v1/workflows/definitionen/{pk}/").status_code, 409)

    def test_anfordern_aufgaben_entscheiden(self):
        self.definition()
        b = self.bestellung()
        r = self.api(self.gast).post("/api/v1/workflows/vorgaenge/anfordern/", {"prozess": CODE, "objekt_id": b.pk},
                                     format="json")
        self.assertEqual(r.status_code, 403)
        r = self.api(self.einkauf).post("/api/v1/workflows/vorgaenge/anfordern/",
                                        {"prozess": CODE, "objekt_id": b.pk}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(self.api(self.einkauf).post("/api/v1/workflows/vorgaenge/anfordern/",
                                                     {"prozess": CODE, "objekt_id": b.pk}, format="json").status_code,
                         409)
        vorgang = r.json()["id"]
        self.assertEqual(self.api(self.gast).get("/api/v1/workflows/aufgaben/").json()["count"], 0)
        aufgaben = self.api(self.leitung).get("/api/v1/workflows/aufgaben/").json()
        self.assertEqual(aufgaben["count"], 1)
        schritt = aufgaben["results"][0]["id"]
        self.assertEqual(self.api(self.gast).post(f"/api/v1/workflows/aufgaben/{schritt}/genehmigen/")
                         .status_code, 404)
        r = self.api(self.leitung).post(f"/api/v1/workflows/aufgaben/{schritt}/ablehnen/", {}, format="json")
        self.assertEqual(r.status_code, 409)
        with self.captureOnCommitCallbacks(execute=True):
            r = self.api(self.leitung).post(f"/api/v1/workflows/aufgaben/{schritt}/genehmigen/",
                                            {"kommentar": "ok"}, format="json")
        self.assertEqual((r.status_code, r.json()["status"]), (200, "GENEHMIGT"))
        r = self.api(self.leitung).get(f"/api/v1/workflows/vorgaenge/{vorgang}/protokoll/")
        self.assertGreaterEqual(r.json()["count"], 4)
        self.assertEqual(self.api(self.leitung).get("/api/v1/workflows/vorgaenge/?status=FALSCH").status_code, 400)

    def test_vertretungen_api(self):
        heute = timezone.localdate().isoformat()
        c = self.api(self.gast)
        r = c.post("/api/v1/workflows/vertretungen/", {"vertreter": self.vertreter.pk, "von": heute, "bis": heute},
                   format="json")
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(r.json()["benutzer"], self.gast.pk)
        r = c.post("/api/v1/workflows/vertretungen/", {"benutzer": self.leitung.pk, "vertreter": self.vertreter.pk,
                                                        "von": heute, "bis": heute}, format="json")
        self.assertEqual(r.status_code, 403)
        pk = Vertretung.objects.get().pk
        self.assertFalse(c.post(f"/api/v1/workflows/vertretungen/{pk}/beenden/").json()["aktiv"])


class BenachrichtigungTests(Basis):
    def test_ohne_postfach_keine_mail_und_kein_fehler(self):
        from . import benachrichtigung

        self.assertFalse(benachrichtigung._aktiv())
        self.definition()
        with self.captureOnCommitCallbacks(execute=True):
            inst = services.starten(self.bestellung(), CODE, self.einkauf)
        self.assertFalse(inst.protokoll.filter(aktion=A.BENACHRICHTIGT).exists())

    def test_genehmiger_ermittlung(self):
        from . import benachrichtigung

        self.definition(stufen=[{"art": Genehmigerart.GRUPPE, "gruppe": self.gruppe, "frist_stunden": 1,
                                 "eskalation_benutzer": self.admin}])
        inst = services.starten(self.bestellung(), CODE, self.einkauf)
        schritt = self.offen(inst)
        self.assertEqual({u.pk for u in benachrichtigung.genehmiger(schritt)}, {self.chef.pk})
        self.assertEqual({u.pk for u in benachrichtigung.genehmiger(schritt, eskalation=True)}, {self.admin.pk})


class QueryBudgetTests(Basis):
    def _daten(self, n):
        self.definition(stufen=[{"art": Genehmigerart.MODULRECHT}, {"art": Genehmigerart.GRUPPE,
                                                                   "gruppe": self.gruppe}])
        heute = timezone.localdate()
        for _ in range(n):
            services.starten(self.bestellung(), CODE, self.einkauf)
            Vertretung.objects.create(benutzer=self.chef, vertreter=self.leitung, von=heute, bis=heute)

    def _zaehlen(self, url):
        self.client.force_login(self.leitung)
        self.client.get(url)
        with CaptureQueriesContext(connection) as ctx:
            r = self.client.get(url)
        self.assertEqual(r.status_code, 200, url)
        return len(ctx)

    URLS = ["/workflows/", "/workflows/vorgaenge/", "/workflows/definitionen/", "/workflows/vertretungen/",
            "/api/v1/workflows/vorgaenge/", "/api/v1/workflows/aufgaben/", "/api/v1/workflows/definitionen/",
            "/api/v1/workflows/vertretungen/"]

    def test_listen_konstant_und_im_budget(self):
        self._daten(2)
        wenige = {u: self._zaehlen(u) for u in self.URLS}
        inst = Workflowinstanz.objects.first()
        wenige_detail = self._zaehlen(reverse("workflows:vorgang", args=[inst.pk]))
        self._daten(8)
        for u in self.URLS:
            with self.subTest(url=u):
                viele = self._zaehlen(u)
                self.assertEqual(wenige[u], viele, u)
                self.assertLessEqual(viele, BUDGET_QUERIES_LISTE, u)
        self.assertLessEqual(wenige_detail, BUDGET_QUERIES_LISTE)
