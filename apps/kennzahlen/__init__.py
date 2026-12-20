"""Kennzahlenbibliothek: ``from apps.kennzahlen import berechnen``; Filter: ``apps.kennzahlen.filter``."""


def berechnen(schluessel, f):
    from .registry import berechnen as _berechnen

    return _berechnen(schluessel, f)
