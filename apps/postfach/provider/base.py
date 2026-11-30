"""Gemeinsames Provider-Interface für E-Mail-Anbindungen.

Ein Provider kapselt Versand und Abruf für eine Anbindungsart. Neue Anbieter (z. B. Gmail-API) werden als
Unterklasse von MailProvider implementiert und in provider/__init__.py (PROVIDER) registriert – Versand-
und Abruflogik (apps.postfach.versand, apps.dms.mailabruf) arbeiten ausschließlich gegen dieses Interface.
"""
from abc import ABC, abstractmethod
from dataclasses import dataclass, field


class MailFehler(Exception):
    """Fehler bei Versand/Abruf. voruebergehend=False: erneuter Versuch zwecklos (z. B. Empfänger abgelehnt)."""

    def __init__(self, text, voruebergehend=True):
        super().__init__(text)
        self.voruebergehend = voruebergehend


@dataclass
class PostfachKonfig:
    anbindung: str = "SMTP_IMAP"
    bezeichnung: str = ""
    absender: str = ""
    absender_name: str = ""
    antwort_an: str = ""
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_sicherheit: str = "STARTTLS"
    smtp_benutzer: str = ""
    smtp_passwort: str = field(default="", repr=False)
    imap_host: str = ""
    imap_port: int = 993
    imap_sicherheit: str = "SSL"
    imap_benutzer: str = ""
    imap_passwort: str = field(default="", repr=False)
    tenant_id: str = ""
    client_id: str = ""
    client_secret: str = field(default="", repr=False)
    graph_postfach: str = ""
    ordner: str = "INBOX"
    timeout: int = 60


@dataclass
class AusgehendeMail:
    an: list
    betreff: str
    text: str
    message_id: str
    cc: list = field(default_factory=list)
    bcc: list = field(default_factory=list)
    anhaenge: list = field(default_factory=list)  # [(dateiname, bytes, mime-typ)]
    antwort_an: str = ""
    kopfzeilen: dict = field(default_factory=dict)  # nur X-…-Kopfzeilen


@dataclass
class EingangsNachricht:
    kennung: str  # IMAP-UID bzw. Graph-Message-ID – nur innerhalb des Providers gültig
    roh: bytes  # vollständige MIME-Nachricht (RFC 5322)


@dataclass
class Testergebnis:
    bereich: str  # „Versand“ / „Empfang“ / „Anmeldung“
    ok: bool
    meldung: str


class MailProvider(ABC):
    """Basisklasse. Empfang als Sitzung: oeffnen() → nachrichten()/kennzeichnen() → schliessen()."""

    name = ""

    def __init__(self, konfig: PostfachKonfig):
        self.k = konfig

    # ---------------------------------------------------------------- Versand
    @abstractmethod
    def senden(self, mail: AusgehendeMail) -> str:
        """Sendet die Mail und liefert die Message-ID; wirft MailFehler."""

    # ---------------------------------------------------------------- Empfang
    @abstractmethod
    def oeffnen(self, ordner=None):
        """Verbindung aufbauen und Abrufordner wählen; wirft MailFehler."""

    @abstractmethod
    def nachrichten(self, alle=False, limit=50):
        """Iterator über EingangsNachricht (Standard: nur ungelesene)."""

    @abstractmethod
    def kennzeichnen(self, kennung, ziel=""):
        """Verarbeitete Mail verschieben (ziel) oder als gelesen markieren → „verschoben“/„gelesen“."""

    def schliessen(self):
        """Sitzung beenden (Aufräumen, z. B. EXPUNGE)."""

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.schliessen()
        return False

    # ---------------------------------------------------------------- Diagnose
    @abstractmethod
    def verbindungstest(self, versand=True, empfang=True):
        """→ Liste von Testergebnis; wirft nicht."""

    @property
    def beschreibung(self):
        return self.k.bezeichnung or self.k.absender
