"""Registry der freigabefähigen Prozesse.

Ein Prozess beschreibt, wie das Workflow-Modul ein Fachobjekt sieht: Modell, Fachmodul, Betrag (netto),
Kostenstelle, ob ein Antrag gerade möglich ist, und welche bestehende Service-Aktion nach der Genehmigung ausgeführt
wird. Die Fachmodule rufen vor ihrer Aktion ``apps.workflows.sperre.pruefen(objekt, code)`` auf – ohne aktive
Definition bleibt alles wie bisher.

Neue Prozesse: ``registrieren(Prozess(...))`` – z. B. in der ``apps.py`` eines Moduls oder hier.
"""
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Callable

from django.apps import apps as django_apps
from django.urls import NoReverseMatch, reverse

NULL = Decimal("0.00")


@dataclass
class Prozess:
    code: str
    name: str
    modell: str                       # "app_label.Modell"
    modul: str                        # Rechte-Modul des Fachobjekts
    recht_start: str                  # Recht im Fachmodul, um eine Freigabe anzufordern
    url_name: str                     # Detailseite (args=[pk])
    aktion_text: str                  # was nach der Genehmigung ausgeführt wird
    betrag: Callable                  # objekt -> Decimal (netto)
    startbar: Callable                # objekt -> None | "Grund, warum kein Antrag möglich ist"
    ausfuehren: Callable              # (objekt, benutzer) -> objekt; führt die bestehende Aktion aus
    fehler: tuple = field(default_factory=tuple)   # Fachfehler der Ausführung (werden protokolliert)
    kostenstelle: Callable = lambda o: ""
    text: Callable = str
    ersteller_feld: str = "erstellt_von_id"

    def model(self):
        return django_apps.get_model(self.modell)

    def objekt(self, pk):
        return self.model().objects.filter(pk=pk).first()

    def url_fuer(self, pk):
        try:
            return reverse(self.url_name, args=[pk])
        except NoReverseMatch:
            return ""

    def ersteller_id(self, obj):
        return getattr(obj, self.ersteller_feld, None)


_REGISTRY = {}


def registrieren(p):
    _REGISTRY[p.code] = p
    return p


def holen(code):
    return _REGISTRY.get(code)


def alle():
    return dict(_REGISTRY)


def auswahl():
    return [(p.code, p.name) for p in sorted(_REGISTRY.values(), key=lambda p: p.name)]


def fuer_objekt(obj):
    """Prozess zu einem Modellobjekt (erster Treffer) – für die Statusanzeige auf Detailseiten."""
    label = obj._meta.label
    return next((p for p in _REGISTRY.values() if p.modell == label), None)


# ---------------------------------------------------------------- Bestellung (Einkauf)

def _bestellung_betrag(b):
    b.berechne_summen()   # Entwürfe tragen ggf. veraltete Summen – nicht speichern, nur rechnen
    return b.summe_netto


def _bestellung_startbar(b):
    if b.typ != b.Typ.BESTELLUNG:
        return "Anfragen benötigen keine Freigabe."
    if b.status != b.Status.ENTWURF:
        return "Nur Bestellentwürfe können zur Freigabe eingereicht werden."
    if not b.positionen.exists():
        return "Die Bestellung hat noch keine Positionen."
    return None


def _bestellung_ausfuehren(b, benutzer):
    from apps.einkauf import services

    return services.freigeben(b, benutzer)


def _bestellung_text(b):
    return f"Bestellentwurf #{b.pk} – {b.lieferant.name}" if not b.nummer else f"{b.nummer} – {b.lieferant.name}"


# ---------------------------------------------------------------- Eingangsrechnung (Fibu)

def _er_startbar(er):
    if er.status != er.Status.ERFASST:
        return "Nur erfasste (nicht gebuchte) Eingangsrechnungen können zur Freigabe eingereicht werden."
    if not er.positionen.exists():
        return "Die Eingangsrechnung hat keine Positionen."
    return None


def _er_ausfuehren(er, benutzer):
    from apps.fibu import services

    services.er_buchen(er, benutzer)
    return er


# ---------------------------------------------------------------- Rechnung im DMS

def _dms_betrag(d):
    from apps.dms import erkennung as E

    felder = (d.erkennung or {}).get("felder") or {}
    return E.feldwert(felder, "netto", "betrag") or E.feldwert(felder, "brutto", "betrag") or NULL


def _dms_startbar(d):
    from apps.dms import pruefung as P

    if not P.bearbeitbar(d):
        return "Nur erkannte, noch nicht verbuchte Eingangsrechnungen im DMS können eingereicht werden."
    return None


def _dms_ausfuehren(d, benutzer):
    from apps.dms import verbuchung

    verbuchung.verbuchen(d, benutzer)
    return d


def _dms_text(d):
    partner = d.partner.name if d.partner_id else "Lieferant noch offen"
    return f"{d.nummer} – {partner}"


# ---------------------------------------------------------------- Investition (Anlagen)

def _inv_startbar(inv):
    if inv.status != inv.Status.GEPLANT:
        return "Nur geplante Investitionen können zur Genehmigung eingereicht werden."
    return None


def _inv_ausfuehren(inv, benutzer):
    from apps.anlagen import services

    return services.investition_status(inv, "genehmigen", benutzer)


def _fehlerklassen(*pfade):
    """Fachfehler-Klassen lazy auflösen (Module sind ggf. nicht installiert)."""
    from importlib import import_module

    klassen = []
    for pfad in pfade:
        modul, name = pfad.rsplit(".", 1)
        try:
            klassen.append(getattr(import_module(modul), name))
        except (ImportError, AttributeError):
            continue
    return tuple(klassen)


def standard_registrieren():
    from django.core.exceptions import ValidationError

    basis = (ValidationError,)
    registrieren(Prozess(
        code="einkauf.bestellung", name="Bestellfreigabe", modell="einkauf.Bestellung", modul="einkauf",
        recht_start="aendern", url_name="einkauf:detail", aktion_text="Bestellung freigeben (Nummer vergeben)",
        betrag=_bestellung_betrag, startbar=_bestellung_startbar, ausfuehren=_bestellung_ausfuehren,
        text=_bestellung_text, fehler=basis + _fehlerklassen("apps.einkauf.models.EinkaufFehler",
                                                             "apps.core.nummernkreise.NummernkreisFehler")))
    registrieren(Prozess(
        code="fibu.eingangsrechnung", name="Rechnungsfreigabe (Fibu)", modell="fibu.Eingangsrechnung",
        modul="fibu", recht_start="anlegen", url_name="fibu:er", aktion_text="Eingangsrechnung buchen",
        betrag=lambda er: er.summe_netto, startbar=_er_startbar, ausfuehren=_er_ausfuehren,
        text=lambda er: f"{er.nummer} – {er.lieferant.name} (Re.-Nr. {er.rechnungsnummer})",
        ersteller_feld="erfasst_von_id",
        fehler=basis + _fehlerklassen("apps.fibu.services.FibuFehler", "apps.fibu.models.FibuFehler")))
    registrieren(Prozess(
        code="dms.rechnung", name="Rechnungsfreigabe (DMS)", modell="dms.Dokument", modul="dms",
        recht_start="aendern", url_name="dms:pruefen", aktion_text="Rechnung verbuchen und archivieren",
        betrag=_dms_betrag, startbar=_dms_startbar, ausfuehren=_dms_ausfuehren, text=_dms_text,
        fehler=basis + _fehlerklassen("apps.dms.services.DmsFehler")))
    registrieren(Prozess(
        code="anlagen.investition", name="Investitionsgenehmigung", modell="anlagen.Investition", modul="anlagen",
        recht_start="anlegen", url_name="anlagen:investition", aktion_text="Investition genehmigen",
        betrag=lambda inv: inv.planbetrag, startbar=_inv_startbar, ausfuehren=_inv_ausfuehren,
        kostenstelle=lambda inv: inv.kostenstelle or "", text=lambda inv: f"{inv.nummer} – {inv.titel}",
        fehler=basis + _fehlerklassen("apps.anlagen.models.AnlagenFehler", "apps.anlagen.services.AnlagenFehler")))


standard_registrieren()
