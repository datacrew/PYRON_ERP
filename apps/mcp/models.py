"""MCP-Zugänge und Protokoll (P6 Feature B3).

* ``McpZugang``: Zugang eines externen KI-Clients. Gebunden an genau einen ERP-Benutzer (dessen Rechte gelten), mit
  ausdrücklich freigegebenen Werkzeugen und Datenkategorien, Ablaufdatum und optionaler Netzbeschränkung. Vom Token
  wird nur die SHA-256-Prüfsumme gespeichert; der Klartext wird genau einmal angezeigt. Ein Widerruf ist endgültig
  (Trigger ``mcp_zugang_widerruf_endgueltig``: widerrufene Zugänge sind unveränderlich, Zugänge nie löschbar).
* ``McpProtokoll``: unveränderliches Protokoll (Trigger ``mcp_protokoll_unveraenderlich``) jedes Aufrufs und jedes
  sicherheitsrelevanten Ereignisses – nur Metadaten (Werkzeug, Kennungen der gelieferten Datensätze, Prüfsumme der
  Argumente), nie gelieferte Inhalte.
"""
import hashlib
import ipaddress
import secrets

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone

from apps.ki import kategorien as K

TOKEN_PRAEFIX = "pyr_mcp_"

# Datenkategorien, die für MCP-Zugänge freigegeben werden können (nur solche, die ein Werkzeug liefert).
# Personal, Finanzen, Dokumente/E-Mails und Geschäftspartnerstamm sind über MCP grundsätzlich nicht erreichbar.
FREIGEBBARE_KATEGORIEN = (K.HILFE, K.ARTIKEL, K.PRODUKTION, K.LAGER, K.BELEGE)
GESPERRTE_KATEGORIEN = (K.PERSONAL, K.FINANZEN, K.DOKUMENTE, K.PARTNER)


def token_erzeugen():
    """→ (Klartext, Präfix zur Anzeige, SHA-256). Der Klartext wird nirgends gespeichert."""
    klartext = TOKEN_PRAEFIX + secrets.token_urlsafe(32)
    return klartext, klartext[:16], token_pruefsumme(klartext)


def token_pruefsumme(klartext):
    return hashlib.sha256((klartext or "").encode("utf-8")).hexdigest()


def netze_lesen(text):
    """Kommagetrennte IP-Adressen/Netze → Liste von ``ip_network``; wirft ValueError bei ungültigen Angaben."""
    netze = []
    for teil in (text or "").replace(";", ",").replace("\n", ",").split(","):
        teil = teil.strip()
        if teil:
            netze.append(ipaddress.ip_network(teil, strict=False))
    return netze


class McpZugang(models.Model):
    name = models.CharField("Bezeichnung", max_length=100, unique=True,
                            help_text="z. B. „Claude Desktop – Arbeitsplatz Müller“")
    beschreibung = models.TextField("Beschreibung / Einsatzzweck", blank=True)
    benutzer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="mcp_zugaenge",
                                 verbose_name="ERP-Benutzer",
                                 help_text="Der Client sieht höchstens, was dieser Benutzer im ERP lesen darf.")
    token_praefix = models.CharField("Token-Anfang", max_length=16, editable=False)
    token_sha256 = models.CharField("SHA-256 des Tokens", max_length=64, unique=True, editable=False)
    werkzeuge = models.JSONField("Freigegebene Funktionen (Werkzeuge)", default=list, blank=True)
    datenkategorien = models.JSONField("Freigegebene Datenbereiche", default=list, blank=True)
    datenschutz_geprueft = models.BooleanField(
        "Datenschutz geprüft", default=False,
        help_text="Pflicht für personenbezogene Datenbereiche (Belege mit Kunden-/Lieferantennamen): der KI-Dienst "
                  "hinter dem Client ist datenschutzrechtlich geprüft (AVV, ggf. Drittland, Betriebsrat).")
    erlaubte_netze = models.CharField("Erlaubte IP-Adressen/Netze", max_length=500, blank=True,
                                      help_text="Kommagetrennt, z. B. 192.168.10.0/24, 10.0.0.5 – leer = alle")
    gueltig_bis = models.DateField("Gültig bis (einschließlich)")
    aktiv = models.BooleanField("Aktiv", default=True, help_text="Pausierte Zugänge können reaktiviert werden.")
    erstellt_am = models.DateTimeField("Angelegt am", default=timezone.now)
    erstellt_von = models.CharField("Angelegt von", max_length=150, blank=True)
    geaendert_am = models.DateTimeField("Geändert am", auto_now=True)
    token_erneuert_am = models.DateTimeField("Token erneuert am", null=True, blank=True)
    widerrufen_am = models.DateTimeField("Widerrufen am", null=True, blank=True)
    widerrufen_von = models.CharField("Widerrufen von", max_length=150, blank=True)
    widerruf_grund = models.CharField("Grund des Widerrufs", max_length=300, blank=True)
    letzte_nutzung_am = models.DateTimeField("Letzte Nutzung", null=True, blank=True)
    letzte_ip = models.GenericIPAddressField("Letzte IP-Adresse", null=True, blank=True)

    class Meta:
        verbose_name = "MCP-Zugang"
        verbose_name_plural = "MCP-Zugänge"
        ordering = ["widerrufen_am", "name"]

    def __str__(self):
        return f"{self.name} ({self.benutzer.get_username()})"

    # ------------------------------------------------------------------ Zustand

    @property
    def widerrufen(self):
        return self.widerrufen_am is not None

    @property
    def abgelaufen(self):
        return self.gueltig_bis < timezone.localdate()

    @property
    def status(self):
        if self.widerrufen:
            return "widerrufen"
        if self.abgelaufen:
            return "abgelaufen"
        return "aktiv" if self.aktiv else "pausiert"

    @property
    def nutzbar(self):
        return self.status == "aktiv"

    def netz_erlaubt(self, ip):
        netze = netze_lesen(self.erlaubte_netze)
        if not netze:
            return True
        try:
            adresse = ipaddress.ip_address(ip or "")
        except ValueError:
            return False
        return any(adresse in n for n in netze)

    def kategorien_namen(self):
        return [K.name(c) for c in self.datenkategorien or []]

    def werkzeug_namen(self):
        from . import werkzeuge

        return [werkzeuge.NACH_CODE[c].titel if c in werkzeuge.NACH_CODE else c for c in self.werkzeuge or []]

    # ------------------------------------------------------------------ Prüfung

    def clean(self):
        from . import werkzeuge

        fehler = {}
        if self.benutzer_id and (self.benutzer.is_superuser or not self.benutzer.is_active):
            fehler["benutzer"] = ("Nur aktive Benutzer ohne Superuser-Status: Superuser haben alle Rechte – für MCP "
                                  "einen eigenen Benutzer mit passenden Leserechten anlegen.")
        unbekannt = [w for w in self.werkzeuge or [] if w not in werkzeuge.NACH_CODE]
        if unbekannt:
            fehler["werkzeuge"] = f"Unbekannte Funktion(en): {', '.join(unbekannt)}"
        gesperrt = [K.name(c) for c in self.datenkategorien or [] if c not in FREIGEBBARE_KATEGORIEN]
        if gesperrt:
            fehler["datenkategorien"] = (f"Über MCP nicht freigebbar: {', '.join(gesperrt)} (Personal-, Finanz- und "
                                         "Dokumentdaten bleiben gesperrt).")
        elif not self.datenschutz_geprueft:
            personen = [K.NACH_CODE[c].name for c in self.datenkategorien or []
                        if c in K.NACH_CODE and K.NACH_CODE[c].personenbezogen]
            if personen:
                fehler["datenschutz_geprueft"] = (f"Personenbezogene Datenbereiche ({', '.join(personen)}) erst nach "
                                                  "geprüftem Datenschutz freigeben.")
        try:
            netze_lesen(self.erlaubte_netze)
        except ValueError:
            fehler["erlaubte_netze"] = "Bitte gültige IP-Adressen oder Netze (z. B. 192.168.10.0/24) angeben."
        if fehler:
            raise ValidationError(fehler)

    def delete(self, *args, **kwargs):
        raise ValidationError("MCP-Zugänge werden nicht gelöscht, sondern widerrufen.")


class McpProtokoll(models.Model):
    """Unveränderliches Protokoll der MCP-Schnittstelle (Trigger ``mcp_protokoll_unveraenderlich``, Migration 0002)."""

    class Ereignis(models.TextChoices):
        ANMELDUNG = "ANMELDUNG", "Verbindung aufgebaut (initialize)"
        WERKZEUGLISTE = "WERKZEUGLISTE", "Funktionsliste abgerufen"
        AUFRUF = "AUFRUF", "Funktion aufgerufen"
        VERWEIGERT = "VERWEIGERT", "Funktion verweigert (nicht freigegeben/keine Berechtigung)"
        UNGUELTIG = "UNGUELTIG", "Ungültige Anfrage"
        LIMIT = "LIMIT", "Abgewiesen (Limit)"
        AUTH_FEHLER = "AUTH_FEHLER", "Anmeldung abgewiesen"
        HERKUNFT = "HERKUNFT", "Abgewiesen (Herkunft/Netz)"
        FEHLER = "FEHLER", "Fehler bei der Ausführung"
        ANGELEGT = "ANGELEGT", "Zugang angelegt"
        GEAENDERT = "GEAENDERT", "Freigaben geändert"
        TOKEN_NEU = "TOKEN_NEU", "Token erneuert"
        PAUSIERT = "PAUSIERT", "Zugang pausiert"
        REAKTIVIERT = "REAKTIVIERT", "Zugang reaktiviert"
        WIDERRUFEN = "WIDERRUFEN", "Zugang widerrufen"

    SICHERHEIT = (Ereignis.VERWEIGERT, Ereignis.LIMIT, Ereignis.AUTH_FEHLER, Ereignis.HERKUNFT, Ereignis.ANGELEGT,
                  Ereignis.GEAENDERT, Ereignis.TOKEN_NEU, Ereignis.PAUSIERT, Ereignis.REAKTIVIERT,
                  Ereignis.WIDERRUFEN)

    zeitpunkt = models.DateTimeField("Zeitpunkt", default=timezone.now, db_index=True)
    ereignis = models.CharField("Ereignis", max_length=15, choices=Ereignis.choices, db_index=True)
    erfolgreich = models.BooleanField("Erfolgreich", default=False)
    zugang = models.ForeignKey(McpZugang, null=True, blank=True, on_delete=models.PROTECT, related_name="protokolle",
                               verbose_name="Zugang")
    zugang_name = models.CharField("Zugang (Name)", max_length=100, blank=True)
    benutzer = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT,
                                 related_name="+", verbose_name="Benutzer des Zugangs")
    benutzer_name = models.CharField("Benutzer (Name)", max_length=150, blank=True)
    ausgefuehrt_von = models.CharField("Ausgeführt von (Verwaltung)", max_length=150, blank=True)
    methode = models.CharField("MCP-Methode", max_length=60, blank=True)
    werkzeug = models.CharField("Funktion", max_length=60, blank=True)
    argumente_sha256 = models.CharField("SHA-256 der Argumente", max_length=64, blank=True)
    kennungen = models.JSONField("Gelieferte Datensätze (Kennungen)", default=list, blank=True)
    kategorien = models.JSONField("Gelieferte Datenbereiche", default=list, blank=True)
    ip = models.GenericIPAddressField("IP-Adresse", null=True, blank=True)
    client = models.CharField("Client", max_length=150, blank=True)
    meldung = models.CharField("Meldung", max_length=500, blank=True)
    dauer_ms = models.PositiveIntegerField("Dauer (ms)", null=True, blank=True)

    class Meta:
        verbose_name = "MCP-Protokolleintrag"
        verbose_name_plural = "MCP-Protokoll"
        ordering = ["-zeitpunkt", "-pk"]

    def __str__(self):
        return f"{self.zeitpunkt:%d.%m.%Y %H:%M} {self.zugang_name or '–'}: {self.get_ereignis_display()}"

    @property
    def sicherheitsrelevant(self):
        return self.ereignis in self.SICHERHEIT

    def kategorien_namen(self):
        return [K.name(c) for c in self.kategorien or []]

    def save(self, *args, **kwargs):
        if self.pk:
            raise ValidationError("Das MCP-Protokoll ist unveränderlich.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Das MCP-Protokoll ist unveränderlich.")
