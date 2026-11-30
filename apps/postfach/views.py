from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import ProtectedError, Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.core.permissions import hat_recht, recht_erforderlich

from . import dienste
from . import versand as V
from .forms import PostfachForm, TestForm, VersandForm, VorlageForm
from .models import EmailVorlage, Postfach, Versand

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
    return redirect("postfach:protokoll")


# ------------------------------------------------------------------ Postfächer

@recht_erforderlich(M)
def postfaecher(request):
    return render(request, "postfach/postfaecher.html", {
        "postfaecher": Postfach.objects.select_related("mandant"), "aktiv": "postfaecher",
        "darf_einrichten": hat_recht(request.user, M, "freigeben"), "testform": TestForm(),
        "darf_abrufen": hat_recht(request.user, M, "freigeben") and hat_recht(request.user, "dms", "anlegen")})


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


@require_POST
@recht_erforderlich(M, "freigeben")
def postfach_abruf(request, pk):
    """Belegempfang sofort ausführen (sonst per Timer: manage.py dms_mailabruf)."""
    from apps.dms import mailabruf

    if not hat_recht(request.user, "dms", "anlegen"):
        raise PermissionDenied
    pf = get_object_or_404(Postfach, pk=pk)
    try:
        erg = mailabruf.abrufen(mailabruf.konfiguration_postfach(pf), verarbeiten=False)
    except mailabruf.MailabrufFehler as exc:
        messages.error(request, f"Abruf {pf.name}: {exc}")
        return redirect("postfach:postfaecher")
    for m in erg.meldungen:
        messages.warning(request, m)
    messages.success(request, f"Abruf {pf.name}: {erg.mails} Mail(s), {erg.uebernommen} übernommen "
                              f"({erg.dokumente} Dokumente), {erg.doppelt} bereits bekannt, {erg.ohne_anhang} ohne "
                              f"Anhang, {erg.fehler} Fehler. Texterkennung folgt im nächsten Verarbeitungslauf.")
    return redirect("postfach:postfaecher")


# ------------------------------------------------------------------ Belegversand

def _quelle_oder_404(request, art, pk):
    try:
        q = V.quelle(art, pk)
    except (LookupError, ValueError) as exc:
        raise Http404 from exc
    if not q.darf_lesen(request.user):
        raise PermissionDenied("Kein Leserecht für diesen Beleg.")
    return q


@recht_erforderlich(M, "anlegen")
def senden(request, art, pk):
    """Formular „Per E-Mail senden“ mit Vorschlag aus Vorlage und Stammdaten."""
    q = _quelle_oder_404(request, art, pk)
    if q.sperrgrund:
        messages.error(request, q.sperrgrund)
        return redirect(q.detail_url)
    vorschlag = V.vorschlag(q, request.user)
    form = VersandForm(request.POST or None, initial={k: vorschlag[k] for k in
                                                      ("postfach", "an", "cc", "bcc", "betreff", "text")})
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        try:
            v = V.senden(q, d["an"], d["betreff"], d["text"], benutzer=request.user, cc=d["cc"], bcc=d["bcc"],
                         postfach=d["postfach"])
        except V.VersandFehler as exc:
            messages.error(request, str(exc))
        else:
            if v.status == Versand.Status.GESENDET:
                messages.success(request, f"{q.belegart_text} {q.nummer} an {v.an} gesendet.")
            else:
                messages.error(request, f"Versand fehlgeschlagen: {v.fehler}")
            return redirect(q.detail_url)
    anhaenge_hinweis = "ZUGFeRD-PDF (EN 16931)" if q.belegart in ("RECHNUNG", "GUTSCHRIFT") else "PDF"
    return render(request, "postfach/senden.html", {
        "q": q, "form": form, "vorschlag": vorschlag, "anhang": anhaenge_hinweis,
        "protokoll": V.protokoll_fuer(q.objekt)[:20], "platzhalter": V.PLATZHALTER, "aktiv": "protokoll"})


@recht_erforderlich(M)
def protokoll(request):
    qs = Versand.objects.select_related("postfach", "partner")
    status, suche = request.GET.get("status", ""), request.GET.get("q", "").strip()
    if status:
        qs = qs.filter(status=status)
    if suche:
        qs = qs.filter(Q(belegnummer__icontains=suche) | Q(an__icontains=suche) | Q(betreff__icontains=suche)
                       | Q(partner__name__icontains=suche) | Q(message_id__icontains=suche)
                       | Q(sammelversand__icontains=suche))
    seite = Paginator(qs, 50).get_page(request.GET.get("seite"))
    return render(request, "postfach/protokoll.html", {
        "seite": seite, "status": status, "q": suche, "stati": Versand.Status.choices, "aktiv": "protokoll",
        "n_fehler": V.offene_wiederholungen(max_versuche=99, wartezeit_min=0).count()})


@recht_erforderlich(M)
def versand_detail(request, pk):
    v = get_object_or_404(Versand.objects.select_related("postfach", "partner", "wiederholung_von", "benutzer"),
                          pk=pk)
    kette = []
    vorgaenger = v.wiederholung_von
    while vorgaenger:
        kette.append(vorgaenger)
        vorgaenger = vorgaenger.wiederholung_von
    nachfolger = Versand.objects.filter(wiederholung_von=v).first()
    try:
        q = V.quelle_fuer(v.objekt_typ.get_object_for_this_type(pk=v.objekt_id))
    except Exception:  # noqa: BLE001 – Quellobjekt nicht mehr vorhanden
        q = None
    return render(request, "postfach/versand_detail.html", {
        "v": v, "kette": kette, "nachfolger": nachfolger, "q": q, "aktiv": "protokoll",
        "darf_wiederholen": v.wiederholbar and hat_recht(request.user, M, "anlegen")
        and (q is None or q.darf_lesen(request.user))})


@require_POST
@recht_erforderlich(M, "anlegen")
def versand_wiederholen(request, pk):
    v = get_object_or_404(Versand, pk=pk)
    q = V.quelle_fuer(v.objekt_typ.get_object_for_this_type(pk=v.objekt_id))
    if not q.darf_lesen(request.user):
        raise PermissionDenied
    try:
        neu = V.wiederholen(v, request.user)
    except V.VersandFehler as exc:
        messages.error(request, str(exc))
        return redirect("postfach:versand", pk)
    if neu.status == Versand.Status.GESENDET:
        messages.success(request, f"Wiederholung erfolgreich: {neu.belegnummer} an {neu.an} gesendet.")
    else:
        messages.error(request, f"Wiederholung fehlgeschlagen: {neu.fehler}")
    return redirect("postfach:versand", neu.pk)


@require_POST
@recht_erforderlich(M, "anlegen")
def mahnlauf_senden(request, pk):
    from apps.fibu.models import Mahnlauf

    if not hat_recht(request.user, "fibu_mahnwesen"):
        raise PermissionDenied
    lauf = get_object_or_404(Mahnlauf, pk=pk)
    if lauf.status != Mahnlauf.Status.AUSGEFUEHRT:
        messages.error(request, "Mahnungen können erst nach dem Ausführen des Mahnlaufs versendet werden.")
        return redirect("fibu:mahnlauf", pk)
    erg = V.mahnlauf_versenden(lauf, request.user)
    (messages.success if not erg.fehler else messages.warning)(request, f"Sammelversand {lauf.nummer}: "
                                                                        f"{erg.zusammenfassung()}.")
    for q, fehler in erg.fehler:
        messages.error(request, f"{q.nummer} ({q.partner}): {fehler}")
    for q in erg.ohne_adresse:
        messages.warning(request, f"{q.partner}: keine E-Mail-Adresse hinterlegt – bitte per Post versenden.")
    return redirect("fibu:mahnlauf", pk)


# ------------------------------------------------------------------ Vorlagen

@recht_erforderlich(M)
def vorlagen(request):
    return render(request, "postfach/vorlagen.html", {
        "vorlagen": EmailVorlage.objects.select_related("postfach"), "aktiv": "vorlagen",
        "darf_aendern": hat_recht(request.user, M, "aendern"), "platzhalter": V.PLATZHALTER})


def _vorlage_speichern(request, vorlage):
    form = VorlageForm(request.POST or None, instance=vorlage)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, f"Vorlage „{form.instance}“ gespeichert.")
        return redirect("postfach:vorlagen")
    return render(request, "postfach/vorlage_form.html", {"form": form, "vorlage": vorlage, "aktiv": "vorlagen",
                                                          "platzhalter": V.PLATZHALTER})


@recht_erforderlich(M, "aendern")
def vorlage_neu(request):
    return _vorlage_speichern(request, EmailVorlage())


@recht_erforderlich(M, "aendern")
def vorlage_bearbeiten(request, pk):
    return _vorlage_speichern(request, get_object_or_404(EmailVorlage, pk=pk))


@require_POST
@recht_erforderlich(M, "loeschen")
def vorlage_loeschen(request, pk):
    vorlage = get_object_or_404(EmailVorlage, pk=pk)
    vorlage.delete()
    messages.info(request, f"Vorlage „{vorlage}“ gelöscht.")
    return redirect("postfach:vorlagen")
