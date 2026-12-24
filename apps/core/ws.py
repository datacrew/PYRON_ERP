"""WebSocket-Endpunkt für Live-Signale (UI-Modernisierung, Punkt 2) – reine ASGI-Anwendung ohne Channels.

Läuft als **eigener, optionaler Prozess** neben gunicorn (``uvicorn config.asgi_ws:application --port 8001``);
der Reverse-Proxy leitet nur ``/ws/`` dorthin. gunicorn/WSGI bleibt unverändert.

Ablauf
------
1. Ein Lauscher je Prozess hält eine eigene PostgreSQL-Verbindung mit ``LISTEN erp_live`` (siehe ``live.py``)
   und baut sie bei Abbruch mit wachsender Wartezeit neu auf.
2. Browser verbinden sich mit ``/ws/live/``. Geprüft werden:
   - **Origin**: muss zur angefragten Adresse passen (gleicher Host) und in ``ALLOWED_HOSTS`` liegen, oder
     ausdrücklich in ``CSRF_TRUSTED_ORIGINS`` stehen (Schutz gegen Cross-Site-WebSocket-Hijacking),
   - **Anmeldung** über das normale Django-Sitzungscookie (inkl. Prüfung des Sitzungs-Hashes),
   - **Modulrechte**: Hallenmonitor-Signale nur mit Leserecht „hallenmonitor", Benachrichtigungen nur an den
     Empfänger (mit Leserecht „benachrichtigungen"), Auftragsfortschritt nur an den Ersteller bzw. mit
     Leserecht „jobs".
   Sitzung und Rechte werden alle ``ERP_WS_PRUEFINTERVALL`` Sekunden erneut geprüft (Abmeldung → Verbindung zu).
3. Weitergereicht werden nur Signale ohne Inhalte, z. B. ``{"typ": "job", "id": 12}``.

Schließcodes: 4401 nicht angemeldet/abgemeldet, 4403 Origin unzulässig, 4404 unbekannter Pfad,
1013 Verbindungsgrenze erreicht.
"""
import asyncio
import json
import logging
import time
from http.cookies import SimpleCookie
from types import SimpleNamespace
from urllib.parse import urlsplit

from asgiref.sync import sync_to_async
from django.conf import settings

logger = logging.getLogger("apps.core.ws")

PFAD = "/ws/live/"
STATUS_PFAD = "/ws/status"
PING_SEKUNDEN = 30


# ---------------------------------------------------------------- Prüfungen (synchron, testbar)

def _kopfzeilen(scope):
    return {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers", [])}


def origin_erlaubt(origin, host):
    """Origin muss zum Host passen und erlaubt sein – oder ausdrücklich als vertrauenswürdig eingetragen sein."""
    from django.http.request import split_domain_port, validate_host

    if not origin or origin == "null":
        return False
    if origin.rstrip("/") in [o.rstrip("/") for o in getattr(settings, "CSRF_TRUSTED_ORIGINS", [])]:
        return True
    teile = urlsplit(origin)
    if teile.scheme not in ("http", "https") or not teile.netloc or not host:
        return False
    if teile.netloc.lower() != host.lower():
        return False
    domain, _port = split_domain_port(host)
    erlaubt = list(settings.ALLOWED_HOSTS)
    if settings.DEBUG and not erlaubt:
        erlaubt = [".localhost", "127.0.0.1", "[::1]"]
    return bool(domain) and validate_host(domain, erlaubt)


def _host(kopf):
    if getattr(settings, "USE_X_FORWARDED_HOST", False) and kopf.get("x-forwarded-host"):
        return kopf["x-forwarded-host"].split(",")[0].strip()
    return kopf.get("host", "")


def berechtigung_laden(session_key):
    """Benutzer zur Sitzung + Abo-Rechte. ``None`` = nicht (mehr) angemeldet."""
    from importlib import import_module

    from django.contrib.auth import get_user

    from .permissions import hat_recht

    _verbindungen_pflegen()
    try:
        if not session_key:
            return None
        store = import_module(settings.SESSION_ENGINE).SessionStore(session_key)
        user = get_user(SimpleNamespace(session=store))
        if not user.is_authenticated or not user.is_active:
            return None
        return {
            "benutzer": user.pk,
            "hallenmonitor": hat_recht(user, "hallenmonitor"),
            "benachrichtigung": hat_recht(user, "benachrichtigungen"),
            "jobs_alle": hat_recht(user, "jobs", "lesen"),
        }
    finally:
        _verbindungen_pflegen()


def _verbindungen_pflegen():
    """Veraltete DB-Verbindungen schließen (langlebiger Prozess) – nie innerhalb einer Transaktion (Tests)."""
    from django.db import connections

    for conn in connections.all(initialized_only=True):
        if not conn.in_atomic_block:
            conn.close_if_unusable_or_obsolete()


def fuer_client(signal, recht):
    """Signal → Nachricht an diesen Client (ohne Benutzerkennung) oder ``None``, wenn nicht berechtigt."""
    typ = signal.get("typ")
    if typ == "hallenmonitor" and recht["hallenmonitor"]:
        return {"typ": "hallenmonitor"}
    if typ == "benachrichtigung" and recht["benachrichtigung"] and signal.get("benutzer") == recht["benutzer"]:
        return {"typ": "benachrichtigung"}
    if typ == "job" and isinstance(signal.get("id"), int) and (
            recht["jobs_alle"] or signal.get("benutzer") == recht["benutzer"]):
        return {"typ": "job", "id": signal["id"], "status": str(signal.get("status", ""))[:20]}
    return None


# ---------------------------------------------------------------- Lauscher (PostgreSQL LISTEN)

class Verteiler:
    def __init__(self):
        self.clients = set()
        self.task = None
        self.verbunden = False

    def starten(self):
        if self.task is None or self.task.done():
            self.task = asyncio.get_running_loop().create_task(self._lauschen())

    async def stoppen(self):
        if self.task:
            self.task.cancel()
            try:
                await self.task
            except (asyncio.CancelledError, Exception):
                pass

    @staticmethod
    def _verbinden():
        import psycopg2
        from django.db import connections

        from .live import KANAL

        params = connections["default"].get_connection_params()
        params.pop("cursor_factory", None)
        conn = psycopg2.connect(**params)
        conn.set_session(autocommit=True)
        with conn.cursor() as cur:
            cur.execute(f"LISTEN {KANAL}")
        return conn

    async def _lauschen(self):
        loop = asyncio.get_running_loop()
        warten = 1
        while True:
            conn = None
            try:
                conn = await asyncio.to_thread(self._verbinden)
                self.verbunden, warten = True, 1
                logger.info("WebSocket-Verteiler lauscht auf PostgreSQL")
                eingang = asyncio.Queue()

                def lesbar():
                    try:
                        conn.poll()
                    except Exception as exc:  # Verbindung weg → Neuaufbau
                        eingang.put_nowait(exc)
                        return
                    while conn.notifies:
                        eingang.put_nowait(conn.notifies.pop(0).payload)

                loop.add_reader(conn.fileno(), lesbar)
                try:
                    while True:
                        try:
                            eintrag = await asyncio.wait_for(eingang.get(), PING_SEKUNDEN * 2)
                        except asyncio.TimeoutError:
                            with conn.cursor() as cur:  # Lebenszeichen der DB-Verbindung prüfen
                                cur.execute("SELECT 1")
                            lesbar()
                            continue
                        if isinstance(eintrag, Exception):
                            raise eintrag
                        self.verteilen(eintrag)
                finally:
                    loop.remove_reader(conn.fileno())
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.warning("WebSocket-Verteiler: PostgreSQL-Verbindung unterbrochen, neuer Versuch in %s s",
                               warten, exc_info=True)
            finally:
                self.verbunden = False
                if conn is not None:
                    try:
                        conn.close()
                    except Exception:
                        pass
            await asyncio.sleep(warten)
            warten = min(warten * 2, 60)

    def verteilen(self, nutzlast):
        try:
            signal = json.loads(nutzlast)
        except (TypeError, ValueError):
            return
        if not isinstance(signal, dict):
            return
        for client in list(self.clients):
            nachricht = fuer_client(signal, client.recht)
            if nachricht is not None:
                client.einreihen(nachricht)


verteiler = Verteiler()


# ---------------------------------------------------------------- Verbindung eines Browsers

class Client:
    def __init__(self, send, recht):
        self.send, self.recht = send, recht
        self.ausgang = asyncio.Queue(maxsize=50)

    def einreihen(self, nachricht):
        try:
            self.ausgang.put_nowait(nachricht)
        except asyncio.QueueFull:  # langsamer Client: ältere Signale genügen, er lädt ohnehin neu
            pass


def _session_key(kopf):
    roh = kopf.get("cookie", "")
    if not roh:
        return None
    c = SimpleCookie()
    try:
        c.load(roh)
    except Exception:
        return None
    m = c.get(settings.SESSION_COOKIE_NAME)
    return m.value if m else None


async def _schliessen_vor_annahme(send, code):
    await send({"type": "websocket.close", "code": code})


async def websocket(scope, receive, send):
    nachricht = await receive()
    if nachricht["type"] != "websocket.connect":
        return
    if scope.get("path") != PFAD:
        return await _schliessen_vor_annahme(send, 4404)
    kopf = _kopfzeilen(scope)
    if not origin_erlaubt(kopf.get("origin"), _host(kopf)):
        logger.warning("WebSocket abgelehnt: Origin %r passt nicht zu Host %r", kopf.get("origin"), _host(kopf))
        return await _schliessen_vor_annahme(send, 4403)
    if len(verteiler.clients) >= getattr(settings, "ERP_WS_MAX_VERBINDUNGEN", 2000):
        return await _schliessen_vor_annahme(send, 1013)
    session_key = _session_key(kopf)
    recht = await sync_to_async(berechtigung_laden, thread_sensitive=True)(session_key)
    if recht is None:
        return await _schliessen_vor_annahme(send, 4401)

    await send({"type": "websocket.accept"})
    client = Client(send, recht)
    verteiler.starten()
    verteiler.clients.add(client)
    pruefen_alle = getattr(settings, "ERP_WS_PRUEFINTERVALL", 300)
    naechste_pruefung = time.monotonic() + pruefen_alle
    empfang = asyncio.ensure_future(receive())
    try:
        await send({"type": "websocket.send", "text": json.dumps({"typ": "hallo", "lauscht": verteiler.verbunden})})
        while True:
            ausgang = asyncio.ensure_future(client.ausgang.get())
            fertig, _ = await asyncio.wait({empfang, ausgang}, timeout=PING_SEKUNDEN,
                                           return_when=asyncio.FIRST_COMPLETED)
            if ausgang in fertig:
                await send({"type": "websocket.send", "text": json.dumps(ausgang.result(), separators=(",", ":"))})
                while not client.ausgang.empty():  # angesammelte Signale gleich mitschicken
                    await send({"type": "websocket.send",
                                "text": json.dumps(client.ausgang.get_nowait(), separators=(",", ":"))})
            else:
                ausgang.cancel()
            if empfang in fertig:
                ein = empfang.result()
                if ein["type"] == "websocket.disconnect":
                    break
                empfang = asyncio.ensure_future(receive())  # Nachrichten des Browsers werden ignoriert
            if not fertig:
                await send({"type": "websocket.send", "text": '{"typ":"ping"}'})
            if time.monotonic() >= naechste_pruefung:
                naechste_pruefung = time.monotonic() + pruefen_alle
                neu = await sync_to_async(berechtigung_laden, thread_sensitive=True)(session_key)
                if neu is None or neu["benutzer"] != recht["benutzer"]:
                    await send({"type": "websocket.close", "code": 4401})
                    break
                client.recht = recht = neu
    except Exception as exc:  # Verbindung vom Browser getrennt o. Ä.
        if exc.__class__.__name__ not in ("ClientDisconnected", "ConnectionClosedOK", "ConnectionClosedError"):
            logger.debug("WebSocket-Verbindung beendet: %s", exc)
    finally:
        verteiler.clients.discard(client)
        empfang.cancel()


async def http(scope, receive, send):
    """Nur ``/ws/status`` (Zustandsprüfung für Betrieb/Monitoring), alles andere 404."""
    if scope.get("path") == STATUS_PFAD:
        koerper = json.dumps({"ok": True, "verbindungen": len(verteiler.clients),
                              "lauscht": verteiler.verbunden}).encode()
        status = 200
    else:
        koerper, status = b'{"ok":false}', 404
    await send({"type": "http.response.start", "status": status,
                "headers": [(b"content-type", b"application/json"), (b"cache-control", b"no-store")]})
    await send({"type": "http.response.body", "body": koerper})


async def anwendung(scope, receive, send):
    if scope["type"] == "websocket":
        return await websocket(scope, receive, send)
    if scope["type"] == "http":
        return await http(scope, receive, send)
    if scope["type"] == "lifespan":
        while True:
            m = await receive()
            if m["type"] == "lifespan.startup":
                verteiler.starten()
                await send({"type": "lifespan.startup.complete"})
            elif m["type"] == "lifespan.shutdown":
                await verteiler.stoppen()
                await send({"type": "lifespan.shutdown.complete"})
                return
