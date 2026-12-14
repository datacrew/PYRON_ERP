"""Basic-Auth mit den Regeln der Zwei-Faktor-Anmeldung (P5 E10).

Eigenes Modul ohne Import von DRF-Views, weil ``DEFAULT_AUTHENTICATION_CLASSES`` beim Laden von ``APIView``
importiert wird. Regeln siehe ``apps/core/api_sicherheit.py``.
"""
from rest_framework import exceptions
from rest_framework.authentication import BasicAuthentication

from . import sicherheit


def _passwort_allein_unzulaessig(user):
    """Grund, warum Benutzername+Passwort allein nicht genügen, sonst ""."""
    if sicherheit.hat_zwei_faktor(user):
        return "Zwei-Faktor-Anmeldung aktiv"
    if sicherheit.frist_status(user).abgelaufen:
        return "Übergangsfrist für die Zwei-Faktor-Anmeldung abgelaufen"
    return ""


class ErpBasicAuthentication(BasicAuthentication):
    def authenticate_credentials(self, userid, password, request=None):
        user, auth = super().authenticate_credentials(userid, password, request)
        grund = _passwort_allein_unzulaessig(user)
        if grund:
            sicherheit.protokollieren(sicherheit.E.API_ABGELEHNT, benutzer=user, request=request, weg="Basic-Auth",
                                      text=grund)
            raise exceptions.AuthenticationFailed(f"{grund}: Basic-Auth ist nicht zulässig, bitte API-Token "
                                                  "verwenden (Abruf über /api/v1/token/ mit Code).")
        return user, auth


try:  # OpenAPI: weiterhin als „basicAuth“ dokumentieren
    from drf_spectacular.authentication import BasicScheme

    class ErpBasicScheme(BasicScheme):
        target_class = "apps.core.api_auth.ErpBasicAuthentication"
except ImportError:  # pragma: no cover
    pass
