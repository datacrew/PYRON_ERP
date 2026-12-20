"""Management-Cockpit: KPI-Kacheln und Diagrammdaten – jeweils nur bei Leserecht auf das Quellmodul."""
from datetime import date, timedelta
from decimal import Decimal

from django.utils import timezone

from apps.core.permissions import hat_recht

from .export import formatieren

NULL = Decimal(0)


def _vorjahr(d):
    try:
        return d.replace(year=d.year - 1)
    except ValueError:  # 29.02.
        return d.replace(year=d.year - 1, day=28)


def _veraenderung(aktuell, vorher):
    if not vorher:
        return None
    return ((aktuell - vorher) / abs(vorher) * 100).quantize(Decimal("0.1"))


def _kachel(name, wert, typ="geld", vergleich=None, hinweis="", stufe="", icon="bi-graph-up"):
    return {"name": name, "wert": wert, "text": formatieren(wert, typ) if wert is not None else "–",
            "vergleich": vergleich, "vergleich_text": formatieren(vergleich, "prozent") if vergleich is not None else "",
            "hinweis": hinweis, "stufe": stufe, "icon": icon}


def _k_vertrieb(heute):
    from apps.vertrieb import berichte as V

    monat_start, jahr_start = heute.replace(day=1), date(heute.year, 1, 1)
    um, um_vj, uj, uj_vj = V.umsatz_summen([(monat_start, heute), (_vorjahr(monat_start), _vorjahr(heute)),
                                             (jahr_start, heute), (_vorjahr(jahr_start), _vorjahr(heute))])
    return [_kachel("Umsatz Monat", um, vergleich=_veraenderung(um, um_vj), hinweis="ggü. Vorjahresmonat",
                    icon="bi-currency-euro"),
            _kachel("Umsatz Jahr (kumuliert)", uj, vergleich=_veraenderung(uj, uj_vj), hinweis="ggü. Vorjahr",
                    icon="bi-calendar3"),
            _kachel("Auftragseingang Monat", V.auftragseingang(monat_start, heute), icon="bi-inbox"),
            _kachel("Auftragsbestand", V.auftragsbestand_wert(), icon="bi-list-check")]


def _k_lager(heute):
    from apps.lager.berichte import lagerwert

    return [_kachel("Lagerwert", lagerwert(), icon="bi-box-seam")]


def _k_fibu(heute):
    from apps.fibu.views import kennzahlen_dashboard

    f = kennzahlen_dashboard()
    return [_kachel("Offene Forderungen", f["debitoren"], icon="bi-arrow-down-left-circle"),
            _kachel("Offene Verbindlichkeiten", f["kreditoren"], icon="bi-arrow-up-right-circle"),
            _kachel("Überfällige Forderungen", f["deb_ueberfaellig"], hinweis=f"{f['deb_ueberfaellig_n']} Posten",
                    stufe="danger" if f["deb_ueberfaellig"] else "", icon="bi-exclamation-triangle"),
            _kachel("Liquidität (Bank)", f["liquiditaet"], stufe="danger" if f["liquiditaet"] < 0 else "",
                    icon="bi-bank")]


def _k_produktion(heute):
    from apps.kennzahlen import berechnen
    from apps.kennzahlen.ergebnis import Status
    from apps.kennzahlen.filter import KennzahlFilter
    from apps.produktion import berichte as P

    von = heute - timedelta(days=30)
    # Ausschussquote aus der Kennzahlenbibliothek (A1): gleiche Filter → gleiche Zahl wie auf der Kennzahlenseite
    e = berechnen("ausschussquote", KennzahlFilter(von=von, bis=heute, stichtag=heute))
    quote = e.wert if e.anzeigbar else None
    hinweis = "letzte 30 Tage" + {Status.VERALTET: " · veraltet", Status.ZU_WENIG_DATEN: " · zu wenig Daten",
                                  Status.FEHLER: " · Fehler"}.get(e.status, "")
    return [_kachel("Leistungsgrad Produktion", P.leistungsgrad_gesamt(von, heute), "prozent",
                    hinweis="letzte 30 Tage", icon="bi-speedometer"),
            _kachel("Ausschussquote", quote, "prozent", hinweis=hinweis,
                    stufe="warning" if quote and quote > 3 else "", icon="bi-x-octagon")]


def _d_vertrieb(heute):
    from apps.vertrieb import berichte as V

    monate = []
    m = date(heute.year, heute.month, 1)
    for _ in range(12):
        monate.insert(0, m)
        m = date(m.year - (m.month == 1), (m.month - 2) % 12 + 1, 1)
    je_monat = V.umsatz_je_monat(monate[0], heute)  # eine Abfrage statt zwölf
    top = V.top_kunden(heute - timedelta(days=365), heute)
    return {"umsatz": {"labels": [m.strftime("%m/%Y") for m in monate],
                       "werte": [float(je_monat.get(m, NULL)) for m in monate]},
            "top_kunden": {"labels": [z["kunde"] for z in top], "werte": [float(z["umsatz"]) for z in top]}}


def _d_fibu(heute):
    from apps.fibu.berichte import RASTER, altersstruktur

    a = altersstruktur("D", heute)
    return {"op_alter": {"labels": [label for _, label, *_ in RASTER], "werte": [float(a[k]) for k, *_ in RASTER]}}


KACHELN = [("vertrieb", _k_vertrieb), ("lager", _k_lager), ("fibu", _k_fibu), ("produktion", _k_produktion)]
DIAGRAMME = [("vertrieb", _d_vertrieb), ("fibu", _d_fibu)]


def _bloecke(art, bloecke, user, heute, cache, neu=False):
    """Je Modul-Block berechnen bzw. aus dem Kennzahlen-Cache holen (gemeinsam für alle berechtigten Benutzer)."""
    from apps.core.cache import kennzahl

    for modul, berechnen in bloecke:
        if hat_recht(user, modul):
            if cache:
                yield kennzahl(f"cockpit:{art}:{modul}:{heute.isoformat()}", lambda: berechnen(heute), neu=neu)
            else:
                yield berechnen(heute), timezone.now()


def cockpit(user, heute=None, neu=False):
    """Kacheln, Diagramme und ältester Berechnungszeitpunkt („Stand“) für das Management-Cockpit."""
    heute = heute or timezone.localdate()
    k = list(_bloecke("kacheln", KACHELN, user, heute, True, neu))
    d = list(_bloecke("diagramme", DIAGRAMME, user, heute, True, neu))
    diagr = {}
    for wert, _ in d:
        diagr.update(wert)
    zeiten = [s for _, s in k + d]
    return [x for wert, _ in k for x in wert], diagr, (min(zeiten) if zeiten else None)


def kacheln(user, heute=None, cache=True):
    heute = heute or timezone.localdate()
    return [k for wert, _ in _bloecke("kacheln", KACHELN, user, heute, cache) for k in wert]


def diagramme(user, heute=None, cache=True):
    heute = heute or timezone.localdate()
    d = {}
    for wert, _ in _bloecke("diagramme", DIAGRAMME, user, heute, cache):
        d.update(wert)
    return d
