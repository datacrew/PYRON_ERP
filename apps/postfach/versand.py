"""Belegversand per E-Mail: Quellen (Beleg, Einkaufsbestellung, Mahnung), Vorlagen, Empfängervorschlag,
Versand mit Protokoll, Wiederholversuch und Sammelversand (Mahnlauf).

Alle Zustellwege laufen über das Provider-Interface (provider/), d. h. SMTP und Microsoft Graph werden
identisch behandelt. Das Versandprotokoll (models.Versand) ist per DB-Trigger unveränderbar.
"""
import hashlib
import logging
from dataclasses import dataclass, field
from datetime import timedelta
from decimal import Decimal

from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.template import Context, Engine, TemplateDoesNotExist, TemplateSyntaxError
from django.urls import reverse
from django.utils import formats, timezone

from apps.core.permissions import hat_recht

from .dienste import neue_message_id
from .models import EmailVorlage, Postfach, Versand
from .provider import AusgehendeMail, MailFehler, provider_fuer

log = logging.getLogger(__name__)
PDF = "application/pdf"

PLATZHALTER = {
    "belegart": "Bezeichnung der Belegart, z. B. „Rechnung“",
    "nummer": "Belegnummer",
    "datum": "Belegdatum (TT.MM.JJJJ)",
    "betrag": "Bruttobetrag mit Währung, z. B. „1.190,00 EUR“",
    "faellig_am": "Fälligkeit (Rechnung) bzw. Zahlungsfrist (Mahnung)",
    "referenz": "Ihre Referenz / Bestellnummer des Kunden",
    "partner": "Name des Geschäftspartners",
    "partner_nummer": "Kunden-/Lieferantennummer",
    "anrede": "Briefanrede, z. B. „Sehr geehrte Frau Muster“",
    "mahnstufe": "Bezeichnung der Mahnstufe",
    "mandant": "Name des eigenen Unternehmens",
    "absender": "Name des Absenders (Postfach)",
    "benutzer": "Vollständiger Name des sendenden Benutzers",
}

# Platzhalter werden mit einer eigenen, abgeschotteten Template-Engine ersetzt: keine Vorlagen-Lader
# (kein {% include %}), kein Autoescaping (Klartext-Mail), Werte sind ausschließlich Zeichenketten.
_ENGINE = Engine(loaders=[("django.template.loaders.locmem.Loader", {})], autoescape=False)


class VorlageFehler(Exception):
    pass


class VersandFehler(Exception):
    """Versand nicht möglich (Beleg nicht versandfähig, keine Empfänger, kein Postfach …)."""


def rendern(vorlage, werte):
    try:
        return _ENGINE.from_string(vorlage or "").render(Context(werte, autoescape=False)).strip()
    except TemplateSyntaxError as exc:
        raise VorlageFehler(f"Ungültiger Platzhalter: {exc}") from exc
    except TemplateDoesNotExist as exc:
        raise VorlageFehler("Einbinden anderer Vorlagen ({% include %}) ist nicht erlaubt.") from exc


def _geld(betrag, waehrung="EUR"):
    return f"{formats.number_format(Decimal(betrag or 0), 2, use_l10n=True, force_grouping=True)} {waehrung}"


def _datum(d):
    return d.strftime("%d.%m.%Y") if d else ""


# ====================================================================== Quellen

@dataclass
class Quelle:
    """Einheitliche Sicht auf ein versendbares Objekt."""

    art: str  # URL-Schlüssel: beleg / bestellung / mahnung
    objekt: object
    belegart: str
    belegart_text: str
    nummer: str
    partner: object
    module: tuple  # Leserecht in einem dieser Module erforderlich
    datum: object = None
    betrag: str = ""
    faellig_am: object = None
    referenz: str = ""
    mahnstufe: str = ""
    detail_url: str = ""
    sperrgrund: str = ""  # nicht leer = (noch) nicht versendbar
    anhang_funktion: object = field(default=None, repr=False)

    @property
    def rechnungsartig(self):
        return self.belegart in ("RECHNUNG", "GUTSCHRIFT", "MAHNUNG")

    def anhaenge(self):
        return self.anhang_funktion()

    def darf_lesen(self, user):
        return any(hat_recht(user, m) for m in self.module)

    def platzhalter(self, postfach=None, benutzer=None):
        from apps.core.models import Mandant

        mandant = Mandant.aktuell()
        ap = self.partner.ansprechpartner.exclude(email="").order_by("pk").first() if self.partner else None
        if ap and ap.nachname:
            anrede = {"frau": "Sehr geehrte Frau", "herr": "Sehr geehrter Herr"}.get((ap.anrede or "").lower())
            anrede = f"{anrede} {ap.nachname}" if anrede else f"Guten Tag {ap}"
        else:
            anrede = "Sehr geehrte Damen und Herren"
        return {
            "belegart": self.belegart_text, "nummer": self.nummer, "datum": _datum(self.datum),
            "betrag": self.betrag, "faellig_am": _datum(self.faellig_am), "referenz": self.referenz,
            "partner": getattr(self.partner, "name", ""), "partner_nummer": getattr(self.partner, "nummer", ""),
            "anrede": anrede, "mahnstufe": self.mahnstufe, "mandant": getattr(mandant, "name", ""),
            "absender": (postfach.absender_name or postfach.absender_adresse) if postfach else "",
            "benutzer": (benutzer.get_full_name() or benutzer.get_username()) if benutzer else "",
        }


def _beleg_quelle(beleg):
    from apps.belege.models import Beleg

    zb = beleg.zahlungsbedingung
    faellig = beleg.belegdatum + timedelta(days=zb.tage_netto) if zb and beleg.belegart == "RECHNUNG" else None
    if beleg.belegart in ("RECHNUNG", "GUTSCHRIFT"):
        module, url = ("vertrieb", "belege"), reverse("vertrieb:rechnung", args=[beleg.pk])
    else:
        module = ("einkauf", "belege") if beleg.ist_einkauf else ("vertrieb", "belege")
        url = reverse("belege:detail", args=[beleg.pk])
    sperre = ""
    if beleg.status != Beleg.Status.FESTGESCHRIEBEN:
        sperre = (f"{beleg} ist {beleg.get_status_display().lower()} – versendet wird nur das festgeschriebene, "
                  "archivierte Original. Bitte den Beleg zuerst festschreiben.")

    def anhaenge():
        name = f"{beleg.get_belegart_display()}_{beleg.nummer}.pdf".replace(" ", "_").replace("/", "-")
        if beleg.belegart in ("RECHNUNG", "GUTSCHRIFT"):
            from apps.vertrieb.erechnung import ERechnungFehler, zugferd_rechnung

            try:
                return [(name, zugferd_rechnung(beleg), PDF)]
            except ERechnungFehler as exc:
                raise MailFehler(f"ZUGFeRD-PDF konnte nicht erzeugt werden: {exc}", voruebergehend=False) from exc
        if beleg.pdf:
            with beleg.pdf.open("rb") as f:
                return [(name, f.read(), PDF)]
        from apps.belege.pdf import beleg_pdf

        return [(name, beleg_pdf(beleg), PDF)]

    return Quelle("beleg", beleg, beleg.belegart, beleg.get_belegart_display(), beleg.nummer or "", beleg.partner,
                  module, datum=beleg.belegdatum, betrag=_geld(beleg.summe_brutto, beleg.waehrung),
                  faellig_am=faellig, referenz=beleg.ihre_referenz, detail_url=url, sperrgrund=sperre,
                  anhang_funktion=anhaenge)


def _bestellung_quelle(b):
    from apps.einkauf.models import Bestellung

    sperre = ""
    if b.status in (Bestellung.Status.ENTWURF, Bestellung.Status.STORNIERT) or not b.nummer:
        sperre = f"{b.get_typ_display()} ist {b.get_status_display().lower()} und kann nicht versendet werden."

    def anhaenge():
        from apps.einkauf.pdf import bestellung_pdf

        return [(f"{b.get_typ_display()}_{b.nummer}.pdf".replace("/", "-"), bestellung_pdf(b), PDF)]

    return Quelle("bestellung", b, b.typ, b.get_typ_display(), b.nummer, b.lieferant, ("einkauf",), datum=b.datum,
                  betrag=_geld(b.summe_brutto), referenz=b.ihre_referenz,
                  detail_url=reverse("einkauf:detail", args=[b.pk]), sperrgrund=sperre, anhang_funktion=anhaenge)


def _mahnung_quelle(m):
    from apps.fibu.models import Mahnlauf

    sperre = "" if m.mahnlauf.status == Mahnlauf.Status.AUSGEFUEHRT else \
        "Der Mahnlauf ist noch ein Vorschlag – Mahnungen können erst nach dem Ausführen versendet werden."
    nummer = f"{m.mahnlauf.nummer}/{m.partner.nummer}"

    def anhaenge():
        from apps.fibu.mahnwesen import mahnung_pdf

        return [(f"Mahnung_{nummer}.pdf".replace("/", "_"), mahnung_pdf(m), PDF)]

    return Quelle("mahnung", m, "MAHNUNG", "Mahnung", nummer, m.partner, ("fibu_mahnwesen",),
                  datum=m.mahnlauf.stichtag, betrag=_geld(m.gesamt), faellig_am=m.frist,
                  mahnstufe=m.stufe.bezeichnung, detail_url=reverse("fibu:mahnlauf", args=[m.mahnlauf_id]),
                  sperrgrund=sperre, anhang_funktion=anhaenge)


def _modelle():
    from apps.belege.models import Beleg
    from apps.einkauf.models import Bestellung
    from apps.fibu.models import Mahnung

    return {
        "beleg": (Beleg.objects.select_related("partner", "zahlungsbedingung"), _beleg_quelle),
        "bestellung": (Bestellung.objects.select_related("lieferant"), _bestellung_quelle),
        "mahnung": (Mahnung.objects.select_related("mahnlauf", "partner", "stufe"), _mahnung_quelle),
    }


def quelle(art, pk):
    """→ Quelle oder LookupError."""
    eintrag = _modelle().get(art)
    if not eintrag:
        raise LookupError(art)
    qs, fabrik = eintrag
    return fabrik(qs.get(pk=pk))


def quelle_fuer(objekt):
    for art, (qs, fabrik) in _modelle().items():
        if isinstance(objekt, qs.model):
            return fabrik(objekt)
    raise LookupError(type(objekt).__name__)


def protokoll_fuer(objekt):
    return Versand.objects.filter(objekt_typ=ContentType.objects.get_for_model(objekt), objekt_id=objekt.pk)


# ====================================================================== Vorschlag

def adressen(text):
    """Komma-/Semikolon-getrennte Liste → bereinigte, eindeutige Adressen; ValidationError bei ungültigen."""
    ergebnis = []
    for teil in (text or "").replace(";", ",").replace("\n", ",").split(","):
        teil = teil.strip()
        if not teil:
            continue
        try:
            validate_email(teil)
        except ValidationError as exc:
            raise ValidationError(f"Ungültige E-Mail-Adresse: {teil}") from exc
        if teil.lower() not in (a.lower() for a in ergebnis):
            ergebnis.append(teil)
    return ergebnis


def bekannte_adressen(partner):
    """Adressen aus den Stammdaten für die Auswahl (Adresse, Beschriftung)."""
    if not partner:
        return []
    liste = []
    if partner.email_rechnung:
        liste.append((partner.email_rechnung, "Rechnungsadresse"))
    if partner.email:
        liste.append((partner.email, "Allgemein"))
    for ap in partner.ansprechpartner.exclude(email=""):
        liste.append((ap.email, f"{ap}{' – ' + ap.funktion if ap.funktion else ''}"))
    gesehen, eindeutig = set(), []
    for adresse, text in liste:
        if adresse.lower() not in gesehen:
            gesehen.add(adresse.lower())
            eindeutig.append((adresse, text))
    return eindeutig


def vorschlag(q, benutzer=None):
    """Startwerte für das Versandformular aus Vorlage und Stammdaten."""
    vorlage = EmailVorlage.fuer(q.belegart)
    postfach = (vorlage.postfach if vorlage and vorlage.postfach and vorlage.postfach.aktiv else None) \
        or Postfach.standard_versand()
    p = q.partner
    if q.rechnungsartig:
        an = p.email_rechnung or p.email
    else:
        an = p.email or p.email_rechnung
    if not an:
        an = next((a for a, _ in bekannte_adressen(p)), "")
    werte = q.platzhalter(postfach, benutzer)
    return {
        "postfach": postfach, "an": an or "", "cc": vorlage.cc if vorlage else "", "bcc": vorlage.bcc if vorlage else "",
        "betreff": rendern(vorlage.betreff, werte) if vorlage else f"{q.belegart_text} {q.nummer}",
        "text": rendern(vorlage.text, werte) if vorlage else "",
        "vorlage": vorlage, "adressen": bekannte_adressen(p),
    }


# ====================================================================== Versand

def senden(q, an, betreff, text, benutzer=None, cc="", bcc="", postfach=None, sammelversand="",
           wiederholung_von=None):
    """Versendet den Beleg und protokolliert den Versuch. → Versand (Status GESENDET oder FEHLER).

    Wirft VersandFehler, wenn gar kein Versuch möglich ist (nicht versendbar, keine Empfänger, kein Postfach).
    """
    if q.sperrgrund:
        raise VersandFehler(q.sperrgrund)
    an_liste, cc_liste, bcc_liste = adressen(an) if isinstance(an, str) else an, adressen(cc), adressen(bcc)
    if not an_liste:
        raise VersandFehler(f"Keine Empfängeradresse für {q.belegart_text} {q.nummer} "
                            f"({getattr(q.partner, 'name', '')}) – bitte in den Stammdaten hinterlegen.")
    postfach = postfach or Postfach.standard_versand()
    if not postfach or not postfach.aktiv or not postfach.fuer_versand:
        raise VersandFehler("Kein aktives Postfach für den Versand eingerichtet (E-Mail & Postfächer).")
    if postfach.bcc_kopie:
        bcc_liste += [a for a in adressen(postfach.bcc_kopie) if a.lower() not in map(str.lower, bcc_liste)]

    protokoll = dict(
        benutzer=benutzer if getattr(benutzer, "pk", None) else None,
        benutzer_name=(benutzer.get_full_name() or benutzer.get_username()) if getattr(benutzer, "pk", None)
        else "System (automatischer Wiederholversuch)",
        postfach=postfach, absender=postfach.absender_adresse,
        objekt_typ=ContentType.objects.get_for_model(q.objekt), objekt_id=q.objekt.pk, belegart=q.belegart,
        belegnummer=q.nummer, partner=q.partner, an=", ".join(an_liste), cc=", ".join(cc_liste),
        bcc=", ".join(bcc_liste), betreff=betreff[:250], text=text, sammelversand=sammelversand,
        wiederholung_von=wiederholung_von, versuch=(wiederholung_von.versuch + 1) if wiederholung_von else 1,
        message_id=neue_message_id(postfach.absender_adresse))
    try:
        anhaenge = q.anhaenge()
    except MailFehler as exc:
        return Versand.objects.create(**protokoll, status=Versand.Status.FEHLER, fehler=str(exc),
                                      voruebergehend=exc.voruebergehend)
    except Exception as exc:  # noqa: BLE001 – PDF-Erzeugung: Fehler protokollieren statt abbrechen
        log.exception("PDF für %s %s konnte nicht erzeugt werden", q.belegart, q.nummer)
        return Versand.objects.create(**protokoll, status=Versand.Status.FEHLER,
                                      fehler=f"PDF konnte nicht erzeugt werden: {exc}"[:2000])
    protokoll["anhaenge"] = [{"name": n, "groesse": len(d), "sha256": hashlib.sha256(d).hexdigest()}
                             for n, d, _ in anhaenge]
    v = Versand.objects.create(**protokoll)
    mail = AusgehendeMail(an=an_liste, cc=cc_liste, bcc=bcc_liste, betreff=v.betreff, text=text,
                          message_id=v.message_id, anhaenge=anhaenge, antwort_an=postfach.antwort_an,
                          kopfzeilen={"X-PYRON-Beleg": f"{q.belegart}:{q.nummer}"})
    try:
        provider_fuer(postfach).senden(mail)
        Versand.objects.filter(pk=v.pk).update(status=Versand.Status.GESENDET, gesendet_am=timezone.now())
        log.info("E-Mail %s %s an %s gesendet (%s)", q.belegart, q.nummer, v.an, v.message_id)
    except MailFehler as exc:
        Versand.objects.filter(pk=v.pk).update(status=Versand.Status.FEHLER, fehler=str(exc)[:2000],
                                               voruebergehend=exc.voruebergehend)
        log.warning("E-Mail %s %s an %s fehlgeschlagen: %s", q.belegart, q.nummer, v.an, exc)
    v.refresh_from_db()
    return v


def wiederholen(versand, benutzer=None):
    """Neuer Versuch mit identischem Inhalt; der Fehlversuch bleibt unverändert im Protokoll."""
    if not versand.wiederholbar:
        raise VersandFehler("Nur fehlgeschlagene Sendungen ohne bisherige Wiederholung können wiederholt werden.")
    q = quelle_fuer(versand.objekt_typ.get_object_for_this_type(pk=versand.objekt_id))
    postfach = versand.postfach if versand.postfach.aktiv and versand.postfach.fuer_versand else None
    return senden(q, versand.an, versand.betreff, versand.text, benutzer=benutzer, cc=versand.cc, bcc=versand.bcc,
                  postfach=postfach, sammelversand=versand.sammelversand, wiederholung_von=versand)


def offene_wiederholungen(max_versuche=3, wartezeit_min=10):
    grenze = timezone.now() - timedelta(minutes=wartezeit_min)
    return Versand.objects.filter(status=Versand.Status.FEHLER, voruebergehend=True, versuch__lt=max_versuche,
                                  erstellt_am__lte=grenze, wiederholung__isnull=True).order_by("erstellt_am")


def automatisch_wiederholen(max_versuche=3, wartezeit_min=10):
    """Für Management-Command/Timer: vorübergehende Fehler erneut versuchen. → Liste neuer Versand-Datensätze."""
    neu = []
    for v in offene_wiederholungen(max_versuche, wartezeit_min):
        try:
            neu.append(wiederholen(v))
        except (VersandFehler, LookupError, ValidationError) as exc:
            log.warning("Wiederholung von Versand %s nicht möglich: %s", v.pk, exc)
    return neu


@dataclass
class SammelErgebnis:
    gesendet: list = field(default_factory=list)
    fehler: list = field(default_factory=list)
    ohne_adresse: list = field(default_factory=list)
    bereits: list = field(default_factory=list)

    def zusammenfassung(self):
        return (f"{len(self.gesendet)} gesendet, {len(self.fehler)} fehlgeschlagen, "
                f"{len(self.ohne_adresse)} ohne E-Mail-Adresse, {len(self.bereits)} bereits versendet")


def sammelversand(objekte, benutzer=None, kennung=""):
    """Versendet mehrere Belege mit ihrer jeweiligen Vorlage; bereits erfolgreich versendete werden übersprungen."""
    erg = SammelErgebnis()
    for obj in objekte:
        q = quelle_fuer(obj)
        if protokoll_fuer(obj).filter(status=Versand.Status.GESENDET).exists():
            erg.bereits.append(q)
            continue
        v = vorschlag(q, benutzer)
        if not v["an"]:
            erg.ohne_adresse.append(q)
            continue
        try:
            versand = senden(q, v["an"], v["betreff"], v["text"], benutzer=benutzer, cc=v["cc"], bcc=v["bcc"],
                             postfach=v["postfach"], sammelversand=kennung)
        except (VersandFehler, ValidationError) as exc:
            erg.fehler.append((q, str(exc)))
            continue
        (erg.gesendet if versand.status == Versand.Status.GESENDET else erg.fehler).append((q, versand.fehler))
    return erg


def mahnlauf_versenden(lauf, benutzer=None):
    return sammelversand(lauf.mahnungen.select_related("partner", "stufe", "mahnlauf"), benutzer, kennung=lauf.nummer)


def status_je_objekt(objekte):
    """{pk: letzter Versand} für eine Liste gleichartiger Objekte (z. B. Mahnungen eines Laufs)."""
    objekte = list(objekte)
    if not objekte:
        return {}
    ct = ContentType.objects.get_for_model(objekte[0])
    ergebnis = {}
    for v in Versand.objects.filter(objekt_typ=ct, objekt_id__in=[o.pk for o in objekte]).order_by("erstellt_am", "pk"):
        ergebnis[v.objekt_id] = v
    return ergebnis


__all__ = ["Quelle", "VersandFehler", "VorlageFehler", "PLATZHALTER", "quelle", "quelle_fuer", "vorschlag",
           "senden", "wiederholen", "automatisch_wiederholen", "sammelversand", "mahnlauf_versenden",
           "protokoll_fuer", "status_je_objekt", "rendern", "adressen"]
