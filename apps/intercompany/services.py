"""Fachlogik der Intercompany-Buchhaltung (P4 Feature 13).

Buchungslogik (aus Sicht der eigenen Gesellschaft):

* Richtung FORDERUNG (wir belasten die Partnergesellschaft):
  IC-Forderungskonto (Soll, brutto) an Erlös-/Ertragskonto (Haben, netto) + ggf. Umsatzsteuer (Haben).
* Richtung VERBINDLICHKEIT (die Partnergesellschaft belastet uns):
  Aufwandskonto (Soll, netto) + ggf. Vorsteuer (Soll) an IC-Verbindlichkeitskonto (Haben, brutto).

Die IC-Konten sind eigene Sachkonten je Partnergesellschaft (Bilanzposition „Forderungen gegen verbundene
Unternehmen“ B.II.2 bzw. „Verbindlichkeiten gegenüber verbundenen Unternehmen“ P.C.6) und werden beim Anlegen der
Gesellschaft automatisch eröffnet. Zahlungen/Verrechnungen zwischen den Gesellschaften werden in der Fibu direkt
auf diese Konten gebucht und fließen damit automatisch in Saldenabstimmung und Eliminierung ein.

Datenaustausch zwischen PYRON-Installationen: JSON-Dateien mit SHA-256-Prüfsumme (IC-Belege und
Saldenbestätigungen); das Kürzel der Gesellschaft verbindet Absender und Empfänger.
"""
import hashlib
import json
from decimal import Decimal, InvalidOperation

from django.db import IntegrityError, transaction
from django.db.models import F, Q, Sum
from django.utils import timezone

from apps.core.models import Mandant
from apps.core.nummernkreise import naechste_nummer
from apps.fibu import services as fibu
from apps.fibu.models import Buchungszeile
from apps.stammdaten.models import Konto

from .models import NULL, Gesellschaft, ICAbstimmung, ICFehler, ICProtokoll, ICVerrechnung

QUELLE = "intercompany"
FORMAT_BELEG = "PYRON-IC-BELEG"
FORMAT_SALDO = "PYRON-IC-SALDO"
FORMAT_VERSION = 1
MAX_DATEI = 2 * 1024 * 1024  # 2 MB je Austauschdatei

# Nummernbereiche der automatisch angelegten IC-Konten (je Partnergesellschaft ein Konto).
# SKR03: 1310 ff. Forderungen gg. verbundene Unternehmen, 0700 ff. Verbindlichkeiten gg. verbundene Unternehmen.
# SKR04: 1260 ff. bzw. 3400 ff. – Abstimmung mit dem Steuerberater empfohlen (siehe hilfe/intercompany.md).
KONTOBEREICHE = {
    "SKR03": {"F": (1310, 1339), "V": (700, 729)},
    "SKR04": {"F": (1260, 1289), "V": (3400, 3429)},
}
STANDARDKONTEN = {  # (SKR03, SKR04)
    "ERLOES": ("8400", "4400"),
    "AUFWAND": ("4900", "6300"),
    "ZINSAUFWAND": ("2100", "7300"),
    "BANK": ("1200", "1800"),
}
EU_LAENDER = {"AT", "BE", "BG", "CY", "CZ", "DE", "DK", "EE", "ES", "FI", "FR", "GR", "HR", "HU", "IE", "IT", "LT",
              "LU", "LV", "MT", "NL", "PL", "PT", "RO", "SE", "SI", "SK"}
STEUERFREIE_ARTEN = {ICVerrechnung.Art.DARLEHEN, ICVerrechnung.Art.ZINSEN}  # § 4 Nr. 8 UStG


def _user(benutzer):
    return benutzer if getattr(benutzer, "pk", None) else None


def protokollieren(aktion, objekt, text="", benutzer=None, gesellschaft=None, verrechnung=None, abstimmung=None):
    return ICProtokoll.objects.create(aktion=aktion, objekt=str(objekt)[:60], text=str(text)[:500],
                                      benutzer=_user(benutzer), gesellschaft=gesellschaft, verrechnung=verrechnung,
                                      abstimmung=abstimmung)


def _pruefsumme(daten):
    roh = json.dumps(daten, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str)
    return hashlib.sha256(roh.encode("utf-8")).hexdigest()


def _dezimal(wert, feld):
    try:
        return fibu.q(Decimal(str(wert)))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ICFehler(f"Ungültiger Betrag im Feld „{feld}“: {wert!r}.") from exc


# ------------------------------------------------------------------ Gesellschaften und Konten

def eigene_gesellschaft(anlegen=True):
    """Die eigene Gesellschaft (= Mandant dieser Installation); wird bei Bedarf aus den Mandantendaten angelegt."""
    ges = Gesellschaft.objects.filter(ist_eigene=True).first()
    if ges or not anlegen:
        return ges
    m = Mandant.aktuell()
    name = (m.name if m else "") or "Eigene Gesellschaft"
    kuerzel = "".join(ch for ch in name.upper() if ch.isalnum())[:8] or "EIGEN"
    while Gesellschaft.objects.filter(kuerzel=kuerzel).exists():
        kuerzel = kuerzel[:7] + "1"
    return Gesellschaft.objects.create(kuerzel=kuerzel, name=name[:200], ist_eigene=True,
                                       land=((m.land if m else "") or "DE")[:2].upper() or "DE",
                                       ust_id=(m.ust_id if m else "") or "")


def _freie_nummer(rahmen, von, bis):
    breite = 4
    belegt = set(Konto.objects.filter(kontenrahmen=rahmen, nummer__in=[f"{n:0{breite}d}" for n in range(von, bis + 1)])
                 .values_list("nummer", flat=True))
    for n in range(von, bis + 1):
        nr = f"{n:0{breite}d}"
        if nr not in belegt:
            return nr
    raise ICFehler(f"Der Nummernbereich {von:04d}–{bis:04d} für IC-Konten ist im {rahmen} ausgeschöpft – "
                   "bitte das Konto manuell anlegen und in der Gesellschaft hinterlegen.")


def konten_anlegen(ges):
    """Eröffnet fehlende IC-Forderungs-/Verbindlichkeitskonten für eine Partnergesellschaft."""
    if ges.ist_eigene:
        return ges
    rahmen = fibu.rahmen()
    bereiche = KONTOBEREICHE.get(rahmen, KONTOBEREICHE["SKR03"])
    geaendert = []
    if not ges.forderungskonto_id:
        von, bis = bereiche["F"]
        ges.forderungskonto = Konto.objects.create(
            kontenrahmen=rahmen, nummer=_freie_nummer(rahmen, von, bis), kontoart="aktiv", bilanz_position="B.II.2",
            bezeichnung=f"Forderungen gg. verb. Unternehmen {ges.kuerzel}"[:200])
        geaendert.append("forderungskonto")
    if not ges.verbindlichkeitskonto_id:
        von, bis = bereiche["V"]
        ges.verbindlichkeitskonto = Konto.objects.create(
            kontenrahmen=rahmen, nummer=_freie_nummer(rahmen, von, bis), kontoart="passiv", bilanz_position="P.C.6",
            bezeichnung=f"Verbindlichkeiten gg. verb. Unternehmen {ges.kuerzel}"[:200])
        geaendert.append("verbindlichkeitskonto")
    if geaendert and ges.pk:
        ges.save(update_fields=geaendert)
    return ges


def gesellschaft_speichern(ges, benutzer=None):
    neu = ges.pk is None
    ges.full_clean()
    with transaction.atomic():
        ges.save()
        konten_anlegen(ges)
        protokollieren(ICProtokoll.Aktion.ANGELEGT if neu else ICProtokoll.Aktion.GEAENDERT, ges.kuerzel,
                       f"Gesellschaft {ges.name}", benutzer, gesellschaft=ges)
    return ges


# ------------------------------------------------------------------ Vorschläge und Berechnung

def _standardkonto(code):
    nr = STANDARDKONTEN[code][1 if fibu.rahmen() == "SKR04" else 0]
    return Konto.objects.filter(kontenrahmen=fibu.rahmen(), nummer=nr).first()


def vorschlag_konto(ges, richtung, art):
    """Erlös-/Aufwandskonto-Vorschlag (Gesellschaftsvorgabe → Standardkonto je Art)."""
    forderung = richtung == ICVerrechnung.Richtung.FORDERUNG
    if art == ICVerrechnung.Art.DARLEHEN:
        return _standardkonto("BANK")
    if art == ICVerrechnung.Art.ZINSEN:
        if forderung:
            return Konto.objects.filter(kontenrahmen=fibu.rahmen(), automatik="ZINSERTRAG").order_by("nummer").first()
        return _standardkonto("ZINSAUFWAND")
    if forderung:
        return ges.erloeskonto or _standardkonto("ERLOES")
    return ges.aufwandskonto or _standardkonto("AUFWAND")


def vorschlag_steuer(ges, richtung, art):
    """Steuerschlüssel-Vorschlag (vereinfachte Regeln, im Einzelfall prüfen):

    Darlehen/Zinsen und Organschaft → ohne USt; Inland → U19/V19; EU-Ausland: Warenlieferung igL (IGL) bzw.
    innergem. Erwerb (IGE19), sonstige Leistungen Reverse Charge (Eingang RC19, Ausgang nicht steuerbar);
    Drittland: Ausfuhr (AUS) bzw. ohne Schlüssel.
    """
    forderung = richtung == ICVerrechnung.Richtung.FORDERUNG
    if art in STEUERFREIE_ARTEN or ges.organschaft:
        return ""
    land = (ges.land or "DE").upper()
    if land == "DE":
        return "U19" if forderung else "V19"
    ware = art == ICVerrechnung.Art.WARE
    if land in EU_LAENDER:
        if forderung:
            return "IGL" if ware else ""
        return "IGE19" if ware else "RC19"
    if forderung:
        return "AUS" if ware else ""
    return ""


def verrechnung_berechnen(v):
    """Setzt Steuer und Brutto aus Netto und Steuerschlüssel (gleiche Rundung wie die Fibu-Steuerautomatik)."""
    v.betrag_netto = fibu.q(v.betrag_netto)
    steuer = NULL
    if v.steuerschluessel:
        try:
            st = fibu.steuerschluessel(v.steuerschluessel)
        except fibu.FibuFehler as exc:
            raise ICFehler(str(exc)) from exc
        if st.satz and st.art in ("UST", "VST") and not st.zwei_seitig:
            steuer = fibu.q(v.betrag_netto * st.satz / 100)
    v.betrag_steuer = steuer
    v.betrag_brutto = v.betrag_netto + steuer
    return v


def verrechnung_speichern(v, benutzer=None):
    if not v.ist_entwurf:
        raise ICFehler(f"{v.anzeige} ist nicht mehr im Entwurf.")
    if v.gesellschaft.ist_eigene:
        raise ICFehler("Verrechnungen mit der eigenen Gesellschaft sind nicht möglich.")
    if not v.betrag_netto or v.betrag_netto <= 0:
        raise ICFehler("Der Nettobetrag muss größer als 0 sein.")
    neu = v.pk is None
    verrechnung_berechnen(v)
    if neu:
        v.erstellt_von = _user(benutzer)
    with transaction.atomic():
        v.save()
        protokollieren(ICProtokoll.Aktion.ANGELEGT if neu else ICProtokoll.Aktion.GEAENDERT, v.anzeige,
                       f"{v.get_richtung_display()}: {fibu.euro(v.betrag_brutto)}", benutzer,
                       gesellschaft=v.gesellschaft, verrechnung=v)
    return v


def entwurf_loeschen(v, benutzer=None):
    if not v.ist_entwurf:
        raise ICFehler(f"{v.anzeige} ist gebucht bzw. storniert und kann nicht gelöscht werden (GoBD).")
    with transaction.atomic():
        protokollieren(ICProtokoll.Aktion.GELOESCHT, v.anzeige, v.text, benutzer, gesellschaft=v.gesellschaft)
        v.delete()


# ------------------------------------------------------------------ Buchen / Stornieren

def buchen(v, benutzer=None):
    """Bucht einen Entwurf in die Fibu (Nummer erst jetzt – keine Lücken durch verworfene Entwürfe)."""
    with transaction.atomic():
        v = ICVerrechnung.objects.select_for_update(of=("self",)).select_related("gesellschaft", "gegenkonto").get(pk=v.pk)
        if not v.ist_entwurf:
            raise ICFehler(f"{v.anzeige} ist bereits {v.get_status_display().lower()}.")
        ges = konten_anlegen(v.gesellschaft)
        if not ges.aktiv:
            raise ICFehler(f"Die Gesellschaft {ges.kuerzel} ist inaktiv.")
        verrechnung_berechnen(v)
        nummer = naechste_nummer("IC_VERRECHNUNG", v.datum)
        text = f"IC {ges.kuerzel}: {v.text}"[:200]
        if v.richtung == ICVerrechnung.Richtung.FORDERUNG:
            zeilen = [{"konto": ges.forderungskonto, "soll": v.betrag_brutto, "partner": ges.partner, "text": text},
                      {"konto": v.gegenkonto, "haben": v.betrag_netto, "steuerschluessel": v.steuerschluessel or None,
                       "text": text}]
        else:
            zeilen = [{"konto": v.gegenkonto, "soll": v.betrag_netto, "steuerschluessel": v.steuerschluessel or None,
                       "text": text},
                      {"konto": ges.verbindlichkeitskonto, "haben": v.betrag_brutto, "partner": ges.partner,
                       "text": text}]
        try:
            b = fibu.buchen(v.datum, nummer, text, zeilen, quelle=QUELLE, quelle_id=v.pk, benutzer=benutzer)
        except fibu.FibuFehler as exc:
            raise ICFehler(str(exc)) from exc
        v.nummer, v.buchung, v.status = nummer, b, ICVerrechnung.Status.GEBUCHT
        v.gebucht_von, v.gebucht_am = _user(benutzer), timezone.now()
        v._ic_statuswechsel = True
        v.save()
        del v._ic_statuswechsel  # Sperre im Modell für das zurückgegebene Objekt wieder scharf
        protokollieren(ICProtokoll.Aktion.GEBUCHT, nummer, f"Fibu-Buchung {b.nummer}, {fibu.euro(v.betrag_brutto)}",
                       benutzer, gesellschaft=ges, verrechnung=v)
    return v


def stornieren(v, benutzer=None, grund=""):
    if not (grund or "").strip():
        raise ICFehler("Bitte einen Stornogrund angeben.")
    with transaction.atomic():
        v = ICVerrechnung.objects.select_for_update(of=("self",)).select_related("gesellschaft", "buchung").get(pk=v.pk)
        if v.status != ICVerrechnung.Status.GEBUCHT:
            raise ICFehler(f"Nur gebuchte Verrechnungen können storniert werden ({v.anzeige}: "
                           f"{v.get_status_display()}).")
        try:
            st = fibu.stornieren(v.buchung, benutzer=benutzer, grund=grund.strip())
        except fibu.FibuFehler as exc:
            raise ICFehler(str(exc)) from exc
        v.status, v.storno_buchung, v.storno_grund = ICVerrechnung.Status.STORNIERT, st, grund.strip()[:300]
        v.storniert_von, v.storniert_am = _user(benutzer), timezone.now()
        v._ic_statuswechsel = True
        v.save()
        del v._ic_statuswechsel  # Sperre im Modell für das zurückgegebene Objekt wieder scharf
        protokollieren(ICProtokoll.Aktion.STORNIERT, v.nummer, f"Storno-Buchung {st.nummer}: {grund}", benutzer,
                       gesellschaft=v.gesellschaft, verrechnung=v)
    return v


# ------------------------------------------------------------------ Salden

def _salden_je_konto(konto_ids, stichtag=None):
    if not konto_ids:
        return {}
    qs = Buchungszeile.objects.filter(konto_id__in=konto_ids)
    if stichtag:
        qs = qs.filter(buchung__belegdatum__lte=stichtag)
    return {r["konto_id"]: (r["s"] or NULL) - (r["h"] or NULL)
            for r in qs.values("konto_id").annotate(s=Sum("soll"), h=Sum("haben"))}


def _konten_der_gesellschaften(gesellschaften):
    """{gesellschaft_id: {"F": id, "V": id, "P": [Personenkonten des Partners]}} – eine Abfrage für Personenkonten."""
    partner_ges = {g.partner_id: g.pk for g in gesellschaften if g.partner_id}
    ergebnis = {g.pk: {"F": g.forderungskonto_id, "V": g.verbindlichkeitskonto_id, "P": []} for g in gesellschaften}
    for kid, pid in Konto.objects.filter(partner_id__in=partner_ges).values_list("pk", "partner_id"):
        ergebnis[partner_ges[pid]]["P"].append(kid)
    return ergebnis


def salden(gesellschaften, stichtag=None):
    """Saldenübersicht je Partnergesellschaft (Soll − Haben; positiv = Forderung gegen den Partner).

    Berücksichtigt IC-Konten und Personenkonten (Debitor/Kreditor) des Geschäftspartners – zwei Abfragen gesamt.
    """
    gesellschaften = [g for g in gesellschaften if not g.ist_eigene]
    konten = _konten_der_gesellschaften(gesellschaften)
    alle = [k for d in konten.values() for k in [d["F"], d["V"], *d["P"]] if k]
    werte = _salden_je_konto(alle, stichtag)
    zeilen = []
    for g in gesellschaften:
        d = konten[g.pk]
        forderung = werte.get(d["F"], NULL) if d["F"] else NULL
        verbindlichkeit = werte.get(d["V"], NULL) if d["V"] else NULL
        personen = sum((werte.get(k, NULL) for k in d["P"]), NULL)
        zeilen.append({"gesellschaft": g, "ic_forderung": forderung, "ic_verbindlichkeit": verbindlichkeit,
                       "personenkonten": personen, "saldo": forderung + verbindlichkeit + personen})
    return zeilen


def saldo_eigen(ges, stichtag=None):
    return salden([ges], stichtag)[0]["saldo"] if not ges.ist_eigene else NULL


# ------------------------------------------------------------------ Dateiaustausch: IC-Belege

def _datei_lesen(datei, erwartetes_format):
    roh = datei.read() if hasattr(datei, "read") else datei
    if isinstance(roh, str):
        roh = roh.encode("utf-8")
    if len(roh) > MAX_DATEI:
        raise ICFehler("Die Datei ist zu groß (max. 2 MB).")
    try:
        daten = json.loads(roh.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ICFehler("Die Datei ist keine gültige JSON-Datei.") from exc
    if not isinstance(daten, dict) or daten.get("format") != erwartetes_format:
        raise ICFehler(f"Falsches Dateiformat – erwartet wird „{erwartetes_format}“.")
    if daten.get("version") != FORMAT_VERSION:
        raise ICFehler(f"Nicht unterstützte Formatversion {daten.get('version')!r}.")
    summe = daten.pop("pruefsumme", "")
    if not summe or summe != _pruefsumme(daten):
        raise ICFehler("Prüfsumme ungültig – die Datei wurde verändert oder ist unvollständig.")
    eigene = eigene_gesellschaft()
    empf = (daten.get("empfaenger") or {}).get("kuerzel", "")
    if empf != eigene.kuerzel:
        raise ICFehler(f"Die Datei ist für „{empf}“ bestimmt, die eigene Gesellschaft heißt „{eigene.kuerzel}“.")
    abs_kuerzel = (daten.get("absender") or {}).get("kuerzel", "")
    absender = Gesellschaft.objects.filter(kuerzel=abs_kuerzel, ist_eigene=False).first()
    if not absender:
        raise ICFehler(f"Absender „{abs_kuerzel}“ ist nicht als Konzerngesellschaft angelegt.")
    return daten, summe, absender


def beleg_export(verrechnungen, benutzer=None):
    """Exportiert gebuchte Verrechnungen an eine Gesellschaft als JSON-Austauschdatei → (dateiname, bytes)."""
    verrechnungen = list(verrechnungen)
    if not verrechnungen:
        raise ICFehler("Keine Verrechnungen für den Export ausgewählt.")
    ges = verrechnungen[0].gesellschaft
    if any(v.gesellschaft_id != ges.pk for v in verrechnungen):
        raise ICFehler("Ein Export darf nur Verrechnungen einer Partnergesellschaft enthalten.")
    if any(v.status != ICVerrechnung.Status.GEBUCHT for v in verrechnungen):
        raise ICFehler("Nur gebuchte (nicht stornierte) Verrechnungen können exportiert werden.")
    eigene = eigene_gesellschaft()
    daten = {
        "format": FORMAT_BELEG, "version": FORMAT_VERSION, "erstellt_am": timezone.now().isoformat(),
        "absender": {"kuerzel": eigene.kuerzel, "name": eigene.name, "ust_id": eigene.ust_id},
        "empfaenger": {"kuerzel": ges.kuerzel, "name": ges.name},
        "belege": [{"nummer": v.nummer, "datum": v.datum.isoformat(), "richtung": v.richtung, "art": v.art,
                    "text": v.text, "netto": str(v.betrag_netto), "steuer": str(v.betrag_steuer),
                    "brutto": str(v.betrag_brutto), "steuerschluessel": v.steuerschluessel,
                    "fremdreferenz": v.fremdreferenz, "waehrung": "EUR"}
                   for v in sorted(verrechnungen, key=lambda x: x.nummer)],
    }
    daten["pruefsumme"] = _pruefsumme(daten)
    for v in verrechnungen:
        protokollieren(ICProtokoll.Aktion.EXPORTIERT, v.nummer, f"IC-Beleg an {ges.kuerzel}", benutzer,
                       gesellschaft=ges, verrechnung=v)
    name = f"IC-Belege_{eigene.kuerzel}_an_{ges.kuerzel}_{timezone.localdate():%Y%m%d}.json"
    return name, json.dumps(daten, ensure_ascii=False, indent=2).encode("utf-8")


def beleg_import(datei, benutzer=None):
    """Importiert IC-Belege eines Partners als Entwürfe mit gespiegelter Richtung.

    Dubletten (gleiche Partnernummer, nicht storniert) werden übersprungen. Rückgabe: dict mit ``angelegt``
    (Liste der Entwürfe), ``dubletten`` (Partnernummern) und ``gesellschaft``.
    """
    daten, summe, ges = _datei_lesen(datei, FORMAT_BELEG)
    belege = daten.get("belege")
    if not isinstance(belege, list) or not belege:
        raise ICFehler("Die Datei enthält keine Belege.")
    angelegt, dubletten = [], []
    with transaction.atomic():
        for b in belege:
            nummer = str(b.get("nummer") or "").strip()[:40]
            if not nummer:
                raise ICFehler("Ein Beleg in der Datei hat keine Nummer.")
            if ICVerrechnung.objects.filter(gesellschaft=ges, fremdreferenz=nummer,
                                            herkunft=ICVerrechnung.Herkunft.IMPORT) \
                    .exclude(status=ICVerrechnung.Status.STORNIERT).exists():
                dubletten.append(nummer)
                continue
            richtung = (ICVerrechnung.Richtung.VERBINDLICHKEIT if b.get("richtung") == ICVerrechnung.Richtung.FORDERUNG
                        else ICVerrechnung.Richtung.FORDERUNG)
            art = b.get("art") if b.get("art") in ICVerrechnung.Art.values else ICVerrechnung.Art.SONSTIGES
            try:
                datum = timezone.datetime.fromisoformat(str(b.get("datum"))).date()
            except ValueError as exc:
                raise ICFehler(f"Beleg {nummer}: ungültiges Datum {b.get('datum')!r}.") from exc
            gegenkonto = vorschlag_konto(ges, richtung, art)
            if not gegenkonto:
                raise ICFehler(f"Beleg {nummer}: kein Erlös-/Aufwandskonto ermittelbar – bitte in der Gesellschaft "
                               "ein Standardkonto hinterlegen.")
            v = ICVerrechnung(gesellschaft=ges, richtung=richtung, art=art, datum=datum,
                              text=str(b.get("text") or f"IC-Beleg {nummer}")[:200], gegenkonto=gegenkonto,
                              steuerschluessel=vorschlag_steuer(ges, richtung, art),
                              betrag_netto=_dezimal(b.get("netto"), "netto"), herkunft=ICVerrechnung.Herkunft.IMPORT,
                              fremdreferenz=nummer, import_pruefsumme=summe, erstellt_von=_user(benutzer))
            if v.betrag_netto <= 0:
                raise ICFehler(f"Beleg {nummer}: Nettobetrag muss größer als 0 sein.")
            verrechnung_berechnen(v)
            brutto_partner = _dezimal(b.get("brutto"), "brutto")
            if brutto_partner != v.betrag_brutto:
                v.hinweis = (f"Bruttobetrag beim Partner {fibu.euro(brutto_partner)} weicht ab "
                             f"(Steuerschlüssel prüfen).")[:300]
            try:
                with transaction.atomic():
                    v.save()
            except IntegrityError:
                dubletten.append(nummer)
                continue
            protokollieren(ICProtokoll.Aktion.IMPORTIERT, v.anzeige, f"IC-Beleg {nummer} von {ges.kuerzel}",
                           benutzer, gesellschaft=ges, verrechnung=v)
            angelegt.append(v)
    return {"gesellschaft": ges, "angelegt": angelegt, "dubletten": dubletten}


# ------------------------------------------------------------------ Saldenabstimmung

def _eigene_belege(ges, stichtag):
    """Gebuchte IC-Verrechnungen bis zum Stichtag, Betrag mit Vorzeichen aus unserer Sicht (+ = Forderung)."""
    qs = (ICVerrechnung.objects.filter(gesellschaft=ges, datum__lte=stichtag)
          .filter(Q(status=ICVerrechnung.Status.GEBUCHT)
                  | Q(status=ICVerrechnung.Status.STORNIERT, storno_buchung__belegdatum__gt=stichtag))
          .order_by("datum", "nummer").values("nummer", "fremdreferenz", "datum", "richtung", "betrag_brutto"))
    return [{"nummer": r["nummer"], "fremdreferenz": r["fremdreferenz"], "datum": r["datum"].isoformat(),
             "betrag": str(r["betrag_brutto"] if r["richtung"] == ICVerrechnung.Richtung.FORDERUNG
                           else -r["betrag_brutto"])} for r in qs]


def abstimmung_anlegen(ges, stichtag, benutzer=None):
    if ges.ist_eigene:
        raise ICFehler("Mit der eigenen Gesellschaft gibt es keine Saldenabstimmung.")
    if ICAbstimmung.objects.filter(gesellschaft=ges, stichtag=stichtag).exists():
        raise ICFehler(f"Für {ges.kuerzel} gibt es zum {stichtag:%d.%m.%Y} bereits eine Abstimmung.")
    with transaction.atomic():
        a = ICAbstimmung.objects.create(nummer=naechste_nummer("IC_ABSTIMMUNG", stichtag), gesellschaft=ges,
                                        stichtag=stichtag, saldo_eigen=saldo_eigen(ges, stichtag),
                                        erstellt_von=_user(benutzer))
        protokollieren(ICProtokoll.Aktion.ANGELEGT, a.nummer, f"Saldenabstimmung {ges.kuerzel} zum "
                       f"{stichtag:%d.%m.%Y}: eigener Saldo {fibu.euro(a.saldo_eigen)}", benutzer,
                       gesellschaft=ges, abstimmung=a)
    return a


def _offen(a):
    if a.status != ICAbstimmung.Status.OFFEN:
        raise ICFehler(f"Abstimmung {a.nummer} ist abgeschlossen und versiegelt (GoBD).")


def saldo_aktualisieren(a):
    _offen(a)
    a.saldo_eigen = saldo_eigen(a.gesellschaft, a.stichtag)
    a.save(update_fields=["saldo_eigen"])
    return a


def partnersaldo_erfassen(a, betrag, benutzer=None, belege=None, quelle=ICAbstimmung.Quelle.MANUELL):
    _offen(a)
    a.saldo_partner = _dezimal(betrag, "Saldo laut Partner")
    a.partner_quelle = quelle
    if belege is not None:
        a.partner_belege = belege
    a.saldo_eigen = saldo_eigen(a.gesellschaft, a.stichtag)
    with transaction.atomic():
        a.save()
        protokollieren(ICProtokoll.Aktion.PARTNERSALDO, a.nummer,
                       f"Saldo laut Partner {fibu.euro(a.saldo_partner)} ({a.get_partner_quelle_display()}), "
                       f"Differenz {fibu.euro(a.differenz)}", benutzer, gesellschaft=a.gesellschaft, abstimmung=a)
    return a


def saldenbestaetigung_export(a, benutzer=None):
    """Eigene Saldenbestätigung an den Partner (Saldo und Belegliste aus unserer Sicht) → (dateiname, bytes)."""
    eigene = eigene_gesellschaft()
    ges = a.gesellschaft
    saldo = a.saldo_eigen if a.status == ICAbstimmung.Status.ABGESCHLOSSEN else saldo_eigen(ges, a.stichtag)
    daten = {"format": FORMAT_SALDO, "version": FORMAT_VERSION, "erstellt_am": timezone.now().isoformat(),
             "absender": {"kuerzel": eigene.kuerzel, "name": eigene.name},
             "empfaenger": {"kuerzel": ges.kuerzel, "name": ges.name},
             "stichtag": a.stichtag.isoformat(), "saldo": str(saldo), "belege": _eigene_belege(ges, a.stichtag)}
    daten["pruefsumme"] = _pruefsumme(daten)
    protokollieren(ICProtokoll.Aktion.EXPORTIERT, a.nummer, f"Saldenbestätigung an {ges.kuerzel}: "
                   f"{fibu.euro(saldo)}", benutzer, gesellschaft=ges, abstimmung=a)
    name = f"IC-Saldo_{eigene.kuerzel}_an_{ges.kuerzel}_{a.stichtag:%Y%m%d}.json"
    return name, json.dumps(daten, ensure_ascii=False, indent=2).encode("utf-8")


def saldenbestaetigung_import(datei, benutzer=None):
    """Liest die Saldenbestätigung eines Partners ein (legt die Abstimmung zum Stichtag bei Bedarf an)."""
    daten, _summe, ges = _datei_lesen(datei, FORMAT_SALDO)
    try:
        stichtag = timezone.datetime.fromisoformat(str(daten.get("stichtag"))).date()
    except ValueError as exc:
        raise ICFehler(f"Ungültiger Stichtag {daten.get('stichtag')!r}.") from exc
    belege = daten.get("belege") if isinstance(daten.get("belege"), list) else []
    with transaction.atomic():
        a = (ICAbstimmung.objects.filter(gesellschaft=ges, stichtag=stichtag).first()
             or abstimmung_anlegen(ges, stichtag, benutzer))
        partnersaldo_erfassen(a, daten.get("saldo"), benutzer, belege=belege, quelle=ICAbstimmung.Quelle.IMPORT)
    return a


def differenzanalyse(a):
    """Gegenüberstellung eigener IC-Belege und der Belegliste des Partners.

    Zuordnung über die Belegnummern (unsere ``fremdreferenz`` = Partnernummer bzw. Partner-``fremdreferenz`` =
    unsere Nummer). Ergebnis: abgestimmte Paare, Betragsabweichungen, nur bei uns / nur beim Partner gebuchte Belege
    und der Rest aus direkten Fibu-Buchungen auf IC- bzw. Personenkonten (z. B. Zahlungen).
    """
    eigene = _eigene_belege(a.gesellschaft, a.stichtag)
    partner = [p for p in (a.partner_belege or []) if isinstance(p, dict)]
    p_nach_nummer = {str(p.get("nummer")): p for p in partner}
    p_nach_ref = {str(p.get("fremdreferenz")): p for p in partner if p.get("fremdreferenz")}
    verwendet = set()
    paare, abweichungen, nur_eigen = [], [], []
    for e in eigene:
        p = p_nach_nummer.get(e["fremdreferenz"]) if e["fremdreferenz"] else None
        p = p or p_nach_ref.get(e["nummer"])
        if not p or id(p) in verwendet:
            nur_eigen.append(e)
            continue
        verwendet.add(id(p))
        betrag_p = _dezimal(p.get("betrag"), "betrag")
        eintrag = {"eigen": e, "partner": p, "differenz": str(Decimal(e["betrag"]) + betrag_p)}
        (paare if Decimal(e["betrag"]) + betrag_p == 0 else abweichungen).append(eintrag)
    nur_partner = [p for p in partner if id(p) not in verwendet]
    summe_eigen = sum((Decimal(e["betrag"]) for e in eigene), NULL)
    saldo = a.saldo_eigen if a.status == ICAbstimmung.Status.ABGESCHLOSSEN else saldo_eigen(a.gesellschaft,
                                                                                               a.stichtag)
    return {"paare": paare, "abweichungen": abweichungen, "nur_eigen": nur_eigen, "nur_partner": nur_partner,
            "summe_eigene_belege": str(summe_eigen), "direkte_buchungen": str(saldo - summe_eigen),
            "saldo_eigen": str(saldo), "saldo_partner": None if a.saldo_partner is None else str(a.saldo_partner),
            "differenz": None if a.saldo_partner is None else str(saldo + a.saldo_partner)}


def _siegel(a):
    return _pruefsumme({"nummer": a.nummer, "gesellschaft": a.gesellschaft.kuerzel, "stichtag": a.stichtag,
                        "saldo_eigen": str(a.saldo_eigen), "saldo_partner": str(a.saldo_partner),
                        "ergebnis": a.ergebnis, "begruendung": a.begruendung, "aufstellung": a.aufstellung,
                        "partner_belege": a.partner_belege,
                        "abgeschlossen_am": a.abgeschlossen_am.isoformat() if a.abgeschlossen_am else ""})


def abschliessen(a, benutzer=None, begruendung=""):
    """Schließt die Abstimmung ab und versiegelt sie (SHA-256). Differenzen brauchen eine Begründung."""
    with transaction.atomic():
        a = ICAbstimmung.objects.select_for_update(of=("self",)).select_related("gesellschaft").get(pk=a.pk)
        _offen(a)
        if a.saldo_partner is None:
            raise ICFehler("Bitte zuerst den Saldo laut Partner erfassen bzw. die Saldenbestätigung importieren.")
        a.saldo_eigen = saldo_eigen(a.gesellschaft, a.stichtag)
        begruendung = (begruendung or a.begruendung or "").strip()
        if a.differenz != 0 and not begruendung:
            raise ICFehler(f"Differenz {fibu.euro(a.differenz)} – bitte eine Begründung angeben.")
        a.begruendung = begruendung
        a.ergebnis = ICAbstimmung.Ergebnis.ABGESTIMMT if a.differenz == 0 else ICAbstimmung.Ergebnis.DIFFERENZ
        a.aufstellung = differenzanalyse(a)
        a.status = ICAbstimmung.Status.ABGESCHLOSSEN
        a.abgeschlossen_von, a.abgeschlossen_am = _user(benutzer), timezone.now()
        a.pruefsumme = _siegel(a)
        a._ic_abschluss = True
        a.save()
        del a._ic_abschluss
        protokollieren(ICProtokoll.Aktion.ABGESCHLOSSEN, a.nummer, f"{a.get_ergebnis_display()}, Differenz "
                       f"{fibu.euro(a.differenz)}, Siegel {a.pruefsumme[:12]}…", benutzer,
                       gesellschaft=a.gesellschaft, abstimmung=a)
    return a


def siegel_pruefen(a):
    """True, wenn das Siegel einer abgeschlossenen Abstimmung zum gespeicherten Inhalt passt."""
    return bool(a.pruefsumme) and a.pruefsumme == _siegel(a)


# ------------------------------------------------------------------ Konsolidierungsvorbereitung

def eliminierungsliste(von, bis):
    """Vorbereitung der Schulden- und Aufwands-/Ertragskonsolidierung je Partnergesellschaft.

    * Schuldenkonsolidierung: IC-Forderungen/-Verbindlichkeiten (inkl. Personenkonten) zum Stichtag ``bis``.
    * Aufwands-/Ertragskonsolidierung: Innenumsätze (Forderungs-Verrechnungen, netto) und Innenaufwand
      (Verbindlichkeits-Verrechnungen, netto) im Zeitraum ``von``–``bis``.
    * Quote: 100 % bei Vollkonsolidierung, Beteiligungsquote bei Quotenkonsolidierung, 0 bei Equity/ohne.
    Drei Abfragen unabhängig von der Anzahl der Gesellschaften.
    """
    gesellschaften = list(Gesellschaft.objects.filter(ist_eigene=False).order_by("kuerzel"))
    saldenzeilen = {z["gesellschaft"].pk: z for z in salden(gesellschaften, bis)}
    umsatz = {}
    for r in (ICVerrechnung.objects.filter(datum__gte=von, datum__lte=bis)
              .filter(Q(status=ICVerrechnung.Status.GEBUCHT)
                      | Q(status=ICVerrechnung.Status.STORNIERT, storno_buchung__belegdatum__gt=bis))
              .values("gesellschaft_id", "richtung").annotate(n=Sum("betrag_netto"))):
        umsatz[(r["gesellschaft_id"], r["richtung"])] = r["n"] or NULL
    zeilen, summe = [], {"forderungen": NULL, "verbindlichkeiten": NULL, "innenumsatz": NULL, "innenaufwand": NULL,
                         "zu_eliminieren_schulden": NULL, "zu_eliminieren_ergebnis": NULL}
    for g in gesellschaften:
        s = saldenzeilen[g.pk]
        quote = {Gesellschaft.Konsolidierung.VOLL: Decimal(100),
                 Gesellschaft.Konsolidierung.QUOTE: g.beteiligung_prozent}.get(g.konsolidierung, NULL)
        forderungen = max(s["saldo"], NULL)
        verbindlichkeiten = max(-s["saldo"], NULL)
        innenumsatz = umsatz.get((g.pk, ICVerrechnung.Richtung.FORDERUNG), NULL)
        innenaufwand = umsatz.get((g.pk, ICVerrechnung.Richtung.VERBINDLICHKEIT), NULL)
        z = {"gesellschaft": g, "quote": quote, "forderungen": forderungen, "verbindlichkeiten": verbindlichkeiten,
             "innenumsatz": innenumsatz, "innenaufwand": innenaufwand,
             "zu_eliminieren_schulden": fibu.q((forderungen + verbindlichkeiten) * quote / 100),
             "zu_eliminieren_ergebnis": fibu.q((innenumsatz + innenaufwand) * quote / 100)}
        for k in summe:
            summe[k] += z[k]
        zeilen.append(z)
    return {"von": von, "bis": bis, "zeilen": zeilen, "summe": summe}


def kennzahlen():
    """Kennzahlen für Übersicht und Dashboard (wenige Abfragen)."""
    gesellschaften = list(Gesellschaft.objects.filter(ist_eigene=False, aktiv=True))
    zeilen = salden(gesellschaften)
    return {
        "gesellschaften": len(gesellschaften),
        "entwuerfe": ICVerrechnung.objects.filter(status=ICVerrechnung.Status.ENTWURF).count(),
        "offene_abstimmungen": ICAbstimmung.objects.filter(status=ICAbstimmung.Status.OFFEN).count(),
        "differenzen": ICAbstimmung.objects.filter(status=ICAbstimmung.Status.OFFEN, saldo_partner__isnull=False)
        .annotate(diff=F("saldo_eigen") + F("saldo_partner")).exclude(diff=0).count(),
        "forderungen": sum((max(z["saldo"], NULL) for z in zeilen), NULL),
        "verbindlichkeiten": sum((max(-z["saldo"], NULL) for z in zeilen), NULL),
        "salden": zeilen,
    }
