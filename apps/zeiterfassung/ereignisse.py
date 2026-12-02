"""Ereignis-Abonnements: Korrekturen und Nachträge an Zeitbuchungen landen im unveränderlichen Korrekturprotokoll."""
from apps.core.events import abonnieren


@abonnieren("bde.korrigiert")
def korrektur_protokollieren(objekt, art, aktion, mitarbeiter, vorher, nachher, grund, benutzer=None, **_):
    from .services import korrektur_protokollieren as protokollieren

    protokollieren(art=art, objekt_id=objekt.pk, aktion=aktion, mitarbeiter=mitarbeiter, vorher=vorher,
                   nachher=nachher, grund=grund, benutzer=benutzer)
