"""Reine Rechenformeln der Kennzahlenbibliothek (ohne Datenbankzugriff).

Diese Funktionen sind die einzige Stelle, an der Quoten und Fortschritte gerechnet werden. Fachmodule
(z. B. ``Fertigungsauftrag.fortschritt_prozent``, Bericht ``produktion.ausschuss``, Management-Cockpit) verwenden sie,
damit Dashboard, Bericht und Kennzahlenseite dieselbe Zahl zeigen.

Grundsatz: Ist der Nenner 0 oder fehlt ein Wert, liefern die Formeln ``None`` – niemals stillschweigend 0.
"""
from decimal import Decimal

NULL = Decimal(0)
HUNDERT = Decimal(100)


def _dec(wert):
    if wert is None:
        return None
    return wert if isinstance(wert, Decimal) else Decimal(str(wert))


def quote(teil, gesamt):
    """Anteil in Prozent (ungerundet) oder ``None``, wenn ``gesamt`` fehlt oder 0 ist."""
    teil, gesamt = _dec(teil), _dec(gesamt)
    if teil is None or not gesamt:
        return None
    return teil / gesamt * HUNDERT


def ausschussquote(gut, ausschuss):
    """Ausschussquote in % = Ausschuss / (Gut + Ausschuss) × 100; Nacharbeit zählt nicht als Ausschuss."""
    gut, ausschuss = _dec(gut) or NULL, _dec(ausschuss) or NULL
    return quote(ausschuss, gut + ausschuss)


def fortschritt(gut, menge):
    """Mengenfortschritt in % = min(Gutmenge / Auftragsmenge × 100, 100); ``None`` bei Auftragsmenge 0."""
    wert = quote(gut, menge)
    return None if wert is None else min(wert, HUNDERT)


def runden(wert, stellen=1):
    """Rundet wie die bestehenden Berichte (``Decimal.quantize`` mit Standardkontext); ``None`` bleibt ``None``."""
    if wert is None:
        return None
    return _dec(wert).quantize(Decimal(1).scaleb(-stellen))
