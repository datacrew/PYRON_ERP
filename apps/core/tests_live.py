"""Tests Live-Signale/WebSockets (UI-Modernisierung, Punkt 2): Origin, Anmeldung, Rechte, Signale ohne Inhalte."""
import asyncio
import json
from unittest import mock

import psycopg2
from asgiref.sync import async_to_sync
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import connection, connections
from django.test import Client, TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from apps.core import live, ws
from apps.core.models import Rolle
from apps.core.rechte import modulrechte_setzen

User = get_user_model()


class OriginTests(TestCase):
    @override_settings(ALLOWED_HOSTS=["erp.example.de"], CSRF_TRUSTED_ORIGINS=["https://extern.example.de"])
    def test_origin_pruefung(self):
        self.assertTrue(ws.origin_erlaubt("https://erp.example.de", "erp.example.de"))
        self.assertTrue(ws.origin_erlaubt("https://extern.example.de", "erp.example.de"))
        self.assertFalse(ws.origin_erlaubt("https://boese.example.com", "erp.example.de"))
        self.assertFalse(ws.origin_erlaubt("https://erp.example.de", "boese.example.com"))  # Host nicht erlaubt
        self.assertFalse(ws.origin_erlaubt("https://boese.example.com", "boese.example.com"))
        self.assertFalse(ws.origin_erlaubt("", "erp.example.de"))
        self.assertFalse(ws.origin_erlaubt("null", "erp.example.de"))
        self.assertFalse(ws.origin_erlaubt("file://x", "erp.example.de"))

    def test_signalfilter_nach_rechten(self):
        recht = {"benutzer": 5, "hallenmonitor": False, "benachrichtigung": True, "jobs_alle": False}
        self.assertIsNone(ws.fuer_client({"typ": "hallenmonitor"}, recht))
        self.assertEqual(ws.fuer_client({"typ": "benachrichtigung", "benutzer": 5}, recht), {"typ": "benachrichtigung"})
        self.assertIsNone(ws.fuer_client({"typ": "benachrichtigung", "benutzer": 6}, recht))
        self.assertEqual(ws.fuer_client({"typ": "job", "id": 3, "benutzer": 5, "status": "LAEUFT"}, recht),
                         {"typ": "job", "id": 3, "status": "LAEUFT"})
        self.assertIsNone(ws.fuer_client({"typ": "job", "id": 3, "benutzer": 6}, recht))
        self.assertIsNone(ws.fuer_client({"typ": "unbekannt"}, recht))
        recht.update(hallenmonitor=True, jobs_alle=True)
        self.assertEqual(ws.fuer_client({"typ": "hallenmonitor", "x": "geheim"}, recht), {"typ": "hallenmonitor"})
        self.assertIsNotNone(ws.fuer_client({"typ": "job", "id": 3, "benutzer": 6}, recht))


class SendenTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user("liveuser", password="x")

    def _notify_abfragen(self, ctx):
        return [q["sql"] for q in ctx.captured_queries if "pg_notify" in q["sql"]]

    def test_in_tests_standardmaessig_aus(self):
        with CaptureQueriesContext(connection) as ctx:
            live.senden("hallenmonitor")
        self.assertEqual(self._notify_abfragen(ctx), [])

    @override_settings(ERP_LIVE_AKTIV=True)
    def test_signale_klein_und_ohne_inhalte(self):
        from apps.core.events import veroeffentlichen

        with CaptureQueriesContext(connection) as ctx:
            veroeffentlichen("benachrichtigungen.neu", empfaenger=self.user, anzahl=3)
            live.senden("hallenmonitor")
            live.senden("unbekannt", geheim="x")
        sql = self._notify_abfragen(ctx)
        self.assertEqual(len(sql), 2)
        self.assertIn(f'{{"typ":"benachrichtigung","benutzer":{self.user.pk}}}', sql[0])
        self.assertIn('{"typ":"hallenmonitor"}', sql[1])

    @override_settings(ERP_LIVE_AKTIV=True)
    def test_modellaenderung_loest_hallenmonitor_aus(self):
        from apps.hallenmonitor.models import Produktionslinie

        if not any(m.endswith("Monitor") for m in live.HALLENMONITOR_MODELLE):
            self.skipTest("kein Monitor-Modell")
        call_command("erp_grunddaten", verbosity=0)
        linie = Produktionslinie.objects.create(code="LIVE", bezeichnung="Live")
        from apps.hallenmonitor.models import Monitor

        with CaptureQueriesContext(connection) as ctx:
            Monitor.objects.create(code="live-mon", bezeichnung="Live", linie=linie)
        self.assertTrue(any('"typ":"hallenmonitor"' in s for s in self._notify_abfragen(ctx)))

    @override_settings(ERP_LIVE_AKTIV=True)
    def test_jobfortschritt_sendet_signal(self):
        from apps.jobs.models import Job
        from apps.jobs.queue import JobKontext

        job = Job.objects.create(typ="test", titel="T", erstellt_von=self.user, status=Job.Status.LAEUFT)
        with CaptureQueriesContext(connection) as ctx:
            JobKontext(job).fortschritt(40, "läuft")
        sql = self._notify_abfragen(ctx)
        self.assertEqual(len(sql), 1)
        self.assertIn(f'"id":{job.pk}', sql[0])
        self.assertNotIn("läuft", sql[0])  # Fortschrittstext (Inhalt) wird nicht gesendet


class WebSocketTests(TestCase):
    """Verbindungsaufbau über die ASGI-Anwendung mit echtem Sitzungscookie (Rechte, Origin, Anmeldung)."""

    @classmethod
    def setUpTestData(cls):
        call_command("erp_grunddaten", verbosity=0)
        cls.mit = User.objects.create_user("wsmit", password="x")
        rolle = Rolle.objects.create(name="WS-Monitor")
        modulrechte_setzen(rolle, {"hallenmonitor": ["lesen"], "benachrichtigungen": ["lesen"]})
        cls.mit.groups.add(rolle)
        cls.ohne = User.objects.create_user("wsohne", password="x")

    def _cookie(self, user):
        c = Client()
        c.force_login(user)
        return c.cookies[settings.SESSION_COOKIE_NAME].value

    def _verbinden(self, cookie=None, origin="http://testserver", pfad="/ws/live/", signale=()):
        kopf = [(b"host", b"testserver")]
        if origin:
            kopf.append((b"origin", origin.encode()))
        if cookie:
            kopf.append((b"cookie", f"{settings.SESSION_COOKIE_NAME}={cookie}".encode()))
        scope = {"type": "websocket", "path": pfad, "headers": kopf}
        gesendet = []

        async def ablauf():
            eingang = asyncio.Queue()
            await eingang.put({"type": "websocket.connect"})

            async def receive():
                return await eingang.get()

            async def send(m):
                gesendet.append(m)
                if m["type"] == "websocket.send" and json.loads(m["text"])["typ"] == "hallo":
                    for s in signale:
                        ws.verteiler.verteilen(json.dumps(s))
                    await asyncio.sleep(0.05)
                    await eingang.put({"type": "websocket.disconnect", "code": 1000})

            with mock.patch.object(ws.verteiler, "starten"):
                await asyncio.wait_for(ws.websocket(scope, receive, send), 5)

        async_to_sync(ablauf)()
        return gesendet

    @override_settings(ALLOWED_HOSTS=["testserver"])
    def test_angemeldet_mit_rechten_erhaelt_nur_eigene_signale(self):
        m = self._verbinden(self._cookie(self.mit), signale=[
            {"typ": "hallenmonitor"}, {"typ": "benachrichtigung", "benutzer": self.mit.pk},
            {"typ": "benachrichtigung", "benutzer": self.ohne.pk}, {"typ": "job", "id": 9, "benutzer": self.ohne.pk}])
        self.assertEqual(m[0]["type"], "websocket.accept")
        texte = [json.loads(x["text"]) for x in m if x["type"] == "websocket.send"]
        self.assertEqual([t["typ"] for t in texte], ["hallo", "hallenmonitor", "benachrichtigung"])
        self.assertFalse(ws.verteiler.clients)

    @override_settings(ALLOWED_HOSTS=["testserver"])
    def test_ohne_modulrecht_keine_hallenmonitor_signale(self):
        m = self._verbinden(self._cookie(self.ohne), signale=[{"typ": "hallenmonitor"}])
        self.assertEqual([json.loads(x["text"])["typ"] for x in m if x["type"] == "websocket.send"], ["hallo"])

    @override_settings(ALLOWED_HOSTS=["testserver"])
    def test_ablehnung_ohne_anmeldung_falscher_origin_pfad(self):
        self.assertEqual(self._verbinden(None), [{"type": "websocket.close", "code": 4401}])
        self.assertEqual(self._verbinden("ungueltig"), [{"type": "websocket.close", "code": 4401}])
        cookie = self._cookie(self.mit)
        self.assertEqual(self._verbinden(cookie, origin="https://boese.example.com"),
                         [{"type": "websocket.close", "code": 4403}])
        self.assertEqual(self._verbinden(cookie, origin=None), [{"type": "websocket.close", "code": 4403}])
        self.assertEqual(self._verbinden(cookie, pfad="/ws/anders/"), [{"type": "websocket.close", "code": 4404}])

    def test_status_endpunkt(self):
        gesendet = []

        async def send(m):
            gesendet.append(m)

        async_to_sync(ws.anwendung)({"type": "http", "path": "/ws/status"}, None, send)
        self.assertEqual(gesendet[0]["status"], 200)
        self.assertTrue(json.loads(gesendet[1]["body"])["ok"])

    def test_basisvorlage_und_hallenmonitor_binden_live_skript_ein(self):
        self.client.force_login(self.mit)
        r = self.client.get(reverse("core:dashboard"))
        self.assertContains(r, 'data-live="/ws/live/"')
        self.assertContains(r, "js/erp-live.js")
        with override_settings(ERP_WS_URL=""):
            self.assertNotContains(self.client.get(reverse("core:dashboard")), "data-live=")


class ListenNotifyTests(TestCase):
    """Echter Weg über PostgreSQL: NOTIFY aus einer anderen Verbindung erreicht den Verteiler (LISTEN)."""

    def test_notify_erreicht_verbundenen_client(self):
        params = connections["default"].get_connection_params()
        params.pop("cursor_factory", None)
        empfangen = []

        class FakeClient:
            recht = {"benutzer": 1, "hallenmonitor": True, "benachrichtigung": True, "jobs_alle": False}

            def einreihen(self, n):
                empfangen.append(n)

        async def ablauf():
            v = ws.Verteiler()
            v.clients.add(FakeClient())
            v.starten()
            for _ in range(50):
                if v.verbunden:
                    break
                await asyncio.sleep(0.1)
            self.assertTrue(v.verbunden)
            sender = psycopg2.connect(**params)
            sender.autocommit = True
            with sender.cursor() as cur:
                cur.execute("SELECT pg_notify(%s, %s)", [live.KANAL, '{"typ":"hallenmonitor"}'])
                cur.execute("SELECT pg_notify(%s, %s)", [live.KANAL, '{"typ":"benachrichtigung","benutzer":2}'])
            sender.close()
            for _ in range(50):
                if empfangen:
                    break
                await asyncio.sleep(0.1)
            await asyncio.sleep(0.2)
            await v.stoppen()

        asyncio.run(ablauf())
        self.assertEqual(empfangen, [{"typ": "hallenmonitor"}])
