"""Tests KI-Anbindung (P6 B1) – alle Anbieter sind gemockt (``requests.post``), es gibt keine echten Netzwerkaufrufe."""
from unittest import mock

import requests
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.db import IntegrityError, connection, transaction
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from apps.core.models import AuditLog, Modul, Rolle
from apps.core.performance import BUDGET_QUERIES_LISTE
from apps.core.permissions import hat_recht
from apps.core.profile import standardrechte
from apps.core.rechte import modulrechte_setzen

from . import dienste, krypto
from . import kategorien as K
from .dienste import Nachricht
from .models import KiAnbieter, KiProtokoll
from .provider import adapter_fuer
from .provider.base import AnbieterKonfig

User = get_user_model()
POST = "apps.ki.provider.base.requests.post"
SCHLUESSEL = "sk-test-GEHEIM-1234567890"


def antwort(status=200, daten=None, text=None):
    r = mock.Mock(status_code=status)
    if daten is None and text is not None:
        r.json.side_effect = ValueError("kein JSON")
        r.text = text
    else:
        r.json.return_value = daten if daten is not None else {}
        r.text = ""
    return r


def openai_ok(text="OK"):
    return antwort(daten={"model": "gpt-4o-mini", "choices": [{"message": {"content": text}}],
                          "usage": {"prompt_tokens": 12, "completion_tokens": 3}})


def ollama_ok(text="OK"):
    return antwort(daten={"model": "llama3.1:8b", "message": {"role": "assistant", "content": text},
                          "prompt_eval_count": 10, "eval_count": 2})


FRAGE = [Nachricht("system", "Du bist ein Helfer."), Nachricht("user", "Wie lege ich einen Artikel an?")]


class Basis(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("erp_grunddaten", verbosity=0)
        cls.admin = User.objects.create_superuser("kiadmin", password="x")
        cls.ollama = KiAnbieter.objects.create(
            name="Ollama lokal", art=KiAnbieter.Art.OLLAMA, modell="llama3.1:8b", aktiv=True, standard=True,
            datenkategorien=[K.HILFE, K.ARTIKEL, K.PERSONAL], letzter_test_ok=True)
        cls.openai = KiAnbieter.objects.create(
            name="OpenAI EU", art=KiAnbieter.Art.OPENAI, modell="gpt-4o-mini", api_schluessel=SCHLUESSEL,
            verarbeitungsort=KiAnbieter.Ort.EU, datenkategorien=[K.HILFE, K.BELEGE], avv_geprueft=True)

    def setUp(self):
        cache.clear()
        p = mock.patch(POST)
        self.post = p.start()
        self.addCleanup(p.stop)
        self.post.return_value = ollama_ok()

    def neu_laden(self, obj):
        return type(obj).objects.get(pk=obj.pk)


class VerschluesselungTests(Basis):
    def test_schluessel_verschluesselt_in_der_datenbank(self):
        with connection.cursor() as cur:
            cur.execute("SELECT api_schluessel FROM ki_kianbieter WHERE id = %s", [self.openai.pk])
            roh = cur.fetchone()[0]
        self.assertTrue(roh.startswith(krypto.PRAEFIX))
        self.assertNotIn("GEHEIM", roh)
        self.assertEqual(self.neu_laden(self.openai).api_schluessel, SCHLUESSEL)
        self.assertNotIn(SCHLUESSEL, repr(self.openai.konfig()))

    def test_eigener_schluessel_und_rotation(self):
        from cryptography.fernet import Fernet

        alt, neu = Fernet.generate_key().decode(), Fernet.generate_key().decode()
        with self.settings(ERP_KI_SCHLUESSEL=alt):
            wert = krypto.verschluesseln("s3cr3t")
        with self.settings(ERP_KI_SCHLUESSEL=f"{neu},{alt}"):
            self.assertEqual(krypto.entschluesseln(wert), "s3cr3t")
        with self.settings(ERP_KI_SCHLUESSEL=neu), self.assertLogs("apps.ki.krypto", "WARNING"):
            self.assertEqual(krypto.entschluesseln(wert), "")

    def test_audit_log_maskiert_schluessel(self):
        a = KiAnbieter.objects.create(name="Audit", art=KiAnbieter.Art.OPENAI, modell="m", api_schluessel="ganz-geheim",
                                      verarbeitungsort=KiAnbieter.Ort.EU)
        eintraege = AuditLog.objects.filter(app_label="ki", objekt_id=str(a.pk))
        self.assertTrue(eintraege.exists())
        for e in eintraege:
            self.assertNotIn("ganz-geheim", str(e.aenderungen))
            self.assertNotIn(krypto.PRAEFIX, str(e.aenderungen))

    def test_schluessel_aus_umgebung_hat_vorrang(self):
        self.openai.schluessel_env = "ERP_KI_TEST_KEY"
        with mock.patch.dict("os.environ", {"ERP_KI_TEST_KEY": "env-schluessel"}):
            self.assertEqual(self.openai.schluessel(), "env-schluessel")
        with mock.patch.dict("os.environ", {}, clear=False):
            import os
            os.environ.pop("ERP_KI_TEST_KEY", None)
            self.assertEqual(self.openai.schluessel(), SCHLUESSEL)
            self.assertIn("nicht gesetzt", self.openai.schluessel_quelle)


class AdapterTests(Basis):
    def konfig(self, art, url, **kw):
        return AnbieterKonfig(art=art, url=url, modell=kw.pop("modell", "m1"), schluessel=kw.pop("schluessel", ""),
                              timeout=kw.pop("timeout", 20), **kw)

    def test_ollama(self):
        erg = adapter_fuer("OLLAMA").chat(self.konfig("OLLAMA", "http://localhost:11434"), FRAGE, 99, 0.2)
        url, kw = self.post.call_args[0][0], self.post.call_args[1]
        self.assertEqual(url, "http://localhost:11434/api/chat")
        self.assertFalse(kw["json"]["stream"])
        self.assertEqual(kw["json"]["options"], {"num_predict": 99, "temperature": 0.2})
        self.assertEqual(kw["json"]["messages"][1], {"role": "user", "content": FRAGE[1].inhalt})
        self.assertNotIn("Authorization", kw["headers"])
        self.assertEqual(kw["timeout"], (5, 20))
        self.assertEqual((erg.text, erg.modell, erg.tokens_eingabe, erg.tokens_ausgabe), ("OK", "llama3.1:8b", 10, 2))

    def test_openai(self):
        self.post.return_value = openai_ok("Antwort")
        erg = adapter_fuer("OPENAI").chat(
            self.konfig("OPENAI", "https://api.openai.com/v1", schluessel=SCHLUESSEL, organisation="org-1"), FRAGE, 50)
        url, kw = self.post.call_args[0][0], self.post.call_args[1]
        self.assertEqual(url, "https://api.openai.com/v1/chat/completions")
        self.assertEqual(kw["headers"]["Authorization"], f"Bearer {SCHLUESSEL}")
        self.assertEqual(kw["headers"]["OpenAI-Organization"], "org-1")
        self.assertEqual(kw["json"]["max_completion_tokens"], 50)
        self.assertNotIn("temperature", kw["json"])
        self.assertEqual((erg.text, erg.tokens_eingabe, erg.tokens_ausgabe), ("Antwort", 12, 3))

    def test_openai_kompatibler_server_nutzt_max_tokens(self):
        self.post.return_value = openai_ok()
        adapter_fuer("OPENAI").chat(self.konfig("OPENAI", "http://vllm:8000/v1"), FRAGE, 70)
        kw = self.post.call_args[1]
        self.assertEqual(kw["json"]["max_tokens"], 70)
        self.assertNotIn("Authorization", kw["headers"])

    def test_azure(self):
        self.post.return_value = openai_ok()
        adapter_fuer("AZURE_OPENAI").chat(
            self.konfig("AZURE_OPENAI", "https://firma.openai.azure.com", modell="gpt-4o-prod",
                        api_version="2024-10-21", schluessel=SCHLUESSEL), FRAGE, 30)
        url, kw = self.post.call_args[0][0], self.post.call_args[1]
        self.assertEqual(url, "https://firma.openai.azure.com/openai/deployments/gpt-4o-prod/chat/completions"
                              "?api-version=2024-10-21")
        self.assertEqual(kw["headers"]["api-key"], SCHLUESSEL)
        self.assertNotIn("Authorization", kw["headers"])
        self.assertEqual(kw["json"]["max_tokens"], 30)

    def test_fehlerabbildung(self):
        k = self.konfig("OPENAI", "https://api.openai.com/v1", schluessel=SCHLUESSEL)
        faelle = [
            (requests.Timeout(), "Zeitüberschreitung", True),
            (requests.ConnectionError(), "nicht erreichbar", True),
            (antwort(401, {"error": {"message": f"Incorrect API key {SCHLUESSEL}"}}), "Zugangsdaten abgelehnt", False),
            (antwort(404, {"error": "model not found"}), "nicht gefunden", False),
            (antwort(429, {"error": {"message": "rate"}}), "Anfragelimit", True),
            (antwort(500, text="Internal error"), "HTTP 500", True),
            (antwort(200, text="<html>"), "kein gültiges JSON", False),
            (antwort(200, {"choices": []}), "Unerwartetes Antwortformat", False),
        ]
        for wirkung, text, voruebergehend in faelle:
            with self.subTest(text):
                if isinstance(wirkung, Exception):
                    self.post.side_effect, self.post.return_value = wirkung, None
                else:
                    self.post.side_effect, self.post.return_value = None, wirkung
                with self.assertRaises(dienste.AdapterFehler) as ctx:
                    adapter_fuer("OPENAI").chat(k, FRAGE, 10)
                self.assertIn(text, ctx.exception.meldung)
                self.assertEqual(ctx.exception.voruebergehend, voruebergehend)
                self.assertNotIn(SCHLUESSEL, ctx.exception.meldung)


class VerbindungstestTests(Basis):
    def test_erfolg_speichert_ergebnis_und_protokolliert_ohne_inhalt(self):
        self.post.return_value = openai_ok()
        ok, meldung = dienste.verbindung_testen(self.openai, self.admin)
        self.assertTrue(ok, meldung)
        a = self.neu_laden(self.openai)
        self.assertTrue(a.letzter_test_ok)
        self.assertIsNotNone(a.letzter_test_am)
        p = KiProtokoll.objects.get(anbieter=a)
        self.assertEqual((p.status, p.zweck, p.kategorien, p.benutzer_name), ("OK", "Verbindungstest", [K.TEST],
                                                                              "kiadmin"))
        self.assertEqual(len(p.anfrage_sha256), 64)
        self.assertFalse(a.aktiv)  # Test gibt nicht automatisch frei

    def test_fehlschlag(self):
        self.post.side_effect = requests.ConnectionError()
        ok, meldung = dienste.verbindung_testen(self.openai, self.admin)
        self.assertFalse(ok)
        self.assertIn("nicht erreichbar", meldung)
        self.assertFalse(self.neu_laden(self.openai).letzter_test_ok)
        self.assertEqual(KiProtokoll.objects.get(anbieter=self.openai).status, "FEHLER")
        with self.assertRaises(dienste.KiNichtErlaubt):
            dienste.freigeben(self.neu_laden(self.openai), self.admin)

    def test_freigabe_nach_test_und_deaktivieren(self):
        self.post.return_value = openai_ok()
        dienste.verbindung_testen(self.openai, self.admin)
        a = self.neu_laden(self.openai)
        dienste.freigeben(a, self.admin)
        a = self.neu_laden(self.openai)
        self.assertTrue(a.aktiv)
        self.assertEqual(a.freigegeben_von, "kiadmin")
        self.assertEqual(dienste.anfragen(FRAGE, kategorien=[K.BELEGE], zweck="Test", anbieter=a).text, "OK")
        dienste.deaktivieren(a)
        self.post.reset_mock()
        with self.assertRaises(dienste.KiNichtVerfuegbar):
            dienste.anfragen(FRAGE, kategorien=[K.BELEGE], zweck="Test", anbieter=self.neu_laden(a))
        self.post.assert_not_called()

    @override_settings(ERP_KI_AKTIV=False)
    def test_notschalter_verhindert_test(self):
        ok, meldung = dienste.verbindung_testen(self.openai, self.admin)
        self.assertFalse(ok)
        self.assertIn("ERP_KI_AKTIV", meldung)
        self.post.assert_not_called()


class FreigabeTests(Basis):
    def test_anfrage_an_standardanbieter(self):
        erg = dienste.anfragen(FRAGE, kategorien=[K.HILFE], zweck="Hilfe", benutzer=self.admin)
        self.assertEqual((erg.text, erg.anbieter), ("OK", "Ollama lokal"))
        p = KiProtokoll.objects.get(pk=erg.protokoll_id)
        self.assertEqual((p.status, p.kategorien, p.zeichen_gesendet, p.zeichen_empfangen),
                         ("OK", [K.HILFE], sum(len(n.inhalt) for n in FRAGE), 2))
        werte = " ".join(str(v) for v in KiProtokoll.objects.filter(pk=p.pk).values().first().values())
        self.assertNotIn("Artikel an", werte)  # kein Anfrageinhalt im Protokoll

    def test_nicht_freigegebene_kategorie_wird_abgelehnt_und_protokolliert(self):
        with self.assertRaises(dienste.KiNichtErlaubt):
            dienste.anfragen(FRAGE, kategorien=[K.FINANZEN], zweck="Analyse", benutzer=self.admin)
        self.post.assert_not_called()
        p = KiProtokoll.objects.get()
        self.assertEqual((p.status, p.kategorien, p.anfrage_sha256, p.zeichen_gesendet), ("ABGELEHNT", [K.FINANZEN],
                                                                                        "", 0))

    def test_vorgegebener_anbieter_ohne_kategorie(self):
        with self.assertRaises(dienste.KiNichtErlaubt) as ctx:
            dienste.anfragen(FRAGE, kategorien=[K.LAGER], zweck="Lager", anbieter=self.ollama)
        self.assertIn("Lager", str(ctx.exception))
        self.assertEqual(KiProtokoll.objects.get().anbieter, self.ollama)
        self.post.assert_not_called()

    def test_anbieterwahl_standard_sonst_erster_passender(self):
        KiAnbieter.objects.filter(pk=self.openai.pk).update(aktiv=True, letzter_test_ok=True)
        self.assertEqual(dienste.anbieter_fuer([K.HILFE]), self.ollama)
        self.assertEqual(dienste.anbieter_fuer([K.BELEGE]).pk, self.openai.pk)
        self.assertIsNone(dienste.anbieter_fuer([K.FINANZEN]))
        self.assertTrue(dienste.verfuegbar([K.BELEGE]))
        self.assertFalse(dienste.verfuegbar([K.FINANZEN]))
        self.assertFalse(dienste.verfuegbar(["GIBTSNICHT"]))

    def test_unbekannte_kategorie_und_pflichtangaben(self):
        with self.assertRaises(ValueError):
            dienste.anfragen(FRAGE, kategorien=["GIBTSNICHT"], zweck="x")
        with self.assertRaises(ValueError):
            dienste.anfragen(FRAGE, kategorien=[K.HILFE], zweck="")
        with self.assertRaises(ValueError):
            dienste.anfragen(FRAGE, kategorien=[K.TEST], zweck="x")
        with self.assertRaises(ValueError):
            Nachricht("tool", "x")

    @override_settings(ERP_KI_MAX_ZEICHEN=20)
    def test_groessengrenze(self):
        with self.assertRaises(dienste.KiNichtErlaubt):
            dienste.anfragen(FRAGE, kategorien=[K.HILFE], zweck="Hilfe")
        self.post.assert_not_called()
        self.assertEqual(KiProtokoll.objects.get().status, "ABGELEHNT")

    def test_kein_anbieter(self):
        KiAnbieter.objects.update(aktiv=False)
        with self.assertRaises(dienste.KiNichtVerfuegbar):
            dienste.anfragen(FRAGE, kategorien=[K.HILFE], zweck="Hilfe")
        self.assertFalse(dienste.verfuegbar())
        self.post.assert_not_called()

    @override_settings(ERP_KI_AKTIV=False)
    def test_notschalter(self):
        self.assertFalse(dienste.verfuegbar([K.HILFE]))
        with self.assertRaises(dienste.KiNichtVerfuegbar):
            dienste.anfragen(FRAGE, kategorien=[K.HILFE], zweck="Hilfe")
        self.post.assert_not_called()


class ValidierungTests(Basis):
    def pruefen(self, **kw):
        werte = {"name": "Neu", "art": KiAnbieter.Art.OPENAI, "modell": "m", "api_schluessel": "k",
                 "verarbeitungsort": KiAnbieter.Ort.EU}
        werte.update(kw)
        KiAnbieter(**werte).full_clean()

    def fehlerfelder(self, **kw):
        with self.assertRaises(ValidationError) as ctx:
            self.pruefen(**kw)
        return set(ctx.exception.message_dict)

    def test_gueltige_konfigurationen(self):
        self.pruefen()
        self.pruefen(art=KiAnbieter.Art.OLLAMA, api_schluessel="", verarbeitungsort=KiAnbieter.Ort.LOKAL,
                     basis_url="http://192.168.1.20:11434", datenkategorien=[K.PERSONAL])
        self.pruefen(art=KiAnbieter.Art.AZURE_OPENAI, basis_url="https://firma.openai.azure.com",
                     datenkategorien=[K.BELEGE], avv_geprueft=True)
        self.pruefen(art=KiAnbieter.Art.OPENAI, api_schluessel="", basis_url="http://lmstudio:1234/v1",
                     verarbeitungsort=KiAnbieter.Ort.LOKAL)

    def test_personaldaten_nur_lokal(self):
        self.assertIn("datenkategorien", self.fehlerfelder(datenkategorien=[K.PERSONAL], avv_geprueft=True))

    def test_personenbezogen_extern_nur_mit_avv(self):
        self.assertIn("avv_geprueft", self.fehlerfelder(datenkategorien=[K.PARTNER]))
        self.pruefen(datenkategorien=[K.ARTIKEL, K.LAGER])  # nicht personenbezogen → ohne AVV erlaubt

    def test_http_extern_und_lokal_mit_externer_adresse(self):
        self.assertIn("basis_url", self.fehlerfelder(basis_url="http://api.example.com/v1"))
        self.assertIn("verarbeitungsort", self.fehlerfelder(basis_url="https://api.example.com/v1",
                                                            verarbeitungsort=KiAnbieter.Ort.LOKAL))
        self.assertIn("verarbeitungsort", self.fehlerfelder(verarbeitungsort=KiAnbieter.Ort.LOKAL))  # openai.com

    def test_azure_und_schluesselpflicht(self):
        self.assertIn("basis_url", self.fehlerfelder(art=KiAnbieter.Art.AZURE_OPENAI))
        self.assertIn("api_schluessel", self.fehlerfelder(api_schluessel=""))
        self.assertIn("schluessel_env", self.fehlerfelder(schluessel_env="BÖSE-NAME"))
        self.assertIn("datenkategorien", self.fehlerfelder(datenkategorien=[K.TEST]))

    def test_nur_ein_standard(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            KiAnbieter.objects.filter(pk=self.openai.pk).update(standard=True)


class AusfallTests(Basis):
    def test_ausfall_wirft_kifehler_und_sperrt_kurzzeitig(self):
        self.post.side_effect = requests.Timeout()
        with self.assertRaises(dienste.KiNichtVerfuegbar) as ctx:
            dienste.anfragen(FRAGE, kategorien=[K.HILFE], zweck="Hilfe")
        self.assertIn("Zeitüberschreitung", str(ctx.exception))
        self.assertEqual(self.post.call_count, 1)
        self.assertTrue(dienste.gesperrt(self.ollama))
        self.assertFalse(dienste.verfuegbar([K.HILFE]))
        with self.assertRaises(dienste.KiNichtVerfuegbar) as ctx:
            dienste.anfragen(FRAGE, kategorien=[K.HILFE], zweck="Hilfe")
        self.assertIn("vorübergehend gestört", str(ctx.exception))
        self.assertEqual(self.post.call_count, 1)  # kein erneutes Warten auf den toten Dienst
        p = KiProtokoll.objects.get()
        self.assertEqual(p.status, "FEHLER")

    def test_dauerhafter_fehler_sperrt_nicht(self):
        self.post.return_value = antwort(404, {"error": "model not found"})
        with self.assertRaises(dienste.KiNichtVerfuegbar):
            dienste.anfragen(FRAGE, kategorien=[K.HILFE], zweck="Hilfe")
        self.assertFalse(dienste.gesperrt(self.ollama))

    def test_erfolgreicher_test_hebt_sperre_auf(self):
        dienste._sperren(self.ollama, "gestört")
        dienste.verbindung_testen(self.ollama, self.admin)
        self.assertFalse(dienste.gesperrt(self.ollama))

    def test_erp_seiten_laufen_bei_anbieterausfall(self):
        self.post.side_effect = requests.ConnectionError()
        dienste._sperren(self.ollama, "gestört")
        self.client.force_login(self.admin)
        for url in (reverse("core:dashboard"), reverse("ki:index"), reverse("ki:protokoll")):
            self.assertEqual(self.client.get(url).status_code, 200, url)
        self.assertContains(self.client.get(reverse("ki:index")), "gestört")
        self.post.assert_not_called()  # Seitenaufrufe lösen keine KI-Anfragen aus


class ProtokollTests(Basis):
    def eintrag(self):
        return dienste._protokoll(self.ollama, self.admin, "Test", [K.HILFE], KiProtokoll.Status.OK, "", FRAGE)

    def test_save_auf_vorhandenem_eintrag_wirft(self):
        p = self.eintrag()
        p.zweck = "geändert"
        with self.assertRaises(ValidationError):
            p.save()

    def test_trigger_verhindert_update_und_delete(self):
        p = self.eintrag()
        for sql in ("UPDATE ki_kiprotokoll SET zweck = 'x' WHERE id = %s", "DELETE FROM ki_kiprotokoll WHERE id = %s"):
            with self.subTest(sql), self.assertRaises(Exception), transaction.atomic():
                with connection.cursor() as cur:
                    cur.execute(sql, [p.pk])
        self.assertEqual(KiProtokoll.objects.get(pk=p.pk).zweck, "Test")


class OberflaecheTests(Basis):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.admin)

    def formdaten(self, a, **kw):
        daten = {"name": a.name, "art": a.art, "basis_url": a.basis_url, "modell": a.modell,
                 "api_version": a.api_version, "organisation": a.organisation, "api_schluessel": "",
                 "schluessel_env": a.schluessel_env, "verarbeitungsort": a.verarbeitungsort,
                 "datenkategorien": a.datenkategorien, "timeout": a.timeout, "max_tokens": a.max_tokens}
        if a.avv_geprueft:
            daten["avv_geprueft"] = "on"
        if a.standard:
            daten["standard"] = "on"
        daten.update(kw)
        return daten

    def test_anlegen_ist_inaktiv_und_schluessel_nicht_im_html(self):
        self.assertNotContains(self.client.get(reverse("ki:anbieter_neu")), 'name="schluessel_loeschen"')
        self.assertContains(self.client.get(reverse("ki:anbieter_bearbeiten", args=[self.openai.pk])),
                            'name="schluessel_loeschen"')
        r = self.client.post(reverse("ki:anbieter_neu"), {
            "name": "Azure Prod", "art": "AZURE_OPENAI", "basis_url": "https://firma.openai.azure.com",
            "modell": "gpt-4o", "api_version": "2024-10-21", "api_schluessel": "azure-geheim-123",
            "verarbeitungsort": "EU", "datenkategorien": [K.HILFE], "timeout": 30, "max_tokens": 1024})
        self.assertRedirects(r, reverse("ki:index"))
        a = KiAnbieter.objects.get(name="Azure Prod")
        self.assertFalse(a.aktiv)
        self.assertEqual(a.api_schluessel, "azure-geheim-123")
        html = self.client.get(reverse("ki:anbieter_bearbeiten", args=[a.pk])).content.decode()
        self.assertNotIn("azure-geheim-123", html)
        self.assertNotIn(krypto.PRAEFIX, html)

    def test_leeres_schluesselfeld_behaelt_wert_und_aenderung_hebt_freigabe_auf(self):
        a = self.openai
        KiAnbieter.objects.filter(pk=a.pk).update(aktiv=True, letzter_test_ok=True)
        # nur Datenschutz-Notiz geändert → Freigabe bleibt, Schlüssel bleibt
        self.client.post(reverse("ki:anbieter_bearbeiten", args=[a.pk]),
                         self.formdaten(a, datenschutz_hinweis="AVV vom 01.12.2026"))
        a = self.neu_laden(a)
        self.assertTrue(a.aktiv)
        self.assertEqual(a.api_schluessel, SCHLUESSEL)
        # Modell geändert → Freigabe und Testergebnis verfallen
        r = self.client.post(reverse("ki:anbieter_bearbeiten", args=[a.pk]), self.formdaten(a, modell="gpt-4o"),
                             follow=True)
        a = self.neu_laden(a)
        self.assertFalse(a.aktiv)
        self.assertIsNone(a.letzter_test_ok)
        self.assertContains(r, "deaktiviert")
        # neuer Schlüssel → ebenfalls neue Prüfung; löschen per Haken
        self.client.post(reverse("ki:anbieter_bearbeiten", args=[a.pk]),
                         self.formdaten(a, schluessel_env="ERP_KI_OPENAI_KEY", schluessel_loeschen="on"))
        self.assertEqual(self.neu_laden(a).api_schluessel, "")

    def test_formular_lehnt_personenbezug_ohne_avv_ab(self):
        a = self.openai
        r = self.client.post(reverse("ki:anbieter_bearbeiten", args=[a.pk]),
                             {**self.formdaten(a, datenkategorien=[K.PARTNER]), "avv_geprueft": ""})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Auftragsverarbeitung")
        self.assertEqual(self.neu_laden(a).datenkategorien, [K.HILFE, K.BELEGE])

    def test_standard_wird_umgesetzt(self):
        a = self.openai
        self.client.post(reverse("ki:anbieter_bearbeiten", args=[a.pk]), self.formdaten(a, standard="on"))
        self.assertTrue(self.neu_laden(a).standard)
        self.assertFalse(self.neu_laden(self.ollama).standard)

    def test_test_freigeben_deaktivieren_ueber_oberflaeche(self):
        self.post.return_value = openai_ok()
        pk = self.openai.pk
        r = self.client.post(reverse("ki:anbieter_freigeben", args=[pk]), follow=True)
        self.assertContains(r, "erst nach erfolgreichem Verbindungstest")
        self.assertFalse(KiAnbieter.objects.get(pk=pk).aktiv)
        r = self.client.post(reverse("ki:anbieter_test", args=[pk]), follow=True)
        self.assertContains(r, "Verbindung erfolgreich")
        self.client.post(reverse("ki:anbieter_freigeben", args=[pk]))
        self.assertTrue(KiAnbieter.objects.get(pk=pk).aktiv)
        self.client.post(reverse("ki:anbieter_deaktivieren", args=[pk]))
        self.assertFalse(KiAnbieter.objects.get(pk=pk).aktiv)
        self.assertEqual(self.client.get(reverse("ki:anbieter_test", args=[pk])).status_code, 405)

    def test_loeschen_mit_protokoll_deaktiviert(self):
        dienste.anfragen(FRAGE, kategorien=[K.HILFE], zweck="Hilfe")
        self.client.post(reverse("ki:anbieter_loeschen", args=[self.ollama.pk]))
        self.assertFalse(KiAnbieter.objects.get(pk=self.ollama.pk).aktiv)
        self.client.post(reverse("ki:anbieter_loeschen", args=[self.openai.pk]))
        self.assertFalse(KiAnbieter.objects.filter(pk=self.openai.pk).exists())

    def test_protokoll_filter(self):
        dienste.anfragen(FRAGE, kategorien=[K.HILFE], zweck="Hilfe-Assistent")
        with self.assertRaises(dienste.KiNichtErlaubt):
            dienste.anfragen(FRAGE, kategorien=[K.FINANZEN], zweck="Finanzanalyse")
        r = self.client.get(reverse("ki:protokoll"), {"status": "ABGELEHNT"})
        self.assertContains(r, "Finanzanalyse")
        self.assertNotContains(r, "Hilfe-Assistent")
        r = self.client.get(reverse("ki:protokoll"), {"q": "Hilfe"})
        self.assertContains(r, "Hilfe-Assistent")

    def test_abfragebudget(self):
        for i in range(5):
            KiAnbieter.objects.create(name=f"Ollama {i}", modell="m", datenkategorien=[K.HILFE])
            dienste.anfragen(FRAGE, kategorien=[K.HILFE], zweck=f"Lauf {i}")
        for url in (reverse("ki:index"), reverse("ki:protokoll"), reverse("ki:protokoll") + "?status=OK",
                    reverse("ki:anbieter_bearbeiten", args=[self.openai.pk])):
            self.client.get(url)
            with CaptureQueriesContext(connection) as ctx:
                self.assertEqual(self.client.get(url).status_code, 200, url)
            self.assertLessEqual(len(ctx.captured_queries), BUDGET_QUERIES_LISTE, url)


class RechteTests(Basis):
    def benutzer(self, name, profil=None, rechte=None):
        u = User.objects.create_user(name, password="x")
        if profil:
            Rolle.objects.get(name=profil).benutzer.add(u)
        if rechte:
            modulrechte_setzen(u, rechte)
        return User.objects.get(pk=u.pk)

    def test_lesen_ohne_einrichtung(self):
        u = self.benutzer("leser", rechte={"ki": ["lesen"]})
        self.client.force_login(u)
        r = self.client.get(reverse("ki:index"))
        self.assertEqual(r.status_code, 200)
        self.assertNotContains(r, reverse("ki:anbieter_neu"))
        self.assertEqual(self.client.get(reverse("ki:protokoll")).status_code, 200)
        self.assertEqual(self.client.get(reverse("ki:anbieter_neu")).status_code, 403)
        for name in ("anbieter_test", "anbieter_freigeben", "anbieter_deaktivieren", "anbieter_loeschen"):
            self.assertEqual(self.client.post(reverse(f"ki:{name}", args=[self.ollama.pk])).status_code, 403, name)
        self.post.assert_not_called()
        self.assertTrue(KiAnbieter.objects.get(pk=self.ollama.pk).aktiv)

    def test_ohne_recht(self):
        self.client.force_login(self.benutzer("vk", profil="Vertrieb"))
        self.assertEqual(self.client.get(reverse("ki:index")).status_code, 403)
        self.assertEqual(self.client.get(reverse("ki:protokoll")).status_code, 403)

    def test_profile(self):
        codes = list(Modul.objects.values_list("code", flat=True))
        self.assertNotIn("ki", standardrechte("Nur Lesen", codes))
        self.assertEqual(standardrechte("Leitung", codes).get("ki"), ["lesen"])
        self.assertIn("freigeben", standardrechte("Administrator", codes)["ki"])
        for profil in ("Vertrieb", "Buchhaltung", "Produktion", "Lagerist", "Betriebsrat", "Terminal"):
            self.assertNotIn("ki", standardrechte(profil, codes), profil)
        leitung = self.benutzer("chef", profil="Leitung")
        self.assertTrue(hat_recht(leitung, "ki"))
        self.assertFalse(hat_recht(leitung, "ki", "freigeben"))

    def test_modul_registriert(self):
        m = Modul.objects.get(code="ki")
        self.assertEqual(m.url_name, "ki:index")
