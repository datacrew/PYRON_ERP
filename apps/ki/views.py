from django.conf import settings
from django.contrib import messages
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import ProtectedError, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.core.permissions import hat_recht, recht_erforderlich

from . import dienste
from . import kategorien as K
from .forms import AnbieterForm, ProtokollFilter
from .models import KiAnbieter, KiProtokoll

M = "ki"
GRUPPEN = [
    ("Allgemein", "", ["name", "art", "standard"], False),
    ("Verbindung", "Ollama läuft im eigenen Netz und braucht meist keinen Schlüssel. Für OpenAI bzw. Azure OpenAI "
                   "einen API-Schlüssel hinterlegen – für Produktivsysteme bevorzugt über eine Umgebungsvariable.",
     ["basis_url", "modell", "api_version", "organisation", "api_schluessel", "schluessel_env", "schluessel_loeschen"],
     False),
    ("Datenschutz & freigegebene Daten", "Übermittelt wird nur, was hier freigegeben ist. Personenbezogene Kategorien "
                                         "an externe Dienste erst nach geprüfter Auftragsverarbeitung; Personaldaten "
                                         "nur an lokal betriebene Anbieter.",
     ["verarbeitungsort", "datenkategorien", "avv_geprueft", "datenschutz_hinweis"], False),
    ("Erweitert", "", ["timeout", "max_tokens", "temperatur"], True),
]


def _kontext(request, **extra):
    return {"darf_einrichten": hat_recht(request.user, M, "freigeben"),
            "darf_loeschen": hat_recht(request.user, M, "loeschen"),
            "ki_eingeschaltet": dienste.eingeschaltet(), **extra}


@recht_erforderlich(M)
def index(request):
    anbieter = list(KiAnbieter.objects.all())
    for a in anbieter:
        a.gestoert = a.aktiv and dienste.gesperrt(a)
    matrix = [(k, [(a, a.erlaubt([k.code])) for a in anbieter]) for k in K.KATEGORIEN]
    return render(request, "ki/anbieter.html", _kontext(request, anbieter=anbieter, matrix=matrix, aktiv="anbieter",
                                                        sperre_sekunden=settings.ERP_KI_SPERRE_SEKUNDEN))


def _speichern(request, anbieter):
    form = AnbieterForm(request.POST or None, instance=anbieter)
    if request.method == "POST" and form.is_valid():
        neu = anbieter.pk is None
        geaendert = form.verbindung_geaendert()
        with transaction.atomic():
            if form.cleaned_data.get("standard"):
                KiAnbieter.objects.exclude(pk=anbieter.pk).filter(standard=True).update(standard=False)
            obj = form.save(commit=False)
            if geaendert:
                # Neue Verbindungsdaten → Testergebnis verfällt, Freigabe wird zurückgenommen
                war_aktiv = obj.aktiv
                obj.aktiv = False
                obj.letzter_test_ok = None
                obj.letzter_test_meldung = ""
                if war_aktiv:
                    messages.warning(request, "Verbindungsdaten geändert: der Anbieter wurde deaktiviert. Bitte "
                                              "Verbindung testen und erneut freigeben.")
            obj.save()
        dienste.sperre_aufheben(obj)
        messages.success(request, f"KI-Anbieter „{obj.name}“ gespeichert."
                         + (" Nächster Schritt: Verbindung testen und freigeben." if neu else ""))
        return redirect("ki:index")
    gruppen = [(titel, hinweis, [form[f] for f in felder if f in form.fields], eingeklappt)
               for titel, hinweis, felder, eingeklappt in GRUPPEN]
    return render(request, "ki/anbieter_form.html", _kontext(request, form=form, anbieter=anbieter, gruppen=gruppen,
                                                             kategorien=K.KATEGORIEN, aktiv="anbieter"))


@recht_erforderlich(M, "freigeben")
def anbieter_neu(request):
    return _speichern(request, KiAnbieter())


@recht_erforderlich(M, "freigeben")
def anbieter_bearbeiten(request, pk):
    return _speichern(request, get_object_or_404(KiAnbieter, pk=pk))


@require_POST
@recht_erforderlich(M, "freigeben")
def anbieter_test(request, pk):
    a = get_object_or_404(KiAnbieter, pk=pk)
    ok, meldung = dienste.verbindung_testen(a, benutzer=request.user)
    (messages.success if ok else messages.error)(request, f"{a.name}: {meldung}")
    return redirect("ki:index")


@require_POST
@recht_erforderlich(M, "freigeben")
def anbieter_freigeben(request, pk):
    a = get_object_or_404(KiAnbieter, pk=pk)
    try:
        dienste.freigeben(a, request.user)
    except dienste.KiFehler as exc:
        messages.error(request, f"{a.name}: {exc}")
    else:
        messages.success(request, f"KI-Anbieter „{a.name}“ freigegeben.")
    return redirect("ki:index")


@require_POST
@recht_erforderlich(M, "freigeben")
def anbieter_deaktivieren(request, pk):
    a = get_object_or_404(KiAnbieter, pk=pk)
    dienste.deaktivieren(a)
    messages.info(request, f"KI-Anbieter „{a.name}“ deaktiviert – es werden keine Daten mehr übermittelt.")
    return redirect("ki:index")


@require_POST
@recht_erforderlich(M, "loeschen")
def anbieter_loeschen(request, pk):
    a = get_object_or_404(KiAnbieter, pk=pk)
    try:
        with transaction.atomic():
            a.delete()
        messages.info(request, f"KI-Anbieter „{a.name}“ gelöscht.")
    except ProtectedError:
        dienste.deaktivieren(a)
        messages.warning(request, f"„{a.name}“ ist im Übermittlungsprotokoll verwendet und wurde deaktiviert statt "
                                  "gelöscht.")
    return redirect("ki:index")


@recht_erforderlich(M)
def protokoll(request):
    form = ProtokollFilter(request.GET or None)
    qs = KiProtokoll.objects.all()
    if form.is_valid():
        d = form.cleaned_data
        if d["q"]:
            qs = qs.filter(Q(zweck__icontains=d["q"]) | Q(benutzer_name__icontains=d["q"])
                           | Q(meldung__icontains=d["q"]) | Q(anbieter_name__icontains=d["q"]))
        if d["status"]:
            qs = qs.filter(status=d["status"])
        if d["anbieter"]:
            qs = qs.filter(anbieter=d["anbieter"])
        if d["von"]:
            qs = qs.filter(zeitpunkt__date__gte=d["von"])
        if d["bis"]:
            qs = qs.filter(zeitpunkt__date__lte=d["bis"])
    seite = Paginator(qs, 50).get_page(request.GET.get("seite"))
    abfrage = request.GET.copy()
    abfrage.pop("seite", None)
    return render(request, "ki/protokoll.html", _kontext(request, form=form, seite=seite, abfrage=abfrage.urlencode(),
                                                         aktiv="protokoll"))
