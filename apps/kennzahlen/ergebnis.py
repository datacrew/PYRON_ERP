"""Ergebnisobjekt einer Kennzahlberechnung: immer Wert, Datenstand und Status."""
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal

from django.db import models
from django.utils import timezone


class Status(models.TextChoices):
    GUELTIG = "GUELTIG", "gültig"
    ZU_WENIG_DATEN = "ZU_WENIG_DATEN", "zu wenig Daten"
    VERALTET = "VERALTET", "veraltet"
    FEHLER = "FEHLER", "Fehler"


#: Bootstrap-Farbe je Status (Oberfläche)
STATUS_STUFE = {Status.GUELTIG: "success", Status.ZU_WENIG_DATEN: "secondary", Status.VERALTET: "warning",
                Status.FEHLER: "danger"}


def _json(wert):
    if isinstance(wert, Decimal):
        return str(wert)
    if isinstance(wert, datetime):
        return timezone.localtime(wert).isoformat()
    if isinstance(wert, dict):
        return {k: _json(v) for k, v in wert.items()}
    if isinstance(wert, (list, tuple)):
        return [_json(v) for v in wert]
    return wert


@dataclass(frozen=True)
class Ergebnis:
    """Ergebnis einer Kennzahl.

    * ``wert``       – Decimal (gerundet) oder ``None`` bei „zu wenig Daten“ und „Fehler“ – nie ersatzweise 0
    * ``status``     – ``Status``; bei „veraltet“ bleibt der Wert sichtbar, ist aber markiert
    * ``datenstand`` – Zeitpunkt des jüngsten einbezogenen Datensatzes (``None``, wenn keine Daten)
    * ``basis``      – Anzahl der einbezogenen Datensätze (Rückmeldungen bzw. Aufträge)
    * ``berechnet_am`` – Zeitpunkt der Berechnung (nicht Teil des Vergleichs, siehe ``vergleichswert``)
    """

    schluessel: str
    name: str
    einheit: str
    wert: Decimal | None
    status: str
    datenstand: datetime | None
    basis: int
    mindestdatenbasis: int
    filter: dict
    hinweise: tuple = ()
    details: dict = field(default_factory=dict)
    berechnet_am: datetime | None = None

    @property
    def status_text(self):
        return Status(self.status).label

    @property
    def stufe(self):
        return STATUS_STUFE[Status(self.status)]

    @property
    def anzeigbar(self):
        """Wert darf angezeigt werden (gültig oder – markiert – veraltet)."""
        return self.wert is not None and self.status in (Status.GUELTIG, Status.VERALTET)

    def vergleichswert(self):
        """Alles außer ``berechnet_am`` – gleiche Filter + gleicher Datenstand ⇒ gleicher Vergleichswert."""
        d = self.als_dict()
        d.pop("berechnet_am")
        return d

    def als_dict(self):
        return {
            "schluessel": self.schluessel, "name": self.name, "einheit": self.einheit, "wert": _json(self.wert),
            "status": self.status, "status_text": self.status_text, "datenstand": _json(self.datenstand),
            "basis": self.basis, "mindestdatenbasis": self.mindestdatenbasis, "filter": dict(self.filter),
            "hinweise": list(self.hinweise), "details": _json(self.details),
            "berechnet_am": _json(self.berechnet_am),
        }
