"""Benachrichtigungen der Workflows.

* Dashboard: Widget „Meine Freigaben“ und Sammelseite „Freigaben“ zeigen offene Aufgaben immer (ohne Konfiguration).
* E-Mail: über das Standard-Versandpostfach des Moduls ``postfach`` – nur wenn ein Postfach eingerichtet ist, der
  Empfänger eine E-Mail-Adresse hat und ``ERP_WORKFLOW_MAIL`` nicht abgeschaltet ist. Der Versand läuft nach dem
  Commit der Transaktion; Fehler werden protokolliert und brechen den Workflow nie ab.
"""
import logging

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import transaction
from django.urls import reverse
from django.utils import timezone

logger = logging.getLogger(__name__)


def _aktiv():
    """E-Mail eingeschaltet und ein Versandpostfach vorhanden (sonst nur Dashboard)."""
    if not getattr(settings, "ERP_WORKFLOW_MAIL", True) or "apps.postfach" not in settings.INSTALLED_APPS:
        return False
    from apps.postfach.models import Postfach

    return Postfach.objects.filter(aktiv=True, fuer_versand=True).exists()


def genehmiger(schritt, eskalation=False):
    """Benutzer, die den Schritt entscheiden können (inkl. aktiver Vertreter)."""
    from apps.core.permissions import hat_recht

    from .models import Genehmigerart

    User = get_user_model()
    aktiv = User.objects.filter(is_active=True)
    if eskalation:
        basis = set(aktiv.filter(pk=schritt.eskalation_benutzer_id)) if schritt.eskalation_benutzer_id else set()
        if schritt.eskalation_gruppe_id:
            basis |= set(aktiv.filter(groups=schritt.eskalation_gruppe_id))
    elif schritt.art == Genehmigerart.BENUTZER:
        basis = set(aktiv.filter(pk=schritt.benutzer_id))
    elif schritt.art == Genehmigerart.GRUPPE:
        basis = set(aktiv.filter(groups=schritt.gruppe_id))
    else:
        basis = {u for u in aktiv.exclude(email="") if hat_recht(u, schritt.modul, "freigeben")}
    heute = timezone.localdate()
    vertreter = set(aktiv.filter(workflow_vertritt__benutzer__in=basis, workflow_vertritt__aktiv=True,
                                 workflow_vertritt__von__lte=heute, workflow_vertritt__bis__gte=heute))
    instanz = schritt.instanz
    ausgeschlossen = {instanz.gestartet_von_id, instanz.ersteller_id} if instanz.definition.selbstfreigabe_verboten \
        else set()
    return sorted((u for u in basis | vertreter if u.pk not in ausgeschlossen), key=lambda u: u.pk)


def _link(pfad):
    basis = getattr(settings, "ERP_BASIS_URL", "") or ""
    return f"{basis.rstrip('/')}{pfad}"


def _senden(instanz_pk, empfaenger_ids, betreff, text, schritt_pk=None):
    """E-Mail versenden und im Protokoll vermerken (läuft nach dem Commit)."""
    from .models import Workflowinstanz, Workflowprotokoll

    User = get_user_model()
    empfaenger = list(User.objects.filter(pk__in=empfaenger_ids).exclude(email="").order_by("pk"))
    if not empfaenger:
        return False
    try:
        from apps.postfach.dienste import neue_message_id
        from apps.postfach.models import Postfach
        from apps.postfach.provider import AusgehendeMail, provider_fuer

        postfach = Postfach.standard_versand()
        if postfach is None:
            return False
        provider_fuer(postfach).senden(AusgehendeMail(
            an=[u.email for u in empfaenger], betreff=betreff, text=text,
            message_id=neue_message_id(postfach.absender_adresse)))
        ergebnis = "E-Mail an " + ", ".join(u.get_username() for u in empfaenger)
    except Exception as exc:  # Versandfehler dürfen den Workflow nie stören
        logger.warning("Workflow-Benachrichtigung fehlgeschlagen: %s", exc)
        ergebnis = f"E-Mail-Versand fehlgeschlagen: {exc}"
    Workflowprotokoll.objects.create(instanz=Workflowinstanz.objects.get(pk=instanz_pk), schritt_id=schritt_pk,
                                     aktion=Workflowprotokoll.Aktion.BENACHRICHTIGT, text=ergebnis[:1000],
                                     daten={"empfaenger": [u.pk for u in empfaenger]})
    return True


def _nach_commit(instanz, empfaenger, betreff, text, schritt=None):
    if not _aktiv() or not empfaenger:
        return
    ids = [u.pk for u in empfaenger]
    transaction.on_commit(lambda: _senden(instanz.pk, ids, betreff, text, getattr(schritt, "pk", None)),
                          robust=True)


def schritt_offen(schritt, erinnerung=False):
    if not _aktiv():
        return
    i = schritt.instanz
    frist = f"\nFällig bis: {timezone.localtime(schritt.faellig_am):%d.%m.%Y %H:%M}" if schritt.faellig_am else ""
    praefix = "Erinnerung: " if erinnerung else ""
    text = (f"Guten Tag,\n\n{'die Frist ist überschritten – ' if erinnerung else ''}"
            f"bitte entscheiden Sie über die Freigabe {i.nummer} ({i.prozess_text}).\n\n"
            f"Vorgang: {i.objekt_text}\nBetrag (netto): {i.betrag} €\nStufe: {schritt.name}{frist}\n"
            f"Antragsteller: {i.gestartet_von or '–'}\n"
            + (f"Begründung: {i.kommentar}\n" if i.kommentar else "")
            + f"\nZu Ihren Freigaben: {_link(reverse('workflows:index'))}\n\nPYRON ERP")
    _nach_commit(i, genehmiger(schritt), f"{praefix}Freigabe erbeten: {i.nummer} – {i.objekt_text}"[:200], text,
                 schritt)


def eskaliert(schritt):
    if not _aktiv():
        return
    i = schritt.instanz
    text = (f"Guten Tag,\n\ndie Freigabe {i.nummer} ({i.prozess_text}) wurde in der Stufe „{schritt.name}“ "
            f"nicht fristgerecht entschieden und an Sie eskaliert.\n\nVorgang: {i.objekt_text}\n"
            f"Betrag (netto): {i.betrag} €\n\nZu Ihren Freigaben: {_link(reverse('workflows:index'))}\n\nPYRON ERP")
    _nach_commit(i, genehmiger(schritt, eskalation=True), f"Eskalation: Freigabe {i.nummer}"[:200], text, schritt)


def abgeschlossen(instanz):
    if not _aktiv() or not instanz.gestartet_von_id:
        return
    ergebnis = instanz.get_status_display().lower()
    text = (f"Guten Tag,\n\nIhre Freigabeanforderung {instanz.nummer} ({instanz.prozess_text}) wurde {ergebnis}."
            f"\n\nVorgang: {instanz.objekt_text}\n\nDetails: "
            f"{_link(reverse('workflows:vorgang', args=[instanz.pk]))}\n\nPYRON ERP")
    _nach_commit(instanz, [instanz.gestartet_von], f"Freigabe {instanz.nummer} {ergebnis}"[:200], text)
