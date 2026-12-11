"""Fachlogik Zoll (P5 C1): Zollsatzfindung, Satzpflege ohne Rückwirkung und Einfuhr-Referenzkalkulation.

Rechenweg je Position (alle Beträge in EUR, kaufmännisch auf Cent gerundet):

    Warenwert EUR   = Warenwert / Kurs
    Zollwert        = Warenwert EUR + Anteil Fracht bis EU-Grenze + Anteil Versicherung   (CIF, Art. 70/71 UZK)
    Zoll            = Zollwert × Zollsatz
    EUSt-Bemessung  = Zollwert + Zoll + Anteil Fracht ab Grenze bis Bestimmungsort        (§ 11 UStG)
    EUSt            = EUSt-Bemessung × EUSt-Satz        (als Vorsteuer abziehbar → nicht im Einstandswert)
    Einstandswert   = Warenwert EUR + Fracht + Versicherung + Fracht ab Grenze + Nebenkosten + Zoll
    Einstandspreis  = Einstandswert / Menge (4 Nachkommastellen)

Kopfkosten werden nach Warenwert oder Bruttogewicht auf die Positionen verteilt; der Rundungsrest geht an die
Position mit dem größten Schlüssel, damit die Summe exakt stimmt. „Sonstige Nebenkosten“ (z. B. Abfertigungs-
gebühr des Spediteurs) fließen vereinfachend nicht in die EUSt-Bemessung ein.
"""
import csv
import io
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone

from apps.stammdaten.models import zolltarifnummer_normalisieren

from .models import EU_LAENDER, Einfuhrkalkulation, Einfuhrkalkulationsposition, ZollFehler, Zollsatz

ZWEI, VIER, NULL = Decimal("0.01"), Decimal("0.0001"), Decimal("0")
SATZFELDER = ("drittlandszollsatz", "praeferenzzollsatz", "eust_satz", "warennummer", "ursprungsland", "gueltig_ab")


def _cent(wert):
    return Decimal(wert).quantize(ZWEI, ROUND_HALF_UP)


def heute():
    return timezone.localdate()


# ================================================================== Satzfindung

def satz_finden(warennummer, ursprungsland, stichtag=None):
    """Gültigen Zollsatz für Warennummer/Land zum Stichtag (eine Abfrage).

    Vorrang: längste Warennummer → landesspezifischer Satz vor „alle Drittländer“ → jüngstes ``gueltig_ab``."""
    nummer = zolltarifnummer_normalisieren(warennummer)
    if len(nummer) < 2:
        return None
    stichtag = stichtag or heute()
    land = (ursprungsland or "").upper()
    praefixe = [nummer[:k] for k in range(2, min(len(nummer), 10) + 1)]
    kandidaten = Zollsatz.objects.filter(
        Q(gueltig_bis__isnull=True) | Q(gueltig_bis__gte=stichtag),
        warennummer__in=praefixe, ursprungsland__in={land, ""}, gueltig_ab__lte=stichtag)
    beste = None
    for s in kandidaten:
        schluessel = (len(s.warennummer), s.ursprungsland != "", s.gueltig_ab)
        if beste is None or schluessel > beste[0]:
            beste = (schluessel, s)
    return beste[1] if beste else None


# ================================================================== Satzpflege (ohne Rückwirkung)

def _normalisieren(daten):
    d = dict(daten)
    d["warennummer"] = zolltarifnummer_normalisieren(d.get("warennummer", ""))
    d["ursprungsland"] = (d.get("ursprungsland") or "").strip().upper()
    return d


@transaction.atomic
def satz_anlegen(daten, benutzer=None, stichtag_heute=None):
    """Neuen Satz anlegen. Gibt es für Warennummer/Land schon Sätze, beginnt der neue frühestens heute und
    beendet den laufenden Satz am Vortag (keine Rückwirkung). Die Ersterfassung darf in der Vergangenheit beginnen."""
    t = stichtag_heute or heute()
    d = _normalisieren(daten)
    satz = Zollsatz(**d, erfasst_von=benutzer if getattr(benutzer, "pk", None) else None)
    try:
        satz.full_clean(validate_unique=False, validate_constraints=False)
    except ValidationError as exc:
        raise ZollFehler("; ".join(f"{k}: {' '.join(v)}" if k != "__all__" else " ".join(v)
                                   for k, v in exc.message_dict.items())) from exc
    if satz.gueltig_bis and satz.gueltig_bis < satz.gueltig_ab:
        raise ZollFehler("„Gültig bis“ liegt vor „Gültig ab“.")
    vorhandene = list(Zollsatz.objects.select_for_update().filter(
        warennummer=satz.warennummer, ursprungsland=satz.ursprungsland).order_by("gueltig_ab"))
    if vorhandene:
        if satz.gueltig_ab < t:
            raise ZollFehler(f"Keine Rückwirkung: Für {satz.warennummer}/{satz.ursprungsland or 'alle Drittländer'} "
                             f"gibt es bereits Sätze – ein neuer Satz beginnt frühestens heute ({t:%d.%m.%Y}).")
        spaeter = [s for s in vorhandene if s.gueltig_ab >= satz.gueltig_ab]
        if spaeter:
            raise ZollFehler(f"Überschneidung: Es gibt bereits einen Satz ab {spaeter[0].gueltig_ab:%d.%m.%Y}. "
                             "Einen noch nicht wirksamen Satz korrigieren oder löschen.")
        laufend = vorhandene[-1]
        if laufend.gueltig_bis is None or laufend.gueltig_bis >= satz.gueltig_ab:
            laufend.gueltig_bis = satz.gueltig_ab - timedelta(days=1)
            laufend.save(update_fields=["gueltig_bis", "geaendert_am"])
    satz.save()
    return satz


@transaction.atomic
def satz_beenden(satz, gueltig_bis, stichtag_heute=None):
    """Gültigkeit beenden – frühestens zum gestrigen Tag (der Satz bleibt für vergangene Kalkulationen erhalten)."""
    t = stichtag_heute or heute()
    satz = Zollsatz.objects.select_for_update().get(pk=satz.pk)
    if satz.gueltig_bis and satz.gueltig_bis < t:
        raise ZollFehler("Der Satz ist bereits abgelaufen und unveränderbar.")
    if gueltig_bis < t - timedelta(days=1):
        raise ZollFehler(f"Keine Rückwirkung: „Gültig bis“ frühestens {t - timedelta(days=1):%d.%m.%Y}.")
    if gueltig_bis < satz.gueltig_ab:
        if satz.gueltig_ab > t:
            raise ZollFehler("Ein noch nicht wirksamer Satz wird gelöscht statt beendet.")
        raise ZollFehler("„Gültig bis“ liegt vor „Gültig ab“.")
    satz.gueltig_bis = gueltig_bis
    satz.save(update_fields=["gueltig_bis", "geaendert_am"])
    return satz


def satz_aenderbar(satz, stichtag_heute=None):
    """Werte dürfen nur korrigiert werden, solange der Satz noch nicht wirksam ist (gueltig_ab in der Zukunft)."""
    return satz.gueltig_ab > (stichtag_heute or heute())


@transaction.atomic
def satz_loeschen(satz, stichtag_heute=None):
    if not satz_aenderbar(satz, stichtag_heute):
        raise ZollFehler("Wirksame oder vergangene Sätze werden nie gelöscht – stattdessen beenden.")
    if Einfuhrkalkulationsposition.objects.filter(zollsatz=satz).exists():
        raise ZollFehler("Der Satz wurde bereits in Kalkulationen verwendet.")
    satz.delete()


# ================================================================== CSV-Import

CSV_SPALTEN = ["warennummer", "ursprungsland", "drittlandszollsatz", "praeferenzzollsatz", "eust_satz",
               "gueltig_ab", "gueltig_bis", "quelle", "bemerkung"]
CSV_PFLICHT = ("warennummer", "drittlandszollsatz", "gueltig_ab")


def vorlage_csv():
    return ("warennummer;ursprungsland;drittlandszollsatz;praeferenzzollsatz;eust_satz;gueltig_ab;gueltig_bis;"
            "quelle;bemerkung\n"
            "84818081;;2,2;;19;01.01.2026;;EZT-Online;Absperrarmaturen erga omnes\n"
            "84818081;KR;2,2;0;19;01.01.2026;;EZT-Online;Präferenz Südkorea\n")


def _dez(text, feld, pflicht=False):
    text = (text or "").strip().replace("%", "").replace(" ", "")
    if not text:
        if pflicht:
            raise ZollFehler(f"{feld} fehlt")
        return None
    if "," in text:
        text = text.replace(".", "").replace(",", ".")
    try:
        return Decimal(text)
    except InvalidOperation:
        raise ZollFehler(f"{feld} „{text}“ ist keine Zahl") from None


def _datum(text, feld, pflicht=False):
    text = (text or "").strip()
    if not text:
        if pflicht:
            raise ZollFehler(f"{feld} fehlt")
        return None
    for fmt in ("%d.%m.%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            pass
    raise ZollFehler(f"{feld} „{text}“ ist kein Datum (TT.MM.JJJJ oder JJJJ-MM-TT)")


@dataclass
class ImportErgebnis:
    gelesen: int = 0
    importiert: int = 0
    fehler: list = field(default_factory=list)  # [(Zeilennummer, Meldung)]
    nur_pruefen: bool = False

    @property
    def ok(self):
        return not self.fehler


def csv_importieren(inhalt, benutzer=None, nur_pruefen=False, stichtag_heute=None):
    """Zollsätze aus CSV (Semikolon oder Komma, UTF-8 oder Windows-1252, Kopfzeile Pflicht).

    Jede Zeile läuft durch dieselben Regeln wie die Einzelerfassung (``satz_anlegen``). Fehlerhafte Zeilen werden
    mit Zeilennummer gemeldet und übersprungen; gültige Zeilen werden importiert (im Prüfmodus nichts)."""
    if isinstance(inhalt, bytes):
        try:
            inhalt = inhalt.decode("utf-8-sig")
        except UnicodeDecodeError:
            inhalt = inhalt.decode("cp1252")
    erg = ImportErgebnis(nur_pruefen=nur_pruefen)
    if not inhalt.strip():
        erg.fehler.append((0, "Die Datei ist leer."))
        return erg
    kopf = inhalt.splitlines()[0]
    trenner = ";" if kopf.count(";") >= kopf.count(",") else ","
    leser = csv.DictReader(io.StringIO(inhalt), delimiter=trenner)
    spalten = [(s or "").strip().lower() for s in (leser.fieldnames or [])]
    fehlend = [s for s in CSV_PFLICHT if s not in spalten]
    if fehlend:
        erg.fehler.append((1, f"Pflichtspalten fehlen: {', '.join(fehlend)}"))
        return erg
    leser.fieldnames = spalten
    for nr, zeile in enumerate(leser, start=2):
        if not any((v or "").strip() for v in zeile.values() if isinstance(v, str)):
            continue
        erg.gelesen += 1
        try:
            daten = {
                "warennummer": (zeile.get("warennummer") or "").strip(),
                "ursprungsland": (zeile.get("ursprungsland") or "").strip(),
                "drittlandszollsatz": _dez(zeile.get("drittlandszollsatz"), "Drittlandszollsatz", True),
                "praeferenzzollsatz": _dez(zeile.get("praeferenzzollsatz"), "Präferenzzollsatz"),
                "gueltig_ab": _datum(zeile.get("gueltig_ab"), "Gültig ab", True),
                "gueltig_bis": _datum(zeile.get("gueltig_bis"), "Gültig bis"),
                "quelle": (zeile.get("quelle") or "").strip()[:200],
                "bemerkung": (zeile.get("bemerkung") or "").strip()[:300],
            }
            eust = _dez(zeile.get("eust_satz"), "EUSt-Satz")
            if eust is not None:
                daten["eust_satz"] = eust
            with transaction.atomic():
                satz_anlegen(daten, benutzer, stichtag_heute)
                if nur_pruefen:
                    transaction.set_rollback(True)
            if not nur_pruefen:
                erg.importiert += 1
        except IntegrityError:
            erg.fehler.append((nr, "Satz mit gleicher Warennummer, Land und Beginn existiert bereits"))
        except ZollFehler as exc:
            erg.fehler.append((nr, str(exc)))
    return erg


# ================================================================== Einfuhrkalkulation

@dataclass
class PosEingabe:
    bezeichnung: str
    menge: Decimal
    warenwert: Decimal  # Rechnungswährung
    artikel: object = None
    bestellposition: object = None
    warennummer: str = ""
    ursprungsland: str = ""
    praeferenzberechtigt: bool = False
    bruttogewicht_kg: Decimal = None
    zollsatz_manuell: Decimal = None  # % – überschreibt die Stammdaten


def eingabe_aus_artikel(artikel, menge, warenwert, **extra):
    gewicht = artikel.gewicht_kg * Decimal(menge) if artikel.gewicht_kg else None
    return PosEingabe(bezeichnung=f"{artikel.artikelnummer} {artikel.bezeichnung}"[:200], menge=Decimal(menge),
                      warenwert=Decimal(warenwert), artikel=artikel, warennummer=artikel.zolltarifnummer,
                      ursprungsland=artikel.ursprungsland, praeferenzberechtigt=artikel.praeferenzberechtigt,
                      bruttogewicht_kg=gewicht, **extra)


def eingaben_aus_bestellung(bestellung):
    return [eingabe_aus_artikel(p.artikel, p.menge, p.betrag_netto, bestellposition=p)
            for p in bestellung.positionen.select_related("artikel").order_by("position", "pk")]


def verteilen(betrag, schluessel):
    """Betrag nach Schlüsseln auf Cent verteilen; Rundungsrest an den größten Schlüssel."""
    betrag = _cent(betrag)
    summe = sum(schluessel, NULL)
    if not schluessel:
        return []
    if summe <= 0:
        anteile = [NULL] * len(schluessel)
        anteile[0] = betrag
        return anteile
    anteile = [_cent(betrag * s / summe) for s in schluessel]
    rest = betrag - sum(anteile, NULL)
    if rest:
        groesster = max(range(len(schluessel)), key=lambda i: schluessel[i])
        anteile[groesster] += rest
    return anteile


def berechnen(positionen, *, fracht_grenze=0, versicherung=0, fracht_inland=0, nebenkosten=0, kurs=1,
              aufteilung=Einfuhrkalkulation.Aufteilung.WERT, stichtag=None, lieferant=None):
    """Rechnet ohne zu speichern. Ergebnis: dict mit ``positionen`` (Liste von dicts), ``summen``, ``hinweise``."""
    if not positionen:
        raise ZollFehler("Die Kalkulation braucht mindestens eine Position.")
    stichtag = stichtag or heute()
    kurs = Decimal(kurs)
    if kurs <= 0:
        raise ZollFehler("Der Kurs muss größer als 0 sein.")
    kosten = {k: _cent(v or 0) for k, v in (("fracht_grenze", fracht_grenze), ("versicherung", versicherung),
                                             ("fracht_inland", fracht_inland), ("nebenkosten", nebenkosten))}
    if any(v < 0 for v in kosten.values()):
        raise ZollFehler("Kosten dürfen nicht negativ sein.")
    hinweise, fehler = [], []
    zeilen = []
    for i, p in enumerate(positionen, start=1):
        if Decimal(p.menge) <= 0:
            fehler.append(f"Pos. {i}: Menge muss größer als 0 sein.")
            continue
        warenwert_eur = _cent(Decimal(p.warenwert) / kurs)
        satz_obj, praeferenz, manuell = None, False, p.zollsatz_manuell is not None
        if manuell:
            # Manueller Satz (z. B. verbindliche Zolltarifauskunft): EUSt-Satz aus den Stammdaten, sonst 19 %
            satz = Decimal(p.zollsatz_manuell)
            treffer = satz_finden(p.warennummer, p.ursprungsland, stichtag) if p.warennummer else None
            eust_satz = treffer.eust_satz if treffer else Decimal(19)
        else:
            if not p.warennummer:
                fehler.append(f"Pos. {i} ({p.bezeichnung}): keine Zolltarifnummer – im Artikel pflegen oder "
                              "Zollsatz manuell angeben.")
                continue
            satz_obj = satz_finden(p.warennummer, p.ursprungsland, stichtag)
            if not satz_obj:
                fehler.append(f"Pos. {i} ({p.bezeichnung}): kein Zollsatz für {p.warennummer} / "
                              f"{p.ursprungsland or 'ohne Ursprungsland'} gültig am {stichtag:%d.%m.%Y}.")
                continue
            satz, praeferenz = satz_obj.satz_fuer(p.praeferenzberechtigt)
            eust_satz = satz_obj.eust_satz
        if p.ursprungsland in EU_LAENDER:
            hinweise.append(f"Pos. {i}: Ursprungsland {p.ursprungsland} liegt in der EU – Ware mit EU-Ursprung ist "
                            "bei Einfuhr aus einem Drittland i. d. R. nur mit Präferenznachweis zollfrei.")
        zeilen.append({"eingabe": p, "position": i, "warenwert_eur": warenwert_eur, "satz": satz,
                       "eust_satz": eust_satz, "zollsatz": satz_obj, "praeferenz": praeferenz, "manuell": manuell,
                       # gleiche Schlüssel wie Einfuhrkalkulationsposition (gemeinsame Ergebnistabelle)
                       "bezeichnung": p.bezeichnung, "menge": Decimal(p.menge),
                       "warennummer": zolltarifnummer_normalisieren(p.warennummer),
                       "ursprungsland": p.ursprungsland or "", "zollsatz_prozent": satz, "zollsatz_manuell": manuell})
    if fehler:
        raise ZollFehler(" ".join(fehler))
    if aufteilung == Einfuhrkalkulation.Aufteilung.GEWICHT:
        if any(not z["eingabe"].bruttogewicht_kg for z in zeilen):
            raise ZollFehler("Aufteilung nach Gewicht: Für alle Positionen muss ein Bruttogewicht bekannt sein.")
        schluessel = [Decimal(z["eingabe"].bruttogewicht_kg) for z in zeilen]
    else:
        schluessel = [z["warenwert_eur"] for z in zeilen]
    anteile = {k: verteilen(v, schluessel) for k, v in kosten.items()}
    summen = dict.fromkeys(("warenwert_eur", "zollwert", "zoll", "eust_bemessung", "eust", "einstandswert"), NULL)
    for idx, z in enumerate(zeilen):
        a = {k: anteile[k][idx] for k in kosten}
        zollwert = z["warenwert_eur"] + a["fracht_grenze"] + a["versicherung"]
        zoll = _cent(zollwert * z["satz"] / 100)
        bemessung = zollwert + zoll + a["fracht_inland"]
        eust = _cent(bemessung * z["eust_satz"] / 100)
        einstandswert = zollwert + a["fracht_inland"] + a["nebenkosten"] + zoll
        z.update(anteil_fracht_grenze=a["fracht_grenze"], anteil_versicherung=a["versicherung"],
                 anteil_fracht_inland=a["fracht_inland"], anteil_nebenkosten=a["nebenkosten"], zollwert=zollwert,
                 zoll=zoll, eust_bemessung=bemessung, eust=eust, einstandswert=einstandswert,
                 einstandspreis=(einstandswert / Decimal(z["eingabe"].menge)).quantize(VIER, ROUND_HALF_UP))
        for k in summen:
            summen[k] += z[k]
    land = ""
    if lieferant is not None:
        adresse = getattr(lieferant, "rechnungsadresse", None)
        land = getattr(adresse, "land", "") or ""
    if land in EU_LAENDER:
        hinweise.insert(0, f"Der Lieferant sitzt in der EU ({land}) – innergemeinschaftlicher Erwerb, keine Einfuhr. "
                           "Die Kalkulation ist nur bei Direktlieferung aus einem Drittland sinnvoll.")
    return {"positionen": zeilen, "summen": summen, "kosten": kosten, "hinweise": hinweise, "stichtag": stichtag}


@transaction.atomic
def kalkulation_speichern(positionen, *, benutzer=None, bestellung=None, lieferant=None, bezeichnung="",
                          bemerkung="", waehrung="EUR", **parameter):
    """Berechnen und unveränderbar speichern (Kopf + Positionen in einem Zug, danach nur noch lesbar)."""
    if bestellung is not None and lieferant is None:
        lieferant = bestellung.lieferant
    erg = berechnen(positionen, lieferant=lieferant, **parameter)
    s = erg["summen"]
    kalk = Einfuhrkalkulation.objects.create(
        bezeichnung=bezeichnung or (f"Bestellung {bestellung.nummer or bestellung.pk}" if bestellung else ""),
        bestellung=bestellung, lieferant=lieferant, stichtag=erg["stichtag"], waehrung=(waehrung or "EUR").upper(),
        kurs=Decimal(parameter.get("kurs", 1)),
        aufteilung=parameter.get("aufteilung", Einfuhrkalkulation.Aufteilung.WERT),
        bemerkung=bemerkung, erstellt_von=benutzer if getattr(benutzer, "pk", None) else None,
        **erg["kosten"], **s)
    Einfuhrkalkulationsposition.objects.bulk_create([
        Einfuhrkalkulationsposition(
            kalkulation=kalk, position=z["position"], artikel=z["eingabe"].artikel,
            bestellposition=z["eingabe"].bestellposition, bezeichnung=z["eingabe"].bezeichnung[:200],
            menge=z["eingabe"].menge, warenwert=_cent(z["eingabe"].warenwert), warenwert_eur=z["warenwert_eur"],
            bruttogewicht_kg=z["eingabe"].bruttogewicht_kg,
            warennummer=zolltarifnummer_normalisieren(z["eingabe"].warennummer),
            ursprungsland=z["eingabe"].ursprungsland or "", praeferenz=z["praeferenz"], zollsatz=z["zollsatz"],
            zollsatz_manuell=z["manuell"], zollsatz_prozent=z["satz"], eust_satz=z["eust_satz"],
            anteil_fracht_grenze=z["anteil_fracht_grenze"], anteil_versicherung=z["anteil_versicherung"],
            anteil_fracht_inland=z["anteil_fracht_inland"], anteil_nebenkosten=z["anteil_nebenkosten"],
            zollwert=z["zollwert"], zoll=z["zoll"], eust_bemessung=z["eust_bemessung"], eust=z["eust"],
            einstandswert=z["einstandswert"], einstandspreis=z["einstandspreis"])
        for z in erg["positionen"]])
    return kalk


# ================================================================== Artikelbewertung

def referenz_einstandspreis(artikel):
    """Jüngste gespeicherte Referenzkalkulation des Artikels (Position) oder None."""
    return (Einfuhrkalkulationsposition.objects.select_related("kalkulation")
            .filter(artikel=artikel).order_by("-kalkulation__erstellt_am", "-kalkulation_id", "-position").first())


def einstandspreise(artikel_id=None, nur_mit_kalkulation=True):
    """Artikelbewertung: Stamm-EK und gleitender Durchschnittspreis gegen den jüngsten Referenz-Einstandspreis."""
    from apps.lager.models import ArtikelLager
    from apps.stammdaten.models import Artikel

    artikel_id = getattr(artikel_id, "pk", artikel_id)  # Berichtsfilter liefert das Artikelobjekt
    qs = (Einfuhrkalkulationsposition.objects.filter(artikel__isnull=False)
          .order_by("artikel_id", "-kalkulation__erstellt_am", "-kalkulation_id", "-position")
          .distinct("artikel_id").select_related("kalkulation"))
    if artikel_id:
        qs = qs.filter(artikel_id=artikel_id)
    letzte = {p.artikel_id: p for p in qs}
    artikel = Artikel.objects.filter(pk__in=letzte) if nur_mit_kalkulation else Artikel.objects.all()
    if artikel_id:
        artikel = artikel.filter(pk=artikel_id)
    gd = dict(ArtikelLager.objects.filter(artikel__in=artikel).values_list("artikel_id", "durchschnittspreis"))
    zeilen = []
    for a in artikel.order_by("artikelnummer"):
        p = letzte.get(a.pk)
        ref = p.einstandspreis if p else None
        aufschlag = ((ref / a.einkaufspreis - 1) * 100).quantize(ZWEI, ROUND_HALF_UP) \
            if ref is not None and a.einkaufspreis else None
        zeilen.append({"artikelnummer": a.artikelnummer, "bezeichnung": a.bezeichnung,
                       "warennummer": a.zolltarifnummer, "ursprungsland": a.ursprungsland,
                       "einkaufspreis": a.einkaufspreis, "durchschnittspreis": gd.get(a.pk),
                       "referenz_einstandspreis": ref, "aufschlag": aufschlag,
                       "kalkulation": p.kalkulation.nummer if p else "",
                       "stichtag": p.kalkulation.stichtag if p else None})
    return zeilen


def gueltig_am_text(satz):
    bis = f" bis {satz.gueltig_bis:%d.%m.%Y}" if satz.gueltig_bis else ""
    return f"ab {satz.gueltig_ab:%d.%m.%Y}{bis}"


def status(satz, stichtag=None):
    t = stichtag or heute()
    if satz.gueltig_ab > t:
        return "geplant"
    if satz.gueltig_bis and satz.gueltig_bis < t:
        return "abgelaufen"
    return "gültig"

