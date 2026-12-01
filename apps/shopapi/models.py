"""Shop- und Marktplatz-Anbindung (Feature 1, P1): Verkaufskanäle mit Adaptern für Shopify, Amazon (SP-API),
eBay (Sell APIs) und eine generische REST-Schnittstelle.

Zusätzlich zur bestehenden Shop-REST-API (apps.vertrieb.api, Shops „schieben“ Bestellungen) holt das ERP hier
Bestellungen aktiv ab, meldet Bestände und Versand zurück. Zugangsdaten werden verschlüsselt gespeichert
(apps.postfach.krypto) oder – empfohlen – aus Umgebungsvariablen gelesen (Feld „env_praefix“).
"""
import os
import re

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone

from apps.postfach.krypto import VerschluesseltesFeld

ENV_MUSTER = re.compile(r"^[A-Z][A-Z0-9_]{1,60}$")


class Verkaufskanal(models.Model):
    class Typ(models.TextChoices):
        SHOPIFY = "SHOPIFY", "Shopify (Admin-API)"
        AMAZON = "AMAZON", "Amazon (Selling Partner API)"
        EBAY = "EBAY", "eBay (Sell Fulfillment/Inventory API)"
        REST = "REST", "Generische REST-Schnittstelle"

    name = models.CharField("Bezeichnung", max_length=100, unique=True)
    typ = models.CharField("Kanaltyp", max_length=10, choices=Typ.choices)
    aktiv = models.BooleanField("Aktiv", default=True,
                                help_text="Inaktive Kanäle werden nicht automatisch synchronisiert.")

    # Verbindung (nicht geheim)
    basis_url = models.URLField(
        "Basis-URL", blank=True,
        help_text="Shopify: https://<shop>.myshopify.com · Amazon: SP-API-Endpunkt (leer = Europa) · "
                  "eBay: leer = https://api.ebay.com · REST: Basisadresse der Schnittstelle")
    konto_kennung = models.CharField("Verkäufer-/Konto-ID", max_length=100, blank=True,
                                     help_text="Amazon: Seller-ID (Merchant Token); sonst optional")
    client_id = models.CharField("Client-ID / App-ID", max_length=200, blank=True,
                                 help_text="Amazon: LWA-Client-ID · eBay: App-ID (Client-ID)")
    marktplatz_id = models.CharField("Marktplatz-ID", max_length=50, blank=True,
                                     help_text="Amazon z. B. A1PA6795UKMFR9 (amazon.de) · eBay z. B. EBAY_DE")
    standort_id = models.CharField("Lagerstandort im Kanal", max_length=100, blank=True,
                                   help_text="Shopify: Location-ID für den Bestand")
    api_version = models.CharField("API-Version", max_length=20, blank=True,
                                   help_text="Shopify z. B. 2024-10 (leer = Vorgabe)")

    # Geheimnisse: verschlüsselt in der DB oder aus Umgebungsvariablen (Vorrang)
    zugangstoken = VerschluesseltesFeld(
        "Zugangstoken", blank=True,
        help_text="Shopify: Admin-API-Access-Token · Amazon/eBay: Refresh-Token · REST: API-Schlüssel")
    client_secret = VerschluesseltesFeld("Client-Secret", blank=True, help_text="Amazon (LWA) und eBay")
    webhook_geheimnis = VerschluesseltesFeld("Webhook-Geheimnis", blank=True,
                                             help_text="Shopify: Signaturschlüssel der Webhooks (App-Secret)")
    env_praefix = models.CharField(
        "Zugangsdaten aus Umgebungsvariablen", max_length=60, blank=True,
        help_text="Präfix, z. B. ERP_KANAL_SHOPIFY → liest ERP_KANAL_SHOPIFY_TOKEN, …_CLIENT_SECRET und "
                  "…_WEBHOOK_SECRET; gesetzte Variablen haben Vorrang vor den gespeicherten Werten.")

    # Abbildung auf das ERP
    standard_kunde = models.ForeignKey(
        "stammdaten.Geschaeftspartner", null=True, blank=True, on_delete=models.PROTECT, related_name="+",
        verbose_name="Sammelkunde", limit_choices_to={"ist_kunde": True},
        help_text="Leer = je Käufer einen Kunden suchen bzw. anlegen; sonst alle Bestellungen auf diesen Kunden "
                  "(mit Lieferadresse der Bestellung)")
    zahlungsbedingung = models.ForeignKey("stammdaten.Zahlungsbedingung", null=True, blank=True,
                                          on_delete=models.PROTECT, related_name="+",
                                          verbose_name="Zahlungsbedingung",
                                          help_text="Für neu angelegte Kunden und die Aufträge des Kanals")
    lagerort = models.ForeignKey("lager.Lagerort", null=True, blank=True, on_delete=models.PROTECT,
                                 related_name="+", verbose_name="Lagerort für den Bestand",
                                 help_text="Leer = frei verfügbarer Bestand aller Lagerorte")
    versandartikel = models.ForeignKey(
        "stammdaten.Artikel", null=True, blank=True, on_delete=models.PROTECT, related_name="+",
        verbose_name="Artikel für Versandkosten",
        help_text="Versandkosten der Bestellung werden als Position mit diesem Artikel übernommen")
    preise_brutto = models.BooleanField(
        "Kanalpreise enthalten USt", default=True,
        help_text="Marktplätze liefern in der EU Bruttopreise; das ERP rechnet je Steuersatz auf netto um")
    auto_bestaetigen = models.BooleanField("Aufträge automatisch bestätigen", default=False,
                                           help_text="Erzeugt sofort die (festgeschriebene) Auftragsbestätigung")

    # Bestand
    bestand_sync_aktiv = models.BooleanField("Bestand melden", default=True)
    bestand_puffer = models.DecimalField("Sicherheitspuffer", max_digits=12, decimal_places=3, default=0,
                                         help_text="Wird vom verfügbaren Bestand abgezogen, bevor er gemeldet wird")

    # Versand
    versand_melden = models.BooleanField("Versand zurückmelden", default=True)
    versand_ohne_tracking = models.BooleanField(
        "Auch ohne Trackingnummer melden", default=False,
        help_text="Aus = Versandmeldung wartet auf die Trackingnummer (Eingabe in der Liste der Versandmeldungen)")
    versanddienstleister = models.CharField("Standard-Versanddienstleister", max_length=50, default="DHL",
                                            help_text="z. B. DHL, DPD, UPS, Hermes, GLS")

    # Zeitpläne (über die Job-Queue, Zeitplan „Marktplätze & Shops synchronisieren“)
    intervall_bestellungen = models.PositiveIntegerField("Bestellabruf alle … Minuten", default=15)
    intervall_bestand = models.PositiveIntegerField("Bestandsabgleich alle … Minuten", default=60,
                                                    help_text="0 = nur manuell")
    bestellungen_seit = models.DateTimeField(
        "Bestellungen abrufen ab", null=True, blank=True,
        help_text="Leer = die letzten 7 Tage; wird nach jedem erfolgreichen Abruf fortgeschrieben")

    letzter_bestellabruf = models.DateTimeField("Letzter Bestellabruf", null=True, blank=True, editable=False)
    letzter_bestandsabgleich = models.DateTimeField("Letzter Bestandsabgleich", null=True, blank=True,
                                                    editable=False)
    letzter_test_am = models.DateTimeField("Letzter Verbindungstest", null=True, blank=True, editable=False)
    letzter_test_ok = models.BooleanField("Letzter Test erfolgreich", null=True, blank=True, editable=False)
    letzter_test_meldung = models.TextField("Ergebnis letzter Test", blank=True, editable=False)
    erstellt_am = models.DateTimeField("Angelegt am", default=timezone.now, editable=False)
    geaendert_am = models.DateTimeField("Geändert am", auto_now=True)

    class Meta:
        verbose_name = "Verkaufskanal"
        verbose_name_plural = "Verkaufskanäle"
        ordering = ["name"]

    def __str__(self):
        return self.name

    def _env(self, suffix):
        if self.env_praefix:
            return os.environ.get(f"{self.env_praefix}_{suffix}", "")
        return ""

    def token(self):
        return self._env("TOKEN") or self.zugangstoken

    def secret(self):
        return self._env("CLIENT_SECRET") or self.client_secret

    def webhook_secret(self):
        return self._env("WEBHOOK_SECRET") or self.webhook_geheimnis

    def clean(self):
        fehler = {}
        if self.env_praefix:
            self.env_praefix = self.env_praefix.strip().upper()
            if not ENV_MUSTER.match(self.env_praefix):
                fehler["env_praefix"] = "Nur Großbuchstaben, Ziffern und Unterstrich, beginnend mit einem Buchstaben."
        if self.typ in (self.Typ.SHOPIFY, self.Typ.REST) and not self.basis_url:
            fehler["basis_url"] = "Für diesen Kanaltyp ist die Basis-URL erforderlich."
        if self.typ == self.Typ.AMAZON:
            for feld in ("konto_kennung", "client_id", "marktplatz_id"):
                if not getattr(self, feld):
                    fehler[feld] = "Für Amazon erforderlich."
        if self.typ == self.Typ.EBAY and not self.client_id:
            fehler["client_id"] = "Für eBay erforderlich."
        if self.bestand_puffer is not None and self.bestand_puffer < 0:
            fehler["bestand_puffer"] = "Der Puffer darf nicht negativ sein."
        if self.intervall_bestellungen is not None and self.intervall_bestellungen < 1:
            fehler["intervall_bestellungen"] = "Mindestens 1 Minute."
        if self.versandartikel_id and not self.versandartikel.aktiv:
            fehler["versandartikel"] = "Der Artikel ist inaktiv."
        if fehler:
            raise ValidationError(fehler)


class KanalArtikel(models.Model):
    """Zuordnung SKU/Listing des Kanals ↔ ERP-Artikel."""
    kanal = models.ForeignKey(Verkaufskanal, on_delete=models.CASCADE, related_name="artikel",
                              verbose_name="Kanal")
    sku = models.CharField("SKU im Kanal", max_length=100)
    listing_id = models.CharField(
        "Listing-/Inventar-ID", max_length=100, blank=True,
        help_text="Shopify: Inventory-Item-ID (wird beim ersten Bestandsabgleich ermittelt) · Amazon: ASIN · "
                  "eBay: Angebotsnummer (optional)")
    artikel = models.ForeignKey("stammdaten.Artikel", on_delete=models.PROTECT, related_name="kanal_zuordnungen",
                                verbose_name="Artikel")
    aktiv = models.BooleanField("Aktiv", default=True)
    bestand_melden = models.BooleanField("Bestand melden", default=True)
    letzter_bestand = models.DecimalField("Zuletzt gemeldeter Bestand", max_digits=12, decimal_places=3,
                                          null=True, blank=True, editable=False)
    bestand_gemeldet_am = models.DateTimeField("Bestand gemeldet am", null=True, blank=True, editable=False)
    bestand_fehler = models.CharField("Letzter Fehler beim Bestandsabgleich", max_length=500, blank=True,
                                      editable=False)

    class Meta:
        verbose_name = "Artikel-Zuordnung"
        verbose_name_plural = "Artikel-Zuordnungen"
        ordering = ["kanal__name", "sku"]
        constraints = [models.UniqueConstraint(fields=["kanal", "sku"], name="kanalartikel_sku_eindeutig")]

    def __str__(self):
        return f"{self.kanal}: {self.sku} → {self.artikel.artikelnummer}"


class KanalBestellung(models.Model):
    """Abgerufene Bestellung eines Kanals; eindeutig je Kanal und externer Bestell-ID (Idempotenz)."""

    class Status(models.TextChoices):
        IMPORTIERT = "IMPORTIERT", "Importiert"
        KLAERUNG = "KLAERUNG", "In Klärung"
        IGNORIERT = "IGNORIERT", "Ignoriert"

    kanal = models.ForeignKey(Verkaufskanal, on_delete=models.PROTECT, related_name="bestellungen")
    externe_id = models.CharField("Externe Bestell-ID", max_length=100)
    externe_nummer = models.CharField("Bestellnummer im Kanal", max_length=100, blank=True)
    status = models.CharField("Status", max_length=10, choices=Status.choices, default=Status.KLAERUNG,
                              db_index=True)
    auftrag = models.OneToOneField("vertrieb.Auftrag", null=True, blank=True, on_delete=models.PROTECT,
                                   related_name="kanal_bestellung", verbose_name="Kundenauftrag")
    bestellt_am = models.DateTimeField("Bestellt am", null=True, blank=True)
    kunde_name = models.CharField("Käufer", max_length=200, blank=True)
    waehrung = models.CharField("Währung", max_length=3, default="EUR")
    summe_brutto = models.DecimalField("Bestellsumme (brutto)", max_digits=14, decimal_places=2, null=True,
                                       blank=True)
    versandkosten = models.DecimalField("Versandkosten", max_digits=14, decimal_places=2, null=True, blank=True)
    rabatt = models.DecimalField("Rabatte", max_digits=14, decimal_places=2, null=True, blank=True)
    gebuehren = models.DecimalField("Marktplatzgebühren", max_digits=14, decimal_places=2, null=True, blank=True,
                                    help_text="Nur zur Dokumentation (keine Buchung)")
    daten = models.JSONField("Normierte Bestelldaten", default=dict, blank=True)
    meldung = models.TextField("Hinweis", blank=True)
    importiert_am = models.DateTimeField("Abgerufen am", default=timezone.now)
    aktualisiert_am = models.DateTimeField("Aktualisiert am", auto_now=True)

    class Meta:
        verbose_name = "Kanal-Bestellung"
        verbose_name_plural = "Kanal-Bestellungen"
        ordering = ["-importiert_am", "-pk"]
        constraints = [models.UniqueConstraint(fields=["kanal", "externe_id"], name="kanalbestellung_eindeutig")]

    def __str__(self):
        return f"{self.kanal}: {self.externe_nummer or self.externe_id}"


class Versandmeldung(models.Model):
    """Rückmeldung eines gebuchten Lieferscheins (mit Trackingnummer) an den Kanal."""

    class Status(models.TextChoices):
        WARTET = "WARTET", "Wartet auf Trackingnummer"
        BEREIT = "BEREIT", "Bereit zur Meldung"
        GEMELDET = "GEMELDET", "Gemeldet"
        FEHLER = "FEHLER", "Fehler"

    MAX_VERSUCHE = 5

    kanal_bestellung = models.ForeignKey(KanalBestellung, on_delete=models.PROTECT, related_name="versandmeldungen")
    lieferung = models.OneToOneField("vertrieb.Lieferung", on_delete=models.PROTECT, related_name="versandmeldung",
                                     verbose_name="Lieferschein")
    versanddienstleister = models.CharField("Versanddienstleister", max_length=50, blank=True)
    trackingnummer = models.CharField("Trackingnummer", max_length=100, blank=True)
    status = models.CharField("Status", max_length=10, choices=Status.choices, default=Status.WARTET,
                              db_index=True)
    versuche = models.PositiveIntegerField("Versuche", default=0)
    fehler = models.TextField("Letzter Fehler", blank=True)
    gemeldet_am = models.DateTimeField("Gemeldet am", null=True, blank=True)
    erstellt_am = models.DateTimeField("Angelegt am", default=timezone.now)

    class Meta:
        verbose_name = "Versandmeldung"
        verbose_name_plural = "Versandmeldungen"
        ordering = ["-erstellt_am", "-pk"]

    def __str__(self):
        return f"Versandmeldung {self.lieferung_id} ({self.get_status_display()})"


class SyncLauf(models.Model):
    """Protokoll je Synchronisationslauf (Meldungen auf Deutsch)."""

    class Art(models.TextChoices):
        BESTELLUNGEN = "BESTELLUNGEN", "Bestellabruf"
        BESTAND = "BESTAND", "Bestandsabgleich"
        VERSAND = "VERSAND", "Versandmeldung"
        TEST = "TEST", "Verbindungstest"
        WEBHOOK = "WEBHOOK", "Webhook"

    class Status(models.TextChoices):
        LAEUFT = "LAEUFT", "Läuft"
        OK = "OK", "Erfolgreich"
        TEILWEISE = "TEILWEISE", "Mit Hinweisen"
        FEHLER = "FEHLER", "Fehlgeschlagen"

    kanal = models.ForeignKey(Verkaufskanal, on_delete=models.CASCADE, related_name="laeufe")
    art = models.CharField("Art", max_length=12, choices=Art.choices)
    status = models.CharField("Status", max_length=10, choices=Status.choices, default=Status.LAEUFT,
                              db_index=True)
    gestartet_am = models.DateTimeField("Gestartet", default=timezone.now, db_index=True)
    beendet_am = models.DateTimeField("Beendet", null=True, blank=True)
    anzahl_ok = models.PositiveIntegerField("Verarbeitet", default=0)
    anzahl_fehler = models.PositiveIntegerField("Fehler", default=0)
    anzahl_klaerfaelle = models.PositiveIntegerField("Klärfälle", default=0)
    meldungen = models.JSONField("Meldungen", default=list, blank=True)
    fehler = models.TextField("Fehler", blank=True)
    job = models.ForeignKey("jobs.Job", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    ausgeloest_von = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                       related_name="+", verbose_name="Ausgelöst von")

    MAX_MELDUNGEN = 200

    class Meta:
        verbose_name = "Sync-Lauf"
        verbose_name_plural = "Sync-Läufe"
        ordering = ["-gestartet_am", "-pk"]

    def __str__(self):
        return f"{self.kanal} · {self.get_art_display()} {self.gestartet_am:%d.%m.%Y %H:%M}"

    def melden(self, text, fehler=False):
        if len(self.meldungen) < self.MAX_MELDUNGEN:
            self.meldungen.append({"text": str(text)[:500], "fehler": bool(fehler)})
        if fehler:
            self.anzahl_fehler += 1

    @property
    def dauer_sekunden(self):
        if self.beendet_am:
            return int((self.beendet_am - self.gestartet_am).total_seconds())
        return None


class Klaerfall(models.Model):
    class Art(models.TextChoices):
        SKU = "SKU", "Unbekannte SKU"
        ARTIKEL = "ARTIKEL", "Artikel inaktiv/gesperrt"
        VERSAND = "VERSAND", "Versandkosten ohne Versandartikel"
        DATEN = "DATEN", "Unvollständige Bestelldaten"
        STORNO = "STORNO", "Im Kanal storniert"
        BESTAND = "BESTAND", "Bestandsmeldung abgelehnt"
        VERSANDMELDUNG = "VERSANDMELDUNG", "Versandmeldung abgelehnt"

    class Status(models.TextChoices):
        OFFEN = "OFFEN", "Offen"
        ERLEDIGT = "ERLEDIGT", "Erledigt"

    kanal = models.ForeignKey(Verkaufskanal, on_delete=models.CASCADE, related_name="klaerfaelle")
    art = models.CharField("Art", max_length=15, choices=Art.choices)
    status = models.CharField("Status", max_length=10, choices=Status.choices, default=Status.OFFEN,
                              db_index=True)
    referenz = models.CharField("Referenz", max_length=100, blank=True, help_text="Bestellnummer bzw. SKU")
    sku = models.CharField("SKU", max_length=100, blank=True)
    text = models.TextField("Beschreibung")
    kanal_bestellung = models.ForeignKey(KanalBestellung, null=True, blank=True, on_delete=models.CASCADE,
                                         related_name="klaerfaelle")
    erstellt_am = models.DateTimeField("Erkannt am", default=timezone.now)
    erledigt_am = models.DateTimeField("Erledigt am", null=True, blank=True)
    erledigt_von = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                     related_name="+", verbose_name="Erledigt von")

    class Meta:
        verbose_name = "Klärfall"
        verbose_name_plural = "Klärfälle"
        ordering = ["status", "-erstellt_am", "-pk"]

    def __str__(self):
        return f"{self.get_art_display()}: {self.referenz}"
