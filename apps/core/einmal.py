"""Schutz vor Mehrfachabsendung (UI-Modernisierung, Punkt 6) – zentral für alle Formulare und fetch-Requests.

Zusammenspiel
=============
* **Browser** (``static/js/erp-formulare.js``): sperrt beim Absenden die Schaltflächen, zeigt nach kurzer Zeit
  einen Warte-Hinweis und hängt an jedes POST-Formular ein zufälliges Einmal-Token (Feld ``_erp_einmal``).
  ``ERP.senden()`` macht dasselbe für fetch (Kopfzeile ``X-ERP-Einmal``).
* **Server** (diese Middleware): belegt das Token vor der Verarbeitung in der Tabelle ``EinmalToken``.
  Kommt derselbe Token ein zweites Mal (Doppelklick, Enter + Klick, erneutes Absenden nach „Zurück"), wird die
  Aktion **nicht** noch einmal ausgeführt:
    - Läuft der erste Request noch, wartet der zweite bis ``ERP_EINMAL_WARTEN`` Sekunden auf dessen Ergebnis.
    - Endete der erste mit einer Umleitung (üblicher Erfolgsfall, Post/Redirect/Get), erhält der zweite dieselbe
      Umleitung plus Hinweis „bereits ausgeführt" – das Token bleibt ``ERP_EINMAL_GUELTIG`` Sekunden gesperrt.
    - Endete der erste mit einer anderen Antwort (z. B. Formular mit Validierungsfehlern, Download), wird diese
      Antwort ``ERP_EINMAL_KURZ`` Sekunden lang identisch wiederholt; danach ist das Token frei. So bleibt erneutes
      Absenden nach einem Validierungsfehler möglich (die neu geladene Seite hat ohnehin ein neues Token).
    - Serverfehler (5xx) geben das Token sofort frei.

Nicht betroffen (bewusst): Requests ohne Token – REST-API, EDI, Shop-/MCP-Schnittstellen, Tests mit dem
Django-Testclient, Terminal-/Stempelseiten (Formular mit ``data-erp-wiederholbar``) und alle Pfade aus
``ERP_EINMAL_AUSNAHMEN``. Ein fehlendes Token führt nie zu einer Ablehnung.

Die Antwort auf jeden Request mit Token setzt das Cookie ``erp_einmal_fertig`` (nur das zufällige Token, kein
Inhalt). Daran erkennt der Browser, dass z. B. ein Datei-Download fertig ist, und hebt Sperre und Warte-Hinweis auf.
"""
import logging
import random
import re
import time
from datetime import timedelta

from django.conf import settings
from django.contrib import messages
from django.db import IntegrityError, transaction
from django.http import HttpResponse, HttpResponseRedirect
from django.template.loader import render_to_string
from django.utils import timezone

logger = logging.getLogger("apps.core.einmal")

FELD = "_erp_einmal"
KOPFZEILE = "HTTP_X_ERP_EINMAL"
COOKIE = "erp_einmal_fertig"
_FORMAT = re.compile(r"^[A-Za-z0-9_-]{16,64}$")
METHODEN = {"POST", "PUT", "PATCH", "DELETE"}


def _einstellung(name, standard):
    return getattr(settings, name, standard)


def token_aus_request(request):
    """Token aus Kopfzeile oder Formularfeld – nur wohlgeformte Werte, sonst None."""
    wert = request.META.get(KOPFZEILE)
    if not wert and request.content_type in ("application/x-www-form-urlencoded", "multipart/form-data"):
        wert = request.POST.get(FELD)
    wert = (wert or "").strip()
    return wert if _FORMAT.match(wert) else None


def _ausgenommen(pfad):
    return any(pfad.startswith(p) for p in _einstellung("ERP_EINMAL_AUSNAHMEN", ()))


def _aufraeumen():
    from .models import EinmalToken

    try:
        EinmalToken.objects.filter(gueltig_bis__lt=timezone.now()).delete()
    except Exception:  # Aufräumen darf nie einen Request scheitern lassen
        logger.exception("Einmal-Tokens konnten nicht aufgeräumt werden")


class EinmalTokenMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        antwort = self.get_response(request)
        token = getattr(request, "_erp_einmal", None)
        if token is not None:
            if getattr(request, "_erp_einmal_belegt", False):
                self._abschliessen(request, token, antwort)
            antwort.set_cookie(COOKIE, token, max_age=120, samesite="Lax", httponly=False,
                               secure=bool(getattr(settings, "SESSION_COOKIE_SECURE", False)))
        return antwort

    # ---------------------------------------------------------------- vor der View (nach CSRF-Prüfung)
    def process_view(self, request, view_func, view_args, view_kwargs):
        if request.method not in METHODEN or not _einstellung("ERP_EINMAL_AKTIV", True):
            return None
        user = getattr(request, "user", None)
        if user is None or not user.is_authenticated or _ausgenommen(request.path):
            return None
        token = token_aus_request(request)
        if token is None:
            return None
        request._erp_einmal = token

        from .models import EinmalToken

        jetzt = timezone.now()
        try:
            with transaction.atomic():
                EinmalToken.objects.create(
                    token=token, benutzer=user, pfad=request.path[:300],
                    gueltig_bis=jetzt + timedelta(seconds=_einstellung("ERP_EINMAL_GUELTIG", 3600)))
        except IntegrityError:
            return self._wiederholung(request, token, user)
        request._erp_einmal_belegt = True
        if random.random() < 0.02:
            _aufraeumen()
        return None

    # ---------------------------------------------------------------- nach der View
    def _abschliessen(self, request, token, antwort):
        from .models import EinmalToken

        status = antwort.status_code
        qs = EinmalToken.objects.filter(token=token)
        try:
            if status >= 500:
                qs.delete()
            elif 300 <= status < 400 and antwort.get("Location"):
                qs.update(status=EinmalToken.Status.FERTIG, http_status=status, umleitung=antwort["Location"][:2000])
            else:
                # Nur HTML/JSON-Seiten zwischenspeichern (z. B. Formular mit Fehlern); Downloads (PDF, CSV …)
                # werden bewusst nicht in der Datenbank abgelegt – ein Doppel erhält dann die Hinweisseite.
                inhalt = None
                typ = antwort.get("Content-Type", "")
                if (not getattr(antwort, "streaming", False) and not antwort.has_header("Content-Disposition")
                        and (typ.startswith("text/html") or typ.startswith("application/json"))):
                    daten = antwort.content
                    if len(daten) <= _einstellung("ERP_EINMAL_MAX_ANTWORT", 1024 * 1024):
                        inhalt = daten
                qs.update(status=EinmalToken.Status.FERTIG, http_status=status, inhalt=inhalt,
                          inhalt_typ=antwort.get("Content-Type", "")[:200],
                          gueltig_bis=timezone.now() + timedelta(seconds=_einstellung("ERP_EINMAL_KURZ", 10)))
        except Exception:
            logger.exception("Einmal-Token %s… konnte nicht abgeschlossen werden", token[:8])

    def _wiederholung(self, request, token, user):
        """Zweiter Request mit bereits belegtem Token: Ergebnis des ersten liefern, nicht erneut ausführen."""
        from .models import EinmalToken

        ende = time.monotonic() + _einstellung("ERP_EINMAL_WARTEN", 25)
        while True:
            eintrag = EinmalToken.objects.filter(token=token).first()
            if eintrag is None or eintrag.benutzer_id != user.pk:
                # Token inzwischen frei (Serverfehler) oder fremd: ganz normal verarbeiten, ohne Schutz
                request._erp_einmal = None
                return None
            verwaist = (eintrag.status == EinmalToken.Status.LAEUFT
                        and eintrag.angelegt < timezone.now() - timedelta(seconds=_einstellung("ERP_EINMAL_VERWAIST", 300)))
            if eintrag.gueltig_bis < timezone.now() or verwaist:
                # abgelaufen bzw. erster Request ohne Abschluss abgebrochen (z. B. Worker beendet): neu belegen
                eintrag.delete()
                return self.process_view(request, None, (), {})
            if eintrag.status == EinmalToken.Status.FERTIG:
                break
            if time.monotonic() >= ende:
                return self._seite(request, "laeuft", status=409)
            time.sleep(0.3)

        logger.info("Mehrfachabsendung abgefangen: %s (Benutzer %s)", eintrag.pfad, user.pk)
        if eintrag.umleitung:
            messages.info(request, "Dieser Vorgang wurde bereits ausgeführt – die doppelte Absendung wurde ignoriert.")
            return HttpResponseRedirect(eintrag.umleitung)
        if eintrag.inhalt is not None:
            antwort = HttpResponse(bytes(eintrag.inhalt), status=eintrag.http_status or 200,
                                   content_type=eintrag.inhalt_typ or "text/html; charset=utf-8")
            antwort["X-ERP-Wiederholt"] = "1"
            return antwort
        return self._seite(request, "fertig", status=409)

    @staticmethod
    def _seite(request, zustand, status):
        if "application/json" in request.headers.get("Accept", ""):
            from django.http import JsonResponse

            return JsonResponse({"detail": "Dieser Vorgang wird bereits verarbeitet." if zustand == "laeuft"
                                 else "Dieser Vorgang wurde bereits ausgeführt.", "doppelt": True}, status=status)
        html = render_to_string("core/doppelt.html", {"zustand": zustand}, request=request)
        return HttpResponse(html, status=status)
