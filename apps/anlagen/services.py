"""Fachlogik Anlagen & Investitionsplanung: Anlage aktivieren/bearbeiten, AfA-Lauf (Vorschau, Buchen, Storno),
Abgang (inkl. Storno) und Investitionsworkflow. Alle Fibu-Buchungen laufen über ``apps.fibu.services.buchen``
(idempotent über Quelle/Quell-ID) bzw. ``stornieren`` (Gegenbuchung)."""
from collections import OrderedDict
from datetime import date
from types import SimpleNamespace

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from apps.core.events import veroeffentlichen
from apps.core.nummernkreise import naechste_nummer
from apps.fibu import services as fibu

from . import afa
from .models import NULL, AfaLauf, AfaPosition, Anlage, Anlagenklasse, AnlagenFehler, Anlagenprotokoll, Investition, \
    Methode

# Konten je Kontenrahmen, die nicht an der Anlagenklasse hängen
SONDERKONTEN = {
    "SKR03": {"gwg_afa": "4855", "sammel_afa": "4862", "abgang": "2310"},
    "SKR04": {"gwg_afa": "6260", "sammel_afa": "6264", "abgang": "6895"},
}

# Standard-Anlagenklassen: (Code, Bezeichnung, {Rahmen: (Bestandskonto, AfA-Konto)}, Methode, Nutzungsdauer Monate)
# Nutzungsdauern nach amtlicher AfA-Tabelle (AV) bzw. BMF-Schreiben vom 22.02.2022 (Computerhardware/Software 1 Jahr
# wahlweise – hier bewusst 36 Monate für Software und 12 Monate für Hardware als Vorschlag).
KLASSEN = [
    ("SOFTWARE", "EDV-Software", {"SKR03": ("0027", "4822"), "SKR04": ("0135", "6200")}, Methode.LINEAR, 36),
    ("MASCHINEN", "Maschinen und technische Anlagen", {"SKR03": ("0210", "4830"), "SKR04": ("0440", "6220")},
     Methode.LINEAR, 120),
    ("PKW", "Pkw", {"SKR03": ("0320", "4830"), "SKR04": ("0520", "6220")}, Methode.LINEAR, 72),
    ("BGA", "Betriebs- und Geschäftsausstattung", {"SKR03": ("0400", "4830"), "SKR04": ("0690", "6220")},
     Methode.LINEAR, 120),
    ("EDV", "Computerhardware", {"SKR03": ("0400", "4830"), "SKR04": ("0690", "6220")}, Methode.LINEAR, 12),
    ("BUERO", "Büroeinrichtung", {"SKR03": ("0420", "4830"), "SKR04": ("0650", "6220")}, Methode.LINEAR, 156),
    ("GWG", "Geringwertige Wirtschaftsgüter", {"SKR03": ("0480", "4855"), "SKR04": ("0670", "6260")},
     Methode.GWG, 0),
    ("SAMMEL", "Sammelposten (250–1.000 €)", {"SKR03": ("0485", "4862"), "SKR04": ("0675", "6264")},
     Methode.SAMMELPOSTEN, 60),
]

BEWERTUNGSFELDER = ("klasse", "bestandskonto", "anschaffungsdatum", "anschaffungskosten", "methode",
                    "nutzungsdauer_monate", "degressiv_satz", "uebernahme_bis", "afa_uebernahme")
FREIE_FELDER = ("bezeichnung", "kostenstelle", "standort", "seriennummer", "bemerkung", "lieferant",
                "eingangsrechnung", "bestellung")


def _user(benutzer):
    return benutzer if getattr(benutzer, "pk", None) else None


def protokoll(aktion, text, benutzer=None, anlage=None, investition=None, lauf=None, **daten):
    return Anlagenprotokoll.objects.create(aktion=aktion, text=text[:300], benutzer=_user(benutzer), anlage=anlage,
                                           investition=investition, lauf=lauf, daten=daten)


def grunddaten_anlegen():
    """Standard-Anlagenklassen für den Kontenrahmen des Mandanten (idempotent; vorhandene Klassen bleiben)."""
    from apps.stammdaten.models import Konto

    r = fibu.rahmen()
    angelegt = 0
    for code, bez, konten, methode, nd in KLASSEN:
        if Anlagenklasse.objects.filter(code=code).exists():
            continue
        bestand = Konto.objects.filter(kontenrahmen=r, nummer=konten[r][0]).first()
        afa_k = Konto.objects.filter(kontenrahmen=r, nummer=konten[r][1]).first()
        if bestand and afa_k:
            Anlagenklasse.objects.create(code=code, bezeichnung=bez, bestandskonto=bestand, afa_konto=afa_k,
                                         methode=methode, nutzungsdauer_monate=nd)
            angelegt += 1
    return angelegt


def afa_konto(anlage):
    """GWG und Sammelposten auf die eigenen AfA-Konten, sonst AfA-Konto der Anlagenklasse."""
    if anlage.methode == Methode.GWG:
        return fibu.konto(SONDERKONTEN[fibu.rahmen()]["gwg_afa"])
    if anlage.methode == Methode.SAMMELPOSTEN:
        return fibu.konto(SONDERKONTEN[fibu.rahmen()]["sammel_afa"])
    return anlage.klasse.afa_konto


def _validieren(a):
    fehler = afa.pruefen(a)
    if fehler:
        d = {}
        for feld, text in fehler:
            d.setdefault(feld, []).append(text)
        raise ValidationError(d)


def _vorbelegen(a):
    """Leere AfA-Parameter aus der Anlagenklasse ableiten; „automatisch“ = GWG bis zur GWG-Grenze."""
    if not a.methode:
        a.methode = Methode.GWG if afa.q(a.anschaffungskosten) <= afa.gwg_grenze() else a.klasse.methode
    if not a.bestandskonto_id:
        a.bestandskonto = a.klasse.bestandskonto
    if a.methode in (Methode.LINEAR, Methode.DEGRESSIV) and not a.nutzungsdauer_monate:
        a.nutzungsdauer_monate = a.klasse.nutzungsdauer_monate
    if a.methode == Methode.SAMMELPOSTEN:
        a.nutzungsdauer_monate = 60
    if a.methode == Methode.GWG:
        a.nutzungsdauer_monate = 0
    if a.methode == Methode.DEGRESSIV and not a.degressiv_satz:
        a.degressiv_satz = afa.degressiv_hoechstsatz(a.anschaffungsdatum, a.nutzungsdauer_monate)
    if a.methode != Methode.DEGRESSIV:
        a.degressiv_satz = None
    if a.uebernahme_bis:
        a.uebernahme_bis = afa.monatsende_von(a.uebernahme_bis)
    else:
        a.afa_uebernahme = NULL
    a.afa_bis = a.uebernahme_bis
    a.afa_kumuliert = afa.q(a.afa_uebernahme) if a.uebernahme_bis else NULL


def _investition_pruefen(inv):
    if inv and inv.pk:
        inv.refresh_from_db(fields=["status"])  # Status kann sich seit dem Laden geändert haben (Genehmigung)
    if inv and inv.status not in (Investition.Status.GENEHMIGT, Investition.Status.BESTELLT,
                                  Investition.Status.AKTIVIERT):
        raise AnlagenFehler(f"Investition {inv.nummer} ist {inv.get_status_display().lower()} – nur genehmigte oder "
                            "bestellte Investitionen können aktiviert werden.")


def _investition_aktivieren(inv, anlage, benutzer):
    if inv and inv.status != Investition.Status.AKTIVIERT:
        alt = inv.status
        inv.status = Investition.Status.AKTIVIERT
        inv.save(update_fields=["status", "geaendert_am"])
        protokoll(Anlagenprotokoll.Aktion.STATUS, f"{inv.nummer}: aktiviert mit Anlage {anlage.inventarnummer}",
                  benutzer, investition=inv, anlage=anlage, vorher=alt, nachher=inv.status)


@transaction.atomic
def anlage_anlegen(benutzer=None, **daten):
    """Anlage aktivieren. Leere Felder werden aus der Anlagenklasse bzw. der Eingangsrechnung vorbelegt."""
    er = daten.get("eingangsrechnung")
    if er:
        if not daten.get("lieferant"):
            daten["lieferant"] = er.lieferant
        if not daten.get("bestellung"):
            daten["bestellung"] = er.bestellung
        if not daten.get("anschaffungsdatum"):
            daten["anschaffungsdatum"] = er.rechnungsdatum
        if not daten.get("anschaffungskosten"):
            daten["anschaffungskosten"] = er.summe_netto
    if not daten.get("klasse"):
        raise ValidationError({"klasse": ["Bitte eine Anlagenklasse wählen."]})
    for feld in ("anschaffungsdatum", "anschaffungskosten"):
        if daten.get(feld) in (None, ""):
            raise ValidationError({feld: ["Dieses Feld ist erforderlich."]})
    daten = {k: v for k, v in daten.items() if v is not None or k in ("degressiv_satz", "uebernahme_bis")}
    daten.setdefault("afa_uebernahme", NULL)
    daten.setdefault("nutzungsdauer_monate", 0)
    a = Anlage(erstellt_von=_user(benutzer), **daten)
    _vorbelegen(a)
    _validieren(a)
    _investition_pruefen(a.investition)
    a.inventarnummer = naechste_nummer("ANLAGE", a.anschaffungsdatum)
    a.save()
    protokoll(Anlagenprotokoll.Aktion.ANGELEGT, f"{a.inventarnummer} aktiviert: {a.bezeichnung}, AK "
              f"{fibu.euro(a.anschaffungskosten)}, {a.get_methode_display()}", benutzer, anlage=a,
              anschaffungskosten=str(a.anschaffungskosten), methode=a.methode, nd=a.nutzungsdauer_monate)
    _investition_aktivieren(a.investition, a, benutzer)
    transaction.on_commit(lambda: veroeffentlichen("anlagen.aktiviert", anlage=a, benutzer=benutzer))
    return a


def _wert(v):
    return getattr(v, "pk", v)


@transaction.atomic
def anlage_bearbeiten(anlage, daten, benutzer=None):
    a = Anlage.objects.select_for_update().get(pk=anlage.pk)
    gesperrt = a.stammdaten_gesperrt
    geaendert = {}
    for feld, wert in daten.items():
        if feld not in BEWERTUNGSFELDER + FREIE_FELDER + ("investition",):
            continue
        alt = getattr(a, feld)
        if _wert(alt) == _wert(wert) or (alt in (None, "") and wert in (None, "")):
            continue
        if feld in BEWERTUNGSFELDER and gesperrt:
            raise AnlagenFehler(f"{a.inventarnummer}: Bewertungsrelevante Felder (z. B. "
                                f"„{Anlage._meta.get_field(feld).verbose_name}“) sind nach gebuchter AfA bzw. "
                                "Abgang gesperrt – Korrektur über Storno der AfA-Läufe.")
        geaendert[feld] = (str(_wert(alt)), str(_wert(wert)))
        setattr(a, feld, wert)
    if not geaendert:
        return a
    if "investition" in geaendert:
        _investition_pruefen(a.investition)
    if not gesperrt:
        _vorbelegen(a)
        _validieren(a)
    a.save()
    protokoll(Anlagenprotokoll.Aktion.GEAENDERT, f"{a.inventarnummer} geändert: {', '.join(geaendert)}", benutzer,
              anlage=a, aenderungen=geaendert)
    _investition_aktivieren(a.investition, a, benutzer)
    return a


# ---------------------------------------------------------------- AfA-Lauf

def _pruef_monat(jahr, monat):
    if not (1 <= int(monat) <= 12) or not (2000 <= int(jahr) <= 2100):
        raise AnlagenFehler("Ungültiger Monat.")
    heute = timezone.localdate()
    if (int(jahr), int(monat)) > (heute.year, heute.month):
        raise AnlagenFehler("Ein AfA-Lauf für einen zukünftigen Monat ist nicht möglich.")


def vorschau(jahr, monat):
    """Fällige AfA bis einschließlich Monat je aktiver Anlage (Nachholung nicht gebuchter Vormonate inklusive)."""
    bis = jahr * 12 + monat - 1
    ende = afa.monatsende(jahr, monat)
    zeilen = []
    for a in (Anlage.objects.filter(status=Anlage.Status.AKTIV, anschaffungsdatum__lte=ende)
              .exclude(methode=Methode.KEINE).select_related("klasse__afa_konto", "bestandskonto")
              .order_by("inventarnummer")):
        raten = afa.faellig(a, bis)
        if not raten:
            continue
        betrag = sum((r.betrag for r in raten), NULL)
        zeilen.append(SimpleNamespace(anlage=a, raten=raten, betrag=betrag, monate=len(raten), von=raten[0].von,
                                      buchwert_vorher=a.buchwert, buchwert_nachher=a.buchwert - betrag))
    return zeilen


def letzter_lauf():
    return AfaLauf.objects.filter(status=AfaLauf.Status.GEBUCHT).order_by("-jahr", "-monat", "-pk").first()


@transaction.atomic
def afa_buchen(jahr, monat, benutzer=None):
    jahr, monat = int(jahr), int(monat)
    _pruef_monat(jahr, monat)
    if AfaLauf.objects.filter(jahr=jahr, monat=monat, status=AfaLauf.Status.GEBUCHT).exists():
        raise AnlagenFehler(f"Für {monat:02d}/{jahr} ist bereits ein AfA-Lauf gebucht.")
    zeilen = vorschau(jahr, monat)
    if not zeilen:
        raise AnlagenFehler(f"Für {monat:02d}/{jahr} ist keine AfA fällig.")
    ids = [z.anlage.pk for z in zeilen]
    list(Anlage.objects.select_for_update().filter(pk__in=ids).values_list("pk", flat=True))
    ende = afa.monatsende(jahr, monat)
    summe = sum((z.betrag for z in zeilen), NULL)
    lauf = AfaLauf.objects.create(jahr=jahr, monat=monat, summe=summe, anzahl=len(zeilen),
                                  gebucht_von=_user(benutzer))
    gruppen = OrderedDict()
    for z in zeilen:
        k_afa, k_bestand = afa_konto(z.anlage), z.anlage.bestandskonto
        g = gruppen.setdefault((k_afa.pk, k_bestand.pk), {"afa": k_afa, "bestand": k_bestand, "betrag": NULL,
                                                          "anzahl": 0})
        g["betrag"] += z.betrag
        g["anzahl"] += 1
    buchungszeilen = []
    for g in gruppen.values():
        text = f"AfA {monat:02d}/{jahr} ({g['anzahl']} Anlage(n))"
        buchungszeilen += [{"konto": g["afa"], "soll": g["betrag"], "text": text},
                           {"konto": g["bestand"], "haben": g["betrag"], "text": text}]
    try:
        buchung = fibu.buchen(ende, f"AFA-{jahr}-{monat:02d}", f"Abschreibungen {monat:02d}/{jahr}", buchungszeilen,
                              quelle="anlagen_afa", quelle_id=lauf.pk, benutzer=benutzer)
    except (fibu.FibuFehler, fibu.FibuGesperrt) as exc:
        raise AnlagenFehler(f"AfA-Lauf nicht buchbar: {exc}") from exc
    lauf.buchung = buchung
    lauf.save(update_fields=["buchung"])
    for z in zeilen:
        a = z.anlage
        AfaPosition.objects.create(lauf=lauf, anlage=a, von=z.von, bis=ende, betrag=z.betrag,
                                   buchwert_vorher=z.buchwert_vorher, buchwert_nachher=z.buchwert_nachher,
                                   afa_bis_vorher=a.afa_bis)
        Anlage.objects.filter(pk=a.pk).update(afa_bis=ende, afa_kumuliert=a.afa_kumuliert + z.betrag)
    protokoll(Anlagenprotokoll.Aktion.AFA, f"{lauf}: {len(zeilen)} Anlage(n), {fibu.euro(summe)} – Buchung "
              f"{buchung.nummer}", benutzer, lauf=lauf, summe=str(summe))
    transaction.on_commit(lambda: veroeffentlichen("anlagen.afa_gebucht", lauf=lauf, benutzer=benutzer))
    return lauf


@transaction.atomic
def afa_stornieren(lauf, benutzer=None, grund=""):
    lauf = AfaLauf.objects.select_for_update().get(pk=lauf.pk)
    if lauf.status != AfaLauf.Status.GEBUCHT:
        raise AnlagenFehler(f"{lauf} ist bereits storniert.")
    if not (grund or "").strip():
        raise AnlagenFehler("Bitte einen Stornogrund angeben.")
    letzter = letzter_lauf()
    if letzter and letzter.pk != lauf.pk:
        raise AnlagenFehler(f"Nur der jeweils letzte AfA-Lauf kann storniert werden (zuerst {letzter}).")
    positionen = list(lauf.positionen.select_related("anlage"))
    for p in positionen:
        if p.anlage.status != Anlage.Status.AKTIV:
            raise AnlagenFehler(f"{p.anlage.inventarnummer} ist abgegangen – zuerst den Abgang stornieren.")
    try:
        st = fibu.stornieren(lauf.buchung, benutzer, grund=grund.strip()) if lauf.buchung_id else None
    except (fibu.FibuFehler, fibu.FibuGesperrt) as exc:
        raise AnlagenFehler(f"Storno nicht möglich: {exc}") from exc
    for p in positionen:
        a = Anlage.objects.select_for_update().get(pk=p.anlage_id)
        Anlage.objects.filter(pk=a.pk).update(afa_bis=p.afa_bis_vorher, afa_kumuliert=a.afa_kumuliert - p.betrag)
    lauf.status = AfaLauf.Status.STORNIERT
    lauf.storno_buchung = st
    lauf.storniert_von = _user(benutzer)
    lauf.storniert_am = timezone.now()
    lauf.storno_grund = grund.strip()[:250]
    lauf.save(update_fields=["status", "storno_buchung", "storniert_von", "storniert_am", "storno_grund"])
    protokoll(Anlagenprotokoll.Aktion.AFA_STORNO, f"{lauf} storniert: {grund}", benutzer, lauf=lauf)
    return lauf


def faelliger_monat(heute=None):
    """Monat, für den der nächste AfA-Lauf ansteht (Vormonat, wenn er noch nicht gebucht ist) – sonst None."""
    heute = heute or timezone.localdate()
    vm = date(heute.year, heute.month, 1).toordinal() - 1
    vm = date.fromordinal(vm)
    if AfaLauf.objects.filter(jahr=vm.year, monat=vm.month, status=AfaLauf.Status.GEBUCHT).exists():
        return None
    letzter = letzter_lauf()
    if letzter and (letzter.jahr, letzter.monat) > (vm.year, vm.month):
        return None
    return vm.year, vm.month


# ---------------------------------------------------------------- Abgang

def abgang_vorschau(anlage, datum):
    """(AfA bis Abgang, Restbuchwert) ohne zu buchen."""
    probe = SimpleNamespace(**{f: getattr(anlage, f) for f in (
        "anschaffungskosten", "anschaffungsdatum", "methode", "nutzungsdauer_monate", "degressiv_satz",
        "uebernahme_bis", "afa_uebernahme", "afa_bis")}, abgangsdatum=datum)
    rest_afa = sum((r.betrag for r in afa.faellig(probe, afa.mi(datum))), NULL)
    return rest_afa, anlage.anschaffungskosten - anlage.afa_kumuliert - rest_afa


@transaction.atomic
def abgang_buchen(anlage, datum, abgangsart, erloes=NULL, benutzer=None, bemerkung=""):
    a = Anlage.objects.select_for_update().select_related("klasse__afa_konto", "bestandskonto").get(pk=anlage.pk)
    if a.status != Anlage.Status.AKTIV:
        raise AnlagenFehler(f"{a.inventarnummer} ist bereits abgegangen.")
    if a.methode == Methode.SAMMELPOSTEN:
        raise AnlagenFehler("Sammelposten werden unabhängig vom Ausscheiden über 5 Jahre aufgelöst "
                            "(§ 6 Abs. 2a EStG) – ein Einzelabgang wird nicht gebucht.")
    if abgangsart not in Anlage.Abgangsart.values:
        raise AnlagenFehler("Bitte eine Abgangsart wählen.")
    if datum < a.anschaffungsdatum:
        raise AnlagenFehler("Das Abgangsdatum liegt vor der Anschaffung.")
    if datum > timezone.localdate():
        raise AnlagenFehler("Das Abgangsdatum darf nicht in der Zukunft liegen.")
    if a.afa_bis and afa.mi(a.afa_bis) > afa.mi(datum):
        raise AnlagenFehler(f"AfA ist bereits bis {a.afa_bis:%m/%Y} gebucht – zuerst die AfA-Läufe nach dem "
                            "Abgangsmonat stornieren.")
    rest_afa, restbuchwert = abgang_vorschau(a, datum)
    nr = a.protokoll.filter(aktion=Anlagenprotokoll.Aktion.ABGANG).count() + 1
    zeilen = []
    text = f"Abgang {a.inventarnummer} {a.bezeichnung}"[:200]
    if rest_afa:
        zeilen += [{"konto": afa_konto(a), "soll": rest_afa, "text": f"AfA bis Abgang {a.inventarnummer}"},
                   {"konto": a.bestandskonto, "haben": rest_afa, "text": f"AfA bis Abgang {a.inventarnummer}"}]
    if restbuchwert:
        zeilen += [{"konto": SONDERKONTEN[fibu.rahmen()]["abgang"], "soll": restbuchwert, "text": text},
                   {"konto": a.bestandskonto, "haben": restbuchwert, "text": text}]
    buchung = None
    if zeilen:
        try:
            buchung = fibu.buchen(datum, a.inventarnummer, text, zeilen, quelle="anlagen_abgang",
                                  quelle_id=f"{a.pk}-{nr}", benutzer=benutzer)
        except (fibu.FibuFehler, fibu.FibuGesperrt) as exc:
            raise AnlagenFehler(f"Abgang nicht buchbar: {exc}") from exc
    a.afa_bis_vor_abgang = a.afa_bis
    if rest_afa:
        a.afa_bis = afa.monatsende_von(datum)
    a.afa_kumuliert += rest_afa
    a.status, a.abgangsdatum, a.abgangsart = Anlage.Status.ABGEGANGEN, datum, abgangsart
    a.erloes, a.abgang_afa, a.abgang_restbuchwert, a.abgang_buchung = afa.q(erloes), rest_afa, restbuchwert, buchung
    a.save()
    protokoll(Anlagenprotokoll.Aktion.ABGANG, f"{a.inventarnummer} abgegangen am {datum:%d.%m.%Y} "
              f"({a.get_abgangsart_display()}): AfA {fibu.euro(rest_afa)}, Restbuchwert {fibu.euro(restbuchwert)}, "
              f"Erlös {fibu.euro(a.erloes)}{' – ' + bemerkung if bemerkung else ''}", benutzer, anlage=a)
    transaction.on_commit(lambda: veroeffentlichen("anlagen.abgang", anlage=a, benutzer=benutzer))
    return a


@transaction.atomic
def abgang_stornieren(anlage, benutzer=None, grund=""):
    a = Anlage.objects.select_for_update().get(pk=anlage.pk)
    if a.status != Anlage.Status.ABGEGANGEN:
        raise AnlagenFehler(f"{a.inventarnummer} ist nicht abgegangen.")
    if not (grund or "").strip():
        raise AnlagenFehler("Bitte einen Stornogrund angeben.")
    if a.abgang_buchung_id:
        try:
            fibu.stornieren(a.abgang_buchung, benutzer, grund=grund.strip())
        except (fibu.FibuFehler, fibu.FibuGesperrt) as exc:
            raise AnlagenFehler(f"Storno nicht möglich: {exc}") from exc
    a.afa_kumuliert -= a.abgang_afa
    a.afa_bis = a.afa_bis_vor_abgang
    a.status, a.abgangsdatum, a.abgangsart = Anlage.Status.AKTIV, None, ""
    a.erloes = a.abgang_afa = a.abgang_restbuchwert = NULL
    a.abgang_buchung, a.afa_bis_vor_abgang = None, None
    a.save()
    protokoll(Anlagenprotokoll.Aktion.ABGANG_STORNO, f"Abgang {a.inventarnummer} storniert: {grund}", benutzer,
              anlage=a)
    return a


# ---------------------------------------------------------------- Investitionen

INVESTITION_FELDER = ("titel", "beschreibung", "jahr", "monat", "kostenstelle", "klasse", "planbetrag", "prioritaet",
                      "verantwortlich", "bestellung")


def _inv_validieren(inv):
    fehler = {}
    if not (2000 <= int(inv.jahr or 0) <= 2100):
        fehler["jahr"] = ["Bitte ein Planjahr zwischen 2000 und 2100 angeben."]
    if inv.planbetrag is None or afa.q(inv.planbetrag) <= 0:
        fehler["planbetrag"] = ["Der Planbetrag muss größer als 0 sein."]
    if fehler:
        raise ValidationError(fehler)


@transaction.atomic
def investition_anlegen(benutzer=None, **daten):
    inv = Investition(erstellt_von=_user(benutzer), **{k: v for k, v in daten.items() if k in INVESTITION_FELDER})
    _inv_validieren(inv)
    inv.nummer = naechste_nummer("INVESTITION", timezone.localdate())
    inv.save()
    protokoll(Anlagenprotokoll.Aktion.ANGELEGT, f"{inv.nummer} geplant: {inv.titel} ({fibu.euro(inv.planbetrag)})",
              benutzer, investition=inv)
    return inv


@transaction.atomic
def investition_bearbeiten(inv, daten, benutzer=None):
    inv = Investition.objects.select_for_update().get(pk=inv.pk)
    nur_bestellung = set(daten) <= {"bestellung", "verantwortlich", "beschreibung"}
    if not inv.ist_bearbeitbar and not (nur_bestellung and inv.status in Investition.OFFENE_STATI):
        raise AnlagenFehler(f"{inv.nummer} ist {inv.get_status_display().lower()} – Planwerte sind nur im Status "
                            "„Geplant“ änderbar (ggf. zurück in die Planung).")
    geaendert = {}
    for feld, wert in daten.items():
        if feld in INVESTITION_FELDER and _wert(getattr(inv, feld)) != _wert(wert):
            geaendert[feld] = (str(_wert(getattr(inv, feld))), str(_wert(wert)))
            setattr(inv, feld, wert)
    if not geaendert:
        return inv
    _inv_validieren(inv)
    inv.save()
    protokoll(Anlagenprotokoll.Aktion.GEAENDERT, f"{inv.nummer} geändert: {', '.join(geaendert)}", benutzer,
              investition=inv, aenderungen=geaendert)
    return inv


S = Investition.Status
# Aktion: (erlaubte Ausgangsstati, Zielstatus, Recht, Grund Pflicht)
INV_AKTIONEN = {
    "genehmigen": ((S.GEPLANT,), S.GENEHMIGT, "freigeben", False),
    "zurueckstellen": ((S.GENEHMIGT,), S.GEPLANT, "freigeben", True),
    "bestellt": ((S.GENEHMIGT,), S.BESTELLT, "aendern", False),
    "verwerfen": ((S.GEPLANT, S.GENEHMIGT), S.VERWORFEN, "freigeben", True),
    "wiederaufnehmen": ((S.VERWORFEN,), S.GEPLANT, "freigeben", False),
    "aktivieren": ((S.GENEHMIGT, S.BESTELLT), S.AKTIVIERT, "aendern", False),
}


@transaction.atomic
def investition_status(inv, aktion, benutzer=None, grund=""):
    if aktion not in INV_AKTIONEN:
        raise AnlagenFehler("Unbekannte Aktion.")
    von, ziel, _recht, mit_grund = INV_AKTIONEN[aktion]
    inv = Investition.objects.select_for_update().get(pk=inv.pk)
    if inv.status not in von:
        raise AnlagenFehler(f"{inv.nummer} ist {inv.get_status_display().lower()} – Aktion nicht möglich.")
    if mit_grund and not (grund or "").strip():
        raise AnlagenFehler("Bitte einen Grund angeben.")
    if aktion == "genehmigen" and settings.ERP_ANLAGEN_VIER_AUGEN and inv.erstellt_von_id and \
            inv.erstellt_von_id == getattr(benutzer, "pk", None):
        raise AnlagenFehler("Vier-Augen-Prinzip: Die eigene Investition kann nicht selbst genehmigt werden.")
    if aktion == "genehmigen" and "apps.workflows" in settings.INSTALLED_APPS:
        from apps.workflows import sperre

        sperre.pruefen(inv, "anlagen.investition", AnlagenFehler, benutzer)
    if aktion == "aktivieren" and not inv.anlagen.exists():
        raise AnlagenFehler("Zum Aktivieren zuerst eine Anlage mit Bezug auf diese Investition anlegen.")
    alt = inv.status
    inv.status = ziel
    felder = ["status", "geaendert_am"]
    if aktion == "genehmigen":
        inv.genehmigt_von, inv.genehmigt_am = _user(benutzer), timezone.now()
        felder += ["genehmigt_von", "genehmigt_am"]
    elif ziel == S.GEPLANT:
        inv.genehmigt_von, inv.genehmigt_am = None, None
        felder += ["genehmigt_von", "genehmigt_am"]
    inv.save(update_fields=felder)
    protokoll(Anlagenprotokoll.Aktion.STATUS, f"{inv.nummer}: {S(alt).label} → {inv.get_status_display()}"
              f"{' – ' + grund.strip() if grund and grund.strip() else ''}", benutzer, investition=inv,
              vorher=alt, nachher=ziel)
    if aktion == "genehmigen":
        transaction.on_commit(lambda: veroeffentlichen("anlagen.investition_genehmigt", investition=inv,
                                                       benutzer=benutzer))
    return inv


def investitionen_mit_ist(qs):
    """Annotiert Ist (Summe Anschaffungskosten verknüpfter Anlagen) und Bestellwert."""
    from django.db.models import DecimalField, OuterRef, Subquery, Sum, Value
    from django.db.models.functions import Coalesce

    ist = (Anlage.objects.filter(investition=OuterRef("pk")).values("investition")
           .annotate(s=Sum("anschaffungskosten")).values("s"))
    return qs.annotate(ist=Coalesce(Subquery(ist, output_field=DecimalField(max_digits=14, decimal_places=2)),
                                    Value(NULL), output_field=DecimalField(max_digits=14, decimal_places=2)))


def investition_afa_vorschau(inv):
    """Plan-AfA je Jahr einer geplanten Investition (Klassen-Defaults, Anschaffung zum geplanten Monat)."""
    if not inv.klasse_id:
        return {}
    probe = SimpleNamespace(anschaffungskosten=inv.planbetrag, anschaffungsdatum=date(inv.jahr, inv.monat or 7, 1),
                            methode=Methode.GWG if afa.q(inv.planbetrag) <= afa.gwg_grenze() else inv.klasse.methode,
                            nutzungsdauer_monate=inv.klasse.nutzungsdauer_monate, degressiv_satz=None,
                            uebernahme_bis=None, afa_uebernahme=NULL, abgangsdatum=None)
    if probe.methode == Methode.DEGRESSIV:
        probe.degressiv_satz = afa.degressiv_hoechstsatz(probe.anschaffungsdatum, probe.nutzungsdauer_monate)
        if probe.degressiv_satz is None:
            probe.methode = Methode.LINEAR
    return afa.jahreswerte(probe)
