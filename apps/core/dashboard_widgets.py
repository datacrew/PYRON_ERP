"""Mitgelieferte Dashboard-Widgets (Startumfang Feature 14), gegliedert nach Fachmodul.

Weitere Widgets kann jedes Modul in ``<app>/dashboard_widgets.py`` registrieren (siehe ``apps/core/widgets.py``).
Gecacht werden ausschließlich Zähler und Summen (``cached``); Belege und benutzerbezogene Listen sind ``live``.
"""
from dataclasses import replace
from datetime import timedelta

from django.urls import NoReverseMatch, reverse
from django.utils import timezone

from .permissions import hat_recht
from .widgets import cached, widget


def _url(name, *args, query=""):
    try:
        return reverse(name, args=args) + (f"?{query}" if query else "")
    except NoReverseMatch:
        return ""


def _geld(wert):
    from apps.reporting.export import formatieren

    return formatieren(wert, "geld") if wert is not None else "–"


def _zahl(wert):
    from apps.reporting.export import formatieren

    return formatieren(wert, "menge" if not isinstance(wert, int) else "zahl") if wert is not None else "–"


def _kachel(name, text, icon="bi-graph-up", hinweis="", stufe="", url="", vergleich=None, vergleich_text=""):
    return {"name": name, "text": text, "icon": icon, "hinweis": hinweis, "stufe": stufe, "url": url,
            "vergleich": vergleich, "vergleich_text": vergleich_text}


def _tageswert(k, code, berechnen):
    """Wie ``cached``, aber nach Mitternacht sofort neu (Werte „heute“)."""
    heute = timezone.localdate()
    wert, stand = cached(k, code, lambda: {"datum": heute, **berechnen(heute)})
    if wert["datum"] != heute:
        wert, stand = cached(replace(k, neu=True), code, lambda: {"datum": heute, **berechnen(heute)})
    return wert, stand


# ------------------------------------------------------------------ Übergreifend

@widget(code="kennzahlen", titel="Kennzahlen-Übersicht", modul="", typ="kpi", groesse="gross", icon="bi-speedometer",
        template="core/widgets/kennzahlen.html",
        oder_module=("stammdaten", "belege", "einkauf", "wareneingang", "lager", "produktion", "fibu"),
        beschreibung="Wichtige Zähler und Summen aller Module, für die Sie Leserechte haben.")
def kennzahlen(k):
    from .views import _dashboard_kennzahlen

    werte, stand = _dashboard_kennzahlen(k.user, neu=k.neu)
    return {"kennzahlen": werte, "stand": stand}


@widget(code="module", titel="Module", modul="", typ="schnellzugriff", groesse="gross", icon="bi-grid-3x3-gap",
        beschreibung="Kacheln aller Module, die für Sie freigegeben sind.")
def module(k):
    from .context_processors import erp_kontext
    from .views import _modul_url

    return {"kacheln": [{"modul": m, "url": _modul_url(m)} for m in erp_kontext(k.request).get("erp_module", [])]}


SCHNELL = [  # (Modul, Aktion, URL-Name, Text, Icon)
    ("belege", "anlegen", "belege:neu", "Neuer Beleg", "bi-file-earmark-plus"),
    ("vertrieb", "anlegen", "vertrieb:angebot_neu", "Neues Angebot", "bi-file-earmark-text"),
    ("vertrieb", "anlegen", "vertrieb:auftrag_neu", "Neuer Auftrag", "bi-cart-plus"),
    ("einkauf", "anlegen", "einkauf:neu", "Neue Bestellung", "bi-bag-plus"),
    ("produktion", "anlegen", "produktion:neu", "Neuer Fertigungsauftrag", "bi-gear-wide-connected"),
    ("dms", "anlegen", "dms:hochladen", "Dokument hochladen", "bi-cloud-upload"),
    ("fibu", "anlegen", "fibu:er_neu", "Eingangsrechnung erfassen", "bi-receipt"),
    ("reporting", "lesen", "reporting:cockpit", "Management-Cockpit", "bi-speedometer2"),
]


@widget(code="schnellzugriff", titel="Schnellzugriff", modul="", typ="schnellzugriff", groesse="mittel",
        icon="bi-lightning-charge", beschreibung="Häufige Aktionen (z. B. neuer Beleg, neue Bestellung) – "
                                                 "nur Aktionen, für die Sie das Recht haben.")
def schnellzugriff(k):
    return {"aktionen": [{"text": t, "icon": i, "url": _url(u)} for m, a, u, t, i in SCHNELL
                         if hat_recht(k.user, m, a) and _url(u)]}


@widget(code="einfuehrung", titel="Einführung", modul="", typ="liste", groesse="gross", icon="bi-signpost-2",
        live=True, link="core:einfuehrung",
        beschreibung="Ihre rollenbasierte Einführung mit Fortschritt. Erscheint automatisch, solange sie offen ist.")
def einfuehrung(k):
    from . import onboarding

    return {"st": onboarding.status(k.user)}


@widget(code="hinweise", titel="Hinweise", modul="", typ="liste", groesse="gross", icon="bi-exclamation-triangle",
        nachladen=True, live=True,
        beschreibung="Handlungsbedarf aus den Modulen (z. B. Lager, Fibu, Produktion) – wird nachgeladen.")
def hinweise(k):
    from .context_processors import erp_kontext
    from .views import _modul_hinweise

    kacheln = [{"modul": m} for m in erp_kontext(k.request).get("erp_module", [])]
    return {"hinweise": _modul_hinweise(k.request, kacheln)}


# ------------------------------------------------------------------ Belege (GoBD: immer live)

@widget(code="letzte_belege", titel="Zuletzt bearbeitete Belege", modul="belege", typ="liste", groesse="gross",
        icon="bi-file-earmark-text", live=True, link="belege:liste",
        beschreibung="Die acht zuletzt angelegten Belege – immer live aus der Datenbank (GoBD).")
def letzte_belege(k):
    from apps.belege.models import Beleg

    return {"belege": list(Beleg.objects.select_related("partner").order_by("-pk")[:8])}


# ------------------------------------------------------------------ Fibu

@widget(code="op_ueberfaellig", titel="Offene Posten & Überfälliges", modul="fibu", typ="kpi", groesse="mittel",
        icon="bi-exclamation-diamond", abhaengig=("fibu", "belege"), link="fibu:op_liste",
        beschreibung="Offene und überfällige Forderungen/Verbindlichkeiten mit Direktlink in die OP-Liste.")
def op_ueberfaellig(k):
    from apps.fibu.views import kennzahlen_dashboard

    f, stand = cached(k, "op_ueberfaellig", kennzahlen_dashboard)
    return {"stand": stand, "kacheln": [
        _kachel("Überfällige Forderungen", _geld(f["deb_ueberfaellig"]), "bi-exclamation-triangle",
                f"{f['deb_ueberfaellig_n']} Posten", "danger" if f["deb_ueberfaellig"] else "",
                _url("fibu:op_liste", query="art=D&ueberfaellig=1")),
        _kachel("Überfällige Verbindlichkeiten", _geld(f["kred_ueberfaellig"]), "bi-alarm",
                f"{f['kred_ueberfaellig_n']} Posten", "warning" if f["kred_ueberfaellig"] else "",
                _url("fibu:op_liste", query="art=K&ueberfaellig=1")),
        _kachel("Offene Forderungen", _geld(f["debitoren"]), "bi-arrow-down-left-circle",
                url=_url("fibu:op_liste", query="art=D")),
        _kachel("Offene Verbindlichkeiten", _geld(f["kreditoren"]), "bi-arrow-up-right-circle",
                url=_url("fibu:op_liste", query="art=K"))]}


@widget(code="op_altersstruktur", titel="OP-Altersstruktur Debitoren", modul="fibu", typ="diagramm",
        groesse="mittel", icon="bi-pie-chart", nachladen=True, abhaengig=("fibu", "belege"),
        beschreibung="Offene Forderungen nach Fälligkeitsraster (Diagramm, wird nachgeladen).")
def op_altersstruktur(k):
    from apps.reporting.kennzahlen import _d_fibu

    d, stand = cached(k, "op_altersstruktur", lambda: _d_fibu(timezone.localdate())["op_alter"])
    return {"stand": stand, "diagramm": {"art": "doughnut", **d}}


# ------------------------------------------------------------------ Vertrieb

@widget(code="umsatz_monat", titel="Umsatz Monat/Vorjahr", modul="vertrieb", typ="kpi", groesse="mittel",
        icon="bi-currency-euro", abhaengig=("belege", "vertrieb"), link="vertrieb:index",
        beschreibung="Umsatz des laufenden Monats und Jahres im Vergleich zum Vorjahreszeitraum, "
                     "Auftragseingang und Auftragsbestand.")
def umsatz_monat(k):
    from apps.reporting.kennzahlen import _k_vertrieb

    werte, stand = _tageswert(k, "umsatz_monat", lambda heute: {"kacheln": _k_vertrieb(heute)})
    return {"stand": stand, "kacheln": werte["kacheln"]}


@widget(code="umsatz_diagramm", titel="Umsatzentwicklung (12 Monate)", modul="vertrieb", typ="diagramm",
        groesse="mittel", icon="bi-bar-chart", nachladen=True, abhaengig=("belege", "vertrieb"),
        beschreibung="Netto-Umsatz der letzten zwölf Monate als Säulendiagramm (wird nachgeladen).")
def umsatz_diagramm(k):
    from apps.reporting.kennzahlen import _d_vertrieb

    werte, stand = _tageswert(k, "umsatz_diagramm", lambda heute: _d_vertrieb(heute)["umsatz"])
    return {"stand": stand, "diagramm": {"art": "bar", "labels": werte["labels"], "werte": werte["werte"]}}


# ------------------------------------------------------------------ Einkauf / Wareneingang

@widget(code="offene_bestellungen", titel="Offene Bestellungen", modul="einkauf", typ="kpi", groesse="klein",
        icon="bi-bag", abhaengig=("einkauf", "wareneingang"), link="einkauf:liste",
        beschreibung="Anzahl offener Bestellungen (noch nicht vollständig geliefert).")
def offene_bestellungen(k):
    def berechnen():
        from apps.einkauf.models import Bestellung

        return Bestellung.objects.filter(typ=Bestellung.Typ.BESTELLUNG, status__in=Bestellung.OFFENE_STATI).count()

    n, stand = cached(k, "offene_bestellungen", berechnen)
    return {"stand": stand, "kacheln": [_kachel("Offene Bestellungen", _zahl(n), "bi-bag",
                                                url=_url("einkauf:liste"))]}


@widget(code="wareneingaenge_heute", titel="Wareneingänge heute", modul="wareneingang", typ="kpi",
        groesse="klein", icon="bi-truck", abhaengig=("wareneingang",), link="wareneingang:liste",
        beschreibung="Heute gebuchte Wareneingänge und offene Qualitätsprüfungen.")
def wareneingaenge_heute(k):
    def berechnen(heute):
        from apps.wareneingang.models import Wareneingang, WEPosition

        return {"heute": Wareneingang.objects.filter(datum=heute).count(),
                "qs": WEPosition.objects.filter(qs_status=WEPosition.QS.OFFEN).count()}

    w, stand = _tageswert(k, "wareneingaenge_heute", berechnen)
    return {"stand": stand, "kacheln": [
        _kachel("Wareneingänge heute", _zahl(w["heute"]), "bi-truck", url=_url("wareneingang:liste")),
        _kachel("Offene QS-Prüfungen", _zahl(w["qs"]), "bi-clipboard-check", stufe="warning" if w["qs"] else "",
                url=_url("wareneingang:liste"))]}


# ------------------------------------------------------------------ Produktion / Lager

@widget(code="produktion", titel="Produktion & Stückzahlen", modul="produktion", typ="kpi", groesse="mittel",
        icon="bi-gear-wide-connected", abhaengig=("produktion",), link="produktion:liste",
        beschreibung="Offene Fertigungsaufträge, laufende Stempelungen und heute/in 7 Tagen gemeldete Gutmengen.")
def produktion(k):
    def berechnen(heute):
        from django.db.models import Q, Sum

        from apps.produktion.models import Fertigungsauftrag, Rueckmeldung, Stempelung

        start = timezone.make_aware(timezone.datetime.combine(heute, timezone.datetime.min.time()))
        gut = Rueckmeldung.objects.filter(zeitpunkt__gte=start - timedelta(days=6)).aggregate(
            heute=Sum("gut_menge", filter=Q(zeitpunkt__gte=start)), woche=Sum("gut_menge"))
        return {"offen": Fertigungsauftrag.objects.filter(status__in=Fertigungsauftrag.OFFENE_STATI).count(),
                "stempel": Stempelung.objects.filter(ende__isnull=True).count(),
                "heute_gut": gut["heute"] or 0, "woche_gut": gut["woche"] or 0}

    p, stand = _tageswert(k, "produktion", berechnen)
    return {"stand": stand, "kacheln": [
        _kachel("Offene Fertigungsaufträge", _zahl(p["offen"]), "bi-list-task", url=_url("produktion:liste")),
        _kachel("Angestempelt", _zahl(p["stempel"]), "bi-person-badge"),
        _kachel("Gutmenge heute", _zahl(p["heute_gut"]), "bi-check2-circle"),
        _kachel("Gutmenge 7 Tage", _zahl(p["woche_gut"]), "bi-calendar-week")]}


@widget(code="lager_unterschreitungen", titel="Lagerunterschreitungen", modul="lager", typ="liste",
        groesse="mittel", icon="bi-box-seam", abhaengig=("lager", "stammdaten"), link="lager:uebersicht",
        beschreibung="Artikel unter Melde- oder Mindestbestand (die dringendsten zuerst).")
def lager_unterschreitungen(k):
    def berechnen():
        from apps.lager.services import unterschreitungen

        zeilen = []
        for u in unterschreitungen():
            a, ld = u["artikel"], u["lagerdaten"]
            zeilen.append({"pk": a.pk, "nummer": a.artikelnummer, "text": a.bezeichnung, "kritisch": u["kritisch"],
                           "frei": _zahl(u["frei"]), "einheit": a.einheit.code,
                           "grenze": _zahl(ld.mindestbestand if u["kritisch"] else ld.meldebestand)})
        zeilen.sort(key=lambda z: (not z["kritisch"], z["nummer"]))
        return {"anzahl": len(zeilen), "zeilen": zeilen[:8]}

    d, stand = cached(k, "lager_unterschreitungen", berechnen)
    for z in d["zeilen"]:
        z["url"] = _url("lager:artikel", z["pk"])
    return {"stand": stand, **d, "alle_url": _url("lager:uebersicht", query="unterschritten=1")}


# ------------------------------------------------------------------ DMS / Postfach / SEPA

DMS_OFFEN = ("NEU", "OCR", "ERKANNT", "PRUEFEN", "FEHLER")


@widget(code="dms_eingang", titel="Offene DMS-Eingänge", modul="dms", typ="kpi", groesse="mittel",
        icon="bi-inboxes", abhaengig=("dms",), link="dms:liste",
        beschreibung="Eingangsdokumente, die noch bearbeitet werden müssen (je Status).")
def dms_eingang(k):
    def berechnen():
        from django.db.models import Count, Q

        from apps.dms.models import Dokument

        return Dokument.objects.aggregate(**{s: Count("pk", filter=Q(status=s)) for s in DMS_OFFEN})

    n, stand = cached(k, "dms_eingang", berechnen)
    from apps.dms.models import Dokument

    namen = dict(Dokument.Status.choices)
    icons = {"NEU": "bi-hourglass", "OCR": "bi-cpu", "ERKANNT": "bi-search", "PRUEFEN": "bi-eye",
             "FEHLER": "bi-x-octagon"}
    return {"stand": stand, "summe": sum(n.values()), "kacheln": [
        _kachel(namen[s], _zahl(n[s]), icons[s], stufe=("danger" if s == "FEHLER" else "warning") if n[s] else "",
                url=_url("dms:liste", query=f"status={s}")) for s in DMS_OFFEN if n[s] or s in ("NEU", "PRUEFEN")]}


@widget(code="postfach_fehler", titel="Postfach-Fehler", modul="postfach", typ="kpi", groesse="klein",
        icon="bi-envelope-exclamation", abhaengig=("postfach", "dms"), link="postfach:protokoll",
        beschreibung="Fehlgeschlagene E-Mail-Versendungen der letzten 30 Tage und fehlerhafte Mail-Abrufe (DMS).")
def postfach_fehler(k):
    def berechnen():
        from apps.dms.models import MailEingang
        from apps.postfach.models import Versand

        seit = timezone.now() - timedelta(days=30)
        return {"versand": Versand.objects.filter(status=Versand.Status.FEHLER, erstellt_am__gte=seit).count(),
                "abruf": MailEingang.objects.filter(status__in=[MailEingang.Status.FEHLER,
                                                                MailEingang.Status.ABGEBROCHEN]).count()}

    n, stand = cached(k, "postfach_fehler", berechnen)
    kacheln = [_kachel("Versand fehlgeschlagen (30 Tage)", _zahl(n["versand"]), "bi-send-x",
                       stufe="danger" if n["versand"] else "", url=_url("postfach:protokoll", query="status=FEHLER"))]
    if hat_recht(k.user, "dms"):
        kacheln.append(_kachel("Mail-Abruf mit Fehler", _zahl(n["abruf"]), "bi-envelope-x",
                               stufe="warning" if n["abruf"] else "", url=_url("dms:mails", query="status=FEHLER")))
    return {"stand": stand, "kacheln": kacheln}


@widget(code="sepa_offen", titel="Offene SEPA-Läufe", modul="fibu_sepa", typ="kpi", groesse="klein",
        icon="bi-bank2", abhaengig=("fibu_sepa",), link="fibu_sepa:laeufe",
        beschreibung="Zahlungsläufe im Entwurf bzw. freigegeben, aber noch nicht exportiert.")
def sepa_offen(k):
    def berechnen():
        from django.db.models import Count, Q, Sum

        from apps.fibu_sepa.models import Zahlungslauf, ZahlungslaufPosten

        S = Zahlungslauf.Status
        n = Zahlungslauf.objects.aggregate(e=Count("pk", filter=Q(status=S.ENTWURF)),
                                           f=Count("pk", filter=Q(status=S.FREIGEGEBEN)))
        n["summe"] = ZahlungslaufPosten.objects.filter(
            lauf__status__in=[S.ENTWURF, S.FREIGEGEBEN], ausgewaehlt=True).aggregate(s=Sum("betrag"))["s"] or 0
        return n

    n, stand = cached(k, "sepa_offen", berechnen)
    url = _url("fibu_sepa:laeufe")
    return {"stand": stand, "kacheln": [
        _kachel("Entwürfe", _zahl(n["e"]), "bi-pencil-square", url=url, stufe="warning" if n["e"] else ""),
        _kachel("Freigegeben, nicht exportiert", _zahl(n["f"]), "bi-check2-square", _geld(n["summe"]) + " gesamt",
                stufe="warning" if n["f"] else "", url=url)]}


# ------------------------------------------------------------------ Reporting

@widget(code="favoriten", titel="Favorisierte Berichte", modul="reporting", typ="liste", groesse="gross",
        icon="bi-star", live=True, link="reporting:cockpit",
        beschreibung="Ihre als Favorit markierten Berichtsvarianten aus dem Reporting.")
def favoriten(k):
    from apps.reporting.views import favoriten as reporting_favoriten

    return {"favoriten": reporting_favoriten(k.user)}
