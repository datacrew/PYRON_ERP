"""Ereignis-Abonnements der Marktplatz-Anbindung."""
import logging

from apps.core.events import abonnieren

log = logging.getLogger(__name__)


@abonnieren("vertrieb.lieferung_gebucht")
def lieferung_gebucht(lieferung, benutzer=None, **kwargs):
    """Gebuchter Lieferschein zu einer Kanal-Bestellung → Versandmeldung anlegen (ggf. sofort einreihen).
    Ein Fehler hier darf die Warenausgangsbuchung nie verhindern."""
    from django.db import transaction

    from .abgleich import versandmeldung_anlegen

    try:
        with transaction.atomic():  # Sicherungspunkt: DB-Fehler hier lassen die Buchung intakt
            versandmeldung_anlegen(lieferung)
    except Exception:  # noqa: BLE001
        log.exception("Versandmeldung zu Lieferung %s konnte nicht angelegt werden", lieferung.pk)
