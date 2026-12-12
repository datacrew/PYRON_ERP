"""Fachlogik Paketversand (P5 Feature E1): Sendung aus Lieferschein, Versandetikett, Druck, Verfolgung, Storno.

Grundsätze:
* Der Lieferschein (``vertrieb.Lieferung`` und sein Beleg) wird nur gelesen – nie verändert (GoBD). Empfänger,
  Gewicht und Referenz werden als Kopie in die Sendung übernommen.
* Jede Anlage, jedes Etikett (mit SHA-256), jeder Druck, jede Statusabfrage mit Statuswechsel, jedes Storno und jeder
  Schnittstellenfehler wird im unveränderbaren ``Versandprotokoll`` festgehalten.
* Fehler der Dienstleister werden als Fachfehler gemeldet (``AdresseUngueltig``, ``Zeitueberschreitung``,
  ``DienstleisterFehler``) und protokolliert.
* Nummern nur über ``apps.core.nummernkreise`` (Nummernkreis „SEND“).
"""
import hashlib
import math
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from django.core.files.base import ContentFile
from django.db import transaction
from django.utils import timezone

from apps.core.nummernkreise import naechste_nummer
from apps.core.permissions import hat_recht

from . import adapter as A
from .models import (DienstleisterFehler, Etikettformat, Packstueck, PaketversandFehler, Sendung, Trackingereignis,
                     Versanddienstleister, Versandprotokoll)

M = "paketversand"
NUMMERNKREIS = "SEND"
MAX_PACKSTUECKE = 99
VERSANDFAEHIG = ("KOMMISSIONIERT", "GEBUCHT", "VERLADEN")


def _benutzer(benutzer):
    return benutzer if getattr(benutzer, "pk", None) else None


def sha256(daten):
    return hashlib.sha256(daten).hexdigest()


def protokollieren(aktion, *, lieferung=None, sendung=None, dienstleister=None, benutzer=None, text="",
                   pruefsumme="", sendungsnummer=None, **daten):
    if sendung is not None:
        lieferung = lieferung or sendung.lieferung
        dienstleister = dienstleister or sendung.dienstleister
    return Versandprotokoll.objects.create(
        aktion=aktion, lieferung=lieferung, sendung=sendung, dienstleister=dienstleister,
        sendungsnummer=(sendungsnummer if sendungsnummer is not None else
                        (sendung.sendungsnummer if sendung else ""))[:60],
        pruefsumme=pruefsumme, benutzer=_benutzer(benutzer), text=(text or "")[:500],
        daten={k: (str(v) if isinstance(v, Decimal) else v) for k, v in daten.items()})


# ------------------------------------------------------------------ Vorschlag / Prüfung

def _dezimal(wert, name):
    try:
        d = Decimal(str(wert).replace(",", "."))
    except (InvalidOperation, ValueError):
        raise PaketversandFehler(f"{name}: „{wert}“ ist keine Zahl.") from None
    if not d.is_finite():
        raise PaketversandFehler(f"{name}: „{wert}“ ist keine Zahl.")
    return d


def aktive_sendung(lieferung):
    return lieferung.sendungen.filter(status__in=Sendung.AKTIVE_STATI).first()


def versandfaehig_pruefen(lieferung):
    if lieferung.status not in VERSANDFAEHIG:
        raise PaketversandFehler(f"Lieferschein {lieferung.nummer or lieferung.pk} ist "
                                 f"„{lieferung.get_status_display()}“ – eine Sendung ist erst ab „Kommissioniert“ "
                                 f"und nur bis „Verladen“ möglich.")
    vorhanden = aktive_sendung(lieferung)
    if vorhanden:
        raise PaketversandFehler(f"Für den Lieferschein besteht bereits die Sendung {vorhanden.nummer} "
                                 f"({vorhanden.get_status_display()}) – bitte zuerst stornieren.")


def vorschlag(lieferung, dienstleister=None):
    """Vorbelegung für die Erfassung: Empfänger aus dem Lieferschein, Packstücke mit gleichmäßig verteiltem Gewicht
    (mindestens so viele Packstücke, dass das Höchstgewicht des Dienstleisters eingehalten wird)."""
    try:
        gesamt = Decimal(str(lieferung.gewicht or 0))
    except (InvalidOperation, TypeError):
        gesamt = Decimal("0")
    anzahl = max(int(lieferung.packstuecke or 0), 1)
    if dienstleister is not None and dienstleister.max_gewicht_kg and gesamt > 0:
        anzahl = max(anzahl, int(math.ceil(gesamt / Decimal(str(dienstleister.max_gewicht_kg)))))
    anzahl = min(anzahl, MAX_PACKSTUECKE)
    je = (gesamt / anzahl).quantize(Decimal("0.001"), ROUND_HALF_UP) if gesamt > 0 else Decimal("1.000")
    return {"empfaenger": {"name": lieferung.name, "zusatz": "", "strasse": lieferung.strasse, "plz": lieferung.plz,
                           "ort": lieferung.ort, "land": (lieferung.land or "DE").upper(), "email": "",
                           "telefon": ""},
            "pakete": [{"gewicht_kg": max(je, Decimal("0.100"))} for _ in range(anzahl)]}


def _pakete_pruefen(pakete, dl):
    if not pakete:
        raise PaketversandFehler("Mindestens ein Packstück angeben.")
    if len(pakete) > MAX_PACKSTUECKE:
        raise PaketversandFehler(f"Höchstens {MAX_PACKSTUECKE} Packstücke je Sendung.")
    ergebnis = []
    for i, p in enumerate(pakete, 1):
        gewicht = _dezimal(p.get("gewicht_kg"), f"Packstück {i}: Gewicht")
        if gewicht <= 0:
            raise PaketversandFehler(f"Packstück {i}: Das Gewicht muss größer als 0 kg sein.")
        if gewicht > dl.max_gewicht_kg:
            raise PaketversandFehler(f"Packstück {i}: {gewicht} kg überschreitet das Höchstgewicht von "
                                     f"{dl.max_gewicht_kg} kg bei {dl.name}.")
        masse = {}
        for feld in ("laenge_cm", "breite_cm", "hoehe_cm"):
            wert = p.get(feld)
            if wert in (None, ""):
                continue
            try:
                masse[feld] = int(wert)
            except (TypeError, ValueError):
                raise PaketversandFehler(f"Packstück {i}: Maß „{wert}“ ist keine ganze Zahl.") from None
            if not 1 <= masse[feld] <= 400:
                raise PaketversandFehler(f"Packstück {i}: Maße müssen zwischen 1 und 400 cm liegen.")
        ergebnis.append({"gewicht_kg": gewicht.quantize(Decimal("0.001")), **masse,
                         "inhalt": str(p.get("inhalt") or "")[:100]})
    return ergebnis


def absender():
    from apps.core.models import Mandant

    m = Mandant.aktuell()
    return A.Adresse(name=getattr(m, "name", "") or "", strasse=getattr(m, "strasse", "") or "",
                     plz=getattr(m, "plz", "") or "", ort=getattr(m, "ort", "") or "",
                     land=(getattr(m, "land", "") or "DE").upper(), email=getattr(m, "email", "") or "",
                     telefon=getattr(m, "telefon", "") or "")


# ------------------------------------------------------------------ Sendung anlegen

def gefahrgut_pruefen(lieferung, dienstleister, benutzer=None):
    """Gefahrgut (P5 E4): Sperre, wenn der Lieferschein Gefahrgut enthält und der Dienstleister keine passende
    Gefahrgut-Freigabe hat (``ERP_GEFAHRGUT_VERSAND_SPERRE``). Ohne App „gefahrgut" ohne Wirkung."""
    from django.conf import settings

    if "apps.gefahrgut" not in settings.INSTALLED_APPS:
        return None
    from apps.gefahrgut.models import GGFehler
    from apps.gefahrgut.services import versand_freigeben_oder_sperren

    try:
        return versand_freigeben_oder_sperren(lieferung, dienstleister, benutzer)
    except GGFehler as exc:
        protokollieren(Versandprotokoll.Aktion.FEHLER, lieferung=lieferung, dienstleister=dienstleister,
                       benutzer=benutzer, text=f"Gefahrgut-Sperre: {exc}", fehlerart="Gefahrgut")
        raise PaketversandFehler(str(exc)) from exc


def gefahrgut_hinweis(lieferung, dienstleister):
    """Vorschau für die Oberfläche (ohne Protokoll): ``(status, meldung)`` mit status OK/WARNUNG/SPERRE."""
    from django.conf import settings

    if "apps.gefahrgut" not in settings.INSTALLED_APPS or lieferung is None:
        return "OK", ""
    from apps.gefahrgut.services import versand_pruefen

    erg = versand_pruefen(lieferung, dienstleister)
    return erg.status, erg.meldung


def sendung_anlegen(lieferung, dienstleister, pakete, benutzer, *, produkt="", empfaenger=None,
                    etikett_format=None):
    """Legt die Sendung beim Dienstleister an, speichert Packstücke und Versandetikett und protokolliert alles.

    ``pakete``: Liste von Dicts (gewicht_kg, laenge_cm, breite_cm, hoehe_cm, inhalt). ``empfaenger``: abweichende
    Felder (name, zusatz, strasse, plz, ort, land, email, telefon); Standard = Lieferanschrift des Lieferscheins.
    """
    if not dienstleister.aktiv:
        raise PaketversandFehler(f"Versanddienstleister „{dienstleister}“ ist deaktiviert.")
    versandfaehig_pruefen(lieferung)
    gefahrgut_pruefen(lieferung, dienstleister, benutzer)
    pakete = _pakete_pruefen(pakete, dienstleister)
    e = {**vorschlag(lieferung)["empfaenger"], **{k: (v or "") for k, v in (empfaenger or {}).items()}}
    ziel = A.Adresse(name=e["name"].strip(), strasse=e["strasse"].strip(), plz=e["plz"].strip(), ort=e["ort"].strip(),
                     land=(e["land"] or "DE").strip().upper(), zusatz=e.get("zusatz", "").strip(),
                     email=e.get("email", "").strip(), telefon=e.get("telefon", "").strip())
    fmt = etikett_format or dienstleister.etikett_format
    if fmt not in Etikettformat.values:
        raise PaketversandFehler(f"Unbekanntes Etikettformat „{fmt}“ (PDF oder ZPL).")
    referenz = lieferung.nummer or f"LF-{lieferung.pk}"
    produkt = (produkt or dienstleister.produkt or "").strip()
    try:
        ad = A.adapter_fuer(dienstleister)
        A.adresse_pruefen(ziel)
        ergebnis = ad.anlegen(A.Auftrag(referenz=referenz, produkt=produkt, absender=absender(), empfaenger=ziel,
                                        pakete=[A.Paket(p["gewicht_kg"], p.get("laenge_cm"), p.get("breite_cm"),
                                                        p.get("hoehe_cm")) for p in pakete], etikett_format=fmt))
    except PaketversandFehler as exc:
        protokollieren(Versandprotokoll.Aktion.FEHLER, lieferung=lieferung, dienstleister=dienstleister,
                       benutzer=benutzer, text=f"Sendungsanlage abgelehnt: {exc}", fehlerart=exc.__class__.__name__)
        raise
    mock = isinstance(ad, A.MockAdapter)
    from apps.vertrieb.models import Lieferung

    with transaction.atomic():
        lf = Lieferung.objects.select_for_update().get(pk=lieferung.pk)  # nur Sperre, keine Änderung
        if aktive_sendung(lf):
            try:  # beim Dienstleister bereits angelegte Sendung wieder freigeben
                ad.stornieren(ergebnis.sendungsnummer)
            except PaketversandFehler:
                pass
            raise PaketversandFehler("Für den Lieferschein wurde gleichzeitig eine andere Sendung angelegt.")
        s = Sendung.objects.create(
            nummer=naechste_nummer(NUMMERNKREIS), lieferung=lf, dienstleister=dienstleister,
            adapter=ad.code, sandbox=mock or dienstleister.sandbox, produkt=produkt, referenz=referenz,
            empfaenger_name=ziel.name, empfaenger_zusatz=ziel.zusatz, empfaenger_strasse=ziel.strasse,
            empfaenger_plz=ziel.plz, empfaenger_ort=ziel.ort, empfaenger_land=ziel.land,
            empfaenger_email=ziel.email, empfaenger_telefon=ziel.telefon,
            gewicht_kg=sum((p["gewicht_kg"] for p in pakete), Decimal("0")),
            sendungsnummer=ergebnis.sendungsnummer[:60], etikett_format=ergebnis.etikett_format or fmt,
            erstellt_von=_benutzer(benutzer))
        nummern = list(ergebnis.paketnummern or [])
        Packstueck.objects.bulk_create([
            Packstueck(sendung=s, lfd_nr=i, gewicht_kg=p["gewicht_kg"], laenge_cm=p.get("laenge_cm"),
                       breite_cm=p.get("breite_cm"), hoehe_cm=p.get("hoehe_cm"), inhalt=p.get("inhalt", ""),
                       paketnummer=(nummern[i - 1] if i <= len(nummern) else ergebnis.sendungsnummer)[:60])
            for i, p in enumerate(pakete, 1)])
        protokollieren(Versandprotokoll.Aktion.ANGELEGT, sendung=s, benutzer=benutzer,
                       text=f"{len(pakete)} Packstück(e), {s.gewicht_kg} kg, {dienstleister.name} "
                            f"({'Mock' if mock else ('Sandbox' if dienstleister.sandbox else 'Produktion')})",
                       paketnummern=[p for p in nummern][:MAX_PACKSTUECKE], antwort=ergebnis.antwort)
        if ergebnis.etikett:
            daten, quelle = ergebnis.etikett, "Dienstleister"
        else:
            daten, quelle = _etikett_a2(s, benutzer), "A2-Vorlage"
        _etikett_speichern(s, daten, quelle, benutzer)
    return s


def vorlage_fuer(dienstleister):
    from apps.etiketten.models import Etikettenvorlage

    if dienstleister.etikettenvorlage_id and dienstleister.etikettenvorlage.aktiv:
        return dienstleister.etikettenvorlage
    vorlage = (Etikettenvorlage.objects.filter(kontext="VERSAND", aktiv=True).order_by("-standard", "name")
               .select_related("format").first())
    if vorlage is None:
        raise PaketversandFehler("Keine aktive Etikettenvorlage für Versandetiketten (Kontext „Versandetikett“) "
                                 "vorhanden – bitte unter Etiketten anlegen.")
    return vorlage


def _etikett_a2(s, benutzer):
    """Versandetikett über die A2-Etikettenvorlage (ein Etikett je Packstück) – wird im Etiketten-Protokoll geführt."""
    from apps.etiketten import services as ES
    from apps.etiketten.models import EtikettenFehler

    vorlage = vorlage_fuer(s.dienstleister)
    ids = list(s.packstuecke.order_by("lfd_nr").values_list("pk", flat=True))
    try:
        ergebnis = ES.erzeugen(vorlage, ids, benutzer, ausgabe=s.etikett_format)
    except EtikettenFehler as exc:
        raise PaketversandFehler(f"Versandetikett konnte nicht erzeugt werden: {exc}") from exc
    ES.protokollieren(vorlage, ergebnis, benutzer)
    return ergebnis["daten"]


def _etikett_speichern(s, daten, quelle, benutzer):
    pruefsumme = sha256(daten)
    s.etikett.save(s.etikett_dateiname, ContentFile(daten), save=False)
    s.etikett_sha256, s.etikett_quelle = pruefsumme, quelle
    s.save(update_fields=["etikett", "etikett_sha256", "etikett_quelle", "geaendert_am"])
    protokollieren(Versandprotokoll.Aktion.ETIKETT, sendung=s, benutzer=benutzer, pruefsumme=pruefsumme,
                   text=f"Versandetikett {s.etikett_format} erzeugt ({quelle}, {len(daten)} Bytes)",
                   format=s.etikett_format, quelle=quelle, bytes=len(daten))


def etikett_lesen(s):
    """Gespeichertes Etikett (unverändert, Prüfsumme wird kontrolliert)."""
    if not s.etikett:
        raise PaketversandFehler(f"Sendung {s.nummer} hat kein Versandetikett.")
    with s.etikett.open("rb") as f:
        daten = f.read()
    if s.etikett_sha256 and sha256(daten) != s.etikett_sha256:
        raise PaketversandFehler(f"Prüfsumme des Versandetiketts von {s.nummer} stimmt nicht – Datei verändert?")
    return daten


def etikett_abrufen(s, benutzer):
    daten = etikett_lesen(s)
    protokollieren(Versandprotokoll.Aktion.ETIKETT, sendung=s, benutzer=benutzer, pruefsumme=s.etikett_sha256,
                   text="Versandetikett heruntergeladen")
    typ = "application/pdf" if s.etikett_format == Etikettformat.PDF else "application/vnd.zebra-zpl"
    return daten, s.etikett_dateiname, typ


def etikett_drucken(s, benutzer, drucker=None, kopien=1):
    """Druck über das Druckmodul (A1). Ohne ``drucker`` gilt die Druckregel „Etikett“; ZPL nur an Raw-Drucker."""
    if s.status == Sendung.Status.STORNIERT:
        raise PaketversandFehler(f"Sendung {s.nummer} ist storniert – das Etikett darf nicht mehr gedruckt werden.")
    if not hat_recht(benutzer, "druck", "anlegen"):
        raise PaketversandFehler("Keine Berechtigung zum Drucken über das Druckmodul (Recht „druck/anlegen“).")
    from apps.druck import services as DS
    from apps.druck.models import Belegart, DruckFehler

    if drucker is None:
        regel = DS.regel_fuer(Belegart.ETIKETT, benutzer)
        if regel is None:
            raise PaketversandFehler("Für Etiketten ist kein Standarddrucker hinterlegt – bitte einen Drucker wählen "
                                     "oder unter Druck → Druckregeln einrichten (oder das Etikett herunterladen).")
        drucker = regel.drucker
    zpl = s.etikett_format == Etikettformat.ZPL
    if zpl and not drucker.raw:
        raise PaketversandFehler(f"Drucker „{drucker}“ ist kein Raw-/ZPL-Drucker – das Etikett liegt als ZPL vor.")
    daten = etikett_lesen(s)
    try:
        auftrag = DS.auftrag_anlegen(
            daten=daten, dateiname=s.etikett_dateiname, titel=f"Versandetikett {s.nummer} – {s.empfaenger_name}",
            belegart=Belegart.ETIKETT, benutzer=benutzer, drucker=drucker, kopien=kopien,
            quelle="paketversand_etikett", quelle_id=s.pk, raw=zpl,
            inhaltstyp="application/vnd.zebra-zpl" if zpl else "application/pdf")
    except DruckFehler as exc:
        protokollieren(Versandprotokoll.Aktion.FEHLER, sendung=s, benutzer=benutzer, text=f"Druck: {exc}")
        raise PaketversandFehler(str(exc)) from exc
    gedruckt_vermerken(s, benutzer, f"an {drucker} gesendet (Druckauftrag {auftrag.pk})", druckauftrag=auftrag.pk)
    return auftrag


def gedruckt_vermerken(s, benutzer, text, **daten):
    with transaction.atomic():
        s = Sendung.objects.select_for_update().get(pk=s.pk)
        if s.status == Sendung.Status.ANGELEGT:
            s.status = Sendung.Status.GEDRUCKT
            s.save(update_fields=["status", "geaendert_am"])
        protokollieren(Versandprotokoll.Aktion.DRUCK, sendung=s, benutzer=benutzer, pruefsumme=s.etikett_sha256,
                       text=f"Versandetikett {text}", **daten)
    return s


# ------------------------------------------------------------------ Storno / Verfolgung

def stornieren(s, benutzer, grund):
    grund = (grund or "").strip()
    if not grund:
        raise PaketversandFehler("Bitte einen Stornogrund angeben.")
    if not s.stornierbar:
        raise PaketversandFehler(f"Sendung {s.nummer} ist „{s.get_status_display()}“ – ein Storno ist nur vor der "
                                 f"Übergabe an den Dienstleister möglich.")
    try:
        A.adapter_fuer(s.dienstleister).stornieren(s.sendungsnummer)
    except PaketversandFehler as exc:
        protokollieren(Versandprotokoll.Aktion.FEHLER, sendung=s, benutzer=benutzer, text=f"Storno abgelehnt: {exc}",
                       fehlerart=exc.__class__.__name__)
        raise
    with transaction.atomic():
        s = Sendung.objects.select_for_update().get(pk=s.pk)
        vorher = s.status
        s.status, s.storniert_am, s.storno_grund = Sendung.Status.STORNIERT, timezone.now(), grund[:300]
        s.save(update_fields=["status", "storniert_am", "storno_grund", "geaendert_am"])
        protokollieren(Versandprotokoll.Aktion.STORNIERT, sendung=s, benutzer=benutzer, text=grund,
                       status_vorher=vorher)
    return s


STATUS_AUS_EREIGNIS = {
    Trackingereignis.Status.UNTERWEGS: Sendung.Status.UNTERWEGS,
    Trackingereignis.Status.ZUSTELLUNG: Sendung.Status.UNTERWEGS,
    Trackingereignis.Status.ZUGESTELLT: Sendung.Status.ZUGESTELLT,
    Trackingereignis.Status.PROBLEM: Sendung.Status.PROBLEM,
    Trackingereignis.Status.RUECKLAUF: Sendung.Status.PROBLEM,
}


def verfolgen(s, benutzer=None):
    """Fragt die Sendungsverfolgung ab, ergänzt neue Ereignisse und leitet den Status ab. → (Sendung, neue)."""
    if s.status == Sendung.Status.STORNIERT:
        raise PaketversandFehler(f"Sendung {s.nummer} ist storniert.")
    try:
        ad = A.adapter_fuer(s.dienstleister)
        if isinstance(ad, A.MockAdapter):
            ereignisse = ad.verfolgen(s.sendungsnummer, angelegt=s.erstellt_am)
        else:
            ereignisse = ad.verfolgen(s.sendungsnummer)
    except PaketversandFehler as exc:
        protokollieren(Versandprotokoll.Aktion.FEHLER, sendung=s, benutzer=benutzer,
                       text=f"Sendungsverfolgung: {exc}", fehlerart=exc.__class__.__name__)
        raise
    with transaction.atomic():
        s = Sendung.objects.select_for_update().select_related("dienstleister", "lieferung").get(pk=s.pk)
        bekannt = set(s.ereignisse.values_list("zeitpunkt", "status", "code"))
        neue = [Trackingereignis(sendung=s, zeitpunkt=e.zeitpunkt, status=e.status, code=e.code[:40],
                                 text=e.text[:300], ort=e.ort[:100])
                for e in ereignisse if (e.zeitpunkt, e.status, e.code[:40]) not in bekannt]
        Trackingereignis.objects.bulk_create(neue)
        letztes = s.ereignisse.order_by("-zeitpunkt", "-pk").first()
        vorher = s.status
        if letztes:
            s.tracking_status = (f"{letztes.get_status_display()}: {letztes.text}" if letztes.text
                                 else letztes.get_status_display())[:200]
            neu = STATUS_AUS_EREIGNIS.get(letztes.status)
            if neu and s.status != Sendung.Status.ZUGESTELLT:
                s.status = neu
            if s.status == Sendung.Status.ZUGESTELLT and not s.zugestellt_am:
                s.zugestellt_am = letztes.zeitpunkt
        s.tracking_aktualisiert = timezone.now()
        s.save(update_fields=["status", "tracking_status", "tracking_aktualisiert", "zugestellt_am", "geaendert_am"])
        if neue or vorher != s.status:
            protokollieren(Versandprotokoll.Aktion.TRACKING, sendung=s, benutzer=benutzer,
                           text=f"{len(neue)} neue(s) Ereignis(se); Status {vorher} → {s.status}",
                           status_vorher=vorher, status_nachher=s.status)
    return s, neue


def verfolgen_alle(benutzer=None, limit=500):
    """Für Cron/Job: alle aktiven, nicht stornierten Sendungen abfragen. → (aktualisiert, fehler)."""
    ok, fehler = 0, []
    qs = Sendung.objects.filter(status__in=(Sendung.Status.ANGELEGT, Sendung.Status.GEDRUCKT,
                                            Sendung.Status.UNTERWEGS, Sendung.Status.PROBLEM)).select_related(
        "dienstleister", "lieferung").order_by("tracking_aktualisiert", "pk")[:limit]
    for s in qs:
        try:
            verfolgen(s, benutzer)
            ok += 1
        except PaketversandFehler as exc:
            fehler.append(f"{s.nummer}: {exc}")
    return ok, fehler


# ------------------------------------------------------------------ Dienstleister

def dienstleister_speichern(dl, benutzer, geaenderte_felder):
    """Speichert Stammdaten/Zugangsdaten und protokolliert nur die Feldnamen – nie die Werte."""
    with transaction.atomic():
        dl.save()
        geheim = [f for f in geaenderte_felder if f in ("passwort", "api_schluessel", "api_geheimnis")]
        protokollieren(Versandprotokoll.Aktion.ZUGANG, dienstleister=dl, benutzer=benutzer,
                       text=f"{dl.name}: geändert – {', '.join(geaenderte_felder) or 'keine Felder'}",
                       felder=list(geaenderte_felder), geheimnisse_geaendert=geheim)
    return dl


def dienstleister_aktiv():
    return Versanddienstleister.objects.filter(aktiv=True).order_by("reihenfolge", "code")


__all__ = ["DienstleisterFehler", "PaketversandFehler", "sendung_anlegen", "stornieren", "verfolgen",
           "etikett_drucken", "etikett_abrufen"]
