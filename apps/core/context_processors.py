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
    return {"erp_module": sichtbar, "rechte": rechte, "mandant": mandant_kopfzeile(),
            "kennzahlen_minuten": max(1, kennzahlen_sekunden() // 60)}
