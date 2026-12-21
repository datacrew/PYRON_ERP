"""Verschlüsselte Ablage der API-Schlüssel von KI-Anbietern (analog zum E-Mail-Modul, ``apps/postfach/krypto.py``).

Verfahren: Fernet (AES-128-CBC + HMAC-SHA256, Paket „cryptography"). Schlüssel aus ERP_KI_SCHLUESSEL (bzw.
ERP_KI_SCHLUESSEL_FILE); mehrere Schlüssel kommagetrennt erlauben eine Rotation (der erste verschlüsselt, alle
entschlüsseln). Ohne eigenen Schlüssel wird einer aus DJANGO_SECRET_KEY abgeleitet – ein Wechsel des SECRET_KEY
macht gespeicherte API-Schlüssel dann unlesbar (sie müssen neu eingegeben werden). Klartext erscheint nie in Logs,
Formularen, im Audit-Log oder im Übermittlungsprotokoll.
"""
import base64
import hashlib
import logging

from cryptography.fernet import Fernet, InvalidToken, MultiFernet
from django.conf import settings
from django.db import models

log = logging.getLogger(__name__)

PRAEFIX = "enc1:"


def _schluessel():
    eigene = [s.strip() for s in (getattr(settings, "ERP_KI_SCHLUESSEL", "") or "").split(",") if s.strip()]
    if eigene:
        return [Fernet(s.encode()) for s in eigene]
    abgeleitet = hashlib.sha256(("pyron-erp/ki/" + settings.SECRET_KEY).encode()).digest()
    return [Fernet(base64.urlsafe_b64encode(abgeleitet))]


def verschluesseln(klartext):
    if not klartext:
        return ""
    return PRAEFIX + MultiFernet(_schluessel()).encrypt(klartext.encode()).decode()


def entschluesseln(wert):
    """→ Klartext; bei falschem Schlüssel leerer Text (Warnung ohne Inhalt im Log)."""
    if not wert:
        return ""
    if not wert.startswith(PRAEFIX):
        return wert
    try:
        return MultiFernet(_schluessel()).decrypt(wert[len(PRAEFIX):].encode()).decode()
    except InvalidToken:
        log.warning("Gespeicherter KI-API-Schlüssel nicht entschlüsselbar (ERP_KI_SCHLUESSEL/SECRET_KEY geändert?).")
        return ""


class VerschluesseltesFeld(models.TextField):
    """TextField, das Werte transparent verschlüsselt speichert und entschlüsselt liest.

    Der Klassenname ist bewusst identisch mit dem des E-Mail-Moduls: das Audit-Log (``apps/core/signals.py``)
    maskiert Felder dieses Typs automatisch.
    """

    def from_db_value(self, value, expression, connection):
        return entschluesseln(value)

    def get_prep_value(self, value):
        value = super().get_prep_value(value)
        if value and not str(value).startswith(PRAEFIX):
            return verschluesseln(str(value))
        return value or ""
