"""Gefahrgut / Gefahrstoffe nach ADR (P5 Feature E4).

* ``UNNummer`` – pflegbarer Stamm der UN-Nummern (Auszug ADR Tabelle A, CSV-Import mit Fehlerzeilen).
* ``ArtikelGefahrgut`` – Gefahrgutdaten je Artikel (1:1, Artikelmodell bleibt unverändert): UN-Nummer, offizielle
  Benennung, Klasse, Nebengefahren, Verpackungsgruppe, Gefahrzettel, Tunnelbeschränkungscode,
  Beförderungskategorie, LQ/EQ, umweltgefährdend, Nettomenge je Einheit (Basis der 1000-Punkte-Berechnung).
* ``Sicherheitsdatenblatt`` – Version eines SDB (Datei revisionssicher im DMS), unveränderbar (Trigger).
* ``DienstleisterFreigabe`` – Gefahrgut-/LQ-Freigabe je Versanddienstleister (Paketversand E1).
* ``Befoerderungspapier`` – Beförderungspapier nach ADR 5.4.1 zu einem Lieferschein; Inhalt als JSON mit SHA-256,
  PDF im DMS archiviert; nur Storno möglich (Trigger).
* ``GGProtokoll`` – unveränderliches Protokoll aller Aktionen.

Rechtlicher Hinweis: Stand ADR 2025. Die mitgelieferten Daten und Berechnungen ersetzen nicht die Prüfung durch
den Gefahrgutbeauftragten vor dem Produktivbetrieb.
"""
import hashlib
import json
from datetime import date
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator
from django.db import models
from django.utils import timezone

BENUTZER = settings.AUTH_USER_MODEL

UN_VALIDATOR = RegexValidator(r"^\d{4}$", "Die UN-Nummer besteht aus genau vier Ziffern (z. B. 1203).")
KLASSE_VALIDATOR = RegexValidator(r"^(1(\.[1-6])?|2(\.[1-3])?|3|4\.[1-3]|5\.[12]|6\.[12]|7|8|9)$",
                                  "Ungültige ADR-Klasse (z. B. 3, 2.1, 4.1, 6.1, 8, 9).")
NEBENGEFAHR_VALIDATOR = RegexValidator(r"^$|^[0-9.]+(\+[0-9.]+)*$",
                                       "Nebengefahren als Klassen mit „+“ getrennt angeben (z. B. 6.1+8).")


def sha256(text):
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()


class GGFehler(Exception):
    """Fachfehler (Pflichtangaben, Status, Freigabe) mit deutscher Meldung."""


class Verpackungsgruppe(models.TextChoices):
    KEINE = "", "keine"
    I = "I", "I (hohe Gefahr)"
    II = "II", "II (mittlere Gefahr)"
    III = "III", "III (geringe Gefahr)"


class Tunnelcode(models.TextChoices):
    KEINER = "", "nicht angegeben"
    B = "B", "B"
    B1000C = "B1000C", "B1000C"
    B_D = "B/D", "B/D"
    B_E = "B/E", "B/E"
    C = "C", "C"
    C5000D = "C5000D", "C5000D"
    C_D = "C/D", "C/D"
    C_E = "C/E", "C/E"
    D = "D", "D"
    D_E = "D/E", "D/E"
    E = "E", "E"
    FREI = "-", "– (keine Beschränkung)"


class Befoerderungskategorie(models.IntegerChoices):
    K0 = 0, "0 (keine Freistellung nach 1.1.3.6)"
    K1 = 1, "1 (Faktor 50)"
    K2 = 2, "2 (Faktor 3)"
    K3 = 3, "3 (Faktor 1)"
    K4 = 4, "4 (Faktor 0, unbegrenzt)"


class Mengeneinheit(models.TextChoices):
    LITER = "L", "Liter"
    KG = "KG", "kg"


class EQCode(models.TextChoices):
    E0 = "E0", "E0 (keine freigestellte Menge)"
    E1 = "E1", "E1"
    E2 = "E2", "E2"
    E3 = "E3", "E3"
    E4 = "E4", "E4"
    E5 = "E5", "E5"


class _GefahrgutFelder(models.Model):
    """Gemeinsame ADR-Felder von UN-Stamm und Artikel-Gefahrgutdaten."""

    un_nummer = models.CharField("UN-Nummer", max_length=4, validators=[UN_VALIDATOR], db_index=True)
    benennung = models.CharField("Offizielle Benennung", max_length=300,
                                 help_text="Offizielle Benennung für die Beförderung (ADR 3.1.2), in Großbuchstaben.")
    klasse = models.CharField("Klasse/Unterklasse", max_length=4, validators=[KLASSE_VALIDATOR])
    klassifizierungscode = models.CharField("Klassifizierungscode", max_length=10, blank=True)
    nebengefahren = models.CharField("Nebengefahren", max_length=30, blank=True, validators=[NEBENGEFAHR_VALIDATOR])
    verpackungsgruppe = models.CharField("Verpackungsgruppe", max_length=3, choices=Verpackungsgruppe.choices,
                                         blank=True, default="")
    gefahrzettel = models.CharField("Gefahrzettel (Muster)", max_length=30, blank=True,
                                    help_text="Muster-Nummern der Gefahrzettel nach 5.2.2.2.2, z. B. „3“ oder "
                                              "„8+6.1“. Leer = wie Klasse + Nebengefahren.")
    tunnelcode = models.CharField("Tunnelbeschränkungscode", max_length=8, choices=Tunnelcode.choices, blank=True,
                                  default="")
    befoerderungskategorie = models.PositiveSmallIntegerField("Beförderungskategorie",
                                                              choices=Befoerderungskategorie.choices, default=3)
    lq_grenze = models.DecimalField("LQ-Grenze je Innenverpackung", max_digits=10, decimal_places=3, null=True,
                                    blank=True, help_text="ADR 3.4 / Tabelle A Spalte 7a. Leer oder 0 = LQ nicht "
                                                          "zulässig.")
    lq_einheit = models.CharField("LQ-Einheit", max_length=2, choices=Mengeneinheit.choices,
                                  default=Mengeneinheit.LITER)
    eq_code = models.CharField("EQ-Code", max_length=2, choices=EQCode.choices, default=EQCode.E0,
                               help_text="Freigestellte Mengen nach ADR 3.5 (Tabelle A Spalte 7b).")
    umweltgefaehrdend = models.BooleanField("Umweltgefährdend", default=False,
                                            help_text="Kennzeichen „umweltgefährdender Stoff“ (5.2.1.8).")
    sondervorschriften = models.CharField("Sondervorschriften", max_length=100, blank=True)

    class Meta:
        abstract = True

    @property
    def gefahrzettel_text(self):
        if self.gefahrzettel:
            return self.gefahrzettel
        return "+".join(filter(None, [self.klasse, self.nebengefahren]))

    @property
    def muster_text(self):
        """Gefahrzettel-Muster für 5.4.1.1.1 c: Hauptgefahr, Nebengefahren in Klammern, z. B. „6.1 (3)“."""
        haupt, *neben = self.gefahrzettel_text.split("+")
        return f"{haupt} ({', '.join(neben)})" if neben else haupt

    @property
    def lq_zulaessig(self):
        return bool(self.lq_grenze and self.lq_grenze > 0)

    @property
    def lq_text(self):
        if not self.lq_zulaessig:
            return "LQ0 (nicht zulässig)"
        return f"{self.lq_grenze.normalize():f} {self.get_lq_einheit_display()}"

    @property
    def klassen_text(self):
        """Klasse mit Nebengefahren in Klammern, z. B. „6.1 (8)“ (Darstellung nach 5.4.1.1.1 c)."""
        if self.nebengefahren:
            return f"{self.klasse} ({self.nebengefahren.replace('+', ', ')})"
        return self.klasse

    def faktor(self):
        """Multiplikationsfaktor nach ADR 1.1.3.6.4 – ``None`` = unbegrenzt (Kategorie 0)."""
        return FAKTOREN[self.befoerderungskategorie]


FAKTOREN = {0: None, 1: Decimal("50"), 2: Decimal("3"), 3: Decimal("1"), 4: Decimal("0")}


class UNNummer(_GefahrgutFelder):
    variante = models.CharField("Variante", max_length=40, blank=True, default="",
                                help_text="Unterscheidet mehrere Einträge gleicher UN-Nummer und Verpackungsgruppe "
                                          "(z. B. unterschiedliche Klassifizierungscodes).")
    aktiv = models.BooleanField("Aktiv", default=True)
    bemerkung = models.CharField("Bemerkung", max_length=300, blank=True)
    geaendert_am = models.DateTimeField("Geändert am", auto_now=True)

    class Meta:
        verbose_name = "UN-Nummer"
        verbose_name_plural = "UN-Nummern"
        ordering = ["un_nummer", "verpackungsgruppe", "variante"]
        constraints = [models.UniqueConstraint(fields=["un_nummer", "verpackungsgruppe", "variante"],
                                               name="gg_un_eindeutig")]

    def __str__(self):
        vg = f" VG {self.verpackungsgruppe}" if self.verpackungsgruppe else ""
        return f"UN {self.un_nummer} {self.benennung[:60]}{vg}"


class ArtikelGefahrgut(_GefahrgutFelder):
    artikel = models.OneToOneField("stammdaten.Artikel", on_delete=models.CASCADE, related_name="gefahrgut",
                                   verbose_name="Artikel")
    un_eintrag = models.ForeignKey(UNNummer, null=True, blank=True, on_delete=models.SET_NULL, related_name="artikel",
                                   verbose_name="Eintrag im UN-Stamm",
                                   help_text="Vorlage für die ADR-Felder; die Werte am Artikel sind maßgeblich.")
    technische_benennung = models.CharField("Technische Benennung", max_length=200, blank=True,
                                            help_text="Bei N.A.G.-Einträgen Pflicht (3.1.2.8), z. B. „enthält "
                                                      "Xylol“.")
    menge_je_einheit = models.DecimalField("Nettomenge je Artikeleinheit", max_digits=12, decimal_places=3,
                                           default=Decimal("1"),
                                           help_text="Basis der 1000-Punkte-Berechnung (1.1.3.6.3): Liter oder kg "
                                                     "Nettomenge; bei Gegenständen Bruttomasse, bei Gasen "
                                                     "Nennfassungsraum.")
    mengeneinheit = models.CharField("Mengeneinheit", max_length=2, choices=Mengeneinheit.choices,
                                     default=Mengeneinheit.LITER)
    brutto_kg_je_einheit = models.DecimalField("Bruttomasse je Einheit (kg)", max_digits=12, decimal_places=3,
                                               null=True, blank=True,
                                               help_text="Für LQ-Summen und Beförderungspapier; leer = Artikelgewicht.")
    verpackung = models.CharField("Art der Verpackung", max_length=80, blank=True,
                                  help_text="Für das Beförderungspapier (5.4.1.1.1 e), z. B. „Kanister 3H1“.")
    lq = models.BooleanField("Versand als begrenzte Menge (LQ)", default=False,
                             help_text="Innenverpackung höchstens LQ-Grenze; zählt nicht zu den 1000 Punkten.")
    eq = models.BooleanField("Versand als freigestellte Menge (EQ)", default=False)
    aktiv = models.BooleanField("Aktiv", default=True)
    geaendert_von = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    geaendert_am = models.DateTimeField("Geändert am", auto_now=True)

    class Meta:
        verbose_name = "Gefahrgutdaten (Artikel)"
        verbose_name_plural = "Gefahrgutdaten (Artikel)"
        ordering = ["artikel__artikelnummer"]

    def __str__(self):
        return f"{self.artikel} – UN {self.un_nummer}"

    def clean(self):
        fehler = {}
        if self.lq and self.eq:
            fehler["eq"] = "Ein Artikel wird entweder als LQ oder als EQ versandt, nicht beides."
        if self.lq:
            if not self.lq_zulaessig:
                fehler["lq"] = "Für diesen Eintrag ist keine begrenzte Menge zulässig (LQ0)."
            elif self.menge_je_einheit and self.menge_je_einheit > self.lq_grenze:
                fehler["menge_je_einheit"] = (f"Nettomenge {self.menge_je_einheit.normalize():f} überschreitet die "
                                              f"LQ-Grenze {self.lq_text} je Innenverpackung.")
        if self.eq and self.eq_code == EQCode.E0:
            fehler["eq"] = "EQ-Code E0: Versand als freigestellte Menge nicht zulässig."
        if self.benennung and "N.A.G." in self.benennung.upper() and not self.technische_benennung:
            fehler["technische_benennung"] = "Bei N.A.G.-Einträgen ist die technische Benennung anzugeben."
        if fehler:
            raise ValidationError(fehler)

    def von_un_eintrag(self, eintrag):
        """Übernimmt die ADR-Felder aus dem UN-Stamm."""
        self.un_eintrag = eintrag
        for feld in UEBERNAHME_FELDER:
            setattr(self, feld, getattr(eintrag, feld))

    @property
    def befoerderungstext(self):
        """Eintrag nach ADR 5.4.1.1.1 a–d + j/k, z. B. „UN 1203 BENZIN, 3, II, (D/E)“."""
        benennung = self.benennung
        if self.technische_benennung:
            benennung = f"{benennung} ({self.technische_benennung})"
        teile = [f"UN {self.un_nummer} {benennung}", self.muster_text]
        if self.verpackungsgruppe:
            teile.append(self.verpackungsgruppe)
        if self.tunnelcode:
            teile.append(f"({self.tunnelcode})")
        text = ", ".join(teile)
        if self.umweltgefaehrdend:
            text += ", UMWELTGEFÄHRDEND"
        return text


UEBERNAHME_FELDER = ("un_nummer", "benennung", "klasse", "klassifizierungscode", "nebengefahren",
                     "verpackungsgruppe", "gefahrzettel", "tunnelcode", "befoerderungskategorie", "lq_grenze",
                     "lq_einheit", "eq_code", "umweltgefaehrdend", "sondervorschriften")


class Sprache(models.TextChoices):
    DE = "de", "Deutsch"
    EN = "en", "Englisch"
    FR = "fr", "Französisch"
    IT = "it", "Italienisch"
    NL = "nl", "Niederländisch"
    PL = "pl", "Polnisch"
    ES = "es", "Spanisch"
    CS = "cs", "Tschechisch"


def sdb_intervall_monate():
    return int(getattr(settings, "ERP_GEFAHRGUT_SDB_MONATE", 36))


class SDBQuerySet(models.QuerySet):
    def aktuell(self):
        """Nur die maßgebliche (jüngste) Version je Artikel und Sprache."""
        neuere = Sicherheitsdatenblatt.objects.filter(
            artikel=models.OuterRef("artikel"), sprache=models.OuterRef("sprache")).filter(
            models.Q(ausgabedatum__gt=models.OuterRef("ausgabedatum"))
            | models.Q(ausgabedatum=models.OuterRef("ausgabedatum"), pk__gt=models.OuterRef("pk")))
        return self.filter(~models.Exists(neuere))


class Sicherheitsdatenblatt(models.Model):
    artikel = models.ForeignKey("stammdaten.Artikel", on_delete=models.PROTECT, related_name="sicherheitsdatenblaetter",
                                verbose_name="Artikel")
    version = models.CharField("Version", max_length=30)
    ausgabedatum = models.DateField("Ausgabedatum / Überarbeitet am")
    sprache = models.CharField("Sprache", max_length=5, choices=Sprache.choices, default=Sprache.DE)
    hersteller = models.CharField("Hersteller/Lieferant", max_length=200, blank=True)
    gueltig_bis = models.DateField("Gültig bis", null=True, blank=True,
                                   help_text="Leer = Ausgabedatum + Überprüfungsintervall.")
    ueberpruefung_monate = models.PositiveSmallIntegerField(
        "Überprüfungsintervall (Monate)", null=True, blank=True,
        help_text="Leer = Standard aus ERP_GEFAHRGUT_SDB_MONATE (36 Monate).")
    dokument = models.ForeignKey("dms.Dokument", on_delete=models.PROTECT, related_name="+",
                                 verbose_name="DMS-Dokument")
    sha256 = models.CharField("SHA-256 der Datei", max_length=64)
    bemerkung = models.CharField("Bemerkung", max_length=300, blank=True)
    erstellt_von = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    erstellt_am = models.DateTimeField("Erfasst am", default=timezone.now)

    objects = SDBQuerySet.as_manager()

    class Meta:
        verbose_name = "Sicherheitsdatenblatt"
        verbose_name_plural = "Sicherheitsdatenblätter"
        ordering = ["artikel__artikelnummer", "sprache", "-ausgabedatum", "-pk"]
        constraints = [models.UniqueConstraint(fields=["artikel", "sprache", "version"], name="gg_sdb_version")]

    def __str__(self):
        return f"SDB {self.artikel} {self.sprache.upper()} V{self.version}"

    @property
    def pruefen_bis(self):
        if self.gueltig_bis:
            return self.gueltig_bis
        monate = self.ueberpruefung_monate or sdb_intervall_monate()
        jahr, monat = divmod(self.ausgabedatum.month - 1 + monate, 12)
        jahr += self.ausgabedatum.year
        tag = min(self.ausgabedatum.day, [31, 29 if jahr % 4 == 0 and (jahr % 100 or jahr % 400 == 0) else 28,
                                          31, 30, 31, 30, 31, 31, 30, 31, 30, 31][monat])
        return date(jahr, monat + 1, tag)

    def veraltet(self, stichtag=None):
        return self.pruefen_bis < (stichtag or timezone.localdate())


class DienstleisterFreigabe(models.Model):
    dienstleister = models.OneToOneField("paketversand.Versanddienstleister", on_delete=models.CASCADE,
                                         related_name="gefahrgut_freigabe", verbose_name="Versanddienstleister")
    gefahrgut_erlaubt = models.BooleanField("Gefahrgut (volle ADR-Vorschriften) erlaubt", default=False,
                                            help_text="Nur setzen, wenn ein Gefahrgutvertrag mit dem Dienstleister "
                                                      "besteht.")
    lq_erlaubt = models.BooleanField("Begrenzte Mengen (LQ) erlaubt", default=False)
    eq_erlaubt = models.BooleanField("Freigestellte Mengen (EQ) erlaubt", default=False)
    bemerkung = models.CharField("Bemerkung / Vertrag", max_length=300, blank=True)
    geaendert_am = models.DateTimeField("Geändert am", auto_now=True)

    class Meta:
        verbose_name = "Gefahrgut-Freigabe Versanddienstleister"
        verbose_name_plural = "Gefahrgut-Freigaben Versanddienstleister"
        ordering = ["dienstleister__name"]

    def __str__(self):
        return f"Gefahrgut-Freigabe {self.dienstleister}"


class Befoerderungspapier(models.Model):
    class Status(models.TextChoices):
        ARCHIVIERT = "ARCHIVIERT", "Archiviert"
        STORNIERT = "STORNIERT", "Storniert"

    nummer = models.CharField("Nummer", max_length=30, unique=True)
    lieferung = models.ForeignKey("vertrieb.Lieferung", on_delete=models.PROTECT, related_name="befoerderungspapiere",
                                  verbose_name="Lieferschein")
    status = models.CharField("Status", max_length=10, choices=Status.choices, default=Status.ARCHIVIERT,
                              db_index=True)
    inhalt = models.TextField("Inhalt (JSON, festgeschrieben)")
    inhalt_sha256 = models.CharField("SHA-256 Inhalt", max_length=64)
    punkte = models.DecimalField("Punkte (1.1.3.6)", max_digits=12, decimal_places=2, null=True, blank=True,
                                 help_text="Leer = Kategorie 0 enthalten (unbegrenzt).")
    freistellung = models.BooleanField("Freistellung nach 1.1.3.6", default=False)
    dokument = models.ForeignKey("dms.Dokument", on_delete=models.PROTECT, related_name="+",
                                 verbose_name="PDF im DMS")
    pdf_sha256 = models.CharField("SHA-256 PDF", max_length=64)
    erstellt_von = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    erstellt_am = models.DateTimeField("Erstellt am", default=timezone.now)
    storno_grund = models.CharField("Stornogrund", max_length=300, blank=True)
    storniert_von = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    storniert_am = models.DateTimeField("Storniert am", null=True, blank=True)

    class Meta:
        verbose_name = "Beförderungspapier"
        verbose_name_plural = "Beförderungspapiere"
        ordering = ["-erstellt_am", "-pk"]

    def __str__(self):
        return self.nummer

    @property
    def daten(self):
        return json.loads(self.inhalt or "{}")

    @property
    def inhalt_ok(self):
        return sha256(self.inhalt) == self.inhalt_sha256


class GGProtokoll(models.Model):
    class Aktion(models.TextChoices):
        UN = "UN", "UN-Nummer gepflegt"
        IMPORT = "IMPORT", "CSV-Import UN-Nummern"
        ARTIKEL = "ARTIKEL", "Gefahrgutdaten Artikel gepflegt"
        ARTIKEL_WEG = "ART_WEG", "Gefahrgutdaten Artikel entfernt"
        SDB = "SDB", "Sicherheitsdatenblatt erfasst"
        SDB_PRUEFUNG = "SDB_PRUEF", "SDB-Prüfung"
        PAPIER = "PAPIER", "Beförderungspapier erzeugt"
        STORNO = "STORNO", "Beförderungspapier storniert"
        FREIGABE = "FREIGABE", "Dienstleister-Freigabe gepflegt"
        SPERRE = "SPERRE", "Versand gesperrt/gewarnt"

    aktion = models.CharField("Aktion", max_length=10, choices=Aktion.choices)
    bezug = models.CharField("Bezug", max_length=60, blank=True)
    text = models.CharField("Text", max_length=500, blank=True)
    benutzer = models.ForeignKey(BENUTZER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    zeitpunkt = models.DateTimeField("Zeitpunkt", auto_now_add=True)

    class Meta:
        verbose_name = "Gefahrgutprotokoll"
        verbose_name_plural = "Gefahrgutprotokoll"
        ordering = ["-zeitpunkt", "-pk"]

    def __str__(self):
        return f"{self.zeitpunkt:%d.%m.%Y %H:%M} {self.bezug} {self.get_aktion_display()}"
