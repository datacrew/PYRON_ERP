"""Dashboard-Widget der Kapazitätsplanung (Feature 8): Auslastung der Arbeitsplätze in den nächsten 14 Tagen."""
from datetime import timedelta

from django.utils import timezone

from apps.core.dashboard_widgets import _url
from apps.core.widgets import cached, widget

TAGE = 14
ANZEIGE_MAX = 8


@widget(code="kapazitaetsauslastung", titel="Kapazitätsauslastung", modul="produktion", typ="liste",
        groesse="mittel", icon="bi-bar-chart-steps", nachladen=True, abhaengig=("produktion", "stammdaten"),
        link="produktion:kapazitaet", template="produktion/widgets/kapazitaetsauslastung.html",
        beschreibung=f"Geplante Belastung je Arbeitsplatz gegen die Kapazität der nächsten {TAGE} Tage; "
                     "Überlast (> 100 %) wird rot hervorgehoben.")
def kapazitaetsauslastung(k):
    from . import planung

    def berechnen():
        von = timezone.localdate()
        d = planung.auslastung(von, von + timedelta(days=TAGE - 1))
        zeilen = [{"code": z["arbeitsplatz"].code, "name": z["arbeitsplatz"].bezeichnung,
                   "prozent": float(z["prozent"]) if z["prozent"] is not None else None,
                   "last_h": float(z["last_h"]), "kap_h": float(z["kap_h"]), "stufe": z["stufe"],
                   "ueberlast_tage": z["ueberlast_tage"], "pk": z["arbeitsplatz"].pk} for z in d["zeilen"]]
        zeilen.sort(key=lambda z: (-(z["prozent"] if z["prozent"] is not None else 1000 if z["last_h"] else -1)))
        g = d["gesamt"]
        return {"zeilen": zeilen, "anzahl": len(zeilen), "ueberlast": sum(1 for z in zeilen if z["stufe"] == "ueber"),
                "prozent": float(g["prozent"]) if g["prozent"] is not None else None, "stufe": g["stufe"]}

    wert, stand = cached(k, "kapazitaetsauslastung", berechnen)
    plantafel = _url("produktion:plantafel")
    for z in wert["zeilen"]:
        z["url"] = f"{plantafel}?arbeitsplatz={z['pk']}" if plantafel else ""
        z["breite"] = min(z["prozent"] or (100 if z["last_h"] else 0), 100)
    return {**wert, "zeilen": wert["zeilen"][:ANZEIGE_MAX], "tage": TAGE, "stand": stand,
            "alle_url": _url("produktion:kapazitaet")}
