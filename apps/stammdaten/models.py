import re
from datetime import time
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.contrib.postgres.indexes import GinIndex, OpClass
from django.db import models
from django.db.models.functions import Upper

from apps.core.bankdaten import bic_validator, iban_validator


class Einheit(models.Model):
    code = models.CharField("Kürzel", max_length=10, unique=True)
    bezeichnung = models.CharField("Bezeichnung", max_length=50)

    class Meta:
        verbose_name = "Einheit"
        verbose_name_plural = "Einheiten"
        ordering = ["code"]

    def __str__(self):
        return self.code


class Steuersatz(models.Model):
    code = models.CharField("Code", max_length=20, unique=True)
    bezeichnung = models.CharField("Bezeichnung", max_length=100)
    satz = models.DecimalField("Satz in %", max_digits=5, decimal_places=2)
    aktiv = models.BooleanField("Aktiv", default=True)

    class Meta:
        verbose_name = "Steuersatz"
        verbose_name_plural = "Steuersätze"
        ordering = ["-satz", "code"]

    def __str__(self):
        return f"{self.bezeichnung} ({self.satz:.0f} %)"


class Konto(models.Model):
    KONTENRAHMEN = [("SKR03", "SKR03"), ("SKR04", "SKR04")]
    KONTOARTEN = [("aktiv", "Aktivkonto"), ("passiv", "Passivkonto"), ("aufwand", "Aufwandskonto"),
                  ("ertrag", "Ertragskonto"), ("steuer", "Steuerkonto"), ("neutral", "Abschluss/Neutral"),
                  ("debitor", "Debitor (Personenkonto)"), ("kreditor", "Kreditor (Personenkonto)")]

    kontenrahmen = models.CharField("Kontenrahmen", max_length=5, choices=KONTENRAHMEN)
    nummer = models.CharField("Kontonummer", max_length=10)
    bezeichnung = models.CharField("Bezeichnung", max_length=200)
    kontoart = models.CharField("Kontoart", max_length=10, choices=KONTOARTEN)
    aktiv = models.BooleanField("Aktiv", default=True)
    # Phase 4 – Finanzbuchhaltung (Positionscodes siehe apps/fibu/gliederung.py)
    bilanz_position = models.CharField("Bilanzposition (§ 266 HGB)", max_length=20, blank=True,
                                       help_text="z. B. B.II.1; Wechselkonten „Aktiv|Passiv“, z. B. B.II.4|P.C.8")
    guv_position = models.CharField("GuV-Position (§ 275 HGB, GKV)", max_length=10, blank=True)
    automatik = models.CharField("Automatikfunktion", max_length=30, blank=True, db_index=True,
                                 help_text="Rolle für automatische Buchungen, z. B. WERE, BANK_VERRECHNUNG")
    steuer_automatik = models.CharField("Steuer-Automatik (Schlüssel)", max_length=10, blank=True,
                                        help_text="Steuerschlüssel, der bei Buchung auf dieses Konto vorbelegt wird "
                                                  "(DATEV-Automatikkonto – kein BU-Schlüssel im Export)")
    partner = models.ForeignKey("Geschaeftspartner", null=True, blank=True, on_delete=models.PROTECT,
                                related_name="personenkonten", verbose_name="Geschäftspartner (Personenkonto)")

    class Meta:
        verbose_name = "Sachkonto"
        verbose_name_plural = "Kontenrahmen"
        ordering = ["kontenrahmen", "nummer"]
        unique_together = [("kontenrahmen", "nummer")]

    def __str__(self):
        return f"{self.nummer} {self.bezeichnung}"


class Zahlungsbedingung(models.Model):
    code = models.CharField("Code", max_length=20, unique=True)
    bezeichnung = models.CharField("Text auf Belegen", max_length=200)
    tage_netto = models.PositiveIntegerField("Zahlungsziel (Tage netto)", default=30)
    skonto_tage = models.PositiveIntegerField("Skontofrist (Tage)", default=0)
    skonto_prozent = models.DecimalField("Skonto %", max_digits=5, decimal_places=2, default=0)

    class Meta:
        verbose_name = "Zahlungsbedingung"
        verbose_name_plural = "Zahlungsbedingungen"
        ordering = ["code"]

    def __str__(self):
        return self.bezeichnung


ZOLLTARIF_MUSTER = re.compile(r"^(\d{8}|\d{10})$")
LAND_MUSTER = re.compile(r"^[A-Z]{2}$")


def zolltarifnummer_normalisieren(wert):
    """Leerzeichen, Punkte und Bindestriche entfernen (z. B. „8481 80 81" → „84818081")."""
    return re.sub(r"[\s.\-]", "", wert or "")


def zolltarifnummer_pruefen(wert):
    """P5 C1: Warennummer 8-stellig (KN, Intrastat) oder 10-stellig (TARIC, Einfuhr)."""
    if wert and not ZOLLTARIF_MUSTER.match(zolltarifnummer_normalisieren(wert)):
        raise ValidationError("Zolltarifnummer muss 8-stellig (KN) oder 10-stellig (TARIC) sein, nur Ziffern.")


def laendercode_pruefen(wert):
    if wert and not LAND_MUSTER.match(wert.strip().upper()):
        raise ValidationError("Ländercode nach ISO 3166-1 Alpha-2 angeben, z. B. CN oder US.")


class Artikel(models.Model):
    class Art(models.TextChoices):
        ROHSTOFF = "ROHSTOFF", "Rohstoff"
        HALBZEUG = "HALBZEUG", "Halbzeug"
        WERKZEUG = "WERKZEUG", "Werkzeug"
        BETRIEBSMITTEL = "BETRIEBSMITTEL", "Betriebsmittel"
        FERTIGARTIKEL = "FERTIGARTIKEL", "Fertigartikel"
        HANDELSWARE = "HANDELSWARE", "Handelsware"

    artikelnummer = models.CharField("Artikelnummer", max_length=40, unique=True)
    bezeichnung = models.CharField("Bezeichnung", max_length=200)
    beschreibung = models.TextField("Beschreibung", blank=True)
    art = models.CharField("Artikelart", max_length=20, choices=Art.choices, default=Art.ROHSTOFF)
    einheit = models.ForeignKey(Einheit, on_delete=models.PROTECT, verbose_name="Einheit")
    chargenpflicht = models.BooleanField("Chargenpflichtig", default=False)
    # Feature 7: Seriennummern werden als Chargen mit genau 1 Einheit geführt (impliziert Chargenpflicht)
    seriennummernpflicht = models.BooleanField("Seriennummernpflichtig", default=False)
    mhd_pflicht = models.BooleanField("MHD-pflichtig", default=False)
    mindestrestlaufzeit_tage = models.PositiveIntegerField("Mindest-Restlaufzeit bei Auslieferung (Tage)", default=0)
    steuersatz = models.ForeignKey(Steuersatz, on_delete=models.PROTECT, verbose_name="Steuersatz")
    einkaufspreis = models.DecimalField("Einkaufspreis (netto)", max_digits=12, decimal_places=4, default=0)
    verkaufspreis = models.DecimalField("Verkaufspreis (netto)", max_digits=12, decimal_places=4, default=0)
    # P5 C1: gewicht_kg ist das Bruttogewicht (mit Verpackung, Basis für Versand); Nettogewicht = Eigenmasse (Zoll/Intrastat)
    gewicht_kg = models.DecimalField("Bruttogewicht (kg)", max_digits=10, decimal_places=3, null=True, blank=True)
    nettogewicht_kg = models.DecimalField("Nettogewicht (kg)", max_digits=10, decimal_places=3, null=True, blank=True)
    ean = models.CharField("EAN/GTIN", max_length=14, blank=True)
    zolltarifnummer = models.CharField("Zolltarifnummer", max_length=11, blank=True, validators=[zolltarifnummer_pruefen])
    ursprungsland = models.CharField("Ursprungsland (ISO)", max_length=2, blank=True, validators=[laendercode_pruefen])
    praeferenzberechtigt = models.BooleanField(
        "Präferenzursprung nachgewiesen", default=False,
        help_text="Ein Ursprungsnachweis (z. B. Lieferantenerklärung, EUR.1, REX) liegt vor → Präferenzzollsatz.")
    aktiv = models.BooleanField("Aktiv", default=True)

    class Meta:
        verbose_name = "Artikel"
        verbose_name_plural = "Artikel"
        ordering = ["artikelnummer"]
        # Trigramm-Indizes für die Suche (icontains → UPPER(...) LIKE), Vorbereitung Unified Search (Feature 17)
        indexes = [GinIndex(OpClass(Upper("artikelnummer"), name="gin_trgm_ops"), name="artikel_nummer_trgm_idx"),
                   GinIndex(OpClass(Upper("bezeichnung"), name="gin_trgm_ops"), name="artikel_bez_trgm_idx")]

    def __str__(self):
        return f"{self.artikelnummer} {self.bezeichnung}"

    def clean(self):
        super().clean()
        if self.nettogewicht_kg and self.gewicht_kg and self.nettogewicht_kg > self.gewicht_kg:
            raise ValidationError({"nettogewicht_kg": "Das Nettogewicht darf nicht größer als das Bruttogewicht sein."})

    def save(self, *args, **kwargs):
        self.zolltarifnummer = zolltarifnummer_normalisieren(self.zolltarifnummer)
        self.ursprungsland = (self.ursprungsland or "").strip().upper()
        if self.seriennummernpflicht or self.mhd_pflicht:  # beides wird an der Charge geführt → Chargenpflicht
            self.chargenpflicht = True
            if kwargs.get("update_fields") is not None:
                kwargs["update_fields"] = set(kwargs["update_fields"]) | {"chargenpflicht"}
        super().save(*args, **kwargs)

    @property
    def aktive_stueckliste(self):
        """Heute gültige Stücklisten-Revision (P5 E7: nur verwendbare Revisionen ohne Chargenbedingung)."""
        return gueltige_revision(self.stuecklisten.all())


USTID_MUSTER = re.compile(r"^[A-Z]{2}[A-Z0-9+*]{2,12}$")
USTID_DE = re.compile(r"^DE\d{9}$")


def ustid_pruefen(wert):
    if not wert:
        return
    wert = wert.replace(" ", "").upper()
    if not USTID_MUSTER.match(wert) or (wert.startswith("DE") and not USTID_DE.match(wert)):
        raise ValidationError("Ungültiges Format der USt-IdNr. (z. B. DE123456789).")


class Geschaeftspartner(models.Model):
    nummer = models.CharField("Partnernummer", max_length=20, unique=True, blank=True,
                              help_text="Leer lassen für automatische Vergabe.")
    name = models.CharField("Name / Firma", max_length=200)
    name2 = models.CharField("Namenszusatz", max_length=200, blank=True)
    ist_kunde = models.BooleanField("Kunde", default=False)
    ist_lieferant = models.BooleanField("Lieferant", default=False)
    ust_id = models.CharField("USt-IdNr.", max_length=20, blank=True, validators=[ustid_pruefen])
    steuernummer = models.CharField("Steuernummer", max_length=30, blank=True)
    leitweg_id = models.CharField("Leitweg-ID (XRechnung)", max_length=50, blank=True)
    email = models.EmailField("E-Mail", blank=True)
    email_rechnung = models.EmailField("E-Mail für Rechnungen", blank=True)
    telefon = models.CharField("Telefon", max_length=50, blank=True)
    zahlungsbedingung = models.ForeignKey(Zahlungsbedingung, null=True, blank=True, on_delete=models.PROTECT,
                                          verbose_name="Zahlungsbedingung")
    debitorenkonto = models.CharField("Debitorenkonto", max_length=10, blank=True)
    kreditorenkonto = models.CharField("Kreditorenkonto", max_length=10, blank=True)
    gln = models.CharField("GLN (EDI)", max_length=13, blank=True)
    iban = models.CharField("IBAN", max_length=34, blank=True, validators=[iban_validator],
                            help_text="Bankverbindung für Zahlungsabgleich und SEPA-Überweisungen")
    bic = models.CharField("BIC", max_length=11, blank=True, validators=[bic_validator],
                           help_text="Optional (IBAN-only im SEPA-Raum)")
    mahnsperre = models.BooleanField("Mahnsperre", default=False)
    aktiv = models.BooleanField("Aktiv", default=True)

    class Meta:
        verbose_name = "Geschäftspartner"
        verbose_name_plural = "Geschäftspartner"
        ordering = ["name"]
        indexes = [GinIndex(OpClass(Upper("name"), name="gin_trgm_ops"), name="partner_name_trgm_idx"),
                   GinIndex(OpClass(Upper("nummer"), name="gin_trgm_ops"), name="partner_nummer_trgm_idx")]

    def __str__(self):
        return f"{self.nummer} {self.name}".strip()

    def clean(self):
        if not (self.ist_kunde or self.ist_lieferant):
            raise ValidationError("Ein Geschäftspartner muss Kunde und/oder Lieferant sein.")
        if self.ust_id:
            self.ust_id = self.ust_id.replace(" ", "").upper()
        # Bankverbindung einheitlich ohne Leerzeichen speichern (Prüfung über die Feld-Validatoren)
        self.iban = (self.iban or "").replace(" ", "").upper()
        self.bic = (self.bic or "").replace(" ", "").upper()

    def save(self, *args, **kwargs):
        if not self.nummer:
            from apps.core.nummernkreise import naechste_nummer

            self.nummer = naechste_nummer("PARTNER")
        super().save(*args, **kwargs)

    @property
    def rechnungsadresse(self):
        adressen = list(self.adressen.all())
        for typ in ("RECHNUNG", "HAUPT"):
            for a in adressen:
                if a.typ == typ:
                    return a
        return adressen[0] if adressen else None

    @property
    def rollen_text(self):
        return " / ".join(t for t, b in (("Kunde", self.ist_kunde), ("Lieferant", self.ist_lieferant)) if b)


class Adresse(models.Model):
    TYPEN = [("HAUPT", "Hauptadresse"), ("RECHNUNG", "Rechnungsadresse"), ("LIEFER", "Lieferadresse")]

    partner = models.ForeignKey(Geschaeftspartner, on_delete=models.CASCADE, related_name="adressen")
    typ = models.CharField("Typ", max_length=10, choices=TYPEN, default="HAUPT")
    zusatz = models.CharField("Zusatz", max_length=200, blank=True)
    strasse = models.CharField("Straße", max_length=200)
    plz = models.CharField("PLZ", max_length=10)
    ort = models.CharField("Ort", max_length=100)
    land = models.CharField("Land (ISO)", max_length=2, default="DE")

    class Meta:
        verbose_name = "Adresse"
        verbose_name_plural = "Adressen"

    def __str__(self):
        return f"{self.strasse}, {self.plz} {self.ort}"


class Ansprechpartner(models.Model):
    partner = models.ForeignKey(Geschaeftspartner, on_delete=models.CASCADE, related_name="ansprechpartner")
    anrede = models.CharField("Anrede", max_length=20, blank=True)
    vorname = models.CharField("Vorname", max_length=100, blank=True)
    nachname = models.CharField("Nachname", max_length=100)
    funktion = models.CharField("Funktion", max_length=100, blank=True)
    email = models.EmailField("E-Mail", blank=True)
    telefon = models.CharField("Telefon", max_length=50, blank=True)

    class Meta:
        verbose_name = "Ansprechpartner"
        verbose_name_plural = "Ansprechpartner"

    def __str__(self):
        return f"{self.vorname} {self.nachname}".strip()


class StuecklistenFehler(Exception):
    pass


class Revisionsstatus(models.TextChoices):
    """Status einer Stücklisten- bzw. Arbeitsplan-Revision (P5 E7 Änderungswesen).

    * FREI – ohne Änderungswesen (Bestand bzw. frei gepflegt), änderbar wie bisher.
    * ENTWURF – Revision eines Änderungsantrags in Arbeit; wird von Fertigungsaufträgen nicht verwendet.
    * FREIGEGEBEN – über einen Änderungsantrag freigegeben (bzw. beim ersten Änderungsantrag eingefroren);
      per Datenbank-Trigger unveränderbar und nicht löschbar.
    * VERWORFEN – Entwurf eines abgelehnten/zurückgezogenen Antrags; unveränderbar, nur Historie.
    """
    FREI = "FREI", "Ohne Änderungswesen"
    ENTWURF = "ENTWURF", "Entwurf (Änderungsantrag)"
    FREIGEGEBEN = "FREIGEGEBEN", "Freigegeben"
    VERWORFEN = "VERWORFEN", "Verworfen"


REVISION_VERWENDBAR = (Revisionsstatus.FREI, Revisionsstatus.FREIGEGEBEN)
REVISION_GESCHUETZT = (Revisionsstatus.FREIGEGEBEN, Revisionsstatus.VERWORFEN)


def _charge_schluessel(charge):
    """Natürlicher Sortierschlüssel für Chargennummern („CH-2026-00010“ > „CH-2026-00009“)."""
    return tuple((0, int(t), "") if t.isdigit() else (1, 0, t.upper())
                 for t in re.findall(r"\d+|[^\d]+", charge or ""))


def charge_erreicht(charge, ab_charge):
    """True, wenn ``charge`` gleich oder nach ``ab_charge`` liegt (Gültigkeit ab Charge)."""
    if not ab_charge:
        return True
    return bool(charge) and _charge_schluessel(charge) >= _charge_schluessel(ab_charge)


def gueltige_revision(qs, stichtag=None, charge=""):
    """Gültige Revision aus ``qs`` (Stücklisten oder Arbeitspläne eines Erzeugnisses) zum Stichtag:
    die höchste aktive, verwendbare Revision (ohne Änderungswesen oder freigegeben), deren „gültig ab“-Datum
    erreicht ist und – falls eine Ab-Charge gesetzt ist – deren Charge erreicht ist. Ohne Charge zählen nur
    Revisionen ohne Chargenbedingung (eine Abfrage)."""
    from django.utils import timezone

    stichtag = stichtag or timezone.localdate()
    qs = (qs.filter(aktiv=True, status__in=REVISION_VERWENDBAR)
          .filter(models.Q(gueltig_ab__isnull=True) | models.Q(gueltig_ab__lte=stichtag)).order_by("-version"))
    if not charge:
        return qs.filter(gueltig_ab_charge="").first()
    for rev in qs:
        if charge_erreicht(charge, rev.gueltig_ab_charge):
            return rev
    return None


class _Revision(models.Model):
    """Gemeinsame Revisionsfelder von Stückliste und Arbeitsplan (P5 E7). „Version“ ist die Revisionsnummer."""
    status = models.CharField("Revisionsstatus", max_length=12, choices=Revisionsstatus.choices,
                              default=Revisionsstatus.FREI)
    gueltig_ab = models.DateField("Gültig ab", null=True, blank=True,
                                  help_text="Leer = sofort gültig. Gesetzt über den Änderungsantrag.")
    gueltig_ab_charge = models.CharField("Gültig ab Charge", max_length=60, blank=True,
                                         help_text="Leer = ohne Chargenbedingung. Sonst gilt die Revision nur für "
                                                   "Fertigungsaufträge ab dieser Charge des Erzeugnisses.")
    freigegeben_am = models.DateTimeField("Freigegeben am", null=True, blank=True)
    freigegeben_von = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                        related_name="+", verbose_name="Freigegeben von")

    class Meta:
        abstract = True

    @property
    def geschuetzt(self):
        return self.status in REVISION_GESCHUETZT

    @property
    def verwendbar(self):
        return self.aktiv and self.status in REVISION_VERWENDBAR

    def _gespeichert_geschuetzt(self):
        if not self.pk:
            return False
        return type(self).objects.filter(pk=self.pk, status__in=REVISION_GESCHUETZT).exists()

    def _revisionsschutz_pruefen(self):
        """Code-Schutz vor dem Datenbank-Trigger: freigegebene/verworfene Revisionen sind unveränderbar; Entwürfe
        werden nur im Änderungsantrag bearbeitet; für Erzeugnisse unter Änderungswesen entstehen neue Revisionen
        nur über einen Änderungsantrag."""
        if self._gespeichert_geschuetzt():
            raise ValidationError(f"{self._meta.verbose_name} {self} ist freigegeben bzw. verworfen und "
                                  f"unveränderbar (GoBD). Änderungen nur über einen Änderungsantrag (ECO).")
        if self.pk and type(self).objects.filter(pk=self.pk, status=Revisionsstatus.ENTWURF).exists():
            raise ValidationError(f"{self._meta.verbose_name} {self} ist der Entwurf eines Änderungsantrags – "
                                  f"bitte im Änderungsantrag (ECO) bearbeiten.")
        if not self.pk and self.status != Revisionsstatus.FREI:
            raise ValidationError("Revisionen mit Änderungswesen entstehen nur über einen Änderungsantrag (ECO).")
        if not self.pk and self.status == Revisionsstatus.FREI and self.artikel_id and type(self).objects.filter(
                artikel_id=self.artikel_id, status=Revisionsstatus.FREIGEGEBEN).exists():
            raise ValidationError(f"Für dieses Erzeugnis gilt das Änderungswesen – neue Revisionen "
                                  f"({self._meta.verbose_name_plural}) nur über einen Änderungsantrag (ECO).")

    def clean(self):
        super().clean()
        self._revisionsschutz_pruefen()

    def delete(self, *args, **kwargs):
        if self._gespeichert_geschuetzt():
            from django.db.models import ProtectedError
            raise ProtectedError(f"{self} ist freigegeben bzw. verworfen und nicht löschbar (GoBD).", {self})
        return super().delete(*args, **kwargs)


class Stueckliste(_Revision):
    artikel = models.ForeignKey(Artikel, on_delete=models.PROTECT, related_name="stuecklisten",
                                verbose_name="Erzeugnis")
    version = models.PositiveIntegerField("Version", default=1)
    bezeichnung = models.CharField("Bezeichnung", max_length=200, blank=True)
    basismenge = models.DecimalField("Basismenge", max_digits=12, decimal_places=3, default=1)
    aktiv = models.BooleanField("Aktiv", default=True)

    class Meta:
        verbose_name = "Stückliste"
        verbose_name_plural = "Stücklisten"
        ordering = ["artikel__artikelnummer", "-version"]
        unique_together = [("artikel", "version")]

    def __str__(self):
        return f"{self.artikel.artikelnummer} V{self.version} {self.bezeichnung}".strip()

    def aufloesen(self, menge=Decimal("1"), ebene=1, _pfad=None):
        """Mehrstufige Auflösung. Liefert [(Ebene, Artikel, Menge, hat_Unterstückliste)].
        Zyklische Stücklisten werden erkannt."""
        pfad = (_pfad or set()) | {self.artikel_id}
        ergebnis = []
        faktor = Decimal(menge) / (self.basismenge or 1)
        for pos in self.positionen.select_related("komponente__einheit").order_by("position"):
            if pos.komponente_id in pfad:
                raise StuecklistenFehler(f"Zyklus in Stückliste bei {pos.komponente}")
            bedarf = (pos.menge * faktor).quantize(Decimal("0.001"))
            unter = pos.komponente.aktive_stueckliste
            ergebnis.append((ebene, pos.komponente, bedarf, unter is not None))
            if unter:
                ergebnis.extend(unter.aufloesen(bedarf, ebene + 1, pfad))
        return ergebnis

    def rohstoffbedarf(self, menge=Decimal("1")):
        """Summierter Bedarf der untersten Ebene (Artikel ohne eigene Stückliste)."""
        summen = {}
        for _, artikel, bedarf, hat_unter in self.aufloesen(menge):
            if not hat_unter:
                summen[artikel] = summen.get(artikel, Decimal(0)) + bedarf
        return summen


class StuecklistenPosition(models.Model):
    stueckliste = models.ForeignKey(Stueckliste, on_delete=models.CASCADE, related_name="positionen")
    position = models.PositiveIntegerField("Pos.", default=10)
    komponente = models.ForeignKey(Artikel, on_delete=models.PROTECT, related_name="verwendungen",
                                   verbose_name="Komponente")
    menge = models.DecimalField("Menge", max_digits=12, decimal_places=3)
    bemerkung = models.CharField("Bemerkung", max_length=200, blank=True)

    class Meta:
        verbose_name = "Stücklistenposition"
        verbose_name_plural = "Stücklistenpositionen"
        ordering = ["position"]

    def __str__(self):
        return f"{self.position}: {self.menge} × {self.komponente}"

    def clean(self):
        if self.komponente_id and self.stueckliste_id and self.komponente_id == self.stueckliste.artikel_id:
            raise ValidationError("Ein Artikel kann nicht Bestandteil seiner eigenen Stückliste sein.")
        if self.stueckliste_id and self.stueckliste.geschuetzt:
            raise ValidationError("Die Stückliste ist freigegeben und unveränderbar (GoBD).")
        if self.stueckliste_id and self.stueckliste.status == Revisionsstatus.ENTWURF:
            raise ValidationError("Die Stückliste ist ein Entwurf – bitte im Änderungsantrag (ECO) bearbeiten.")


class Arbeitsplan(_Revision):
    artikel = models.ForeignKey(Artikel, on_delete=models.PROTECT, related_name="arbeitsplaene",
                                verbose_name="Erzeugnis")
    version = models.PositiveIntegerField("Version", default=1)
    bezeichnung = models.CharField("Bezeichnung", max_length=200, blank=True)
    aktiv = models.BooleanField("Aktiv", default=True)

    class Meta:
        verbose_name = "Arbeitsplan"
        verbose_name_plural = "Arbeitspläne"
        ordering = ["artikel__artikelnummer", "-version"]
        unique_together = [("artikel", "version")]

    def __str__(self):
        return f"{self.artikel.artikelnummer} V{self.version} {self.bezeichnung}".strip()

    def vorgabezeit_min(self, menge=1):
        """Gesamte Vorgabezeit in Minuten (Rüstzeit + Stückzeit × Menge) – Basis für den Akkord."""
        return sum((ag.ruestzeit_min + ag.stueckzeit_min * Decimal(menge)) for ag in self.arbeitsgaenge.all())


class Lohnart(models.TextChoices):
    AKKORD = "AKKORD", "Akkord (Zeitakkord)"
    ZEITLOHN = "ZEITLOHN", "Zeitlohn"


WOCHENTAGE = ["mo", "di", "mi", "do", "fr", "sa", "so"]


class Schichtmodell(models.Model):
    """Arbeitszeit je Wochentag (Kapazitätsplanung, Feature 8). Stunden = Summe aller Schichten des Tages;
    die Schicht(en) beginnen um ``beginn`` und laufen rechnerisch ohne Pause durch."""

    code = models.CharField("Code", max_length=20, unique=True)
    bezeichnung = models.CharField("Bezeichnung", max_length=100)
    beginn = models.TimeField("Schichtbeginn", default=time(6, 0),
                              help_text="Beginn der ersten Schicht; daraus ergeben sich die Uhrzeiten der Planung")
    mo = models.DecimalField("Mo (h)", max_digits=4, decimal_places=2, default=8)
    di = models.DecimalField("Di (h)", max_digits=4, decimal_places=2, default=8)
    mi = models.DecimalField("Mi (h)", max_digits=4, decimal_places=2, default=8)
    do = models.DecimalField("Do (h)", max_digits=4, decimal_places=2, default=8)
    fr = models.DecimalField("Fr (h)", max_digits=4, decimal_places=2, default=8)
    sa = models.DecimalField("Sa (h)", max_digits=4, decimal_places=2, default=0)
    so = models.DecimalField("So (h)", max_digits=4, decimal_places=2, default=0)
    standard = models.BooleanField("Standardmodell", default=False,
                                   help_text="Gilt für Arbeitsplätze ohne eigenes Schichtmodell (nur eines möglich)")

    class Meta:
        verbose_name = "Schichtmodell"
        verbose_name_plural = "Schichtmodelle"
        ordering = ["code"]
        constraints = [
            models.UniqueConstraint(fields=["standard"], condition=models.Q(standard=True),
                                    name="stammdaten_schichtmodell_ein_standard"),
            *[models.CheckConstraint(condition=models.Q(**{f"{t}__gte": 0, f"{t}__lte": 24}),
                                     name=f"stammdaten_schichtmodell_{t}_0_24") for t in WOCHENTAGE],
        ]

    def __str__(self):
        return f"{self.code} {self.bezeichnung}"

    def stunden(self, wochentag):
        """Stunden am Wochentag (0 = Montag)."""
        return getattr(self, WOCHENTAGE[wochentag])

    @property
    def wochenstunden(self):
        return sum((self.stunden(i) for i in range(7)), Decimal(0))


class Arbeitsplatz(models.Model):
    """Arbeitsplatz / Kostenstelle (Maschine, Handarbeitsplatz oder Personalgruppe) mit Platzkostensatz je Stunde
    und Kapazität (Schichtmodell × Anzahl × Effizienz, Feature 8)."""

    class Art(models.TextChoices):
        MASCHINE = "MASCHINE", "Maschine / Anlage"
        HAND = "HAND", "Handarbeitsplatz"
        PERSONAL = "PERSONAL", "Personalgruppe"

    code = models.CharField("Code", max_length=20, unique=True)
    bezeichnung = models.CharField("Bezeichnung", max_length=100)
    art = models.CharField("Art", max_length=10, choices=Art.choices, default=Art.MASCHINE)
    kostenstelle = models.CharField("Kostenstelle", max_length=20, blank=True)
    stundensatz = models.DecimalField("Platzkostensatz (€/h)", max_digits=10, decimal_places=2, default=0,
                                      help_text="Maschinen-/Platzkosten je Stunde ohne Lohn (für die Herstellkosten)")
    schichtmodell = models.ForeignKey(Schichtmodell, null=True, blank=True, on_delete=models.PROTECT,
                                      related_name="arbeitsplaetze", verbose_name="Schichtmodell")
    anzahl = models.PositiveSmallIntegerField("Anzahl (parallel)", default=1,
                                              help_text="Gleichartige Maschinen bzw. Personen dieser Gruppe")
    effizienz = models.DecimalField("Effizienz (%)", max_digits=5, decimal_places=1, default=100,
                                    help_text="Nutzungsgrad der Schichtzeit (z. B. 85 % wegen Störungen)")
    kapazitaet_begrenzt = models.BooleanField("Kapazität begrenzt", default=True,
                                              help_text="Aus: Terminierung ignoriert Überlast (Engpass-freie Plätze)")
    aktiv = models.BooleanField("Aktiv", default=True)

    class Meta:
        verbose_name = "Arbeitsplatz"
        verbose_name_plural = "Arbeitsplätze"
        ordering = ["code"]
        constraints = [models.CheckConstraint(condition=models.Q(effizienz__gt=0, effizienz__lte=200),
                                              name="stammdaten_arbeitsplatz_effizienz")]

    def __str__(self):
        return f"{self.code} {self.bezeichnung}"


class Mitarbeiter(models.Model):
    """Personalstamm für BDE und Akkordlohn (keine Lohnabrechnung)."""

    personalnummer = models.CharField("Personalnummer", max_length=20, unique=True)
    ausweisnummer = models.CharField("Ausweis-/Stempelkarten-Nr.", max_length=30, blank=True)
    vorname = models.CharField("Vorname", max_length=60)
    nachname = models.CharField("Nachname", max_length=60)
    lohngruppe = models.CharField("Lohngruppe", max_length=20, blank=True)
    stundenlohn = models.DecimalField("Grund-/Stundenlohn (€/h)", max_digits=8, decimal_places=2, default=0,
                                      help_text="Zeitlohn und garantierter Mindestverdienst im Akkord")
    akkordrichtsatz = models.DecimalField("Akkordrichtsatz (€/h)", max_digits=8, decimal_places=2, default=0,
                                          help_text="Verdienst bei Normalleistung (Leistungsgrad 100 %)")
    benutzer = models.OneToOneField(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name="mitarbeiter", verbose_name="Benutzerkonto")
    aktiv = models.BooleanField("Aktiv", default=True)

    class Meta:
        verbose_name = "Mitarbeiter"
        verbose_name_plural = "Mitarbeiter"
        ordering = ["personalnummer"]
        constraints = [models.UniqueConstraint(fields=["ausweisnummer"], condition=~models.Q(ausweisnummer=""),
                                               name="stammdaten_mitarbeiter_ausweis_eindeutig")]

    def __str__(self):
        return f"{self.personalnummer} {self.vorname} {self.nachname}"

    @property
    def name(self):
        return f"{self.vorname} {self.nachname}"

    @property
    def minutenfaktor(self):
        """Akkordrichtsatz / 60 – Verdienst je Vorgabeminute."""
        return (self.akkordrichtsatz / 60).quantize(Decimal("0.0001"))


class Arbeitsgang(models.Model):
    arbeitsplan = models.ForeignKey(Arbeitsplan, on_delete=models.CASCADE, related_name="arbeitsgaenge")
    position = models.PositiveIntegerField("AG-Nr.", default=10)
    bezeichnung = models.CharField("Arbeitsgang", max_length=200)
    arbeitsplatz = models.ForeignKey(Arbeitsplatz, null=True, blank=True, on_delete=models.PROTECT,
                                     related_name="arbeitsgaenge", verbose_name="Arbeitsplatz")
    ruestzeit_min = models.DecimalField("Rüstzeit (min)", max_digits=8, decimal_places=2, default=0)
    stueckzeit_min = models.DecimalField("Vorgabezeit te je Stück (min)", max_digits=8, decimal_places=3, default=0)
    lohngruppe = models.CharField("Lohngruppe", max_length=20, blank=True)
    lohnart = models.CharField("Lohnart", max_length=10, choices=Lohnart.choices, default=Lohnart.AKKORD)

    class Meta:
        verbose_name = "Arbeitsgang"
        verbose_name_plural = "Arbeitsgänge"
        ordering = ["position"]

    def __str__(self):
        return f"{self.position} {self.bezeichnung}"

    def clean(self):
        if self.arbeitsplan_id and self.arbeitsplan.geschuetzt:
            raise ValidationError("Der Arbeitsplan ist freigegeben und unveränderbar (GoBD).")
        if self.arbeitsplan_id and self.arbeitsplan.status == Revisionsstatus.ENTWURF:
            raise ValidationError("Der Arbeitsplan ist ein Entwurf – bitte im Änderungsantrag (ECO) bearbeiten.")
