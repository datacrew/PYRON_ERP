"""Adapter je Kanaltyp (Registry)."""
from .base import KanalAdapter, KanalFehler, RateLimitFehler, VerbindungsFehler, ZugangFehler  # noqa: F401

_ADAPTER = {}


def registrieren(cls):
    _ADAPTER[cls.typ] = cls
    return cls


def adapter_fuer(kanal, **kwargs):
    from . import amazon, ebay, rest, shopify  # noqa: F401  Registrierung

    cls = _ADAPTER.get(kanal.typ)
    if cls is None:
        raise KanalFehler(f"Für den Kanaltyp „{kanal.typ}“ ist kein Adapter vorhanden.")
    return cls(kanal, **kwargs)
