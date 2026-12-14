"""Freigabeprozess „vertraege.freigabe“ für apps.workflows (optionale Freigabekette, z. B. ab Jahreswert)."""

PROZESS = "vertraege.freigabe"


def _startbar(v):
    if v.status != "ENTWURF":
        return f"Vertrag ist {v.get_status_display().lower()} – nur Vertragsentwürfe können freigegeben werden."
    return None


def _ausfuehren(v, benutzer):
    from . import services

    return services.freigeben(v, benutzer)


def registrieren():
    from django.core.exceptions import ValidationError

    from apps.workflows.prozesse import Prozess, registrieren as reg

    from .models import VertragFehler

    reg(Prozess(
        code=PROZESS, name="Vertragsfreigabe", modell="vertraege.Vertrag", modul="vertraege", recht_start="anlegen",
        url_name="vertraege:detail", aktion_text="Vertrag freigeben (aktiv setzen)", betrag=lambda v: v.jahreswert,
        startbar=_startbar, ausfuehren=_ausfuehren, fehler=(ValidationError, VertragFehler),
        text=lambda v: f"{v.nummer} – {v.titel} ({v.partner_name})"))
