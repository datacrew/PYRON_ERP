"""Granulare Rechteprüfung pro Modul und Aktion.

Regeln:
* Inaktive Module sind für niemanden erreichbar (auch nicht für Superuser).
* Superuser haben in aktiven Modulen alle Rechte.
* Alle anderen erhalten die Vereinigung aus ihren direkten Benutzerrechten und den Rechten
  aller Gruppen (Berechtigungsprofile), denen sie angehören. Rechte sind Django-Permissions
  (siehe ``apps.core.rechte``); es gibt kein „Verbieten“ – ein Modul ist ausgeschlossen,
  wenn weder der Benutzer noch eine seiner Gruppen ein Recht darauf hat.
"""
from functools import wraps

from django.contrib.auth.mixins import AccessMixin
from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied
from rest_framework.permissions import BasePermission

from .models import AKTION_CODES


def rechte_fuer(user):
    """Liefert {modul_code: {aktionen}}.

    Zweistufig zwischengespeichert: pro Request am User-Objekt und über Requests hinweg im Django-Cache
    (``apps.core.cache``). Jede Änderung an Gruppen, Benutzerrechten, Profilrechten oder Modulen erhöht per
    Signal den Versionszähler – die neuen Rechte gelten damit ab dem nächsten Request.
    """
    if getattr(user, "_erp_rechte", None) is not None:
        return user._erp_rechte
    if not (user.is_authenticated and user.is_active):
        user._erp_rechte = {}
        return user._erp_rechte
    from .cache import rechte_laden, rechte_speichern

    rechte = rechte_laden(user)
    if rechte is None:
        aktiv = set(aktive_module_codes())
        if user.is_superuser:
            rechte = {code: set(AKTION_CODES) for code in aktiv}
        else:
            from .rechte import effektive_modulrechte

            rechte = {code: akt for code, akt in effektive_modulrechte(user).items() if code in aktiv}
        rechte_speichern(user, rechte)
    user._erp_rechte = rechte
    return rechte


def aktive_module():
    """Aktive Module (sortiert wie im Menü) – Stammdaten-Lookup aus dem Cache."""
    from .cache import stamm
    from .models import Modul

    return stamm("module", lambda: list(Modul.objects.filter(aktiv=True)))


def aktive_module_codes():
    return [m.code for m in aktive_module()]


def rechte_cache_leeren(user=None):
    """Rechte neu laden: Request-Zwischenspeicher am Benutzer und gemeinsamen Rechte-/Modul-Cache verwerfen.

    Signale decken normale Änderungen ab; dieser Aufruf ist für Massen-Updates (``QuerySet.update``) gedacht,
    die keine Signale auslösen.
    """
    from .cache import rechte_invalidieren, stamm_invalidieren

    if user is not None and hasattr(user, "_erp_rechte"):
        del user._erp_rechte
    stamm_invalidieren("module")
    rechte_invalidieren()


def hat_recht(user, modul, aktion="lesen"):
    if user is None or not user.is_authenticated or not user.is_active:
        return False
    if aktion not in AKTION_CODES:
        raise ValueError(f"Unbekannte Aktion: {aktion}")
    return aktion in rechte_fuer(user).get(modul, set())


def recht_erforderlich(modul, aktion="lesen"):
    """Decorator für funktionsbasierte Views."""

    def deco(view):
        @wraps(view)
        def wrapper(request, *args, **kwargs):
            if not request.user.is_authenticated:
                return redirect_to_login(request.get_full_path())
            if not hat_recht(request.user, modul, aktion):
                raise PermissionDenied(f"Kein Recht „{aktion}“ im Modul „{modul}“.")
            return view(request, *args, **kwargs)

        return wrapper

    return deco


class ModulRechtMixin(AccessMixin):
    """Mixin für klassenbasierte Views: `modul_code` und `recht_aktion` setzen."""

    modul_code = None
    recht_aktion = "lesen"

    def get_recht_aktion(self):
        return self.recht_aktion

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()
        if not hat_recht(request.user, self.modul_code, self.get_recht_aktion()):
            raise PermissionDenied(f"Kein Recht „{self.get_recht_aktion()}“ im Modul „{self.modul_code}“.")
        return super().dispatch(request, *args, **kwargs)


class ModulRecht(BasePermission):
    """DRF-Permission. ViewSets setzen `modul_code`; Sonderaktionen über `recht_aktionen`."""

    METHODEN = {
        "GET": "lesen", "HEAD": "lesen", "OPTIONS": "lesen",
        "POST": "anlegen", "PUT": "aendern", "PATCH": "aendern", "DELETE": "loeschen",
    }

    def has_permission(self, request, view):
        modul = getattr(view, "modul_code", None)
        if not modul:
            return False
        aktion = getattr(view, "recht_aktionen", {}).get(getattr(view, "action", None))
        aktion = aktion or self.METHODEN.get(request.method, "lesen")
        return hat_recht(request.user, modul, aktion)
