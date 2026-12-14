"""Zwei-Faktor-Anmeldung & Passwortrichtlinie (P5 E10) – Logik.

* Richtlinie: ``richtlinie()`` liefert eine zwischengespeicherte Momentaufnahme der Sicherheitsrichtlinie (pk=1,
  Startwerte aus den Einstellungen ``ERP_PASSWORT_*``, ``ERP_ANMELDUNG_SPERRE_*``, ``ERP_2FA_*``).
* TOTP (RFC 6238, pyotp): 6 Ziffern, 30 s, Toleranz ±1 Zeitschritt, jeder Code nur einmal (``letzter_zeitschritt``).
  Das Geheimnis wird mit Fernet verschlüsselt gespeichert; der Schlüssel entsteht per HKDF-SHA256 aus
  ``ERP_2FA_SCHLUESSEL`` (kommagetrennt = Rotation) bzw. aus ``SECRET_KEY``.
* Wiederherstellungscodes: 10 Stück im Format ``xxxx-xxxx``, gespeichert nur als gesalzener SHA-256, einmalig.
* Sperre: Fehlversuche (Passwort und zweiter Faktor) zählen je Benutzer; ab der Grenze ist das Konto für die
  Sperrdauer blockiert (``SperrBackend`` vor allen Backends, damit auch LDAP, Basic-Auth und Token-Abruf).
* Sicherheitsprotokoll: jeder Eintrag verkettet per SHA-256 mit dem Vorgänger (serialisiert über
  ``pg_advisory_xact_lock``); die Tabelle ist per Trigger unveränderlich. Geheimnisse, Codes und Passwörter
  erscheinen nie im Protokoll.
"""
import base64
import contextvars
import hashlib
import hmac
import ipaddress
import json
import secrets
import time
from dataclasses import dataclass, field
from datetime import timedelta

import pyotp
from cryptography.fernet import Fernet, InvalidToken, MultiFernet
from cryptography.hazmat.primitives.hashes import SHA256
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db import connection, transaction
from django.utils import timezone

from .models_sicherheit import (Benutzersicherheit, Sicherheitsprotokoll, Sicherheitsrichtlinie, Wiederherstellungscode,
                                ZweiFaktorGeraet)

KETTEN_SPERRE = 470830  # Schlüssel für pg_advisory_xact_lock (Hash-Kette des Sicherheitsprotokolls)
CACHE_RICHTLINIE = "core:sicherheitsrichtlinie:v1"
ANZAHL_CODES = 10
CODE_ZEICHEN = "abcdefghjkmnpqrstuvwxyz23456789"  # ohne verwechselbare Zeichen (i, l, o, 0, 1)
PRAEFIX = "zf1:"
E = Sicherheitsprotokoll.Ereignis

# Sitzungsschlüssel
SITZUNG_AUSSTEHEND = "erp_2fa_ausstehend"  # Passwort geprüft, zweiter Faktor fehlt noch (noch nicht angemeldet)
SITZUNG_OFFEN = "erp_sicherheit_offen"  # angemeldet, aber "passwort" (Wechsel) bzw. "2fa" (Einrichtung) offen
AUSSTEHEND_SEKUNDEN = 600  # so lange gilt ein geprüftes Passwort für den zweiten Schritt

_blockiert = contextvars.ContextVar("erp_anmeldung_blockiert", default=False)


# ------------------------------------------------------------------ Richtlinie

@dataclass(frozen=True)
class Richtlinie:
    passwort_min_laenge: int = 12
    passwort_zeichenklassen: int = 3
    passwort_historie: int = 5
    passwort_max_alter_tage: int = 0
    sperre_fehlversuche: int = 5
    sperre_minuten: int = 15
    zwei_faktor_superuser: bool = True
    zwei_faktor_frist_tage: int = 14
    gruppen_ids: frozenset = field(default_factory=frozenset)


def startwerte():
    """Startwerte der Richtlinie aus den Einstellungen (begrenzt auf die zulässigen Bereiche)."""
    def wert(name, standard, mini, maxi):
        try:
            return max(mini, min(maxi, int(getattr(settings, name, standard))))
        except (TypeError, ValueError):
            return standard

    return {
        "passwort_min_laenge": wert("ERP_PASSWORT_MIN_LAENGE", 12, 8, 128),
        "passwort_zeichenklassen": wert("ERP_PASSWORT_ZEICHENKLASSEN", 3, 1, 4),
        "passwort_historie": wert("ERP_PASSWORT_HISTORIE", 5, 0, 24),
        "passwort_max_alter_tage": wert("ERP_PASSWORT_MAX_ALTER_TAGE", 0, 0, 3650),
        "sperre_fehlversuche": wert("ERP_ANMELDUNG_SPERRE_VERSUCHE", 5, 3, 50),
        "sperre_minuten": wert("ERP_ANMELDUNG_SPERRE_MINUTEN", 15, 1, 1440),
        "zwei_faktor_superuser": bool(getattr(settings, "ERP_2FA_SUPERUSER", True)),
        "zwei_faktor_frist_tage": wert("ERP_2FA_FRIST_TAGE", 14, 0, 365),
    }


def richtlinie_objekt():
    """Datensatz der Richtlinie (legt ihn mit den Startwerten und den Pflichtgruppen aus ERP_2FA_GRUPPEN an)."""
    from django.contrib.auth.models import Group

    obj, neu = Sicherheitsrichtlinie.objects.get_or_create(pk=1, defaults=startwerte())
    if neu:
        namen = list(getattr(settings, "ERP_2FA_GRUPPEN", []) or [])
        if namen:
            obj.zwei_faktor_gruppen.set(Group.objects.filter(name__in=namen))
    return obj


def pflichtgruppen_ergaenzen():
    """Nach erp_grunddaten: Bei einer Neuinstallation existieren die Profile beim migrate noch nicht. Solange die
    Richtlinie nie bearbeitet wurde (geaendert_von leer) und keine Gruppe hat, die Gruppen aus ERP_2FA_GRUPPEN
    zuordnen. Bewusst geleerte Pflichtgruppen (über Oberfläche/API) bleiben unangetastet."""
    from django.contrib.auth.models import Group

    obj = richtlinie_objekt()
    namen = list(getattr(settings, "ERP_2FA_GRUPPEN", []) or [])
    if obj.geaendert_von_id is None and namen and not obj.zwei_faktor_gruppen.exists():
        obj.zwei_faktor_gruppen.set(Group.objects.filter(name__in=namen))
        richtlinie_cache_leeren()
    return obj


def richtlinie():
    r = cache.get(CACHE_RICHTLINIE)
    if r is None:
        obj = richtlinie_objekt()
        r = Richtlinie(**{k: getattr(obj, k) for k in startwerte()},
                       gruppen_ids=frozenset(obj.zwei_faktor_gruppen.values_list("pk", flat=True)))
        cache.set(CACHE_RICHTLINIE, r, 300)
    return r


def richtlinie_cache_leeren():
    cache.delete(CACHE_RICHTLINIE)
    transaction.on_commit(lambda: cache.delete(CACHE_RICHTLINIE))


# ------------------------------------------------------------------ Hilfen

def ip_aus(request):
    wert = (request.META.get("REMOTE_ADDR") if request is not None else None) or ""
    try:
        return str(ipaddress.ip_address(wert.strip()))
    except ValueError:
        return None


def anmeldeweg(user):
    backend = getattr(user, "backend", "") or ""
    return "LDAP" if "ldap" in backend.lower() else "lokal"


def zustand(user):
    """Benutzersicherheit (wird bei Bedarf angelegt)."""
    try:
        return user.erp_sicherheit
    except Benutzersicherheit.DoesNotExist:
        z, _ = Benutzersicherheit.objects.get_or_create(benutzer=user)
        user.erp_sicherheit = z
        return z


def lokales_passwort(user):
    """True, wenn das Passwort im ERP liegt (nicht bei LDAP-Benutzern oder Konten ohne Passwort)."""
    from .ldap_sync import ist_ldap_benutzer

    return user.has_usable_password() and not ist_ldap_benutzer(user)


def benutzer_zu_name(benutzername):
    if not benutzername:
        return None
    User = get_user_model()
    try:
        return User._default_manager.get_by_natural_key(benutzername)
    except User.DoesNotExist:
        return None


# ------------------------------------------------------------------ Sicherheitsprotokoll mit Hash-Kette

def _hash(e):
    daten = {"zeitpunkt": e.zeitpunkt.isoformat(), "ereignis": e.ereignis, "benutzer": e.benutzername,
             "von": e.ausgefuehrt_von_name, "weg": e.anmeldeweg, "ip": e.ip or "", "browser": e.user_agent,
             "text": e.text, "vorgaenger": e.vorgaenger_hash}
    return hashlib.sha256(json.dumps(daten, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def protokollieren(ereignis, *, benutzer=None, benutzername="", durch=None, request=None, weg="", text=""):
    """Hängt einen Eintrag an das Sicherheitsprotokoll an (nie Passwörter, Codes oder Geheimnisse übergeben)."""
    benutzer = benutzer if getattr(benutzer, "pk", None) else None
    durch = durch if getattr(durch, "pk", None) and getattr(durch, "is_authenticated", False) else None
    with transaction.atomic():
        if connection.vendor == "postgresql":
            with connection.cursor() as cur:
                cur.execute("SELECT pg_advisory_xact_lock(%s)", [KETTEN_SPERRE])
        vorgaenger = Sicherheitsprotokoll.objects.order_by("-pk").values_list("hash", flat=True).first() or ""
        e = Sicherheitsprotokoll(
            zeitpunkt=timezone.now().replace(microsecond=0), ereignis=ereignis, benutzer=benutzer,
            benutzername=(benutzer.get_username() if benutzer else benutzername or "")[:150],
            ausgefuehrt_von=durch, ausgefuehrt_von_name=durch.get_username()[:150] if durch else "",
            anmeldeweg=weg[:20], ip=ip_aus(request),
            user_agent=((request.META.get("HTTP_USER_AGENT") or "") if request is not None else "")[:200],
            text=(text or "")[:500], vorgaenger_hash=vorgaenger)
        e.hash = _hash(e)
        e.save()
    return e


def kette_pruefen():
    """Prüft die Hash-Kette des Sicherheitsprotokolls → (Anzahl, [Fehler])."""
    fehler, vorher, anzahl = [], None, 0
    for e in Sicherheitsprotokoll.objects.order_by("pk").iterator():
        anzahl += 1
        if vorher is None:
            if e.vorgaenger_hash:
                fehler.append(f"Sicherheitsprotokoll #{e.pk}: Anfang der Kette fehlt.")
        elif e.vorgaenger_hash != vorher:
            fehler.append(f"Sicherheitsprotokoll #{e.pk}: Verkettung unterbrochen.")
        if _hash(e) != e.hash:
            fehler.append(f"Sicherheitsprotokoll #{e.pk}: Prüfsumme abweichend.")
        vorher = e.hash
    return anzahl, fehler


# ------------------------------------------------------------------ Sperre nach Fehlversuchen

def ist_gesperrt(user):
    try:
        z = user.erp_sicherheit
    except Benutzersicherheit.DoesNotExist:
        return False
    return z.gesperrt


def blockiert_merken():
    _blockiert.set(True)


def blockiert_abholen():
    """True, wenn die letzte fehlgeschlagene Anmeldung durch die Sperre abgelehnt wurde (setzt den Merker zurück)."""
    war = _blockiert.get()
    _blockiert.set(False)
    return war


def fehlversuch(user, *, request=None, ereignis=E.FEHLVERSUCH, text=""):
    """Zählt einen Fehlversuch; erreicht der Zähler die Grenze, wird das Konto für die Sperrdauer gesperrt."""
    r = richtlinie()
    with transaction.atomic():
        zustand(user)
        z = Benutzersicherheit.objects.select_for_update().get(benutzer=user)
        jetzt = timezone.now()
        if z.gesperrt_bis and z.gesperrt_bis <= jetzt:  # abgelaufene Sperre: Zählung beginnt neu
            z.fehlversuche, z.gesperrt_bis = 0, None
        z.fehlversuche += 1
        z.letzter_fehlversuch = jetzt
        gesperrt = z.fehlversuche >= r.sperre_fehlversuche and not z.gesperrt
        if gesperrt:
            z.gesperrt_bis = jetzt + timedelta(minutes=r.sperre_minuten)
        z.save(update_fields=["fehlversuche", "letzter_fehlversuch", "gesperrt_bis"])
        user.erp_sicherheit = z
    protokollieren(ereignis, benutzer=user, request=request, text=text)
    if gesperrt:
        protokollieren(E.SPERRE, benutzer=user, request=request,
                       text=f"{z.fehlversuche} Fehlversuche – gesperrt für {r.sperre_minuten} Minuten")
    return gesperrt


def erfolg(user, request=None):
    """Erfolgreiche Anmeldung: Zähler zurücksetzen, IP merken."""
    z = zustand(user)
    felder = {"fehlversuche": 0, "gesperrt_bis": None, "letzte_anmeldung_ip": ip_aus(request)}
    if any(getattr(z, k) != v for k, v in felder.items()):
        for k, v in felder.items():
            setattr(z, k, v)
        z.save(update_fields=list(felder))


def entsperren(user, *, durch=None, request=None):
    z = zustand(user)
    z.fehlversuche, z.gesperrt_bis = 0, None
    z.save(update_fields=["fehlversuche", "gesperrt_bis"])
    protokollieren(E.ENTSPERRT, benutzer=user, durch=durch, request=request)


# ------------------------------------------------------------------ Verschlüsselung der TOTP-Geheimnisse

def _fernet():
    quellen = [s.strip() for s in (getattr(settings, "ERP_2FA_SCHLUESSEL", "") or "").split(",") if s.strip()]
    quellen = quellen or [settings.SECRET_KEY]
    schluessel = []
    for quelle in quellen:
        roh = HKDF(algorithm=SHA256(), length=32, salt=b"pyron-erp", info=b"core/2fa/totp").derive(quelle.encode())
        schluessel.append(Fernet(base64.urlsafe_b64encode(roh)))
    return MultiFernet(schluessel)


def geheimnis_verschluesseln(klartext):
    return PRAEFIX + _fernet().encrypt(klartext.encode()).decode()


def geheimnisse_neu_verschluesseln():
    """Schlüsselwechsel: alle TOTP-Geheimnisse mit dem ersten Schlüssel aus ERP_2FA_SCHLUESSEL neu verschlüsseln.

    → (neu verschlüsselt, nicht lesbar). Nicht lesbare Geräte bleiben unverändert (Verwaltung: 2FA zurücksetzen)."""
    f, ok, kaputt = _fernet(), 0, 0
    for g in ZweiFaktorGeraet.objects.only("pk", "geheimnis").iterator():
        try:
            neu = PRAEFIX + f.rotate(g.geheimnis[len(PRAEFIX):].encode()).decode()
        except (InvalidToken, ValueError):
            kaputt += 1
            continue
        ZweiFaktorGeraet.objects.filter(pk=g.pk).update(geheimnis=neu)
        ok += 1
    return ok, kaputt


def geheimnis_entschluesseln(wert):
    """→ Klartext oder "" (falscher Schlüssel: Gerät unbrauchbar, Verwaltung muss 2FA zurücksetzen)."""
    if not wert or not wert.startswith(PRAEFIX):
        return ""
    try:
        return _fernet().decrypt(wert[len(PRAEFIX):].encode()).decode()
    except InvalidToken:
        return ""


# ------------------------------------------------------------------ TOTP-Geräte

def hat_zwei_faktor(user):
    return ZweiFaktorGeraet.objects.filter(benutzer=user, bestaetigt_am__isnull=False).exists()


def geraet_anlegen(user, name="Authenticator-App"):
    """Legt ein unbestätigtes Gerät an (ältere unbestätigte werden verworfen) → (Gerät, Geheimnis im Klartext)."""
    ZweiFaktorGeraet.objects.filter(benutzer=user, bestaetigt_am__isnull=True).delete()
    klartext = pyotp.random_base32(32)
    g = ZweiFaktorGeraet.objects.create(benutzer=user, name=(name or "Authenticator-App")[:80],
                                        geheimnis=geheimnis_verschluesseln(klartext))
    return g, klartext


def otpauth_uri(user, klartext):
    aussteller = getattr(settings, "ERP_2FA_AUSSTELLER", "PYRON ERP") or "PYRON ERP"
    return pyotp.TOTP(klartext).provisioning_uri(name=user.get_username(), issuer_name=aussteller)


def qr_svg(uri):
    """QR-Code als Inline-SVG (segno, ohne externe Dienste)."""
    import segno

    return segno.make(uri, error="m").svg_inline(scale=5, border=2, dark="#000", light="#fff")


def setup_key_formatiert(klartext):
    return " ".join(klartext[i:i + 4] for i in range(0, len(klartext), 4))


def _normalisieren(code):
    return "".join(ch for ch in str(code or "") if ch.isalnum()).lower()


def _totp_treffer(geraet, code):
    """Zeitschritt des passenden Codes (±1 Schritt) oder None; bereits benutzte Zeitschritte zählen nicht."""
    code = _normalisieren(code)
    if len(code) != 6 or not code.isdigit():
        return None
    klartext = geheimnis_entschluesseln(geraet.geheimnis)
    if not klartext:
        return None
    totp = pyotp.TOTP(klartext)
    jetzt = int(time.time()) // totp.interval
    for schritt in (jetzt - 1, jetzt, jetzt + 1):
        if schritt > geraet.letzter_zeitschritt and hmac.compare_digest(totp.generate_otp(schritt), code):
            return schritt
    return None


def geraet_bestaetigen(geraet, code, *, request=None):
    schritt = _totp_treffer(geraet, code)
    if schritt is None:
        return False
    jetzt = timezone.now()
    geraet.bestaetigt_am = geraet.zuletzt_benutzt_am = jetzt
    geraet.letzter_zeitschritt = schritt
    geraet.save(update_fields=["bestaetigt_am", "zuletzt_benutzt_am", "letzter_zeitschritt"])
    protokollieren(E.ZF_EINGERICHTET, benutzer=geraet.benutzer, durch=geraet.benutzer, request=request,
                   text=f"Gerät „{geraet.name}“")
    return True


def geraet_entfernen(geraet, *, durch=None, request=None):
    name, user = geraet.name, geraet.benutzer
    geraet.delete()
    if not hat_zwei_faktor(user):  # ohne Gerät sind die Wiederherstellungscodes wertlos
        Wiederherstellungscode.objects.filter(benutzer=user).delete()
    protokollieren(E.ZF_ENTFERNT, benutzer=user, durch=durch, request=request, text=f"Gerät „{name}“")


def totp_pruefen(user, code):
    """Prüft einen TOTP-Code gegen alle eingerichteten Geräte (mit Schutz gegen Wiederverwendung)."""
    for g in ZweiFaktorGeraet.objects.filter(benutzer=user, bestaetigt_am__isnull=False):
        schritt = _totp_treffer(g, code)
        if schritt is not None:
            # bedingtes Update: zwei parallele Anmeldungen mit demselben Code – nur eine gewinnt
            treffer = ZweiFaktorGeraet.objects.filter(pk=g.pk, letzter_zeitschritt__lt=schritt).update(
                letzter_zeitschritt=schritt, zuletzt_benutzt_am=timezone.now())
            if treffer:
                return g
    return None


# ------------------------------------------------------------------ Wiederherstellungscodes

def _code_hash(salz, code):
    return hashlib.sha256((salz + _normalisieren(code)).encode()).hexdigest()


def codes_erzeugen(user, *, request=None, protokoll=True):
    """Erzeugt 10 neue Codes (alte werden ungültig) → Liste im Klartext (nur einmal anzeigen)."""
    codes = ["".join(secrets.choice(CODE_ZEICHEN) for _ in range(8)) for _ in range(ANZAHL_CODES)]
    with transaction.atomic():
        Wiederherstellungscode.objects.filter(benutzer=user).delete()
        objs = []
        for c in codes:
            salz = secrets.token_hex(16)
            objs.append(Wiederherstellungscode(benutzer=user, salz=salz, code_hash=_code_hash(salz, c)))
        Wiederherstellungscode.objects.bulk_create(objs)
    if protokoll:
        protokollieren(E.CODES_NEU, benutzer=user, durch=user, request=request)
    return [f"{c[:4]}-{c[4:]}" for c in codes]


def codes_offen(user):
    return Wiederherstellungscode.objects.filter(benutzer=user, benutzt_am__isnull=True).count()


def code_einloesen(user, code, *, request=None):
    norm = _normalisieren(code)
    if len(norm) != 8:
        return False
    for w in Wiederherstellungscode.objects.filter(benutzer=user, benutzt_am__isnull=True):
        if hmac.compare_digest(_code_hash(w.salz, norm), w.code_hash):
            if Wiederherstellungscode.objects.filter(pk=w.pk, benutzt_am__isnull=True).update(
                    benutzt_am=timezone.now()):
                protokollieren(E.CODE_BENUTZT, benutzer=user, request=request,
                               text=f"noch {codes_offen(user)} Codes übrig")
                return True
    return False


def zweiter_faktor_pruefen(user, eingabe, *, request=None):
    """TOTP-Code (6 Ziffern) oder Wiederherstellungscode → "totp", "code" oder None."""
    if totp_pruefen(user, eingabe):
        return "totp"
    if code_einloesen(user, eingabe, request=request):
        return "code"
    return None


# ------------------------------------------------------------------ Pflicht & Übergangsfrist

def zwei_faktor_pflicht(user, r=None):
    r = r or richtlinie()
    if user.is_superuser and r.zwei_faktor_superuser:
        return True
    return bool(r.gruppen_ids) and user.groups.filter(pk__in=r.gruppen_ids).exists()


@dataclass
class FristStatus:
    pflicht: bool
    eingerichtet: bool
    frist_ende: object = None  # datetime oder None

    @property
    def abgelaufen(self):
        return self.pflicht and not self.eingerichtet and self.frist_ende is not None \
            and self.frist_ende <= timezone.now()

    @property
    def resttage(self):
        if self.frist_ende is None:
            return None
        return max(0, (self.frist_ende - timezone.now()).days)


def frist_status(user, *, starten=False):
    """Pflicht/Einrichtung/Fristende; ``starten=True`` (bei der Anmeldung) beginnt die Übergangsfrist."""
    r = richtlinie()
    pflicht = zwei_faktor_pflicht(user, r)
    eingerichtet = hat_zwei_faktor(user)
    if not pflicht or eingerichtet:
        return FristStatus(pflicht, eingerichtet)
    z = zustand(user)
    if z.zwei_faktor_pflicht_seit is None and starten:
        z.zwei_faktor_pflicht_seit = timezone.now()
        z.save(update_fields=["zwei_faktor_pflicht_seit"])
    if z.zwei_faktor_pflicht_seit is None:
        return FristStatus(pflicht, eingerichtet)
    return FristStatus(pflicht, eingerichtet, z.zwei_faktor_pflicht_seit + timedelta(days=r.zwei_faktor_frist_tage))


def zwei_faktor_zuruecksetzen(user, *, durch, request=None, grund=""):
    """Verwaltung: alle Geräte und Codes des Benutzers löschen (z. B. Handy verloren). Nur mit Verwaltungsrecht."""
    with transaction.atomic():
        anzahl = ZweiFaktorGeraet.objects.filter(benutzer=user).count()
        ZweiFaktorGeraet.objects.filter(benutzer=user).delete()
        Wiederherstellungscode.objects.filter(benutzer=user).delete()
        protokollieren(E.ZF_RESET, benutzer=user, durch=durch, request=request,
                       text=f"{anzahl} Gerät(e) entfernt" + (f" – {grund}" if grund else ""))


# ------------------------------------------------------------------ Passwortalter & erzwungener Wechsel

def passwort_abgelaufen(user, r=None):
    r = r or richtlinie()
    if not r.passwort_max_alter_tage or not lokales_passwort(user):
        return False
    z = zustand(user)
    if z.passwort_geaendert_am is None:  # Altbestand: Alter zählt ab der ersten Anmeldung nach dem Update
        z.passwort_geaendert_am = timezone.now()
        z.save(update_fields=["passwort_geaendert_am"])
        return False
    return z.passwort_geaendert_am + timedelta(days=r.passwort_max_alter_tage) <= timezone.now()


def passwortwechsel_noetig(user):
    """→ "erzwungen", "abgelaufen" oder "" (nur für lokale Passwörter; LDAP verwaltet seine Passwörter selbst)."""
    if not lokales_passwort(user):
        return ""
    if zustand(user).muss_passwort_aendern:
        return "erzwungen"
    return "abgelaufen" if passwort_abgelaufen(user) else ""


def passwortwechsel_erzwingen(user, *, durch, request=None):
    z = zustand(user)
    z.muss_passwort_aendern = True
    z.save(update_fields=["muss_passwort_aendern"])
    protokollieren(E.PW_ERZWUNGEN, benutzer=user, durch=durch, request=request)


def passwort_geaendert(user, *, durch=None, request=None):
    """Nach einer Passwortänderung: Zwang aufheben und protokollieren (Historie schreibt der Validator)."""
    selbst = durch is None or durch.pk == user.pk
    z = zustand(user)
    if selbst and z.muss_passwort_aendern:  # von der Verwaltung gesetzte Passwörter heben einen Zwang nicht auf
        z.muss_passwort_aendern = False
        z.save(update_fields=["muss_passwort_aendern"])
    protokollieren(E.PW_GEAENDERT if selbst else E.PW_GESETZT, benutzer=user, durch=durch or user, request=request)
