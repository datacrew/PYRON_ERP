from functools import cache

from .cache import kennzahlen_sekunden, stamm
from .models import Mandant
from .permissions import aktive_module, rechte_fuer


def mandant_kopfzeile():
    """Mandant für Kopfzeile/Menü aus dem Cache (Belege/PDFs/Exporte lesen ``Mandant.aktuell()`` immer live)."""
    return stamm("mandant", lambda: (Mandant.aktuell(),))[0]


def erp_kontext(request):
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        return {}
    rechte = rechte_fuer(user)
    sichtbar = [m for m in aktive_module() if "lesen" in rechte.get(m.code, set())]
    # Navigation nach Fachbereichen: erst beim Rendern des Seitenmenüs berechnet (Fragmente zahlen nichts)
    from .navigation import gruppen_bauen

    nav_gruppen = cache(lambda: gruppen_bauen(request, sichtbar))
    return {"erp_module": sichtbar, "nav_gruppen": nav_gruppen, "rechte": rechte, "mandant": mandant_kopfzeile(),
            "kennzahlen_minuten": max(1, kennzahlen_sekunden() // 60),
            # Mobile Leiste (Feature 15): Einträge nur bei passendem Recht, ohne zusätzliche Abfragen
            "darf_freigaben": any("freigeben" in a for a in rechte.values()),
            "darf_terminal": "lesen" in rechte.get("bde", set())}


def oberflaeche(request):
    """Eigenes CSS (auch für die Anmeldeseite, daher unabhängig von der Anmeldung) und WebSocket-Adresse."""
    from django.conf import settings

    from .oberflaeche import fuer_anfrage

    return {"eigenes_css_version": fuer_anfrage(request), "erp_ws_url": getattr(settings, "ERP_WS_URL", "")}
