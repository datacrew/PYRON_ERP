from django.contrib import messages
from django.db import transaction
from django.db.models import ProtectedError
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.core.permissions import hat_recht, recht_erforderlich

from . import dienste
from .forms import PostfachForm, TestForm
from .models import Postfach

M = "postfach"
GRUPPEN = [
    ("Allgemein", "", ["name", "mandant", "anbindung", "aktiv", "fuer_versand", "fuer_empfang", "standard"]),
    ("Absender", "", ["absender_adresse", "absender_name", "antwort_an", "bcc_kopie"]),
    ("SMTP (Versand)", "Port 587 mit STARTTLS oder 465 mit SSL/TLS. Benutzer/Passwort gelten auch für IMAP, "
                       "sofern dort nichts Abweichendes eingetragen ist.",
     ["smtp_host", "smtp_port", "smtp_sicherheit", "benutzer", "passwort"]),
    ("IMAP (Empfang)", "", ["imap_host", "imap_port", "imap_sicherheit", "imap_benutzer", "imap_passwort"]),
    ("Microsoft 365 (Graph-API)", "App-Registrierung in Microsoft Entra ID mit den Anwendungsberechtigungen "
                                  "Mail.Send und Mail.ReadWrite (Administratorzustimmung) – siehe Installationsanleitung.",
     ["tenant_id", "client_id", "client_secret", "graph_postfach"]),
    ("Zugangsdaten aus der Umgebung", "Empfohlen für Produktivsysteme: das Geheimnis steht dann nur in der .env bzw. "
                                      "einer Secret-Datei.", ["geheimnis_env", "geheimnisse_loeschen"]),
    ("Abruf ins DMS", "", ["ordner", "zielordner", "fehlerordner", "empfang_art", "absender_filter", "max_mails",
                           "timeout"]),
]


@recht_erforderlich(M)
def index(request):
    return redirect("postfach:postfaecher")


# ------------------------------------------------------------------ Postfächer

@recht_erforderlich(M)
def postfaecher(request):
    return render(request, "postfach/postfaecher.html", {
        "postfaecher": Postfach.objects.select_related("mandant"), "aktiv": "postfaecher",
        "darf_einrichten": hat_recht(request.user, M, "freigeben"), "testform": TestForm()})


def _speichern(request, postfach):
    form = PostfachForm(request.POST or None, instance=postfach)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            if form.cleaned_data.get("standard"):
                Postfach.objects.exclude(pk=postfach.pk).filter(standard=True).update(standard=False)
            pf = form.save()
        messages.success(request, f"Postfach „{pf.name}“ gespeichert.")
        return redirect("postfach:postfaecher")
    gruppen = [(titel, hinweis, [form[f] for f in felder]) for titel, hinweis, felder in GRUPPEN]
    return render(request, "postfach/postfach_form.html", {"form": form, "postfach": postfach, "gruppen": gruppen,
                                                           "aktiv": "postfaecher"})


@recht_erforderlich(M, "freigeben")
def postfach_neu(request):
    return _speichern(request, Postfach())


@recht_erforderlich(M, "freigeben")
def postfach_bearbeiten(request, pk):
    return _speichern(request, get_object_or_404(Postfach, pk=pk))


@require_POST
@recht_erforderlich(M, "loeschen")
def postfach_loeschen(request, pk):
    pf = get_object_or_404(Postfach, pk=pk)
    try:
        pf.delete()
        messages.info(request, f"Postfach „{pf.name}“ gelöscht.")
    except ProtectedError:
        pf.aktiv = False
        pf.save(update_fields=["aktiv"])
        messages.warning(request, f"„{pf.name}“ wird im Versandprotokoll verwendet und wurde deaktiviert statt "
                                  "gelöscht.")
    return redirect("postfach:postfaecher")


@require_POST
@recht_erforderlich(M, "freigeben")
def postfach_test(request, pk):
    pf = get_object_or_404(Postfach, pk=pk)
    form = TestForm(request.POST)
    testmail = form.cleaned_data.get("testmail_an") if form.is_valid() else ""
    ergebnisse = dienste.verbindung_testen(pf, testmail_an=testmail, benutzer=request.user)
    for e in ergebnisse:
        (messages.success if e.ok else messages.error)(request, f"{e.bereich}: {e.meldung}")
    return redirect("postfach:postfaecher")
