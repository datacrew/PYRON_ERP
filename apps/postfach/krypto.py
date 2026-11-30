"""Verschlüsselte Ablage von Zugangsdaten (Passwörter, Client-Secrets) in der Datenbank.

Verfahren: Fernet (AES-128-CBC + HMAC-SHA256, Paket „cryptography“). Der Schlüssel kommt aus
ERP_MAIL_SCHLUESSEL (bzw. ERP_MAIL_SCHLUESSEL_FILE); mehrere Schlüssel kommagetrennt erlauben eine
Schlüsselrotation (der erste verschlüsselt, alle entschlüsseln). Ohne eigenen Schlüssel wird einer aus
DJANGO_SECRET_KEY abgeleitet – dann macht ein Wechsel des SECRET_KEY die gespeicherten Geheimnisse unlesbar
(sie müssen neu eingegeben werden). Klartext erscheint nie in Logs, Formularen oder im Admin.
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
    eigene = [s.strip() for s in (getattr(settings, "ERP_MAIL_SCHLUESSEL", "") or "").split(",") if s.strip()]
    if eigene:
        return [Fernet(s.encode()) for s in eigene]
    abgeleitet = hashlib.sha256(("pyron-erp/postfach/" + settings.SECRET_KEY).encode()).digest()
    return [Fernet(base64.urlsafe_b64encode(abgeleitet))]


def verschluesseln(klartext):
    if not klartext:
        return ""
    return PRAEFIX + MultiFernet(_schluessel()).encrypt(klartext.encode()).decode()


def entschluesseln(wert):
    """→ Klartext; bei falschem Schlüssel leerer Text (mit Warnung ohne Inhalt im Log)."""
    if not wert:
        return ""
    if not wert.startswith(PRAEFIX):
        return wert  # Altbestand/Klartext aus Datenmigration – wird beim nächsten Speichern verschlüsselt
    try:
        return MultiFernet(_schluessel()).decrypt(wert[len(PRAEFIX):].encode()).decode()
    except InvalidToken:
        log.warning("Gespeichertes Geheimnis nicht entschlüsselbar (ERP_MAIL_SCHLUESSEL/SECRET_KEY geändert?).")
        return ""


def maskieren(klartext):
    """Für Anzeigen: nur „gesetzt“/„–“, niemals Teile des Geheimnisses."""
    return "•••••• (gesetzt)" if klartext else "–"


class VerschluesseltesFeld(models.TextField):
    """TextField, das Werte transparent verschlüsselt speichert und entschlüsselt liest."""

    def from_db_value(self, value, expression, connection):
        return entschluesseln(value)

    def get_prep_value(self, value):
        value = super().get_prep_value(value)
        if value and not str(value).startswith(PRAEFIX):
            return verschluesseln(str(value))
        return value or ""
