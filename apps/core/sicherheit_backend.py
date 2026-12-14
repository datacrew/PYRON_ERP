"""Sperr-Backend (P5 E10): steht in ``AUTHENTICATION_BACKENDS`` vor allen anderen.

Ist das Konto nach zu vielen Fehlversuchen gesperrt, wird die Anmeldung mit ``PermissionDenied`` beendet – Django
prüft dann kein weiteres Backend (also auch kein LDAP) und sendet ``user_login_failed``. Das gilt für die
Browser-Anmeldung, API-Basic-Auth und den Token-Abruf gleichermaßen. Das Backend liefert nie selbst einen Benutzer
und hat bewusst kein ``get_user`` (Sitzungen gehören immer dem tatsächlichen Backend).
"""
from django.core.exceptions import PermissionDenied


class SperrBackend:
    def authenticate(self, request, username=None, **kwargs):
        if not username:
            return None
        from . import sicherheit

        user = sicherheit.benutzer_zu_name(username)
        if user is not None and sicherheit.ist_gesperrt(user):
            sicherheit.blockiert_merken()
            raise PermissionDenied("Konto vorübergehend gesperrt.")
        return None
