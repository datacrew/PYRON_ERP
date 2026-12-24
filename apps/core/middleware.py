"""Merkt sich den angemeldeten Benutzer des laufenden Requests (für das Audit-Log)."""
from contextvars import ContextVar

_aktueller_benutzer = ContextVar("erp_aktueller_benutzer", default=None)


def aktueller_benutzer():
    return _aktueller_benutzer.get()


def benutzer_setzen(user):
    return _aktueller_benutzer.set(user)


class AktuellerBenutzerMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        token = _aktueller_benutzer.set(getattr(request, "user", None))
        try:
            return self.get_response(request)
        finally:
            _aktueller_benutzer.reset(token)


class SicherheitMiddleware:
    """P5 E10: Hält angemeldete Sitzungen mit offenem Pflichtschritt auf der passenden Seite fest.

    Gesetzt wird der Sitzungsmerker nur von der Anmeldung (``apps.core.views_sicherheit``): "passwort" bei
    erzwungenem/abgelaufenem Passwort, "2fa" nach Ablauf der Übergangsfrist ohne eingerichtetes Gerät. Alle anderen
    Seiten leiten dorthin um, die API antwortet mit 403. Abmelden, statische Dateien und Hilfe bleiben erreichbar.
    """

    FREI = ("/abmelden/", "/anmelden/", "/static/", "/media/", "/hilfe/", "/favicon", "/portal/", "/gesundheit/",
            "/oberflaeche/")

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        offen = request.session.get("erp_sicherheit_offen") if hasattr(request, "session") else None
        if offen and getattr(request, "user", None) is not None and request.user.is_authenticated:
            from django.http import JsonResponse
            from django.shortcuts import redirect
            from django.urls import reverse

            ziel = reverse("core:passwort_aendern" if offen == "passwort" else "core:konto_sicherheit")
            pfad = request.path
            if not (pfad.startswith(ziel) or pfad.startswith(self.FREI)):
                if pfad.startswith("/api/"):
                    return JsonResponse({"detail": "Sicherheitsschritt offen: bitte zuerst im Browser "
                                                   "das Passwort ändern bzw. die Zwei-Faktor-Anmeldung einrichten."},
                                        status=403)
                return redirect(ziel)
        return self.get_response(request)
