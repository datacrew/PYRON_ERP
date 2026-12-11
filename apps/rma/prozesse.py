"""Freigabeprozess „rma.genehmigung“ für apps.workflows (optionale Freigabekette, z. B. ab Warenwert)."""


def _startbar(r):
    if r.status != "ANGELEGT":
        return f"Retoure ist {r.get_status_display().lower()} – nur angelegte Retouren können genehmigt werden."
    return None


def _ausfuehren(r, benutzer):
    from . import services

    return services.genehmigen(r, benutzer)


def registrieren():
    from django.core.exceptions import ValidationError

    from apps.workflows.prozesse import Prozess, registrieren as reg

    from .models import RMAFehler
    from .services import PROZESS

    reg(Prozess(
        code=PROZESS, name="Retourengenehmigung (RMA)", modell="rma.Rueckgabe", modul="rma", recht_start="anlegen",
        url_name="rma:detail", aktion_text="Retoure genehmigen", betrag=lambda r: r.warenwert, startbar=_startbar,
        ausfuehren=_ausfuehren, fehler=(ValidationError, RMAFehler),
        text=lambda r: f"{r.nummer} – {r.kunde.name}"))
