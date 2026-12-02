"""Ereignis-Abonnements des Moduls Lieferantenqualität.

* ``wareneingang.qs_entschieden`` mit Entscheid GESPERRT → automatisch eine Abweichung (Qualitätsmangel) anlegen,
  sofern ERP_LQ_AUTO_ABWEICHUNG aktiv ist und zur Position noch keine (nicht stornierte) Abweichung existiert.
"""
import logging

from django.conf import settings

from apps.core.events import abonnieren

logger = logging.getLogger("apps.qualitaet")


@abonnieren("wareneingang.qs_entschieden")
def qs_sperre_erfassen(position, entscheid, ruecksendung=False, benutzer=None, **kwargs):
    from apps.wareneingang.models import WEPosition

    from .models import Abweichung
    from .services import abweichung_anlegen

    if entscheid != WEPosition.QS.GESPERRT or not settings.ERP_LQ_AUTO_ABWEICHUNG:
        return None
    if Abweichung.objects.filter(we_position=position).exclude(status=Abweichung.Status.STORNIERT).exists():
        return None
    try:
        return abweichung_anlegen(
            we_position=position, titel=f"QS-Sperre {position.artikel.artikelnummer}: {position.qs_bemerkung}"[:200],
            art=Abweichung.Art.QUALITAET, schwere=Abweichung.Schwere.MITTEL, menge_betroffen=position.menge,
            forderung=Abweichung.Forderung.RUECKSENDUNG if ruecksendung else Abweichung.Forderung.ERSATZ,
            beschreibung=position.qs_bemerkung,
            sofortmassnahme="Ware an Lieferanten zurückgesendet" if ruecksendung else "Ware im Sperrbestand",
            benutzer=benutzer, automatisch=True)
    except Exception:  # Der QS-Entscheid selbst ist bereits gebucht – Fehler nur protokollieren
        logger.exception("Automatische Abweichung zur WE-Position %s konnte nicht angelegt werden", position.pk)
        return None
