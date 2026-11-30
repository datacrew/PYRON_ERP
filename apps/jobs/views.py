"""Oberfläche der Hintergrundaufträge: Übersicht (Admin), Meine Aufträge, Detail, Steuerung, Zeitpläne, Download."""
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.core.permissions import hat_recht, recht_erforderlich

from . import queue, registry
from .forms import ZeitplanForm
from .models import Job, Worker, Zeitplan
from .registry import JobFehler

SEITENGROESSE = 50


def _nav_rechte(user):
    return {"darf_jobs": hat_recht(user, "jobs"), "darf_zeitplaene": hat_recht(user, "jobs", "freigeben")}


def _liste(request, qs, vorlage, extra=None):
    status = request.GET.get("status", "")
    typ = request.GET.get("typ", "")
    if status in Job.Status.values:
        qs = qs.filter(status=status)
    if typ:
        qs = qs.filter(typ=typ)
    seite = Paginator(qs.select_related("erstellt_von"), SEITENGROESSE).get_page(request.GET.get("seite"))
    namen = {code: t.name for code, t in registry.alle().items()}
    for j in seite:
        j.typ_name = namen.get(j.typ, j.typ)
    kontext = {"seite": seite, "status": status, "typ": typ, "stati": Job.Status.choices,
               "typen": sorted(namen.items(), key=lambda x: x[1]), **_nav_rechte(request.user),
               "aufbewahrung": getattr(settings, "ERP_JOBS_AUFBEWAHRUNG_TAGE", 30)}
    kontext.update(extra or {})
    return render(request, vorlage, kontext)


@recht_erforderlich("jobs")
def liste(request):
    """Alle Aufträge mit Filter nach Status und Auftragsart – für Administratoren/Leitung."""
    zaehler = Job.objects.aggregate(
        wartend=Count("pk", filter=Q(status=Job.Status.WARTEND)),
        laeuft=Count("pk", filter=Q(status=Job.Status.LAEUFT)),
        fehler=Count("pk", filter=Q(status=Job.Status.FEHLER,
                                    beendet_am__gte=timezone.now() - timezone.timedelta(days=7))))
    return _liste(request, Job.objects.all(), "jobs/liste.html", {
        "zaehler": zaehler, "worker_status": queue.worker_status(),
        "worker": Worker.objects.filter(beendet=False).select_related("aktueller_job")[:10]})


@login_required
def meine(request):
    """Eigene Aufträge (z. B. Berichtsexporte) – ohne Modulrecht erreichbar."""
    return _liste(request, Job.objects.filter(erstellt_von=request.user), "jobs/meine.html")


def _job(request, pk):
    job = get_object_or_404(Job.objects.select_related("erstellt_von", "zeitplan", "erneut_von"), pk=pk)
    if not job.darf_sehen(request.user):
        raise PermissionDenied("Dieser Auftrag gehört einem anderen Benutzer.")
    return job


@login_required
def detail(request, pk):
    job = _job(request, pk)
    return render(request, "jobs/detail.html", {
        "job": job, "typ_name": registry.name(job.typ), "darf_steuern": job.darf_steuern(request.user),
        "darf_datei": job.darf_datei(request.user), "admin": hat_recht(request.user, "jobs"), "now": timezone.now()})


@require_POST
@login_required
def abbrechen(request, pk):
    job = _job(request, pk)
    if not job.darf_steuern(request.user):
        raise PermissionDenied("Kein Recht, diesen Auftrag zu steuern.")
    if not job.aktiv:
        messages.warning(request, "Der Auftrag ist bereits beendet.")
    else:
        job = queue.abbrechen(job)
        if job.status == Job.Status.ABGEBROCHEN:
            messages.success(request, "Auftrag abgebrochen.")
        else:
            messages.info(request, "Abbruch angefordert – der Auftrag stoppt beim nächsten Zwischenschritt.")
    return redirect("jobs:detail", job.pk)


@require_POST
@login_required
def erneut(request, pk):
    job = _job(request, pk)
    if not job.darf_steuern(request.user):
        raise PermissionDenied("Kein Recht, diesen Auftrag zu steuern.")
    try:
        neu = queue.erneut(job, request.user)
    except JobFehler as exc:
        messages.error(request, str(exc))
        return redirect("jobs:detail", job.pk)
    messages.success(request, f"Auftrag erneut eingereiht (#{neu.pk}).")
    return redirect("jobs:detail", neu.pk)


@login_required
def datei(request, pk):
    job = _job(request, pk)
    if not job.datei:
        raise Http404("Keine Ergebnisdatei vorhanden.")
    if not job.darf_datei(request.user):
        raise PermissionDenied("Die Ergebnisdatei steht nur dem Ersteller zur Verfügung.")
    try:
        fh = job.datei.open("rb")
    except FileNotFoundError as exc:
        raise Http404("Die Ergebnisdatei wurde bereits gelöscht.") from exc
    return FileResponse(fh, as_attachment=True, filename=job.dateiname or job.datei.name.rsplit("/", 1)[-1])


@recht_erforderlich("jobs", "freigeben")
def zeitplaene(request, pk=None):
    """Zeitpläne anzeigen, anlegen und bearbeiten."""
    obj = get_object_or_404(Zeitplan, pk=pk) if pk else None
    form = ZeitplanForm(request.POST or None, instance=obj)
    if request.method == "POST" and form.is_valid():
        z = form.save()
        messages.success(request, f"Zeitplan „{z.name}“ gespeichert.")
        return redirect("jobs:zeitplaene")
    plaene = list(Zeitplan.objects.select_related("letzter_job"))
    for z in plaene:
        z.typ_name = registry.name(z.typ)
    return render(request, "jobs/zeitplaene.html", {
        "plaene": plaene, "form": form, "obj": obj, "worker_status": queue.worker_status(),
        **_nav_rechte(request.user)})


@require_POST
@recht_erforderlich("jobs", "freigeben")
def zeitplan_jetzt(request, pk):
    z = get_object_or_404(Zeitplan, pk=pk)
    job, neu = queue.einreihen(z.typ, z.parameter, titel=z.name, zeitplan=z, eindeutig=f"zeitplan:{z.pk}",
                               benutzer=request.user, prioritaet=50)
    if neu:
        Zeitplan.objects.filter(pk=z.pk).update(letzter_job=job)
        messages.success(request, f"„{z.name}“ wurde eingereiht (#{job.pk}).")
    else:
        messages.info(request, f"„{z.name}“ wartet oder läuft bereits (#{job.pk}).")
    return redirect("jobs:detail", job.pk)
