"""Fachlogik Kunden-/Lieferantenportal (P5 E8): Anmeldung mit Rate-Limit und Sperre, Einladung/Passwort-
Rücksetzung per Einmal-Token, Datensatztrennung (alle Portal-Abfragen laufen über die ``*_fuer``-Funktionen und
sind immer auf den Geschäftspartner des Portalbenutzers eingeschränkt), Lieferantenbestätigungen und das
append-only Zugriffsprotokoll.

GoBD: Das Portal liest Belege nur (festgeschriebene bzw. stornierte Belege mit archiviertem PDF); das PDF wird
vor der Auslieferung gegen die archivierte SHA-256-Prüfsumme geprüft. Es gibt keinen schreibenden Zugriff auf
Belege, Aufträge, Bestellungen oder offene Posten.
"""
import hashlib
import secrets
from datetime import date, timedelta

from django.conf import settings
from django.contrib.auth.hashers import check_password, make_password
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.mail import send_mail
from django.db import transaction
from django.db.models import F, Q
from django.urls import reverse
from django.utils import timezone

from apps.belege.models import Beleg
from apps.core.nummernkreise import naechste_nummer
from apps.einkauf.models import Bestellung
from apps.fibu.models import OffenerPosten
from apps.vertrieb.models import Auftrag

from .models import Lieferantenbestaetigung, PortalBenutzer, PortalFehler, PortalProtokoll, sha256

PA = PortalProtokoll.Aktion
KUNDEN_BELEGARTEN = (Beleg.Belegart.ANGEBOT, Beleg.Belegart.AUFTRAG, Beleg.Belegart.LIEFERSCHEIN,
                     Beleg.Belegart.RECHNUNG, Beleg.Belegart.GUTSCHRIFT)
SICHTBARE_BELEGSTATI = (Beleg.Status.FESTGESCHRIEBEN, Beleg.Status.STORNIERT)
SICHTBARE_BESTELLSTATI = (Bestellung.Status.BESTELLT, Bestellung.Status.TEILGELIEFERT, Bestellung.Status.GELIEFERT,
                          Bestellung.Status.STORNIERT)
# Dummy-Hash: auch bei unbekannter E-Mail wird ein Passwort-Hash geprüft (gleiche Antwortzeit, keine Enumeration)
_DUMMY_HASH = None


# ------------------------------------------------------------------ Protokoll

def client_ip(request):
    if request is None:
        return None
    if getattr(settings, "ERP_PORTAL_PROXY_IP", False):
        # hinter dem Reverse Proxy (Caddy): letzter Eintrag von X-Forwarded-For = vom Proxy gesehene Client-IP
        weiter = [t.strip() for t in request.META.get("HTTP_X_FORWARDED_FOR", "").split(",") if t.strip()]
        if weiter:
            return weiter[-1][:45]
    return request.META.get("REMOTE_ADDR") or None


def protokollieren(aktion, request=None, pb=None, objekt="", text="", benutzer=None, email="", partner=None):
    """Schreibt einen Eintrag ins append-only Zugriffsprotokoll."""
    return PortalProtokoll.objects.create(
        aktion=aktion, portal_benutzer=pb, partner=partner or (pb.partner if pb else None),
        email=(email or (pb.email if pb else ""))[:200], objekt=str(objekt)[:120],
        pfad=(request.path if request is not None else "")[:250], ip=client_ip(request),
        user_agent=(request.META.get("HTTP_USER_AGENT", "") if request is not None else "")[:200],
        text=str(text)[:500], benutzer=benutzer)


# ------------------------------------------------------------------ Anmeldung / Rate-Limit

class Anmeldeergebnis:
    def __init__(self, pb=None, fehler="", status=200):
        self.pb, self.fehler, self.status = pb, fehler, status

    @property
    def ok(self):
        return self.pb is not None and not self.fehler


FEHLER_ALLGEMEIN = "E-Mail oder Passwort ist falsch, oder der Zugang ist nicht aktiv."
FEHLER_RATE = ("Zu viele fehlgeschlagene Anmeldeversuche von dieser Adresse. Bitte versuchen Sie es in einigen "
               "Minuten erneut.")
FEHLER_SPERRE = ("Der Zugang ist wegen zu vieler Fehlversuche vorübergehend gesperrt. Bitte versuchen Sie es später "
                 "erneut oder setzen Sie Ihr Passwort zurück.")


def _ip_blockiert(ip):
    if not ip:
        return False
    seit = timezone.now() - timedelta(minutes=settings.ERP_PORTAL_IP_FENSTER_MINUTEN)
    anzahl = PortalProtokoll.objects.filter(aktion=PA.FEHLVERSUCH, ip=ip, zeitpunkt__gte=seit).count()
    return anzahl >= settings.ERP_PORTAL_MAX_FEHLVERSUCHE_IP


def _benutzer_zu_email(email):
    return PortalBenutzer.objects.select_related("partner").filter(email__iexact=(email or "").strip()).first()


def anmelden(request, email, passwort):
    """Prüft die Anmeldedaten mit Rate-Limit (je IP) und Kontosperre (je Portalbenutzer)."""
    global _DUMMY_HASH
    email = (email or "").strip()[:200]
    ip = client_ip(request)
    if _ip_blockiert(ip):
        protokollieren(PA.BLOCKIERT, request=request, email=email, text="Rate-Limit je IP-Adresse")
        return Anmeldeergebnis(fehler=FEHLER_RATE, status=429)
    pb = _benutzer_zu_email(email)
    if pb is None:
        _DUMMY_HASH = _DUMMY_HASH or make_password("pyron-portal-dummy")
        check_password(passwort or "", _DUMMY_HASH)
        protokollieren(PA.FEHLVERSUCH, request=request, email=email, text="Unbekannte E-Mail")
        return Anmeldeergebnis(fehler=FEHLER_ALLGEMEIN)
    if pb.automatisch_gesperrt:
        protokollieren(PA.BLOCKIERT, request=request, pb=pb, text="Konto vorübergehend gesperrt")
        return Anmeldeergebnis(fehler=FEHLER_SPERRE, status=429)
    passwort_ok = pb.hat_passwort and check_password(passwort or "", pb.passwort)
    if not passwort_ok:
        neu = pb.fehlversuche + 1
        werte = {"fehlversuche": F("fehlversuche") + 1}
        sperre = neu >= settings.ERP_PORTAL_MAX_FEHLVERSUCHE
        if sperre:
            werte.update(fehlversuche=0,
                         gesperrt_bis=timezone.now() + timedelta(minutes=settings.ERP_PORTAL_SPERRE_MINUTEN))
        PortalBenutzer.objects.filter(pk=pb.pk).update(**werte)  # ohne Signale: kein Audit-Rauschen je Versuch
        protokollieren(PA.FEHLVERSUCH, request=request, pb=pb, text=f"Falsches Passwort ({neu}. Versuch in Folge)")
        if sperre:
            protokollieren(PA.AUTO_SPERRE, request=request, pb=pb,
                           text=f"Gesperrt für {settings.ERP_PORTAL_SPERRE_MINUTEN} Minuten")
        return Anmeldeergebnis(fehler=FEHLER_ALLGEMEIN)
    if not pb.aktiv or pb.gesperrt:
        protokollieren(PA.BLOCKIERT, request=request, pb=pb,
                       text="Zugang deaktiviert" if not pb.aktiv else "Zugang gesperrt")
        return Anmeldeergebnis(fehler=FEHLER_ALLGEMEIN)
    jetzt = timezone.now()
    PortalBenutzer.objects.filter(pk=pb.pk).update(fehlversuche=0, gesperrt_bis=None, letzte_anmeldung=jetzt)
    pb.fehlversuche, pb.gesperrt_bis, pb.letzte_anmeldung = 0, None, jetzt
    protokollieren(PA.ANMELDUNG, request=request, pb=pb)
    return Anmeldeergebnis(pb=pb)


# ------------------------------------------------------------------ Token / Passwort

def _token_hash(token):
    return hashlib.sha256((token or "").encode("utf-8")).hexdigest()


def token_erzeugen(pb, art):
    """Erzeugt ein Einmal-Token (Klartext nur im Rückgabewert/Link, in der DB nur der SHA-256)."""
    token = secrets.token_urlsafe(32)
    dauer = (timedelta(days=settings.ERP_PORTAL_EINLADUNG_TAGE) if art == PortalBenutzer.TokenArt.EINLADUNG
             else timedelta(hours=settings.ERP_PORTAL_RESET_STUNDEN))
    pb.token_hash, pb.token_art, pb.token_ablauf = _token_hash(token), art, timezone.now() + dauer
    pb.save(update_fields=["token_hash", "token_art", "token_ablauf"])
    return token


def benutzer_zu_token(token):
    if not token or len(token) > 100:
        return None
    pb = PortalBenutzer.objects.select_related("partner").filter(token_hash=_token_hash(token)).first()
    if pb is None or not pb.token_ablauf or pb.token_ablauf < timezone.now() or not pb.aktiv or pb.gesperrt:
        return None
    return pb


def passwort_pruefen(passwort, pb=None):
    """Django-Passwortregeln (AUTH_PASSWORD_VALIDATORS) plus Mindestlänge 10; liefert Fehlerliste."""
    fehler = []
    if len(passwort or "") < 10:
        fehler.append("Das Passwort muss mindestens 10 Zeichen lang sein.")
    try:
        validate_password(passwort or "")
    except ValidationError as exc:
        fehler += list(exc.messages)
    if pb is not None and passwort and pb.email.split("@")[0].lower() in passwort.lower():
        fehler.append("Das Passwort darf den Anmeldenamen nicht enthalten.")
    return list(dict.fromkeys(fehler))


@transaction.atomic
def passwort_setzen(pb, passwort, request=None):
    fehler = passwort_pruefen(passwort, pb)
    if fehler:
        raise PortalFehler(" ".join(fehler))
    pb = PortalBenutzer.objects.select_for_update().get(pk=pb.pk)
    pb.passwort = make_password(passwort)
    pb.token_hash, pb.token_art, pb.token_ablauf = "", "", None
    pb.fehlversuche, pb.gesperrt_bis = 0, None
    pb.passwort_geaendert_am = timezone.now()
    pb.sitzungs_version += 1  # alle bisherigen Sitzungen enden
    pb.save()
    protokollieren(PA.PASSWORT, request=request, pb=pb)
    return pb


def basis_url(request=None):
    """Basis-URL für Links in E-Mails (``ERP_PORTAL_BASIS_URL``, z. B. eigene Portal-Subdomain)."""
    if settings.ERP_PORTAL_BASIS_URL:
        return settings.ERP_PORTAL_BASIS_URL.rstrip("/")
    if request is not None:
        return f"{request.scheme}://{request.get_host()}"
    return ""


def token_link(token, request=None):
    return basis_url(request) + reverse("portal:passwort", args=[token])


def _mail(pb, betreff, text):
    try:
        send_mail(betreff, text, None, [pb.email], fail_silently=False)
        return True
    except Exception:  # Mailversand ist optional; der Link wird intern zusätzlich angezeigt
        return False


def einladung_senden(pb, request=None, benutzer=None):
    """Erzeugt ein Einladungs-Token (gültig ``ERP_PORTAL_EINLADUNG_TAGE``) und versendet den Link per E-Mail.
    Liefert (link, versendet)."""
    from apps.core.models import Mandant

    if not pb.aktiv or pb.gesperrt:
        raise PortalFehler("Gesperrte oder deaktivierte Portalbenutzer können nicht eingeladen werden.")
    art = PortalBenutzer.TokenArt.RESET if pb.hat_passwort else PortalBenutzer.TokenArt.EINLADUNG
    token = token_erzeugen(pb, art)
    link = token_link(token, request)
    firma = Mandant.aktuell().name if Mandant.objects.exists() else "PYRON ERP"
    if art == PortalBenutzer.TokenArt.EINLADUNG:
        text = (f"Guten Tag {pb.name},\n\n{firma} hat für Sie einen Zugang zum Kunden-/Lieferantenportal "
                f"eingerichtet. Bitte legen Sie über folgenden Link Ihr Passwort fest (gültig "
                f"{settings.ERP_PORTAL_EINLADUNG_TAGE} Tage):\n\n{link}\n\nIhr Anmeldename: {pb.email}\n")
        betreff = f"Ihr Portalzugang bei {firma}"
    else:
        text = (f"Guten Tag {pb.name},\n\nüber folgenden Link können Sie ein neues Passwort für das Portal von "
                f"{firma} festlegen (gültig {settings.ERP_PORTAL_RESET_STUNDEN} Stunden):\n\n{link}\n\n"
                "Falls Sie dies nicht angefordert haben, ignorieren Sie diese E-Mail.\n")
        betreff = f"Passwort für das Portal von {firma}"
    versendet = _mail(pb, betreff, text)
    protokollieren(PA.EINGELADEN if benutzer else PA.RESET_ANGEFORDERT, request=request, pb=pb, benutzer=benutzer,
                   text=f"{PortalBenutzer.TokenArt(art).label}, E-Mail {'versendet' if versendet else 'nicht versendet'}")
    return link, versendet


def reset_anfordern(email, request=None):
    """„Passwort vergessen“: versendet einen Link nur an aktive, nicht gesperrte Benutzer; die Antwort an den
    Aufrufer ist immer gleich (keine Enumeration). Rate-Limit über das Protokoll (je IP)."""
    ip = client_ip(request)
    if _ip_blockiert(ip):
        protokollieren(PA.BLOCKIERT, request=request, email=email, text="Rate-Limit (Passwort vergessen)")
        return
    pb = _benutzer_zu_email(email)
    if pb is None:
        protokollieren(PA.FEHLVERSUCH, request=request, email=email, text="Passwort vergessen: unbekannte E-Mail")
        return
    if not pb.aktiv or pb.gesperrt:
        protokollieren(PA.BLOCKIERT, request=request, pb=pb, text="Passwort vergessen: Zugang gesperrt/deaktiviert")
        return
    einladung_senden(pb, request=request)


# ------------------------------------------------------------------ Verwaltung (intern)

def _partner_passt(rolle, partner):
    if rolle == PortalBenutzer.Rolle.LIEFERANT and not partner.ist_lieferant:
        raise PortalFehler(f"{partner.name} ist kein Lieferant – Portalrolle „Lieferant“ nicht möglich.")
    if rolle in PortalBenutzer.KUNDENROLLEN and not partner.ist_kunde:
        raise PortalFehler(f"{partner.name} ist kein Kunde – Kunden-Portalrolle nicht möglich.")


@transaction.atomic
def benutzer_anlegen(partner, email, name, rolle, benutzer=None, request=None, einladen=True):
    """Legt einen Portalbenutzer an und erzeugt optional sofort die Einladung. Liefert (pb, link, versendet)."""
    email = (email or "").strip().lower()
    if not email or not name:
        raise PortalFehler("E-Mail und Name sind Pflichtangaben.")
    _partner_passt(rolle, partner)
    if PortalBenutzer.objects.filter(email__iexact=email).exists():
        raise PortalFehler(f"Für {email} existiert bereits ein Portalbenutzer.")
    pb = PortalBenutzer.objects.create(partner=partner, email=email, name=name.strip(), rolle=rolle,
                                       erstellt_von=benutzer)
    protokollieren(PA.ANGELEGT, request=request, pb=pb, benutzer=benutzer, text=pb.get_rolle_display())
    link = versendet = None
    if einladen:
        link, versendet = einladung_senden(pb, request=request, benutzer=benutzer)
    return pb, link, versendet


@transaction.atomic
def benutzer_aendern(pb, benutzer=None, request=None, **werte):
    pb = PortalBenutzer.objects.select_for_update().select_related("partner").get(pk=pb.pk)
    if not pb.aktiv:
        raise PortalFehler("Deaktivierte Portalbenutzer können nicht mehr geändert werden.")
    neu_email = (werte.get("email") or pb.email).strip().lower()
    if neu_email != pb.email and PortalBenutzer.objects.filter(email__iexact=neu_email).exclude(pk=pb.pk).exists():
        raise PortalFehler(f"Für {neu_email} existiert bereits ein Portalbenutzer.")
    rolle = werte.get("rolle") or pb.rolle
    _partner_passt(rolle, pb.partner)
    if (rolle == PortalBenutzer.Rolle.LIEFERANT) != (pb.rolle == PortalBenutzer.Rolle.LIEFERANT):
        raise PortalFehler("Ein Wechsel zwischen Kunden- und Lieferantenrolle ist nicht möglich – bitte einen neuen "
                           "Portalbenutzer anlegen.")
    aenderungen = []
    for feld, wert in (("email", neu_email), ("name", (werte.get("name") or pb.name).strip()), ("rolle", rolle)):
        if getattr(pb, feld) != wert:
            aenderungen.append(f"{feld}: {getattr(pb, feld)} → {wert}")
            setattr(pb, feld, wert)
    if aenderungen:
        if any(a.startswith(("email", "rolle")) for a in aenderungen):
            pb.sitzungs_version += 1  # neue Rechte/neuer Anmeldename → neu anmelden
        pb.save()
        protokollieren(PA.GEAENDERT, request=request, pb=pb, benutzer=benutzer, text="; ".join(aenderungen))
    return pb


@transaction.atomic
def sperren(pb, grund, benutzer=None, request=None):
    if not (grund or "").strip():
        raise PortalFehler("Bitte einen Sperrgrund angeben.")
    pb = PortalBenutzer.objects.select_for_update().get(pk=pb.pk)
    pb.gesperrt, pb.gesperrt_grund = True, grund.strip()[:200]
    pb.sitzungs_version += 1
    pb.token_hash, pb.token_art, pb.token_ablauf = "", "", None
    pb.save()
    protokollieren(PA.GESPERRT, request=request, pb=pb, benutzer=benutzer, text=pb.gesperrt_grund)
    return pb


@transaction.atomic
def entsperren(pb, benutzer=None, request=None):
    pb = PortalBenutzer.objects.select_for_update().get(pk=pb.pk)
    if not pb.aktiv:
        raise PortalFehler("Deaktivierte Portalbenutzer können nicht entsperrt werden.")
    pb.gesperrt, pb.gesperrt_grund, pb.fehlversuche, pb.gesperrt_bis = False, "", 0, None
    pb.save()
    protokollieren(PA.ENTSPERRT, request=request, pb=pb, benutzer=benutzer)
    return pb


@transaction.atomic
def deaktivieren(pb, benutzer=None, request=None):
    pb = PortalBenutzer.objects.select_for_update().get(pk=pb.pk)
    pb.aktiv = False
    pb.sitzungs_version += 1
    pb.token_hash, pb.token_art, pb.token_ablauf = "", "", None
    pb.save()
    protokollieren(PA.DEAKTIVIERT, request=request, pb=pb, benutzer=benutzer)
    return pb


# ------------------------------------------------------------------ Datensatztrennung (Portal-Abfragen)

def belege_fuer(pb):
    """Belege des Kunden: nur Verkaufsbelege, nur festgeschrieben/storniert (mit archiviertem PDF)."""
    if not pb.ist_kunde:
        return Beleg.objects.none()
    return (Beleg.objects.filter(partner_id=pb.partner_id, belegart__in=KUNDEN_BELEGARTEN,
                                 status__in=SICHTBARE_BELEGSTATI).exclude(pdf=""))


def auftraege_fuer(pb):
    if not pb.ist_kunde:
        return Auftrag.objects.none()
    return Auftrag.objects.filter(partner_id=pb.partner_id).exclude(status=Auftrag.Status.ERFASST)


def offene_posten_fuer(pb):
    if not pb.darf_offene_posten:
        return OffenerPosten.objects.none()
    return OffenerPosten.objects.filter(partner_id=pb.partner_id, art=OffenerPosten.Art.DEBITOR).exclude(offen=0)


def bestellungen_fuer(pb):
    if not pb.ist_lieferant:
        return Bestellung.objects.none()
    return Bestellung.objects.filter(lieferant_id=pb.partner_id, typ=Bestellung.Typ.BESTELLUNG,
                                     status__in=SICHTBARE_BESTELLSTATI)


def bestaetigungen_fuer(pb):
    if not pb.ist_lieferant:
        return Lieferantenbestaetigung.objects.none()
    return Lieferantenbestaetigung.objects.filter(portal_benutzer__partner_id=pb.partner_id,
                                                  bestellung__lieferant_id=pb.partner_id)


class PDFFehler(PortalFehler):
    pass


def archiv_pdf_lesen(beleg):
    """Liest das archivierte PDF und prüft es gegen die archivierte Prüfsumme (keine Neuerzeugung)."""
    if not beleg.pdf:
        raise PDFFehler("Zu diesem Beleg ist kein archiviertes PDF vorhanden.")
    with beleg.pdf.open("rb") as f:
        daten = f.read()
    if beleg.pdf_pruefsumme and hashlib.sha256(daten).hexdigest() != beleg.pdf_pruefsumme:
        raise PDFFehler("Das archivierte PDF stimmt nicht mit der Prüfsumme überein – bitte wenden Sie sich an uns.")
    return daten


# ------------------------------------------------------------------ Lieferantenbestätigungen

def bestaetigung_moeglich(bestellung):
    return bestellung.status in (Bestellung.Status.BESTELLT, Bestellung.Status.TEILGELIEFERT)


@transaction.atomic
def bestaetigung_erfassen(pb, bestellung, art, liefertermin=None, auftragsnummer="", bemerkung="",
                          positionstermine=None, request=None):
    """Lieferant bestätigt eine eigene Bestellung bzw. meldet Liefertermine zurück. Die Bestellung selbst bleibt
    unverändert; intern wird die Bestätigung übernommen oder verworfen."""
    if not pb.ist_lieferant or bestellung.lieferant_id != pb.partner_id:
        raise PortalFehler("Bestellung nicht gefunden.")
    bestellung = Bestellung.objects.select_for_update().get(pk=bestellung.pk)
    if not bestaetigung_moeglich(bestellung):
        raise PortalFehler(f"Bestellung {bestellung.nummer} ist {bestellung.get_status_display().lower()} – "
                           "keine Bestätigung mehr möglich.")
    if art not in Lieferantenbestaetigung.Art.values:
        raise PortalFehler("Bitte die Art der Rückmeldung wählen.")
    heute = timezone.localdate()
    positionen = []
    termine = positionstermine or {}
    for p in bestellung.positionen.select_related("artikel").order_by("position", "pk"):
        t = termine.get(p.pk)
        if t and t < heute:
            raise PortalFehler(f"Pos. {p.position}: Der Liefertermin darf nicht in der Vergangenheit liegen.")
        if t:
            positionen.append({"position_id": p.pk, "position": p.position, "artikel": p.artikel.artikelnummer,
                               "menge": str(p.menge), "liefertermin": t.isoformat()})
    if liefertermin and liefertermin < heute:
        raise PortalFehler("Der Liefertermin darf nicht in der Vergangenheit liegen.")
    if art == Lieferantenbestaetigung.Art.TERMIN and not liefertermin and not positionen:
        raise PortalFehler("Bitte einen abweichenden Liefertermin (gesamt oder je Position) angeben.")
    if art == Lieferantenbestaetigung.Art.ABGELEHNT and not (bemerkung or "").strip():
        raise PortalFehler("Bitte begründen Sie, warum die Bestellung nicht geliefert werden kann.")
    if art == Lieferantenbestaetigung.Art.BESTAETIGT:
        liefertermin, positionen = liefertermin or bestellung.liefertermin, positionen
    lb = Lieferantenbestaetigung.objects.create(
        nummer=naechste_nummer("LIEFERANTENBESTAETIGUNG"), bestellung=bestellung, portal_benutzer=pb, art=art,
        liefertermin=liefertermin, auftragsnummer_lieferant=(auftragsnummer or "").strip()[:60],
        bemerkung=(bemerkung or "").strip()[:1000], positionen=positionen)
    protokollieren(PA.BESTAETIGUNG, request=request, pb=pb, objekt=f"Bestellung {bestellung.nummer}",
                   text=f"{lb.nummer}: {lb.get_art_display()}"
                        + (f", Termin {liefertermin:%d.%m.%Y}" if liefertermin else ""))
    from apps.core.events import veroeffentlichen

    transaction.on_commit(lambda: veroeffentlichen("portale.bestaetigung", bestaetigung=lb, bestellung=bestellung))
    return lb


@transaction.atomic
def bestaetigung_uebernehmen(lb, benutzer, text="", request=None):
    """Übernimmt die bestätigten Liefertermine in die offenen Bestellpositionen (Position mit eigenem Termin aus
    der Rückmeldung, sonst Gesamttermin) und die Lieferanten-Auftragsnummer in „Ihr Angebot / Referenz“ (falls
    leer). Abgelehnte Rückmeldungen können nur verworfen bzw. zur Kenntnis genommen werden."""
    lb = Lieferantenbestaetigung.objects.select_for_update().select_related("bestellung").get(pk=lb.pk)
    if lb.status != Lieferantenbestaetigung.Status.NEU:
        raise PortalFehler(f"{lb.nummer} ist bereits {lb.get_status_display().lower()}.")
    if lb.art == Lieferantenbestaetigung.Art.ABGELEHNT:
        raise PortalFehler("Eine Ablehnung kann nicht übernommen werden – bitte „Nicht übernehmen“ wählen und die "
                           "Bestellung intern klären.")
    b = Bestellung.objects.select_for_update().get(pk=lb.bestellung_id)
    if b.status not in (Bestellung.Status.BESTELLT, Bestellung.Status.TEILGELIEFERT):
        raise PortalFehler(f"Bestellung {b.nummer} ist {b.get_status_display().lower()} – Termine können nicht mehr "
                           "übernommen werden.")
    je_pos = {e["position_id"]: e["liefertermin"] for e in lb.positionen}
    geaendert = 0
    for p in b.positionen.all():
        if p.offen_menge <= 0:
            continue
        neu = je_pos.get(p.pk) or (lb.liefertermin.isoformat() if lb.liefertermin else None)
        neu = date.fromisoformat(neu) if neu else None
        if neu and p.liefertermin != neu:
            p.liefertermin = neu
            p.save(update_fields=["liefertermin"])
            geaendert += 1
    if lb.auftragsnummer_lieferant and not b.ihre_referenz:
        b.ihre_referenz = lb.auftragsnummer_lieferant[:100]
        b.save(update_fields=["ihre_referenz"])
    lb.status, lb.bearbeitet_von, lb.bearbeitet_am = Lieferantenbestaetigung.Status.UEBERNOMMEN, benutzer, timezone.now()
    lb.bearbeitung_text = (text or "").strip()[:300] or f"{geaendert} Positionstermin(e) übernommen"
    lb.save()
    protokollieren(PA.LB_UEBERNOMMEN, request=request, pb=lb.portal_benutzer, benutzer=benutzer,
                   objekt=f"Bestellung {b.nummer}", text=f"{lb.nummer}: {lb.bearbeitung_text}")
    return lb, geaendert


@transaction.atomic
def bestaetigung_verwerfen(lb, benutzer, text, request=None):
    if not (text or "").strip():
        raise PortalFehler("Bitte einen Vermerk angeben, warum die Rückmeldung nicht übernommen wird.")
    lb = Lieferantenbestaetigung.objects.select_for_update().get(pk=lb.pk)
    if lb.status != Lieferantenbestaetigung.Status.NEU:
        raise PortalFehler(f"{lb.nummer} ist bereits {lb.get_status_display().lower()}.")
    lb.status, lb.bearbeitet_von, lb.bearbeitet_am = Lieferantenbestaetigung.Status.VERWORFEN, benutzer, timezone.now()
    lb.bearbeitung_text = text.strip()[:300]
    lb.save()
    protokollieren(PA.LB_VERWORFEN, request=request, pb=lb.portal_benutzer, benutzer=benutzer,
                   objekt=f"Bestellung {lb.bestellung.nummer}", text=f"{lb.nummer}: {lb.bearbeitung_text}")
    return lb


# ------------------------------------------------------------------ Kennzahlen

def kennzahlen():
    from django.db.models import Count

    k = PortalBenutzer.objects.aggregate(
        gesamt=Count("pk", filter=Q(aktiv=True)),
        kunden=Count("pk", filter=Q(aktiv=True, rolle__in=PortalBenutzer.KUNDENROLLEN)),
        lieferanten=Count("pk", filter=Q(aktiv=True, rolle=PortalBenutzer.Rolle.LIEFERANT)),
        gesperrt=Count("pk", filter=Q(aktiv=True) & (Q(gesperrt=True) | Q(gesperrt_bis__gt=timezone.now()))),
        eingeladen=Count("pk", filter=Q(aktiv=True, passwort="")))
    k["bestaetigungen_neu"] = Lieferantenbestaetigung.objects.filter(status=Lieferantenbestaetigung.Status.NEU).count()
    seit = timezone.now() - timedelta(days=1)
    k["fehlversuche_24h"] = PortalProtokoll.objects.filter(aktion=PA.FEHLVERSUCH, zeitpunkt__gte=seit).count()
    return k


__all__ = ["sha256"]
