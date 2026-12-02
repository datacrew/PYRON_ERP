"""Freigabesperre für die Fachmodule.

Die Fachservices (Bestellung freigeben, Eingangsrechnung buchen, DMS-Rechnung verbuchen, Investition genehmigen)
rufen vor ihrer Aktion ``pruefen(objekt, prozesscode, FehlerKlasse)`` auf:

* keine aktive Workflow-Definition für Prozess/Betrag/Kostenstelle → nichts passiert (bisheriges Verhalten),
* Aktion läuft aus einem genehmigten Workflow heraus (``ausfuehrung()``) → erlaubt,
* genehmigter, noch nicht ausgeführter Vorgang vorhanden (manuelle Ausführung) → erlaubt und als ausgeführt
  vermerkt (in derselben Transaktion – schlägt die Aktion fehl, wird auch der Vermerk zurückgerollt),
* sonst → Fachfehler mit Hinweis auf „Freigabe anfordern“.
"""
from contextlib import contextmanager
from contextvars import ContextVar

from django.utils import timezone

_AUSFUEHRUNG = ContextVar("workflow_ausfuehrung", default=False)


@contextmanager
def ausfuehrung():
    """Aktion wird aus einem genehmigten Workflow (oder einem übergeordneten, bereits gesperrten Prozess) ausgeführt."""
    token = _AUSFUEHRUNG.set(True)
    try:
        yield
    finally:
        _AUSFUEHRUNG.reset(token)


def in_ausfuehrung():
    return _AUSFUEHRUNG.get()


def pruefen(obj, code, fehler=Exception, benutzer=None):
    if in_ausfuehrung():
        return
    from . import services
    from .models import Workflowinstanz, Workflowprotokoll
    from .prozesse import holen

    prozess = holen(code)
    if prozess is None:
        return
    definition = services.definition_fuer(prozess, obj)
    if definition is None:
        return
    instanzen = services.instanzen_fuer(obj).filter(prozess=code)
    genehmigt = instanzen.filter(status=Workflowinstanz.Status.GENEHMIGT, ausgefuehrt_am__isnull=True).first()
    if genehmigt is not None:
        betrag = services.betrag_von(prozess, obj)
        if betrag > genehmigt.betrag:
            raise fehler(f"Der Betrag wurde nach der Genehmigung ({genehmigt.nummer}) erhöht – bitte die Freigabe "
                         "erneut anfordern.")
        Workflowinstanz.objects.filter(pk=genehmigt.pk).update(ausgefuehrt_am=timezone.now(), ausfuehrung_fehler="")
        Workflowprotokoll.objects.create(
            instanz=genehmigt, aktion=Workflowprotokoll.Aktion.AUSGEFUEHRT,
            benutzer=benutzer if getattr(benutzer, "pk", None) else None,
            text=f"{prozess.aktion_text} manuell nach Genehmigung ausgeführt.")
        return
    laufend = instanzen.filter(status=Workflowinstanz.Status.LAEUFT).first()
    if laufend is not None:
        raise fehler(f"Freigabe läuft noch ({laufend.nummer}) – die Aktion ist erst nach der Genehmigung möglich.")
    raise fehler(f"Freigabe erforderlich: „{definition.name}“ – bitte über „Freigabe anfordern“ einreichen.")
