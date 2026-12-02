"""Oberfläche Workflows: Meine Freigaben (entscheiden), Freigabevorgänge, Workflow-Definitionen, Vertretungen und
das Anfordern einer Freigabe von den Detailseiten der Fachmodule."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from apps.core.permissions import hat_recht, recht_erforderlich

from . import services
from .forms import DefinitionForm, SchrittFormset, VertretungForm
from .models import Instanzschritt, Vertretung, WorkflowFehler, Workflowdefinition, Workflowinstanz
from .prozesse import auswahl, holen

M = "workflows"


def _rechte(user):
    return {a: hat_recht(user, M, a) for a in ("lesen", "anlegen", "aendern", "freigeben", "loeschen")}


def _zurueck(request, standard):
    ziel = request.POST.get("weiter") or request.GET.get("weiter") or ""
    if ziel and url_has_allowed_host_and_scheme(ziel, allowed_hosts={request.get_host()},
                                                require_https=request.is_secure()):
        return redirect(ziel)
    return redirect(standard)


def _fehler(exc):
    return " ".join(exc.messages) if isinstance(exc, ValidationError) else str(exc)


# ---------------------------------------------------------------- Meine Freigaben

@login_required
def index(request):
    """Aufgabenliste: alle offenen Stufen, über die der Benutzer entscheiden kann (direkt/Vertretung/Eskalation)."""
    page = Paginator(services.meine_aufgaben(request.user), 50).get_page(request.GET.get("page"))
    antraege = (Workflowinstanz.objects.filter(gestartet_von=request.user, status=Workflowinstanz.Status.LAEUFT)
                .select_related("definition").order_by("-gestartet_am")[:20])
    return render(request, "workflows/index.html", {
        "aktiv": "aufgaben", "page_obj": page, "antraege": antraege, "jetzt": timezone.now(),
        "vertretungen": services.vertretene(request.user), "r": _rechte(request.user)})


@login_required
@require_POST
def entscheiden(request, pk):
    schritt = get_object_or_404(Instanzschritt.objects.select_related("instanz__definition"), pk=pk)
    genehmigen = request.POST.get("entscheidung") == "genehmigen"
    try:
        services.entscheiden(schritt, request.user, genehmigen, request.POST.get("kommentar", ""))
    except WorkflowFehler as exc:
        messages.error(request, str(exc))
    else:
        i = schritt.instanz
        i.refresh_from_db()
        if not genehmigen:
            messages.success(request, f"{i.nummer} abgelehnt.")
        elif i.status == Workflowinstanz.Status.GENEHMIGT:
            messages.success(request, f"{i.nummer} vollständig genehmigt."
                             + (" Die Aktion wird ausgeführt." if i.definition.automatisch_ausfuehren else
                                " Der Antragsteller kann die Aktion jetzt ausführen."))
        else:
            messages.success(request, f"{i.nummer}: Stufe „{schritt.name}“ genehmigt – weiter an die nächste Stufe.")
    return _zurueck(request, "workflows:index")


# ---------------------------------------------------------------- Vorgänge

def _darf_vorgang_sehen(user, instanz):
    if hat_recht(user, M, "lesen") or instanz.gestartet_von_id == user.pk:
        return True
    prozess = instanz.prozess_obj
    if prozess and hat_recht(user, prozess.modul, "lesen"):
        return True
    return services.meine_aufgaben(user).filter(instanz=instanz).exists()


@recht_erforderlich(M)
def vorgaenge(request):
    f = {k: request.GET.get(k, "").strip() for k in ("status", "prozess", "q")}
    qs = Workflowinstanz.objects.select_related("definition", "gestartet_von").prefetch_related("schritte")
    if f["status"] in Workflowinstanz.Status.values:
        qs = qs.filter(status=f["status"])
    if f["prozess"]:
        qs = qs.filter(prozess=f["prozess"])
    if f["q"]:
        qs = qs.filter(Q(nummer__icontains=f["q"]) | Q(objekt_text__icontains=f["q"]))
    page = Paginator(qs, 50).get_page(request.GET.get("page"))
    return render(request, "workflows/vorgaenge.html", {
        "aktiv": "vorgaenge", "page_obj": page, "f": f, "stati": Workflowinstanz.Status.choices,
        "prozesse": auswahl(), "r": _rechte(request.user)})


@login_required
def vorgang(request, pk):
    instanz = get_object_or_404(Workflowinstanz.objects.select_related("definition", "gestartet_von"), pk=pk)
    if not _darf_vorgang_sehen(request.user, instanz):
        raise PermissionDenied("Kein Zugriff auf diesen Freigabevorgang.")
    schritte = list(instanz.schritte.select_related("benutzer", "gruppe", "erledigt_von", "vertretung_fuer",
                                                    "eskalation_benutzer", "eskalation_gruppe"))
    offen = next((s for s in schritte if s.status == Instanzschritt.Status.OFFEN), None)
    darf, _fuer, grund = services.entscheidungsrecht(request.user, offen) if offen else (False, None, "")
    r = _rechte(request.user)
    ist_antragsteller = instanz.gestartet_von_id == request.user.pk
    return render(request, "workflows/vorgang.html", {
        "aktiv": "vorgaenge", "i": instanz, "schritte": schritte, "offen": offen, "darf_entscheiden": darf,
        "grund": grund, "protokoll": instanz.protokoll.select_related("benutzer", "schritt"), "r": r,
        "darf_abbrechen": instanz.status == Workflowinstanz.Status.LAEUFT and (ist_antragsteller or r["freigeben"]),
        "darf_ausfuehren": instanz.status == Workflowinstanz.Status.GENEHMIGT and not instanz.ausgefuehrt_am
        and (ist_antragsteller or r["freigeben"])})


@login_required
@require_POST
def vorgang_aktion(request, pk, aktion):
    instanz = get_object_or_404(Workflowinstanz, pk=pk)
    try:
        if aktion == "abbrechen":
            services.abbrechen(instanz, request.user, request.POST.get("grund", ""))
            messages.success(request, f"{instanz.nummer} abgebrochen.")
        elif aktion == "ausfuehren":
            if not (instanz.gestartet_von_id == request.user.pk or hat_recht(request.user, M, "freigeben")):
                raise PermissionDenied("Nur der Antragsteller oder ein Workflow-Verantwortlicher kann ausführen.")
            prozess = holen(instanz.prozess)
            if prozess and not hat_recht(request.user, prozess.modul, prozess.recht_start):
                raise PermissionDenied(f"Kein Recht „{prozess.recht_start}“ im Modul „{prozess.modul}“.")
            services.ausfuehren(instanz, request.user)
            messages.success(request, f"{instanz.nummer}: Aktion ausgeführt.")
        else:
            raise PermissionDenied("Unbekannte Aktion.")
    except WorkflowFehler as exc:
        messages.error(request, str(exc))
    return redirect("workflows:vorgang", pk=instanz.pk)


@login_required
@require_POST
def anfordern(request):
    """Freigabe für ein Fachobjekt anfordern (Button auf der Detailseite)."""
    prozess = holen(request.POST.get("prozess", ""))
    if prozess is None:
        raise PermissionDenied("Unbekannter Prozess.")
    if not hat_recht(request.user, prozess.modul, prozess.recht_start):
        raise PermissionDenied(f"Kein Recht „{prozess.recht_start}“ im Modul „{prozess.modul}“.")
    obj = prozess.objekt(request.POST.get("pk") if str(request.POST.get("pk", "")).isdigit() else 0)
    if obj is None:
        raise PermissionDenied("Vorgang nicht gefunden.")
    try:
        instanz = services.starten(obj, prozess.code, request.user, request.POST.get("kommentar", ""))
    except WorkflowFehler as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, f"Freigabe {instanz.nummer} angefordert ({instanz.definition.name}).")
    return redirect(prozess.url_fuer(obj.pk) or "workflows:index")


# ---------------------------------------------------------------- Definitionen

@recht_erforderlich(M)
def definitionen(request):
    qs = Workflowdefinition.objects.prefetch_related("schritte__benutzer", "schritte__gruppe")
    page = Paginator(qs, 50).get_page(request.GET.get("page"))
    return render(request, "workflows/definitionen.html", {"aktiv": "definitionen", "page_obj": page,
                                                           "r": _rechte(request.user)})


def _definition_formular(request, definition=None):
    neu = definition is None
    definition = definition or Workflowdefinition(erstellt_von=request.user)
    form = DefinitionForm(request.POST or None, instance=definition)
    formset = SchrittFormset(request.POST or None, instance=definition, prefix="schritte")
    if request.method == "POST" and form.is_valid() and formset.is_valid():
        with transaction.atomic():
            definition = form.save()
            formset.instance = definition
            formset.save()
        messages.success(request, f"Workflow-Definition „{definition.name}“ gespeichert.")
        return redirect("workflows:definitionen")
    return render(request, "workflows/definition_form.html", {
        "aktiv": "definitionen", "form": form, "formset": formset, "neu": neu, "d": definition,
        "r": _rechte(request.user)})


@recht_erforderlich(M, "anlegen")
def definition_neu(request):
    return _definition_formular(request)


@recht_erforderlich(M, "aendern")
def definition_bearbeiten(request, pk):
    return _definition_formular(request, get_object_or_404(Workflowdefinition, pk=pk))


@recht_erforderlich(M, "loeschen")
@require_POST
def definition_loeschen(request, pk):
    d = get_object_or_404(Workflowdefinition, pk=pk)
    if d.instanzen.exists():
        Workflowdefinition.objects.filter(pk=d.pk).update(aktiv=False)
        messages.info(request, f"„{d.name}“ wurde bereits verwendet und daher nur deaktiviert (Nachvollziehbarkeit).")
    else:
        d.delete()
        messages.success(request, f"„{d.name}“ gelöscht.")
    return redirect("workflows:definitionen")


# ---------------------------------------------------------------- Vertretungen

@login_required
def vertretungen(request):
    fuer_andere = hat_recht(request.user, M, "aendern")
    qs = Vertretung.objects.select_related("benutzer", "vertreter", "erstellt_von")
    if not fuer_andere:
        qs = qs.filter(Q(benutzer=request.user) | Q(vertreter=request.user))
    page = Paginator(qs, 50).get_page(request.GET.get("page"))
    form = VertretungForm(benutzer=request.user, fuer_andere=fuer_andere,
                          initial={"von": timezone.localdate(), "bis": timezone.localdate()})
    return render(request, "workflows/vertretungen.html", {
        "aktiv": "vertretungen", "page_obj": page, "form": form, "fuer_andere": fuer_andere,
        "heute": timezone.localdate(), "r": _rechte(request.user)})


@login_required
@require_POST
def vertretung_neu(request):
    fuer_andere = hat_recht(request.user, M, "aendern")
    form = VertretungForm(request.POST, benutzer=request.user, fuer_andere=fuer_andere)
    if form.is_valid():
        d = form.cleaned_data
        services.vertretung_anlegen(d["benutzer"] if fuer_andere else request.user, d["vertreter"], d["von"],
                                    d["bis"], d.get("grund", ""), erstellt_von=request.user)
        messages.success(request, "Vertretung eingetragen.")
        return redirect("workflows:vertretungen")
    qs = Vertretung.objects.select_related("benutzer", "vertreter", "erstellt_von")
    if not fuer_andere:
        qs = qs.filter(Q(benutzer=request.user) | Q(vertreter=request.user))
    return render(request, "workflows/vertretungen.html", {
        "aktiv": "vertretungen", "page_obj": Paginator(qs, 50).get_page(1), "form": form,
        "fuer_andere": fuer_andere, "heute": timezone.localdate(), "r": _rechte(request.user)}, status=400)


@login_required
@require_POST
def vertretung_beenden(request, pk):
    v = get_object_or_404(Vertretung, pk=pk)
    if v.benutzer_id != request.user.pk and not hat_recht(request.user, M, "aendern"):
        raise PermissionDenied("Nur die eigene Vertretung kann beendet werden.")
    Vertretung.objects.filter(pk=v.pk).update(aktiv=False)
    messages.success(request, "Vertretung beendet.")
    return redirect("workflows:vertretungen")
