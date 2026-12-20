"""Kennzahlenbibliothek: ``from apps.kennzahlen import berechnen, KennzahlFilter``."""


def berechnen(schluessel, f, cache=False, neu=False):
    from .registry import berechnen as _berechnen

    return _berechnen(schluessel, f, cache=cache, neu=neu)
