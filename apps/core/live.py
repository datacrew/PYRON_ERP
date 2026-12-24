"""Live-Signale für den Browser (UI-Modernisierung, Punkt 2) – Senderseite.

Prozessübergreifend über PostgreSQL ``LISTEN/NOTIFY``: Jeder Prozess (gunicorn-Worker, erp-worker, Kommandos)
ruft ``senden()`` auf; der optionale WebSocket-Prozess (``config/asgi_ws.py``) lauscht auf dem Kanal und reicht
das Signal an berechtigte, verbundene Browser weiter. Es gibt keinen neuen Pflichtdienst: Läuft kein
WebSocket-Prozess, ist ``NOTIFY`` ohne Zuhörer wirkungslos und die Oberfläche fragt wie bisher regelmäßig ab.

Gesendet werden **nur Signale** („es gibt etwas Neues"), nie Inhalte: ``{"typ": "hallenmonitor"}``,
``{"typ": "benachrichtigung", "benutzer": 7}``, ``{"typ": "job", "id": 12, "benutzer": 7}``. Der Browser lädt
die Daten anschließend über die bestehenden, rechtegeprüften Views.

``NOTIFY`` ist transaktional: Innerhalb einer Transaktion wird es erst beim Commit zugestellt, bei Rollback
verworfen, und identische Signale derselben Transaktion fasst PostgreSQL zu einem zusammen.
"""
import json
import logging

from django.conf import settings
from django.db import DatabaseError, connection

logger = logging.getLogger("apps.core.live")

KANAL = "erp_live"
TYPEN = {"hallenmonitor", "benachrichtigung", "job"}

# Änderungen an diesen Modellen lösen das Signal „hallenmonitor" aus (Daten der Produktions-Dashboards)
HALLENMONITOR_MODELLE = (
    "produktion.Fertigungsauftrag", "produktion.FAArbeitsgang", "produktion.Stempelung", "produktion.Rueckmeldung",
    "produktion.Fertigmeldung", "produktion.Materialentnahme", "produktion.Ausfallzeit", "produktion.Anwesenheit",
    "instandhaltung.Stoermeldung", "instandhaltung.Wartungsauftrag", "hallenmonitor.Monitor",
)


def aktiv():
    return getattr(settings, "ERP_LIVE_AKTIV", True) and connection.vendor == "postgresql"


def senden(typ, **daten):
    """Signal veröffentlichen. Fehler werden protokolliert, aber nie an den Aufrufer weitergegeben."""
    if typ not in TYPEN or not aktiv():
        return
    nutzlast = json.dumps({"typ": typ, **daten}, separators=(",", ":"), default=str)
    if len(nutzlast) > 1000:  # Schutz: Signale sind klein, PostgreSQL erlaubt max. 8000 Byte
        logger.warning("Live-Signal %s zu groß – nicht gesendet", typ)
        return
    try:
        with connection.cursor() as cur:
            cur.execute("SELECT pg_notify(%s, %s)", [KANAL, nutzlast])
    except DatabaseError:
        logger.exception("Live-Signal %s konnte nicht gesendet werden", typ)
        if connection.in_atomic_block:
            raise  # die Transaktion ist ohnehin abgebrochen – nicht verschleiern


# ---------------------------------------------------------------- Anbindung an Ereignisse und Modelle

def _hallenmonitor_geaendert(sender, **kwargs):
    if kwargs.get("raw"):
        return
    senden("hallenmonitor")


def _benachrichtigung_neu(empfaenger=None, **kwargs):
    if empfaenger is not None:
        senden("benachrichtigung", benutzer=getattr(empfaenger, "pk", empfaenger))


def anbinden():
    """Aus ``CoreConfig.ready()``: Empfänger registrieren (idempotent über dispatch_uid)."""
    from django.apps import apps
    from django.db.models.signals import post_delete, post_save

    from .events import abonnieren

    for label in HALLENMONITOR_MODELLE:
        try:
            modell = apps.get_model(label)
        except LookupError:
            continue
        post_save.connect(_hallenmonitor_geaendert, sender=modell, dispatch_uid=f"live-hm-save-{label}")
        post_delete.connect(_hallenmonitor_geaendert, sender=modell, dispatch_uid=f"live-hm-del-{label}")
    abonnieren("benachrichtigungen.neu")(_benachrichtigung_neu)
