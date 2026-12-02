"""Auftragsarten der Workflows (Job-Queue): Fristüberwachung mit Eskalation bzw. Erinnerung."""
from apps.jobs.registry import jobtyp

from . import services


@jobtyp("workflows.eskalation", "Workflow-Fristen & Eskalation", max_versuche=1, sperre="workflows_eskalation",
        zeitplanbar=True,
        beschreibung="Eskaliert überfällige Freigabestufen an das hinterlegte Eskalationsziel bzw. erinnert die "
                     "Genehmiger (je Stufe einmal).")
def eskalation(k):
    erg = services.fristen_pruefen()
    return {"meldung": f"{erg['eskaliert']} Stufe(n) eskaliert, {erg['erinnert']} Erinnerung(en).", **erg}
