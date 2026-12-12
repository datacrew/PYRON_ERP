"""Fachlogik Gefahrgut (P5 Feature E4).

* UN-Nummern: Formatprüfung und CSV-Import mit Fehlerzeilen.
* Sicherheitsdatenblätter: Ablage im DMS (sofort revisionssicher archiviert), Status „aktuell / bald fällig /
  veraltet / fehlt", tägliche Prüfung mit E-Mail an die Gefahrgutbeauftragten.
* 1000-Punkte-Berechnung nach ADR 1.1.3.6 (LQ/EQ zählen nicht, werden aber separat ausgewiesen).
* Prüfung eines Lieferscheins auf die Pflichtangaben nach ADR 5.4.1 und Erzeugung des Beförderungspapiers
  (PDF über Django-Template + WeasyPrint, Inhalt als JSON mit SHA-256, PDF im DMS archiviert, Nummernkreis
  „BEFOERDERUNGSPAPIER"). Der Lieferschein selbst bleibt unverändert.
* Versandprüfung für den Paketversand (E1): Sperre bzw. Warnung bei Dienstleistern ohne Gefahrgut-Freigabe.

Rechtlicher Hinweis: Stand ADR 2025, ohne Gewähr – vor Produktivbetrieb durch den Gefahrgutbeauftragten prüfen.
"""
import csv
import io
import json
import logging
from dataclasses import dataclass, field
from datetime import timedelta
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Prefetch
from django.template.loader import get_template
from django.utils import timezone

from apps.core.nummernkreise import naechste_nummer

from .models import (FAKTOREN, ArtikelGefahrgut, Befoerderungspapier, GGFehler, GGProtokoll, Sicherheitsdatenblatt,
                     UNNummer, sha256)

logger = logging.getLogger(__name__)

ADR_STAND = "ADR 2025"
PUNKTE_GRENZE = Decimal("1000")
LQ_FAHRZEUG_KG = Decimal("8000")
SDB_VORWARNUNG_TAGE = 30
NULL = Decimal("0")


def _user(benutzer):
    return benutzer if getattr(benutzer, "is_authenticated", False) else None


def protokollieren(aktion, bezug="", text="", benutzer=None):
    return GGProtokoll.objects.create(aktion=aktion, bezug=str(bezug)[:60], text=str(text)[:500],
                                      benutzer=_user(benutzer))


def _dezimal(wert):
    wert = str(wert if wert is not None else "").strip().replace(" ", "")
    if not wert:
        return None
    if "," in wert:
        wert = wert.replace(".", "").replace(",", ".")
    try:
        return Decimal(wert)
    except InvalidOperation:
        raise GGFehler(f"„{wert}“ ist keine Zahl.") from None


def un_normalisieren(text):
    """„UN 1203“, „un1203“ oder „1203“ → „1203“; sonst Fehler (genau vier Ziffern)."""
    roh = (text or "").strip().upper().replace("UN", "", 1).strip()
    if len(roh) != 4 or not roh.isdigit():
        raise GGFehler(f"„{text}“ ist keine gültige UN-Nummer (genau vier Ziffern, z. B. 1203).")
    return roh


# ------------------------------------------------------------------ CSV-Import UN-Nummern

CSV_SPALTEN = ("un_nummer", "benennung", "klasse", "klassifizierungscode", "nebengefahren", "verpackungsgruppe",
               "gefahrzettel", "tunnelcode", "befoerderungskategorie", "lq_grenze", "lq_einheit", "eq_code",
               "umweltgefaehrdend", "sondervorschriften", "variante", "bemerkung")
CSV_PFLICHT = ("un_nummer", "benennung", "klasse", "befoerderungskategorie")
_WAHR = {"1", "ja", "j", "x", "true", "wahr", "yes", "y"}


@dataclass
class ImportErgebnis:
    angelegt: int = 0
    aktualisiert: int = 0
    fehler: list = field(default_factory=list)  # [(zeilennummer, meldung)]

    @property
    def meldung(self):
        text = f"{self.angelegt} angelegt, {self.aktualisiert} aktualisiert"
        return text + (f", {len(self.fehler)} Fehlerzeile(n)" if self.fehler else "")


def csv_vorlage():
    beispiel = ["1203", "BENZIN", "3", "F1", "", "II", "3", "D/E", "2", "1", "L", "E2", "ja", "243 534 664", "", ""]
    puffer = io.StringIO()
    w = csv.writer(puffer, delimiter=";")
    w.writerow(CSV_SPALTEN)
    w.writerow(beispiel)
    return puffer.getvalue()


def un_csv_importieren(daten, benutzer=None):
    """Importiert UN-Nummern aus CSV (UTF-8 oder Windows-1252, Trenner „;“ oder „,“). Gültige Zeilen werden angelegt
    bzw. über (UN-Nummer, VG, Variante) aktualisiert; fehlerhafte Zeilen werden mit Zeilennummer gemeldet."""
    if isinstance(daten, bytes):
        try:
            text = daten.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = daten.decode("cp1252")
    else:
        text = daten
    if not text.strip():
        raise GGFehler("Die CSV-Datei ist leer.")
    trenner = ";" if text.splitlines()[0].count(";") >= text.splitlines()[0].count(",") else ","
    leser = csv.DictReader(io.StringIO(text), delimiter=trenner)
    kopf = [(k or "").strip().lower() for k in (leser.fieldnames or [])]
    fehlend = [s for s in CSV_PFLICHT if s not in kopf]
    if fehlend:
        raise GGFehler("Pflichtspalten fehlen: " + ", ".join(fehlend) + f" (erwartet: {';'.join(CSV_SPALTEN)}).")
    erg = ImportErgebnis()
    for nr, roh in enumerate(leser, start=2):
        zeile = {(k or "").strip().lower(): (v or "").strip() for k, v in roh.items() if k}
        if not any(zeile.values()):
            continue
        try:
            werte = {
                "un_nummer": un_normalisieren(zeile.get("un_nummer")),
                "verpackungsgruppe": zeile.get("verpackungsgruppe", "").upper(),
                "variante": zeile.get("variante", ""),
            }
            daten_zeile = {
                "benennung": zeile.get("benennung", "").upper(), "klasse": zeile.get("klasse", ""),
                "klassifizierungscode": zeile.get("klassifizierungscode", ""),
                "nebengefahren": zeile.get("nebengefahren", ""), "gefahrzettel": zeile.get("gefahrzettel", ""),
                "tunnelcode": zeile.get("tunnelcode", "").upper(),
                "lq_einheit": (zeile.get("lq_einheit") or "L").upper(),
                "eq_code": (zeile.get("eq_code") or "E0").upper(),
                "umweltgefaehrdend": zeile.get("umweltgefaehrdend", "").lower() in _WAHR,
                "sondervorschriften": zeile.get("sondervorschriften", ""), "bemerkung": zeile.get("bemerkung", ""),
                "lq_grenze": _dezimal(zeile.get("lq_grenze")),
            }
            try:
                daten_zeile["befoerderungskategorie"] = int(zeile.get("befoerderungskategorie", ""))
            except ValueError:
                raise GGFehler("Beförderungskategorie muss 0, 1, 2, 3 oder 4 sein.") from None
            obj = UNNummer.objects.filter(**werte).first()
            neu = obj is None
            obj = obj or UNNummer(**werte)
            for k, v in daten_zeile.items():
                setattr(obj, k, v)
            obj.aktiv = True
            obj.full_clean(validate_unique=neu)
            with transaction.atomic():
                obj.save()
            if neu:
                erg.angelegt += 1
            else:
                erg.aktualisiert += 1
        except ValidationError as exc:
            erg.fehler.append((nr, "; ".join(f"{k}: {' '.join(v)}" if k != "__all__" else " ".join(v)
                                             for k, v in exc.message_dict.items())))
        except GGFehler as exc:
            erg.fehler.append((nr, str(exc)))
    protokollieren(GGProtokoll.Aktion.IMPORT, "UN-Stamm", erg.meldung, benutzer)
    return erg


# ------------------------------------------------------------------ Gefahrgutdaten am Artikel

def artikel_speichern(gg, benutzer=None):
    """Speichert die Gefahrgutdaten eines Artikels (Formular/API) mit Plausibilitätsprüfung und Protokoll."""
    gg.un_nummer = un_normalisieren(gg.un_nummer)
    gg.full_clean()
    gg.geaendert_von = _user(benutzer)
    gg.save()
    protokollieren(GGProtokoll.Aktion.ARTIKEL, gg.artikel.artikelnummer, gg.befoerderungstext, benutzer)
    return gg


def artikel_entfernen(gg, benutzer=None):
    text = f"{gg.artikel.artikelnummer}: {gg.befoerderungstext}"
    gg.delete()
    protokollieren(GGProtokoll.Aktion.ARTIKEL_WEG, text[:60], text, benutzer)


# ------------------------------------------------------------------ Sicherheitsdatenblätter

def sdb_anlegen(artikel, daten, dateiname, *, version, ausgabedatum, sprache="de", gueltig_bis=None,
                ueberpruefung_monate=None, hersteller="", bemerkung="", benutzer=None):
    """Neue SDB-Version: Datei als DMS-Dokument ablegen und sofort revisionssicher archivieren (WORM), Version mit
    SHA-256 unveränderbar erfassen."""
    from apps.dms import services as dms
    from apps.dms.models import Dokument, Dokumentart

    if not dateiname.lower().endswith(".pdf"):
        raise GGFehler("Sicherheitsdatenblätter bitte als PDF hochladen.")
    version = (version or "").strip()
    if not version:
        raise GGFehler("Die Version des Sicherheitsdatenblatts ist anzugeben.")
    if ausgabedatum > timezone.localdate():
        raise GGFehler("Das Ausgabedatum darf nicht in der Zukunft liegen.")
    if gueltig_bis and gueltig_bis < ausgabedatum:
        raise GGFehler("„Gültig bis“ liegt vor dem Ausgabedatum.")
    if Sicherheitsdatenblatt.objects.filter(artikel=artikel, sprache=sprache, version=version).exists():
        raise GGFehler(f"Version {version} ({sprache}) ist für diesen Artikel bereits erfasst – neue Fassungen "
                       f"bitte mit neuer Versionsnummer anlegen.")
    try:
        with transaction.atomic():
            dok = dms.dokument_anlegen(daten, dateiname, art=Dokumentart.SONSTIGES,
                                       titel=f"SDB {artikel.artikelnummer} {sprache.upper()} V{version}",
                                       benutzer=benutzer, quelle_text="Sicherheitsdatenblatt (Gefahrgut)")
            Dokument.objects.filter(pk=dok.pk).update(
                status=Dokument.Status.ABGELEGT, belegdatum=ausgabedatum,
                metadaten={"gefahrgut": "SDB", "artikel": artikel.artikelnummer, "version": version,
                           "sprache": sprache})
            dok.refresh_from_db()
            dms.archivieren(dok, benutzer)
            v = dok.versionen.order_by("-pk").first()
            sdb = Sicherheitsdatenblatt.objects.create(
                artikel=artikel, version=version, ausgabedatum=ausgabedatum, sprache=sprache,
                gueltig_bis=gueltig_bis, ueberpruefung_monate=ueberpruefung_monate or None,
                hersteller=hersteller[:200], bemerkung=bemerkung[:300], dokument=dok, sha256=v.sha256,
                erstellt_von=_user(benutzer))
            protokollieren(GGProtokoll.Aktion.SDB, artikel.artikelnummer,
                           f"SDB V{version} ({sprache}) vom {ausgabedatum:%d.%m.%Y}, DMS {dok.nummer}, "
                           f"SHA-256 {v.sha256}", benutzer)
    except dms.DmsFehler as exc:
        raise GGFehler(str(exc)) from exc
    return sdb


def sdb_datei(sdb):
    """Liest die SDB-Datei aus dem DMS und prüft die Prüfsumme."""
    v = sdb.dokument.versionen.filter(sha256=sdb.sha256).order_by("pk").first()
    if v is None:
        raise GGFehler("Datei zum Sicherheitsdatenblatt nicht gefunden.")
    with v.datei.open("rb") as f:
        daten = f.read()
    if sha256_bytes(daten) != sdb.sha256:
        raise GGFehler("Prüfsumme des Sicherheitsdatenblatts stimmt nicht – Datei verändert?")
    return daten, v.dateiname


def sha256_bytes(daten):
    import hashlib

    return hashlib.sha256(daten).hexdigest()


@dataclass
class SDBStatus:
    artikel: object
    gefahrgut: object
    sdb: object = None            # maßgebliche Version (Deutsch bevorzugt)
    status: str = "FEHLT"         # OK, BALD, VERALTET, FEHLT
    pruefen_bis: object = None

    STUFEN = {"OK": ("success", "aktuell"), "BALD": ("warning", "bald zu prüfen"),
              "VERALTET": ("danger", "veraltet"), "FEHLT": ("danger", "fehlt")}

    @property
    def stufe(self):
        return self.STUFEN[self.status][0]

    @property
    def text(self):
        return self.STUFEN[self.status][1]

    @property
    def warnung(self):
        return self.status in ("VERALTET", "FEHLT")


def _status_fuer(gg, sdbs, stichtag):
    eigene = [s for s in sdbs if s.artikel_id == gg.artikel_id]
    eigene.sort(key=lambda s: (s.sprache != "de", -s.ausgabedatum.toordinal(), -s.pk))
    st = SDBStatus(artikel=gg.artikel, gefahrgut=gg)
    if eigene:
        st.sdb = eigene[0]
        st.pruefen_bis = st.sdb.pruefen_bis
        if st.pruefen_bis < stichtag:
            st.status = "VERALTET"
        elif st.pruefen_bis <= stichtag + timedelta(days=SDB_VORWARNUNG_TAGE):
            st.status = "BALD"
        else:
            st.status = "OK"
    return st


def sdb_status(gefahrgut_qs=None, stichtag=None):
    """SDB-Status je aktivem Gefahrgutartikel (zwei Abfragen, unabhängig von der Anzahl)."""
    stichtag = stichtag or timezone.localdate()
    ggs = list((gefahrgut_qs if gefahrgut_qs is not None else ArtikelGefahrgut.objects.filter(aktiv=True))
               .select_related("artikel"))
    sdbs = list(Sicherheitsdatenblatt.objects.aktuell().filter(artikel_id__in=[g.artikel_id for g in ggs]))
    return [_status_fuer(g, sdbs, stichtag) for g in ggs]


def sdb_pruefung(benutzer=None, fortschritt=None):
    """Täglicher Lauf: veraltete/fehlende SDB ermitteln, protokollieren, Ereignis senden und die Benutzer mit dem
    Recht „Gefahrgutdaten pflegen“ per E-Mail (Standard-Versandpostfach) benachrichtigen. Fehler beim Versand brechen
    den Lauf nie ab."""
    stati = sdb_status()
    problem = [s for s in stati if s.warnung]
    bald = [s for s in stati if s.status == "BALD"]
    meldung = (f"{len(stati)} Gefahrgutartikel geprüft: {len(problem)} mit veraltetem/fehlendem SDB, "
               f"{len(bald)} bald fällig.")
    gesendet = False
    if problem or bald:
        from apps.core.events import veroeffentlichen

        veroeffentlichen("gefahrgut.sdb_veraltet", artikel=[s.artikel.pk for s in problem],
                         bald=[s.artikel.pk for s in bald])
        gesendet = _mail_senden(problem, bald)
    protokollieren(GGProtokoll.Aktion.SDB_PRUEFUNG, "SDB", meldung + (" E-Mail versendet." if gesendet else ""),
                   benutzer)
    if fortschritt:
        fortschritt(100, meldung)
    return {"meldung": meldung, "geprueft": len(stati), "veraltet": len(problem), "bald": len(bald),
            "mail": gesendet}


def empfaenger_pflege():
    from apps.core.permissions import hat_recht

    User = get_user_model()
    return [u for u in User.objects.filter(is_active=True).exclude(email="").order_by("pk")
            if hat_recht(u, "gefahrgut", "aendern")]


def _mail_senden(problem, bald):
    if not getattr(settings, "ERP_GEFAHRGUT_MAIL", True) or "apps.postfach" not in settings.INSTALLED_APPS:
        return False
    empfaenger = empfaenger_pflege()
    if not empfaenger:
        return False
    zeilen = [f"- {s.artikel.artikelnummer} {s.artikel.bezeichnung}: SDB {s.text}"
              + (f" (zu prüfen bis {s.pruefen_bis:%d.%m.%Y})" if s.pruefen_bis else "") for s in problem + bald]
    text = ("Folgende Sicherheitsdatenblätter sind veraltet, fehlen oder sind bald zu prüfen:\n\n" + "\n".join(zeilen)
            + "\n\nBitte aktuelle Fassungen beim Hersteller anfordern und im ERP unter Gefahrgut → "
              "Sicherheitsdatenblätter hochladen.")
    try:
        from apps.postfach.dienste import neue_message_id
        from apps.postfach.models import Postfach
        from apps.postfach.provider import AusgehendeMail, provider_fuer

        postfach = Postfach.standard_versand()
        if postfach is None:
            return False
        provider_fuer(postfach).senden(AusgehendeMail(
            an=[u.email for u in empfaenger], betreff=f"Gefahrgut: {len(problem)} SDB veraltet/fehlend",
            text=text, message_id=neue_message_id(postfach.absender_adresse)))
        return True
    except Exception:  # Versandfehler dürfen die Prüfung nie stören
        logger.exception("SDB-Benachrichtigung konnte nicht versendet werden")
        return False


# ------------------------------------------------------------------ 1000-Punkte-Berechnung (ADR 1.1.3.6)

@dataclass
class Punkteergebnis:
    je_kategorie: dict            # {kategorie: Menge (kg/L)} nur voll ADR-pflichtige Mengen
    punkte: object                # Decimal oder None (Kategorie 0 enthalten → unbegrenzt)
    kategorie0: bool
    freistellung: bool
    lq_brutto_kg: Decimal
    lq_positionen: int
    eq_positionen: int

    @property
    def lq_fahrzeug_kennzeichnung(self):
        """ADR 3.4.13/3.4.14: Fahrzeuge > 12 t mit mehr als 8 t LQ-Bruttomasse sind mit LQ-Kennzeichen zu versehen."""
        return self.lq_brutto_kg > LQ_FAHRZEUG_KG

    @property
    def nur_freigestellt(self):
        return not self.je_kategorie and (self.lq_positionen or self.eq_positionen)

    @property
    def text(self):
        if self.kategorie0:
            return "Beförderungskategorie 0 enthalten – keine Freistellung nach 1.1.3.6 möglich."
        if not self.je_kategorie:
            return "Keine voll ADR-pflichtigen Mengen (nur LQ/EQ oder kein Gefahrgut)."
        if self.freistellung:
            return (f"{self.punkte.normalize():f} Punkte ≤ 1000 – Freistellung nach ADR 1.1.3.6 greift "
                    f"(Beförderungspapier und Feuerlöscher 2 kg weiterhin erforderlich).")
        return f"{self.punkte.normalize():f} Punkte > 1000 – keine Freistellung, volle ADR-Vorschriften."


def punkte_berechnen(zeilen):
    """``zeilen``: Iterable von Dicts mit ``kategorie`` (0–4), ``menge`` (kg/L nach 1.1.3.6.3), optional ``lq``,
    ``eq`` (bool) und ``brutto_kg``. Punkte = Σ Menge × Faktor (Kat. 1: 50, 2: 3, 3: 1, 4: 0); Kategorie 0 =
    unbegrenzt. LQ- und EQ-Mengen zählen nicht, LQ-Bruttomasse wird separat summiert."""
    je_kategorie, lq_brutto, lq_n, eq_n = {}, NULL, 0, 0
    for z in zeilen:
        if z.get("lq"):
            lq_n += 1
            lq_brutto += Decimal(z.get("brutto_kg") or 0)
            continue
        if z.get("eq"):
            eq_n += 1
            continue
        kat = int(z["kategorie"])
        if kat not in FAKTOREN:
            raise GGFehler(f"Unbekannte Beförderungskategorie {kat}.")
        je_kategorie[kat] = je_kategorie.get(kat, NULL) + Decimal(z["menge"])
    kat0 = 0 in je_kategorie
    punkte = None if kat0 else sum((m * FAKTOREN[k] for k, m in je_kategorie.items()), NULL)
    return Punkteergebnis(je_kategorie=dict(sorted(je_kategorie.items())), punkte=punkte, kategorie0=kat0,
                          freistellung=bool(je_kategorie) and not kat0 and punkte <= PUNKTE_GRENZE,
                          lq_brutto_kg=lq_brutto, lq_positionen=lq_n, eq_positionen=eq_n)


# ------------------------------------------------------------------ Prüfung Lieferschein / Pflichtangaben ADR 5.4.1

VG_PFLICHT_KLASSEN = ("3", "4.1", "4.2", "4.3", "5.1", "6.1", "8")


@dataclass
class Position:
    pos: int
    artikel: object
    gg: object
    anzahl: Decimal               # Liefermenge in Artikeleinheiten (≈ Anzahl Versandstücke)
    menge: Decimal                # Nettomenge kg/L
    brutto_kg: Decimal
    punkte: object

    def als_dict(self):
        g = self.gg
        return {"pos": self.pos, "artikelnummer": self.artikel.artikelnummer, "artikel": self.artikel.bezeichnung,
                "text": g.befoerderungstext, "un_nummer": g.un_nummer, "benennung": g.benennung,
                "technische_benennung": g.technische_benennung, "klasse": g.klasse, "muster": g.muster_text,
                "verpackungsgruppe": g.verpackungsgruppe, "tunnelcode": g.tunnelcode,
                "kategorie": g.befoerderungskategorie, "umweltgefaehrdend": g.umweltgefaehrdend,
                "lq": g.lq, "eq": g.eq, "eq_code": g.eq_code, "anzahl": f"{self.anzahl.normalize():f}",
                "verpackung": g.verpackung, "menge": f"{self.menge.normalize():f}", "einheit": g.mengeneinheit,
                "brutto_kg": f"{self.brutto_kg.normalize():f}",
                "punkte": None if self.punkte is None else f"{self.punkte.normalize():f}"}


@dataclass
class Pruefung:
    lieferung: object
    positionen: list
    ergebnis: Punkteergebnis
    absender: dict
    empfaenger: dict
    fehler: list
    warnungen: list
    sdb: list

    @property
    def hat_gefahrgut(self):
        return bool(self.positionen)

    @property
    def ok(self):
        return self.hat_gefahrgut and not self.fehler

    def inhalt(self, nummer, datum):
        e = self.ergebnis
        return {
            "nummer": nummer, "datum": datum.isoformat(), "adr_stand": ADR_STAND,
            "lieferschein": self.lieferung.nummer, "lieferung_id": self.lieferung.pk,
            "absender": self.absender, "empfaenger": self.empfaenger,
            "positionen": [p.als_dict() for p in self.positionen],
            "je_kategorie": {str(k): f"{m.normalize():f}" for k, m in e.je_kategorie.items()},
            "punkte": None if e.punkte is None else f"{e.punkte.normalize():f}",
            "kategorie0": e.kategorie0, "freistellung": e.freistellung,
            "lq_brutto_kg": f"{e.lq_brutto_kg.normalize():f}", "lq_fahrzeug_kennzeichnung":
                e.lq_fahrzeug_kennzeichnung, "hinweis": e.text, "warnungen": self.warnungen,
        }


def _absender():
    from apps.core.models import Mandant

    m = Mandant.aktuell()
    return {"name": getattr(m, "name", "") or "", "strasse": getattr(m, "strasse", "") or "",
            "plz": getattr(m, "plz", "") or "", "ort": getattr(m, "ort", "") or "",
            "land": getattr(m, "land", "") or "DE"}


def _empfaenger(lf):
    return {"name": lf.name, "strasse": lf.strasse, "plz": lf.plz, "ort": lf.ort, "land": lf.land}


def gefahrgut_positionen(lieferung):
    """Lieferscheinpositionen mit aktiven Gefahrgutdaten (eine Abfrage)."""
    from apps.vertrieb.models import LieferPosition

    qs = (LieferPosition.objects.filter(lieferung=lieferung, auftrag_position__artikel__gefahrgut__aktiv=True)
          .select_related("auftrag_position__artikel__gefahrgut__un_eintrag")
          .order_by("auftrag_position__position", "pk"))
    return list(qs)


def pflichtangaben_pruefen(gg):
    """Fehlende/unplausible Pflichtangaben nach 5.4.1.1.1 a–d, k für eine Position (Liste deutscher Meldungen)."""
    fehler = []
    try:
        un_normalisieren(gg.un_nummer)
    except GGFehler as exc:
        fehler.append(str(exc))
    if not gg.benennung.strip():
        fehler.append("offizielle Benennung fehlt")
    if not gg.gefahrzettel_text:
        fehler.append("Gefahrzettel-Muster fehlt")
    if not gg.verpackungsgruppe and gg.klasse in VG_PFLICHT_KLASSEN and not gg.lq and not gg.eq:
        if gg.un_eintrag is None or gg.un_eintrag.verpackungsgruppe:
            fehler.append(f"Verpackungsgruppe fehlt (Klasse {gg.klasse})")
    if not gg.tunnelcode and not gg.lq and not gg.eq:
        fehler.append("Tunnelbeschränkungscode fehlt (für keine Beschränkung „–“ wählen)")
    if "N.A.G." in gg.benennung.upper() and not gg.technische_benennung:
        fehler.append("technische Benennung fehlt (N.A.G.)")
    return fehler


def lieferung_pruefen(lieferung, stichtag=None):
    """Prüft einen Lieferschein auf Gefahrgut: Pflichtangaben, SDB-Stand und 1000-Punkte-Berechnung."""
    positionen, fehler, zeilen = [], [], []
    for lp in gefahrgut_positionen(lieferung):
        art = lp.auftrag_position.artikel
        gg = art.gefahrgut
        menge = (lp.menge * gg.menge_je_einheit).quantize(Decimal("0.001"))
        brutto_je = gg.brutto_kg_je_einheit if gg.brutto_kg_je_einheit is not None else (art.gewicht_kg or NULL)
        brutto = (lp.menge * brutto_je).quantize(Decimal("0.001"))
        faktor = None if (gg.lq or gg.eq) else FAKTOREN.get(gg.befoerderungskategorie)
        punkte = None if (gg.lq or gg.eq or faktor is None) else menge * faktor
        positionen.append(Position(len(positionen) + 1, art, gg, lp.menge, menge, brutto, punkte))
        zeilen.append({"kategorie": gg.befoerderungskategorie, "menge": menge, "lq": gg.lq, "eq": gg.eq,
                       "brutto_kg": brutto})
        for f in pflichtangaben_pruefen(gg):
            fehler.append(f"Pos. {len(positionen)} ({art.artikelnummer}): {f}")
    absender, empfaenger = _absender(), _empfaenger(lieferung)
    if positionen:
        if not (absender["name"] and absender["ort"]):
            fehler.append("Absender unvollständig (Firmenname und Ort im Mandanten pflegen)")
        if not (empfaenger["name"] and empfaenger["ort"]):
            fehler.append("Empfänger unvollständig (Name und Ort im Lieferschein)")
    ergebnis = punkte_berechnen(zeilen)
    stati, warnungen = [], []
    if positionen:
        ids = {p.gg.pk for p in positionen}
        stati = sdb_status(ArtikelGefahrgut.objects.filter(pk__in=ids), stichtag)
        warnungen = [f"SDB {s.text}: {s.artikel.artikelnummer} {s.artikel.bezeichnung}" for s in stati if s.warnung]
        if ergebnis.lq_fahrzeug_kennzeichnung:
            warnungen.append("Mehr als 8 t LQ-Bruttomasse: Fahrzeug (> 12 t) mit LQ-Kennzeichen versehen "
                             "(ADR 3.4.13).")
    return Pruefung(lieferung, positionen, ergebnis, absender, empfaenger, fehler, warnungen, stati)


def hinweis_fuer_lieferung(lieferung):
    """Kurzinfo für den Lieferschein-Hinweis (ohne den Lieferschein zu ändern)."""
    p = lieferung_pruefen(lieferung)
    papier = (Befoerderungspapier.objects.filter(lieferung=lieferung, status=Befoerderungspapier.Status.ARCHIVIERT)
              .order_by("-pk").first()) if p.hat_gefahrgut else None
    return {"pruefung": p, "papier": papier}


# ------------------------------------------------------------------ Beförderungspapier

def papier_erzeugen(lieferung, benutzer=None):
    """Erzeugt das Beförderungspapier: Nummer aus dem Nummernkreis, Inhalt als JSON (SHA-256), PDF über
    Django-Template + WeasyPrint, Ablage revisionssicher im DMS. Der Lieferschein bleibt unverändert."""
    from weasyprint import HTML

    from apps.dms import services as dms
    from apps.dms.models import Dokument, Dokumentart

    if lieferung.status == "STORNIERT":
        raise GGFehler("Der Lieferschein ist storniert.")
    pruefung = lieferung_pruefen(lieferung)
    if not pruefung.hat_gefahrgut:
        raise GGFehler("Der Lieferschein enthält keine Gefahrgutpositionen.")
    if pruefung.fehler:
        raise GGFehler("Pflichtangaben fehlen: " + "; ".join(pruefung.fehler))
    vorhanden = Befoerderungspapier.objects.filter(lieferung=lieferung,
                                                   status=Befoerderungspapier.Status.ARCHIVIERT).first()
    if vorhanden:
        raise GGFehler(f"Zum Lieferschein besteht bereits das Beförderungspapier {vorhanden.nummer} – "
                       f"für eine neue Fassung zuerst stornieren.")
    with transaction.atomic():
        jetzt = timezone.now()
        nummer = naechste_nummer("BEFOERDERUNGSPAPIER", timezone.localdate(jetzt))
        daten = pruefung.inhalt(nummer, timezone.localdate(jetzt))
        inhalt = json.dumps(daten, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        pruefsumme = sha256(inhalt)
        html = get_template("gefahrgut/pdf/befoerderungspapier.html").render(
            {"d": daten, "pruefung": pruefung, "pruefsumme": pruefsumme, "erstellt_am": jetzt})
        pdf = HTML(string=html, base_url=str(settings.BASE_DIR)).write_pdf()
        try:
            dok = dms.dokument_anlegen(pdf, f"{nummer}.pdf", art=Dokumentart.SONSTIGES,
                                       titel=f"Beförderungspapier {nummer} zu {lieferung.nummer}",
                                       benutzer=benutzer, quelle_text="Beförderungspapier (Gefahrgut)")
            Dokument.objects.filter(pk=dok.pk).update(
                status=Dokument.Status.ABGELEGT, belegdatum=timezone.localdate(jetzt),
                metadaten={"gefahrgut": "BEFOERDERUNGSPAPIER", "nummer": nummer, "lieferschein": lieferung.nummer,
                           "inhalt_sha256": pruefsumme})
            dok.refresh_from_db()
            dms.archivieren(dok, benutzer)
        except dms.DmsFehler as exc:
            raise GGFehler(str(exc)) from exc
        e = pruefung.ergebnis
        papier = Befoerderungspapier.objects.create(
            nummer=nummer, lieferung=lieferung, inhalt=inhalt, inhalt_sha256=pruefsumme, punkte=e.punkte,
            freistellung=e.freistellung, dokument=dok, pdf_sha256=sha256_bytes(pdf), erstellt_von=_user(benutzer),
            erstellt_am=jetzt)
        protokollieren(GGProtokoll.Aktion.PAPIER, nummer,
                       f"zu {lieferung.nummer}: {len(pruefung.positionen)} Position(en), {e.text} "
                       f"PDF SHA-256 {papier.pdf_sha256}", benutzer)
    return papier


def papier_pdf(papier):
    """Archiviertes PDF lesen (Prüfsumme wird kontrolliert)."""
    v = papier.dokument.versionen.filter(sha256=papier.pdf_sha256).order_by("pk").first()
    if v is None:
        raise GGFehler(f"PDF zu {papier.nummer} nicht gefunden.")
    with v.datei.open("rb") as f:
        daten = f.read()
    if sha256_bytes(daten) != papier.pdf_sha256:
        raise GGFehler(f"Prüfsumme des Beförderungspapiers {papier.nummer} stimmt nicht – Datei verändert?")
    return daten, f"{papier.nummer}.pdf"


def papier_stornieren(papier, grund, benutzer=None):
    grund = (grund or "").strip()
    if not grund:
        raise GGFehler("Bitte einen Stornogrund angeben.")
    if papier.status != Befoerderungspapier.Status.ARCHIVIERT:
        raise GGFehler(f"{papier.nummer} ist bereits storniert.")
    with transaction.atomic():
        papier.status = Befoerderungspapier.Status.STORNIERT
        papier.storno_grund = grund[:300]
        papier.storniert_am = timezone.now()
        papier.storniert_von = _user(benutzer)
        papier.save(update_fields=["status", "storno_grund", "storniert_am", "storniert_von"])
        protokollieren(GGProtokoll.Aktion.STORNO, papier.nummer, grund, benutzer)
    return papier


# ------------------------------------------------------------------ Paketversand (E1)

@dataclass
class Versandpruefung:
    status: str = "OK"            # OK, WARNUNG, SPERRE
    meldungen: list = field(default_factory=list)

    @property
    def gesperrt(self):
        return self.status == "SPERRE"

    @property
    def meldung(self):
        return " ".join(self.meldungen)


def versand_pruefen(lieferung, dienstleister):
    """Prüft, ob der Dienstleister die Gefahrgutpositionen des Lieferscheins befördern darf.

    Ohne passende Freigabe: Sperre (``ERP_GEFAHRGUT_VERSAND_SPERRE``, Standard) bzw. Warnung. Veraltete oder
    fehlende Sicherheitsdatenblätter erzeugen eine Warnung."""
    erg = Versandpruefung()
    positionen = gefahrgut_positionen(lieferung)
    if not positionen:
        return erg
    arten = {"LQ" if p.auftrag_position.artikel.gefahrgut.lq else "EQ" if p.auftrag_position.artikel.gefahrgut.eq
             else "ADR" for p in positionen}
    from .models import DienstleisterFreigabe

    fg = DienstleisterFreigabe.objects.filter(dienstleister=dienstleister).first() if dienstleister else None
    fehlt = []
    if "ADR" in arten and not (fg and fg.gefahrgut_erlaubt):
        fehlt.append("Gefahrgut")
    if "LQ" in arten and not (fg and (fg.lq_erlaubt or fg.gefahrgut_erlaubt)):
        fehlt.append("begrenzte Mengen (LQ)")
    if "EQ" in arten and not (fg and (fg.eq_erlaubt or fg.gefahrgut_erlaubt)):
        fehlt.append("freigestellte Mengen (EQ)")
    if fehlt:
        sperre = getattr(settings, "ERP_GEFAHRGUT_VERSAND_SPERRE", True)
        erg.status = "SPERRE" if sperre else "WARNUNG"
        erg.meldungen.append(f"Der Lieferschein enthält Gefahrgut; „{dienstleister}“ hat keine Freigabe für "
                             f"{', '.join(fehlt)} (Gefahrgut → Dienstleister-Freigaben)."
                             + (" Versand gesperrt." if sperre else ""))
    stati = sdb_status(ArtikelGefahrgut.objects.filter(
        pk__in={p.auftrag_position.artikel.gefahrgut.pk for p in positionen}))
    veraltet = [s for s in stati if s.warnung]
    if veraltet:
        if erg.status == "OK":
            erg.status = "WARNUNG"
        erg.meldungen.append("Sicherheitsdatenblatt veraltet/fehlt: "
                             + ", ".join(s.artikel.artikelnummer for s in veraltet) + ".")
    return erg


def versand_freigeben_oder_sperren(lieferung, dienstleister, benutzer=None):
    """Hook für ``apps.paketversand.services.sendung_anlegen``: wirft bei Sperre ``GGFehler`` und protokolliert."""
    erg = versand_pruefen(lieferung, dienstleister)
    if erg.status != "OK":
        protokollieren(GGProtokoll.Aktion.SPERRE, lieferung.nummer, f"{erg.status}: {erg.meldung}", benutzer)
    if erg.gesperrt:
        raise GGFehler(erg.meldung)
    return erg


def lieferungen_mit_gefahrgut(qs=None):
    """Lieferscheine mit mindestens einer Gefahrgutposition (Abfrage für Listen)."""
    from apps.vertrieb.models import Lieferung

    qs = qs if qs is not None else Lieferung.objects.all()
    return (qs.filter(positionen__auftrag_position__artikel__gefahrgut__aktiv=True).distinct()
            .select_related("beleg", "auftrag")
            .prefetch_related(Prefetch("befoerderungspapiere",
                                       queryset=Befoerderungspapier.objects.filter(
                                           status=Befoerderungspapier.Status.ARCHIVIERT))))
