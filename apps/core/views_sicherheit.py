"""Zwei-Faktor-Anmeldung & Passwortrichtlinie (P5 E10) – Anmeldeablauf, eigenes Konto und Verwaltung.

Anmeldeablauf:
1. ``AnmeldenView`` prüft Benutzername/Passwort (lokal oder LDAP, Sperre über das Sperr-Backend).
2. Hat der Benutzer ein 2FA-Gerät, wird er noch NICHT angemeldet: die Sitzung merkt sich nur „Passwort geprüft“
   (max. 10 Minuten) und ``zweiter_faktor`` verlangt den Code; erst danach folgt ``login()``.
3. ``anmeldung_abschliessen`` meldet an und prüft Passwortwechsel (erzwungen/abgelaufen) sowie die 2FA-Pflicht:
   innerhalb der Übergangsfrist nur ein Hinweis, danach hält die ``SicherheitMiddleware`` die Sitzung auf der
   Einrichtungsseite fest.
"""
import time

from django.contrib import messages
from django.contrib.auth import authenticate, get_user_model, login, update_session_auth_hash
from django.contrib.auth import views as auth_views
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Count, Prefetch, Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from . import sicherheit as s
from .forms_sicherheit import (AktionGrundForm, CodeForm, EinrichtenForm, ErpPasswortAendernForm, GeraetNeuForm,
                               PasswortBestaetigenForm, RichtlinieForm)
from .models_sicherheit import Sicherheitsprotokoll, ZweiFaktorGeraet
from .permissions import hat_recht, recht_erforderlich

User = get_user_model()
SITZUNG_ZIEL = "erp_sicherheit_ziel"
SITZUNG_EINRICHTUNG = "erp_2fa_einrichtung"  # pk des unbestätigten Geräts


def _ziel(request, ziel):
    if ziel and url_has_allowed_host_and_scheme(ziel, allowed_hosts={request.get_host()},
                                                require_https=request.is_secure()):
        return ziel
    return reverse("core:dashboard")


# ------------------------------------------------------------------ Anmeldung

class AnmeldenView(auth_views.LoginView):
    template_name = "registration/login.html"

    def form_valid(self, form):
        user = form.get_user()
        ziel = self.get_success_url()
        if s.hat_zwei_faktor(user):
            self.request.session.pop(s.SITZUNG_OFFEN, None)
            self.request.session[s.SITZUNG_AUSSTEHEND] = {
                "id": user.pk, "backend": user.backend, "ziel": ziel, "zeit": int(time.time())}
            return redirect("login_zweiter_faktor")
        return anmeldung_abschliessen(self.request, user, ziel)


def anmeldung_abschliessen(request, user, ziel, backend=None):
    login(request, user, backend=backend or getattr(user, "backend", None))
    request.session.pop(s.SITZUNG_OFFEN, None)
    grund = s.passwortwechsel_noetig(user)
    if grund:
        if grund == "abgelaufen":
            s.protokollieren(s.E.PW_ABGELAUFEN, benutzer=user, request=request)
        request.session[s.SITZUNG_OFFEN] = "passwort"
        request.session[SITZUNG_ZIEL] = ziel
        messages.warning(request, "Ihr Passwort ist abgelaufen – bitte jetzt ein neues festlegen." if grund ==
                         "abgelaufen" else "Bitte legen Sie jetzt ein neues Passwort fest.")
        return redirect("core:passwort_aendern")
    return _zwei_faktor_pflicht_pruefen(request, user, ziel)


def _zwei_faktor_pflicht_pruefen(request, user, ziel):
    fs = s.frist_status(user, starten=True)
    if fs.pflicht and not fs.eingerichtet:
        if fs.abgelaufen:
            s.protokollieren(s.E.ZF_FRIST, benutzer=user, request=request)
            request.session[s.SITZUNG_OFFEN] = "2fa"
            request.session[SITZUNG_ZIEL] = ziel
            messages.warning(request, "Die Übergangsfrist ist abgelaufen: Bitte richten Sie jetzt die "
                                      "Zwei-Faktor-Anmeldung ein.")
            return redirect("core:konto_sicherheit")
        messages.info(request, f"Für Ihr Konto ist die Zwei-Faktor-Anmeldung vorgeschrieben. Bitte richten Sie sie "
                               f"unter „Mein Konto → Sicherheit“ ein (noch {fs.resttage} Tag(e)).")
    request.session.pop(SITZUNG_ZIEL, None)
    return redirect(_ziel(request, ziel))


def _ausstehend(request):
    """Benutzer des laufenden zweiten Schritts oder None (abgelaufen/unbekannt/gesperrt)."""
    daten = request.session.get(s.SITZUNG_AUSSTEHEND)
    if not daten or int(time.time()) - int(daten.get("zeit", 0)) > s.AUSSTEHEND_SEKUNDEN:
        request.session.pop(s.SITZUNG_AUSSTEHEND, None)
        return None, None
    user = User.objects.filter(pk=daten.get("id"), is_active=True).first()
    if user is None or s.ist_gesperrt(user):
        request.session.pop(s.SITZUNG_AUSSTEHEND, None)
        return None, None
    user.backend = daten.get("backend")
    return user, daten


def zweiter_faktor(request):
    user, daten = _ausstehend(request)
    if user is None:
        messages.warning(request, "Bitte melden Sie sich erneut an.")
        return redirect("login")
    form = CodeForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        art = s.zweiter_faktor_pruefen(user, form.cleaned_data["code"], request=request)
        if art:
            request.session.pop(s.SITZUNG_AUSSTEHEND, None)
            s.protokollieren(s.E.ZF_OK, benutzer=user, request=request,
                             text="Authenticator-Code" if art == "totp" else "Wiederherstellungscode")
            request.erp_zweiter_faktor = art
            antwort = anmeldung_abschliessen(request, user, daten.get("ziel"), backend=daten.get("backend"))
            if art == "code":
                rest = s.codes_offen(user)
                messages.warning(request, f"Wiederherstellungscode verwendet – noch {rest} übrig. Erzeugen Sie bei "
                                          "Bedarf unter „Mein Konto → Sicherheit“ neue Codes.")
            return antwort
        if s.fehlversuch(user, request=request, ereignis=s.E.ZF_FEHLER):
            request.session.pop(s.SITZUNG_AUSSTEHEND, None)
            messages.error(request, "Zu viele Fehlversuche – das Konto ist vorübergehend gesperrt.")
            return redirect("login")
        form.add_error("code", "Der Code ist ungültig oder wurde bereits verwendet.")
    return render(request, "registration/zweiter_faktor.html", {"form": form, "benutzer_name": user.get_username()})


# ------------------------------------------------------------------ Passwort ändern (eigenes Konto)

@login_required
def passwort_aendern(request):
    user = request.user
    if not s.lokales_passwort(user):
        if request.session.get(s.SITZUNG_OFFEN) == "passwort":
            request.session.pop(s.SITZUNG_OFFEN, None)
        return render(request, "core/sicherheit/passwort_aendern.html", {"ldap": True})
    form = ErpPasswortAendernForm(user, request.POST or None)
    if request.method == "POST" and form.is_valid():
        form.save()
        update_session_auth_hash(request, form.user)
        s.passwort_geaendert(form.user, request=request)
        messages.success(request, "Ihr Passwort wurde geändert.")
        if request.session.get(s.SITZUNG_OFFEN) == "passwort":
            request.session.pop(s.SITZUNG_OFFEN, None)
            return _zwei_faktor_pflicht_pruefen(request, form.user, request.session.get(SITZUNG_ZIEL))
        return redirect("core:konto_sicherheit")
    return render(request, "core/sicherheit/passwort_aendern.html", {
        "form": form, "erzwungen": request.session.get(s.SITZUNG_OFFEN) == "passwort", "r": s.richtlinie()})


# ------------------------------------------------------------------ Mein Konto → Sicherheit

def _passwort_bestaetigt(request, form):
    if not form.is_valid():
        return False
    ok = authenticate(request, username=request.user.get_username(), password=form.cleaned_data["passwort"])
    if ok is None or ok.pk != request.user.pk:
        form.add_error("passwort", "Passwort falsch.")
        return False
    return True


@login_required
def konto_sicherheit(request):
    user = request.user
    geraete = list(ZweiFaktorGeraet.objects.filter(benutzer=user, bestaetigt_am__isnull=False))
    return render(request, "core/sicherheit/konto.html", {
        "geraete": geraete, "fs": s.frist_status(user), "codes_offen": s.codes_offen(user) if geraete else 0,
        "zustand": s.zustand(user), "lokal": s.lokales_passwort(user), "r": s.richtlinie(),
        "neu_form": GeraetNeuForm(), "bestaetigen_form": PasswortBestaetigenForm(),
        "pflichtschritt": request.session.get(s.SITZUNG_OFFEN) == "2fa",
        "letzte": Sicherheitsprotokoll.objects.filter(benutzer=user)[:10],
    })


@login_required
def geraet_einrichten(request):
    """Schritt 1 (POST mit Bezeichnung): Geheimnis erzeugen; Schritt 2 (POST mit Code): bestätigen."""
    user = request.user
    geraet = None
    pk = request.session.get(SITZUNG_EINRICHTUNG)
    if pk:
        geraet = ZweiFaktorGeraet.objects.filter(pk=pk, benutzer=user, bestaetigt_am__isnull=True).first()
    if request.method == "POST" and "name" in request.POST:
        neu = GeraetNeuForm(request.POST)
        if neu.is_valid():
            geraet, _ = s.geraet_anlegen(user, neu.cleaned_data["name"])
            request.session[SITZUNG_EINRICHTUNG] = geraet.pk
            return redirect("core:geraet_einrichten")
    if geraet is None:
        return redirect("core:konto_sicherheit")
    form = EinrichtenForm(request.POST if "code" in request.POST else None)
    if request.method == "POST" and form.is_valid():
        erstes = not s.hat_zwei_faktor(user)
        if s.geraet_bestaetigen(geraet, form.cleaned_data["code"], request=request):
            request.session.pop(SITZUNG_EINRICHTUNG, None)
            pflicht = request.session.pop(s.SITZUNG_OFFEN, None) == "2fa"
            ziel = request.session.pop(SITZUNG_ZIEL, None) if pflicht else None
            messages.success(request, f"Zwei-Faktor-Anmeldung mit „{geraet.name}“ eingerichtet.")
            if erstes:
                codes = s.codes_erzeugen(user, request=request)
                return render(request, "core/sicherheit/codes.html", {"codes": codes, "ziel": _ziel(request, ziel)})
            return redirect(_ziel(request, ziel) if pflicht else reverse("core:konto_sicherheit"))
        form.add_error("code", "Der Code passt nicht – bitte Uhrzeit des Smartphones prüfen und erneut versuchen.")
    klartext = s.geheimnis_entschluesseln(geraet.geheimnis)
    uri = s.otpauth_uri(user, klartext)
    return render(request, "core/sicherheit/einrichten.html", {
        "geraet": geraet, "form": form, "qr": s.qr_svg(uri), "setup_key": s.setup_key_formatiert(klartext)})


@login_required
@require_POST
def geraet_entfernen(request, pk):
    user = request.user
    geraet = get_object_or_404(ZweiFaktorGeraet, pk=pk, benutzer=user)
    form = PasswortBestaetigenForm(request.POST)
    if not _passwort_bestaetigt(request, form):
        messages.error(request, "Gerät nicht entfernt: Passwort falsch.")
        return redirect("core:konto_sicherheit")
    letztes = geraet.bestaetigt_am and not ZweiFaktorGeraet.objects.filter(
        benutzer=user, bestaetigt_am__isnull=False).exclude(pk=geraet.pk).exists()
    if letztes and s.zwei_faktor_pflicht(user):
        messages.error(request, "Für Ihr Konto ist die Zwei-Faktor-Anmeldung vorgeschrieben – richten Sie zuerst ein "
                                "neues Gerät ein und entfernen Sie danach das alte.")
        return redirect("core:konto_sicherheit")
    s.geraet_entfernen(geraet, durch=user, request=request)
    messages.success(request, f"Gerät „{geraet.name}“ entfernt.")
    return redirect("core:konto_sicherheit")


@login_required
@require_POST
def codes_neu(request):
    user = request.user
    if not s.hat_zwei_faktor(user):
        raise Http404
    form = PasswortBestaetigenForm(request.POST)
    if not _passwort_bestaetigt(request, form):
        messages.error(request, "Keine neuen Codes erzeugt: Passwort falsch.")
        return redirect("core:konto_sicherheit")
    codes = s.codes_erzeugen(user, request=request)
    return render(request, "core/sicherheit/codes.html", {"codes": codes, "ziel": reverse("core:konto_sicherheit")})


# ------------------------------------------------------------------ Verwaltung

@recht_erforderlich("verwaltung")
def sicherheit_uebersicht(request):
    """Status aller Benutzer: 2FA, Pflicht, Sperre, Passwortwechsel (≤ 15 Abfragen je Seite)."""
    r = s.richtlinie()
    qs = (User.objects.select_related("erp_sicherheit", "ldap_konto")
          .prefetch_related(Prefetch("groups", to_attr="gruppen_liste"))
          .annotate(anzahl_geraete=Count("erp_zwei_faktor_geraete", filter=Q(
              erp_zwei_faktor_geraete__bestaetigt_am__isnull=False), distinct=True))
          .order_by("username"))
    q = (request.GET.get("q") or "").strip()
    if q:
        qs = qs.filter(Q(username__icontains=q) | Q(first_name__icontains=q) | Q(last_name__icontains=q))
    filter_ = request.GET.get("filter", "")
    if filter_ == "ohne2fa":
        qs = qs.filter(anzahl_geraete=0)
    elif filter_ == "gesperrt":
        qs = qs.filter(erp_sicherheit__gesperrt_bis__gt=timezone.now())
    seite = Paginator(qs, 50).get_page(request.GET.get("page"))
    for u in seite:
        u.zf_pflicht = (u.is_superuser and r.zwei_faktor_superuser) or any(
            g.pk in r.gruppen_ids for g in u.gruppen_liste)
        try:
            u.zustand = u.erp_sicherheit
        except Exception:  # noch kein Zustand angelegt
            u.zustand = None
    return render(request, "core/sicherheit/uebersicht.html", {
        "seite": seite, "page_obj": seite, "r": r, "darf_aendern": hat_recht(request.user, "verwaltung", "aendern"),
        "grund_form": AktionGrundForm(),
    })


@recht_erforderlich("verwaltung", "aendern")
@require_POST
def benutzer_aktion(request, pk, aktion):
    """Verwaltung: 2FA zurücksetzen, Sperre aufheben, Passwortwechsel erzwingen (alles im Sicherheitsprotokoll)."""
    user = get_object_or_404(User, pk=pk)
    grund = AktionGrundForm(request.POST)
    grund = grund.cleaned_data["grund"] if grund.is_valid() else ""
    if aktion == "zuruecksetzen":
        s.zwei_faktor_zuruecksetzen(user, durch=request.user, request=request, grund=grund)
        messages.success(request, f"Zwei-Faktor-Anmeldung von „{user.username}“ zurückgesetzt.")
    elif aktion == "entsperren":
        s.entsperren(user, durch=request.user, request=request)
        messages.success(request, f"Sperre von „{user.username}“ aufgehoben.")
    elif aktion == "passwort":
        if not s.lokales_passwort(user):
            messages.error(request, f"„{user.username}“ meldet sich über LDAP an – das Passwort wird dort verwaltet.")
        else:
            s.passwortwechsel_erzwingen(user, durch=request.user, request=request)
            messages.success(request, f"„{user.username}“ muss bei der nächsten Anmeldung das Passwort ändern.")
    else:
        raise Http404
    return redirect(request.POST.get("zurueck") if url_has_allowed_host_and_scheme(
        request.POST.get("zurueck"), allowed_hosts={request.get_host()}) else reverse("core:sicherheit"))


@recht_erforderlich("verwaltung")
def richtlinie_bearbeiten(request):
    obj = s.richtlinie_objekt()
    darf = hat_recht(request.user, "verwaltung", "aendern")
    form = RichtlinieForm(request.POST or None, instance=obj)
    if not darf:
        for feld in form.fields.values():
            feld.disabled = True
    if request.method == "POST":
        if not darf:
            from django.core.exceptions import PermissionDenied

            raise PermissionDenied
        if form.is_valid():
            geaendert = [form.fields[f].label for f in form.changed_data]
            richtlinie = form.save(commit=False)
            richtlinie.geaendert_von = request.user
            richtlinie.save()
            form.save_m2m()
            s.richtlinie_cache_leeren()
            if geaendert:
                s.protokollieren(s.E.RICHTLINIE, durch=request.user, request=request,
                                 text="Geändert: " + ", ".join(str(g) for g in geaendert))
            messages.success(request, "Sicherheitsrichtlinie gespeichert.")
            return redirect("core:sicherheit")
    return render(request, "core/sicherheit/richtlinie.html", {"form": form, "darf_aendern": darf, "obj": obj})


@recht_erforderlich("verwaltung")
def sicherheitsprotokoll(request):
    qs = Sicherheitsprotokoll.objects.all()
    if request.GET.get("ereignis"):
        qs = qs.filter(ereignis=request.GET["ereignis"])
    if request.GET.get("benutzername"):
        qs = qs.filter(benutzername__icontains=request.GET["benutzername"].strip())
    seite = Paginator(qs, 50).get_page(request.GET.get("page"))
    return render(request, "core/sicherheit/protokoll.html", {
        "seite": seite, "page_obj": seite, "ereignisse": Sicherheitsprotokoll.Ereignis.choices})
