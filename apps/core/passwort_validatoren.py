"""Passwortrichtlinie (P5 E10) als Django-Password-Validatoren (``AUTH_PASSWORD_VALIDATORS``).

Die Grenzwerte kommen zur Laufzeit aus der Sicherheitsrichtlinie (Verwaltung → Sicherheit). Die Validatoren
greifen überall, wo Django ``validate_password`` aufruft: Benutzerverwaltung, eigener Passwortwechsel,
``erp_erstbenutzer``, Portal-Passwörter. ``HistorieValidator.password_changed`` schreibt die Passwort-Historie
und das Änderungsdatum (Grundlage für den Ablauf).
"""
from django.contrib.auth.hashers import check_password
from django.core.exceptions import ValidationError
from django.utils import timezone


def _richtlinie():
    from .sicherheit import richtlinie

    return richtlinie()


def _ist_benutzer(user):
    from django.contrib.auth import get_user_model

    return isinstance(user, get_user_model()) and user.pk is not None


class MindestlaengeValidator:
    def validate(self, password, user=None):
        n = _richtlinie().passwort_min_laenge
        if len(password) < n:
            raise ValidationError(f"Das Passwort ist zu kurz: mindestens {n} Zeichen.", code="password_too_short",
                                  params={"min_length": n})

    def get_help_text(self):
        return f"Mindestens {_richtlinie().passwort_min_laenge} Zeichen."


def zeichenklassen(password):
    return sum([any(c.islower() for c in password), any(c.isupper() for c in password),
                any(c.isdigit() for c in password), any(not c.isalnum() for c in password)])


class ZeichenklassenValidator:
    def validate(self, password, user=None):
        n = _richtlinie().passwort_zeichenklassen
        if zeichenklassen(password) < n:
            raise ValidationError(
                f"Das Passwort muss Zeichen aus mindestens {n} der vier Klassen enthalten: Kleinbuchstaben, "
                "Großbuchstaben, Ziffern, Sonderzeichen.", code="password_zeichenklassen")

    def get_help_text(self):
        n = _richtlinie().passwort_zeichenklassen
        return f"Zeichen aus mindestens {n} Klassen (Klein-, Großbuchstaben, Ziffern, Sonderzeichen)."


class HistorieValidator:
    """Keine Wiederverwendung des aktuellen und der letzten N Passwörter (nur für Benutzer des ERP)."""

    def validate(self, password, user=None):
        n = _richtlinie().passwort_historie
        if not n or not _ist_benutzer(user):
            return
        hashes = list(user.erp_passwort_historie.values_list("passwort_hash", flat=True)[:n])
        if user.password and user.has_usable_password():
            hashes.insert(0, user.password)
        if any(check_password(password, h) for h in hashes):
            raise ValidationError(f"Dieses Passwort wurde bereits verwendet (gesperrt sind die letzten {n}).",
                                  code="password_historie")

    def password_changed(self, password, user=None):
        if not _ist_benutzer(user) or not user.has_usable_password():
            return
        from .models_sicherheit import Benutzersicherheit, PasswortHistorie

        Benutzersicherheit.objects.update_or_create(benutzer=user,
                                                    defaults={"passwort_geaendert_am": timezone.now()})
        user._state.fields_cache.pop("erp_sicherheit", None)  # zwischengespeicherten Zustand verwerfen
        n = _richtlinie().passwort_historie
        if not n:
            return
        PasswortHistorie.objects.create(benutzer=user, passwort_hash=user.password)
        alte = list(user.erp_passwort_historie.values_list("pk", flat=True)[n:])
        if alte:
            PasswortHistorie.objects.filter(pk__in=alte).delete()

    def get_help_text(self):
        n = _richtlinie().passwort_historie
        return f"Nicht eines der letzten {n} Passwörter." if n else ""
