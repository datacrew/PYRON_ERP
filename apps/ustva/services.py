"""Fachlogik Umsatzsteuer-Meldungen (P5 E2): Zeiträume/Fristen, Berechnung aus der Fibu, Prüfung, Export,
Freigabe durch den Steuerberater, Abgabe (Festschreibung) und Korrekturmeldungen.

Datenquelle sind die Buchungszeilen der Finanzbuchhaltung mit Steuerschlüssel (Belegdatum im Meldezeitraum).
Stornobuchungen heben sich mit dem Original auf, sofern beide im Zeitraum liegen.

UStVA – Kennzahlen je Steuerschlüssel (``kz_bemessung``, ``kz_steuer``, ``kz_vorsteuer``)
* Bemessungsgrundlagen werden auf volle Euro **abgerundet** (zugunsten des Unternehmers, Richtung null).
* Für Kz 81/86/89/93 wird die Steuer wie von ELSTER aus der gerundeten Bemessungsgrundlage berechnet
  (Abweichung zur gebuchten Steuer wird als Hinweis ausgewiesen); alle anderen Steuerbeträge (z. B. Kz 85, 66, 61,
  67) werden centgenau aus den Steuerzeilen übernommen.
* Kz 83 = Summe Umsatzsteuer − Summe Vorsteuer (negativ = Überschuss). Schlüssel mit OSS-Land bleiben außen vor.
* Korrekturmeldung = berichtigte Anmeldung (Kz 10 = 1) mit vollständigen, neu berechneten Werten.

ZM – Bemessungsgrundlage je USt-IdNr. des Erwerbers und Art (L/S/D), kaufmännisch auf volle Euro gerundet.
Partner = Partner der Buchungszeile, sonst der Personenkontenzeile derselben Buchung.

OSS – Bemessungsgrundlage und Steuer centgenau je Bestimmungsland und Steuersatz (Schlüssel mit OSS-Land).
"""
import csv
import io
import json
import xml.etree.ElementTree as ET
from datetime import date, timedelta
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal

from django.db import transaction
from django.db.models import Count, OuterRef, Subquery, Sum
from django.utils import timezone

from apps.core.models import Mandant
from apps.core.nummernkreise import naechste_nummer
from apps.fibu.models import Buchungszeile, Periode, Steuerschluessel
from apps.fibu.services import rahmen
from apps.stammdaten.models import Geschaeftspartner

from .models import (OSS_LAENDER, Steuerzuordnung, UStEinstellung, UStFehler, UStMeldezeile, UStMeldung,
                     UStProtokoll, sha256)

NULL, CENT, EURO = Decimal("0"), Decimal("0.01"), Decimal("1")
FEHLER, WARNUNG = "FEHLER", "WARNUNG"
SOFTWARE = "PYRON ERP"
USTVA, ZM, OSS = UStMeldung.Art.USTVA, UStMeldung.Art.ZM, UStMeldung.Art.OSS
MONAT, QUARTAL = UStMeldung.Zeitraumtyp.MONAT, UStMeldung.Zeitraumtyp.QUARTAL
P = UStProtokoll.Aktion
UST_PRAEFIX = {"GR": "EL"}
PRAEFIX_LAND = {"EL": "GR"}

KZ_TEXT = {
    "21": "Nicht steuerbare sonstige Leistungen (§ 18b Satz 1 Nr. 2 UStG)",
    "41": "Innergemeinschaftliche Lieferungen an Abnehmer mit USt-IdNr.",
    "42": "Lieferungen des ersten Abnehmers bei innergemeinschaftlichen Dreiecksgeschäften",
    "43": "Weitere steuerfreie Umsätze mit Vorsteuerabzug (z. B. Ausfuhrlieferungen)",
    "44": "Innergemeinschaftliche Lieferungen neuer Fahrzeuge an Abnehmer ohne USt-IdNr.",
    "45": "Übrige nicht steuerbare Umsätze (Leistungsort nicht im Inland)",
    "48": "Steuerfreie Umsätze ohne Vorsteuerabzug",
    "60": "Steuerpflichtige Umsätze, für die der Leistungsempfänger die Steuer nach § 13b UStG schuldet",
    "81": "Steuerpflichtige Umsätze zum Steuersatz von 19 %",
    "86": "Steuerpflichtige Umsätze zum Steuersatz von 7 %",
    "87": "Steuerpflichtige Umsätze zum Steuersatz von 0 % (§ 12 Abs. 3 UStG)",
    "89": "Steuerpflichtige innergemeinschaftliche Erwerbe zum Steuersatz von 19 %",
    "93": "Steuerpflichtige innergemeinschaftliche Erwerbe zum Steuersatz von 7 %",
    "46": "Sonstige Leistungen eines im übrigen Gemeinschaftsgebiet ansässigen Unternehmers (§ 13b Abs. 1)",
    "47": "Steuer zu Kz 46",
    "84": "Andere Leistungen (§ 13b Abs. 2 UStG)",
    "85": "Steuer zu Kz 84",
    "66": "Vorsteuerbeträge aus Rechnungen von anderen Unternehmern",
    "61": "Vorsteuerbeträge aus dem innergemeinschaftlichen Erwerb von Gegenständen",
    "62": "Entstandene Einfuhrumsatzsteuer",
    "67": "Vorsteuerbeträge aus Leistungen im Sinne des § 13b UStG",
    "83": "Verbleibende Umsatzsteuer-Vorauszahlung bzw. verbleibender Überschuss (−)",
}
# Kennzahlen, deren Steuer ELSTER aus der (gerundeten) Bemessungsgrundlage berechnet
KZ_SATZ = {"81": Decimal(19), "86": Decimal(7), "87": NULL, "89": Decimal(19), "93": Decimal(7)}
# Reihenfolge im Formular; unbekannte Kennzahlen werden numerisch angehängt
KZ_REIHENFOLGE = ["81", "86", "87", "41", "44", "42", "43", "48", "60", "21", "45", "89", "93", "46", "47", "84",
                  "85", "66", "61", "62", "67", "83"]
VORSTEUER_KZ = {"66", "61", "62", "67", "63", "64", "59"}
MONATSNAMEN = ["Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September", "Oktober",
               "November", "Dezember"]


def heute():
    return timezone.localdate()


def protokoll(meldung, aktion, text="", benutzer=None):
    return UStProtokoll.objects.create(meldung=meldung, meldung_nummer=meldung.nummer if meldung else "",
                                       aktion=aktion, text=text[:500],
                                       benutzer=benutzer if getattr(benutzer, "pk", None) else None)


# ================================================================== Zeiträume und Fristen

def zeitraumtyp_fuer(art, einst=None):
    einst = einst or UStEinstellung.laden()
    if art == OSS:
        return QUARTAL
    if art == ZM:
        return QUARTAL if einst.zm_quartal else MONAT
    return QUARTAL if einst.voranmeldung_quartal else MONAT


def zeitraum_grenzen(jahr, typ, periode):
    if typ == QUARTAL:
        if not 1 <= periode <= 4:
            raise UStFehler("Quartal 1 bis 4 angeben.")
        m1, m2 = 3 * periode - 2, 3 * periode
    else:
        if not 1 <= periode <= 12:
            raise UStFehler("Monat 1 bis 12 angeben.")
        m1 = m2 = periode
    ende = date(jahr + (m2 == 12), m2 % 12 + 1, 1) - timedelta(days=1)
    return date(jahr, m1, 1), ende


def _werktag(tag):
    """Fällt die Frist auf Sa/So, endet sie am nächsten Montag (§ 108 Abs. 3 AO; Feiertage unberücksichtigt)."""
    while tag.weekday() >= 5:
        tag += timedelta(days=1)
    return tag


def _monat_plus(d, monate):
    m = d.month - 1 + monate
    return date(d.year + m // 12, m % 12 + 1, 1)


def abgabefrist(art, bis, einst=None):
    """UStVA: 10. des Folgemonats (+1 Monat bei Dauerfristverlängerung); ZM: 25. des Folgemonats;
    OSS: letzter Tag des auf das Quartal folgenden Monats."""
    einst = einst or UStEinstellung.laden()
    folge = _monat_plus(bis, 1)
    if art == USTVA:
        return _werktag(_monat_plus(bis, 2 if einst.dauerfristverlaengerung else 1).replace(day=10))
    if art == ZM:
        return _werktag(folge.replace(day=25))
    return _werktag(_monat_plus(folge, 1) - timedelta(days=1))


def zeitraum_vorbei(meldung, stichtag=None):
    return meldung.bis < (stichtag or heute())


def elster_zeitraum(meldung):
    """ELSTER-Zeitraum: 01–12 (Monat) bzw. 41–44 (Quartal)."""
    if meldung.zeitraumtyp == QUARTAL:
        return f"4{meldung.periode}"
    return f"{meldung.periode:02d}"


def letzte_zeitraeume(art, anzahl=6, einst=None):
    """Die letzten abgelaufenen Zeiträume (neueste zuerst) als Liste (jahr, typ, periode, von, bis)."""
    einst = einst or UStEinstellung.laden()
    typ = zeitraumtyp_fuer(art, einst)
    t = heute()
    j, p = t.year, (t.month if typ == MONAT else (t.month - 1) // 3 + 1)
    ergebnis = []
    for _ in range(anzahl):
        p -= 1
        if p == 0:
            j, p = j - 1, (12 if typ == MONAT else 4)
        von, bis = zeitraum_grenzen(j, typ, p)
        ergebnis.append((j, typ, p, von, bis))
    return ergebnis


# ================================================================== Rundung und Hilfen

def bmg_abrunden(wert):
    """Bemessungsgrundlage auf volle Euro abrunden (Richtung null, auch bei negativen Werten)."""
    return Decimal(wert or 0).quantize(EURO, ROUND_DOWN)


def euro_runden(wert):
    return Decimal(wert or 0).quantize(EURO, ROUND_HALF_UP)


def cent(wert):
    return Decimal(wert or 0).quantize(CENT, ROUND_HALF_UP)


def ust_id_normal(wert):
    return (wert or "").replace(" ", "").replace(".", "").replace("-", "").upper()


def _kz_key(kz):
    return (KZ_REIHENFOLGE.index(kz) if kz in KZ_REIHENFOLGE else 100 + int(kz) if kz.isdigit() else 999, kz)


def _zuordnungen():
    return {z.steuerschluessel_id: z for z in Steuerzuordnung.objects.all()}


def zm_art_fuer(st, zuordnung):
    if zuordnung is not None and zuordnung.zm_art:
        return zuordnung.zm_art
    return "L" if st.art == Steuerschluessel.Art.IGL else ""


def _zeilen_qs(von, bis):
    return Buchungszeile.objects.filter(buchung__belegdatum__gte=von, buchung__belegdatum__lte=bis,
                                        steuerschluessel__isnull=False)


# ================================================================== Berechnung

def berechne_ustva(von, bis):
    """→ (Zeilen als dict, Hinweise, Anzahl Buchungszeilen). Eine Abfrage für alle Summen."""
    schluessel = {s.pk: s for s in Steuerschluessel.objects.all()}
    zuo = _zuordnungen()
    bem, ust, vst, anz, gebucht = {}, {}, {}, {}, {}
    gesamt = 0
    for r in (_zeilen_qs(von, bis).values("steuerschluessel_id", "ist_steuer", "konto_id")
              .annotate(s=Sum("soll"), h=Sum("haben"), n=Count("id"))):
        st = schluessel[r["steuerschluessel_id"]]
        z = zuo.get(st.pk)
        if z is not None and z.oss_land:
            continue
        gesamt += r["n"]
        soll, haben = r["s"] or NULL, r["h"] or NULL
        if not r["ist_steuer"]:
            if st.kz_bemessung:
                ausgang = st.art in ("UST", "IGL", "FREI")
                kz = st.kz_bemessung
                bem[kz] = bem.get(kz, NULL) + ((haben - soll) if ausgang else (soll - haben))
                anz[kz] = anz.get(kz, 0) + r["n"]
            continue
        if st.art == "UST" or (st.zwei_seitig and r["konto_id"] == st.gegenkonto_id):
            kz = st.kz_steuer or st.kz_bemessung
            if not kz:
                continue
            ust[kz] = ust.get(kz, NULL) + (haben - soll)
        else:
            kz = st.kz_vorsteuer or "66"
            vst[kz] = vst.get(kz, NULL) + (soll - haben)
        anz[kz] = anz.get(kz, 0) + r["n"]
    hinweise, zeilen = [], {}
    summe_ust, summe_vst = NULL, NULL
    for kz, b in bem.items():
        gerundet = bmg_abrunden(b)
        steuer = None
        if kz in KZ_SATZ:
            steuer = cent(gerundet * KZ_SATZ[kz] / 100)
            summe_ust += steuer
            g = cent(ust.pop(kz, NULL))
            gebucht[kz] = g
            if abs(g - steuer) >= Decimal("1.00"):
                hinweise.append((WARNUNG, f"Kz {kz}: gebuchte Steuer {g} € weicht um mehr als 1 € von der aus der "
                                          f"Bemessungsgrundlage berechneten Steuer {steuer} € ab."))
        zeilen[kz] = {"kennzahl": kz, "bemessung": cent(b), "wert": gerundet, "steuer": steuer, "anzahl": anz.get(kz, 0)}
    for kz, s in ust.items():
        s = cent(s)
        summe_ust += s
        if kz in zeilen:  # Steuer zu einer Bemessungs-Kz ohne festen Satz (z. B. 84 → eigene Steuer-Kz fehlt)
            zeilen[kz]["steuer"] = s
            hinweise.append((WARNUNG, f"Kz {kz}: Steuer ohne eigene Steuer-Kennzahl – Steuerschlüssel prüfen."))
        else:
            zeilen[kz] = {"kennzahl": kz, "bemessung": None, "wert": s, "steuer": None, "anzahl": anz.get(kz, 0)}
    for kz, s in vst.items():
        s = cent(s)
        summe_vst += s
        if kz in zeilen:
            zeilen[kz]["wert"] = cent(zeilen[kz]["wert"]) + s
        else:
            zeilen[kz] = {"kennzahl": kz, "bemessung": None, "wert": s, "steuer": None, "anzahl": anz.get(kz, 0)}
    zahllast = summe_ust - summe_vst
    zeilen["83"] = {"kennzahl": "83", "bemessung": None, "wert": zahllast, "steuer": None, "anzahl": 0}
    liste = []
    for kz in sorted(zeilen, key=_kz_key):
        z = zeilen[kz]
        z["bezeichnung"] = KZ_TEXT.get(kz, f"Kennzahl {kz}")
        liste.append(z)
    summe_bem = sum((z["bemessung"] or NULL for z in liste), NULL)
    return liste, hinweise, gesamt, summe_bem, zahllast


def _partner_subquery():
    return Subquery(Buchungszeile.objects.filter(buchung=OuterRef("buchung"), partner__isnull=False)
                    .order_by("position").values("partner")[:1])


def berechne_zm(von, bis):
    schluessel = {s.pk: s for s in Steuerschluessel.objects.all()}
    zuo = _zuordnungen()
    relevante = [pk for pk, st in schluessel.items() if zm_art_fuer(st, zuo.get(pk))]
    gruppen, hinweise, gesamt = {}, [], 0
    qs = (_zeilen_qs(von, bis).filter(ist_steuer=False, steuerschluessel_id__in=relevante)
          .annotate(bpartner=_partner_subquery())
          .values("steuerschluessel_id", "partner_id", "bpartner").annotate(s=Sum("soll"), h=Sum("haben"),
                                                                           n=Count("id")))
    for r in qs:
        partner_id = r["partner_id"] or r["bpartner"]
        art = zm_art_fuer(schluessel[r["steuerschluessel_id"]], zuo.get(r["steuerschluessel_id"]))
        key = (partner_id, art)
        g = gruppen.setdefault(key, {"betrag": NULL, "anzahl": 0})
        g["betrag"] += (r["h"] or NULL) - (r["s"] or NULL)
        g["anzahl"] += r["n"]
        gesamt += r["n"]
    partner = Geschaeftspartner.objects.in_bulk({p for p, _ in gruppen if p})
    zeilen = []
    for (pid, art), g in gruppen.items():
        p = partner.get(pid)
        uid = ust_id_normal(p.ust_id if p else "")
        praefix = uid[:2]
        zeilen.append({"partner": p, "ust_id": uid, "land": PRAEFIX_LAND.get(praefix, praefix) if uid else "",
                       "zm_art": art, "bemessung": cent(g["betrag"]), "wert": euro_runden(g["betrag"]),
                       "anzahl": g["anzahl"], "bezeichnung": p.name if p else "ohne Partner"})
    zeilen.sort(key=lambda z: (z["ust_id"] or "~", z["zm_art"]))
    summe = sum((z["bemessung"] for z in zeilen), NULL)
    return zeilen, hinweise, gesamt, summe, NULL


def berechne_oss(von, bis):
    schluessel = {s.pk: s for s in Steuerschluessel.objects.all()}
    zuo = {pk: z for pk, z in _zuordnungen().items() if z.oss_land}
    gruppen, gesamt = {}, 0
    for r in (_zeilen_qs(von, bis).filter(steuerschluessel_id__in=list(zuo)).values("steuerschluessel_id", "ist_steuer")
              .annotate(s=Sum("soll"), h=Sum("haben"), n=Count("id"))):
        st = schluessel[r["steuerschluessel_id"]]
        key = (zuo[st.pk].oss_land, st.satz)
        g = gruppen.setdefault(key, {"bem": NULL, "steuer": NULL, "anzahl": 0})
        g["steuer" if r["ist_steuer"] else "bem"] += (r["h"] or NULL) - (r["s"] or NULL)
        g["anzahl"] += r["n"]
        gesamt += r["n"]
    zeilen = [{"land": land, "satz": satz, "bemessung": cent(g["bem"]), "wert": cent(g["bem"]),
               "steuer": cent(g["steuer"]), "anzahl": g["anzahl"], "bezeichnung": f"Fernverkäufe/Leistungen {land}"}
              for (land, satz), g in sorted(gruppen.items())]
    return (zeilen, [], gesamt, sum((z["bemessung"] for z in zeilen), NULL),
            sum((z["steuer"] for z in zeilen), NULL))


BERECHNUNG = {USTVA: berechne_ustva, ZM: berechne_zm, OSS: berechne_oss}


def werte_pruefsumme(zeilen):
    """SHA-256 über die gemeldeten Werte (zur Erkennung von Änderungen in der Fibu seit der Freigabe)."""
    daten = [[z.get("kennzahl", ""), z.get("land", ""), z.get("ust_id", ""), z.get("zm_art", ""),
              str(z.get("satz") if z.get("satz") is not None else ""), str(z.get("bemessung") or ""), str(z["wert"]),
              str(z.get("steuer") if z.get("steuer") is not None else "")] for z in zeilen]
    return sha256(json.dumps(daten, ensure_ascii=False))


def _zeilen_als_dict(meldung):
    return [{"kennzahl": z.kennzahl, "land": z.land, "ust_id": z.ust_id, "zm_art": z.zm_art, "satz": z.satz,
             "bemessung": z.bemessung, "wert": z.wert, "steuer": z.steuer} for z in meldung.zeilen.order_by("nr")]


def _speichern(meldung, ergebnis):
    zeilen, _hinweise, gesamt, summe_bem, summe_steuer = ergebnis
    meldung.zeilen.all().delete()
    UStMeldezeile.objects.bulk_create([UStMeldezeile(
        meldung=meldung, nr=i, kennzahl=z.get("kennzahl", ""), bezeichnung=(z.get("bezeichnung") or "")[:200],
        land=z.get("land", ""), ust_id=z.get("ust_id", ""), partner=z.get("partner"), zm_art=z.get("zm_art", ""),
        satz=z.get("satz"), bemessung=z.get("bemessung"), wert=z["wert"], steuer=z.get("steuer"),
        anzahl=z.get("anzahl", 0)) for i, z in enumerate(zeilen, 1)])
    meldung.anzahl_zeilen = len(zeilen)
    meldung.anzahl_buchungszeilen = gesamt
    meldung.summe_bemessung = summe_bem
    meldung.summe_steuer = summe_steuer
    meldung.werte_pruefsumme = werte_pruefsumme(zeilen)
    meldung.berechnet_am = timezone.now()
    meldung.save()
    return meldung


def meldung_erzeugen(art, jahr, periode, benutzer=None, zeitraumtyp=None):
    """Originalmeldung anlegen (bzw. vorhandenen Entwurf neu berechnen)."""
    if art not in BERECHNUNG:
        raise UStFehler("Unbekannte Meldungsart.")
    einst = UStEinstellung.laden()
    if art == OSS and not einst.oss_teilnahme:
        raise UStFehler("OSS-Teilnahme ist in den Einstellungen nicht aktiviert.")
    typ = zeitraumtyp or zeitraumtyp_fuer(art, einst)
    if art == OSS and typ != QUARTAL:
        raise UStFehler("Die OSS-Meldung ist vierteljährlich abzugeben.")
    von, bis = zeitraum_grenzen(jahr, typ, periode)
    with transaction.atomic():
        vorhanden = (UStMeldung.objects.select_for_update()
                     .filter(art=art, jahr=jahr, zeitraumtyp=typ, periode=periode, korrektur_von__isnull=True).first())
        if vorhanden:
            if not vorhanden.ist_entwurf:
                raise UStFehler(f"Für {vorhanden.zeitraum_text} gibt es bereits die Meldung {vorhanden.nummer} "
                                f"({vorhanden.get_status_display()}) – bitte eine Korrekturmeldung anlegen.")
            return neu_berechnen(vorhanden, benutzer)
        m = UStMeldung.objects.create(nummer=naechste_nummer("UST_MELDUNG", bis), art=art, jahr=jahr,
                                      zeitraumtyp=typ, periode=periode, von=von, bis=bis, erstellt_von=benutzer)
        _speichern(m, BERECHNUNG[art](von, bis))
        protokoll(m, P.ERSTELLT, f"{m.get_art_display()} {m.zeitraum_text}: {m.anzahl_zeilen} Zeile(n)", benutzer)
    return m


def _nur_entwurf(m):
    if not m.ist_entwurf:
        raise UStFehler(f"Meldung {m.nummer} ist {m.get_status_display().lower()} – nur Entwürfe sind änderbar.")


def neu_berechnen(m, benutzer=None):
    _nur_entwurf(m)
    with transaction.atomic():
        _speichern(m, BERECHNUNG[m.art](m.von, m.bis))
        protokoll(m, P.BERECHNET, f"{m.anzahl_zeilen} Zeile(n), Summe {m.summe_steuer} €", benutzer)
    return m


def korrektur_anlegen(m, grund, benutzer=None):
    """Korrekturmeldung (berichtigte Anmeldung) zu einer abgegebenen Meldung: neuer Entwurf mit Verweis."""
    if not m.ist_abgegeben:
        raise UStFehler("Eine Korrektur ist nur zu einer abgegebenen Meldung möglich – Entwurf neu berechnen.")
    if not (grund or "").strip():
        raise UStFehler("Bitte den Grund der Korrektur angeben.")
    offen = UStMeldung.objects.filter(art=m.art, jahr=m.jahr, zeitraumtyp=m.zeitraumtyp, periode=m.periode,
                                      status__in=[UStMeldung.Status.ENTWURF, UStMeldung.Status.FREIGEGEBEN]).first()
    if offen:
        raise UStFehler(f"Für diesen Zeitraum gibt es bereits die offene Meldung {offen.nummer}.")
    with transaction.atomic():
        neu = UStMeldung.objects.create(nummer=naechste_nummer("UST_MELDUNG", m.bis), art=m.art, jahr=m.jahr,
                                        zeitraumtyp=m.zeitraumtyp, periode=m.periode, von=m.von, bis=m.bis,
                                        korrektur_von=m, korrekturgrund=grund.strip()[:300], erstellt_von=benutzer)
        _speichern(neu, BERECHNUNG[m.art](m.von, m.bis))
        protokoll(neu, P.KORREKTUR, f"Korrektur zu {m.nummer}: {grund.strip()}", benutzer)
        protokoll(m, P.KORREKTUR, f"Korrekturmeldung {neu.nummer} angelegt", benutzer)
    return neu


def verwerfen(m, benutzer=None):
    _nur_entwurf(m)
    with transaction.atomic():
        protokoll(m, P.VERWORFEN, f"Entwurf {m.nummer} verworfen", benutzer)
        m.delete()


# ================================================================== Prüfung

def _perioden_offen(m):
    return Periode.objects.filter(beginn__lte=m.bis, ende__gte=m.von, gesperrt=False).count()


def pruefen(m, zeilen=None):
    """Plausibilitätsprüfung → Liste von {stufe, text}. Fehler verhindern Freigabe und Abgabe."""
    einst = UStEinstellung.laden()
    zeilen = list(m.zeilen.select_related("partner").order_by("nr")) if zeilen is None else zeilen
    e = []
    mandant = Mandant.aktuell()
    if m.art == USTVA:
        if not einst.steuernummer or len(einst.steuernummer) != 13:
            e.append({"stufe": FEHLER, "text": "Steuernummer im 13-stelligen ELSTER-Format fehlt (Einstellungen)."})
        _, hinweise, *_ = berechne_ustva(m.von, m.bis) if m.ist_entwurf else ([], [], 0, 0, 0)
        e += [{"stufe": s, "text": t} for s, t in hinweise]
    else:
        uid = ust_id_normal(mandant.ust_id if mandant else "")
        if not uid.startswith("DE") or len(uid) != 11:
            e.append({"stufe": FEHLER, "text": "Eigene USt-IdNr. (DE + 9 Ziffern) fehlt im Mandanten."})
    if m.art == ZM:
        for z in zeilen:
            if not z.ust_id:
                e.append({"stufe": FEHLER, "text": f"Zeile {z.nr} ({z.bezeichnung}): USt-IdNr. des Erwerbers fehlt."})
            elif z.ust_id.startswith("DE"):
                e.append({"stufe": FEHLER, "text": f"Zeile {z.nr}: deutsche USt-IdNr. {z.ust_id} gehört nicht in "
                                                   "die ZM."})
            elif PRAEFIX_LAND.get(z.ust_id[:2], z.ust_id[:2]) not in OSS_LAENDER and z.ust_id[:2] != "XI":
                e.append({"stufe": FEHLER, "text": f"Zeile {z.nr}: {z.ust_id} ist keine USt-IdNr. eines anderen "
                                                   "EU-Mitgliedstaats."})
            if z.wert < 0:
                e.append({"stufe": WARNUNG, "text": f"Zeile {z.nr}: negativer Betrag (Minderung, z. B. Gutschrift)."})
    if m.art == OSS:
        for z in zeilen:
            if z.satz is None or z.satz <= 0:
                e.append({"stufe": FEHLER, "text": f"Zeile {z.nr} ({z.land}): Steuersatz fehlt."})
            elif z.bemessung and abs(cent(z.bemessung * z.satz / 100) - (z.steuer or NULL)) > Decimal("1.00"):
                e.append({"stufe": WARNUNG, "text": f"Zeile {z.nr} ({z.land}): Steuer weicht von "
                                                    f"Bemessungsgrundlage × {z.satz} % ab."})
    if not zeilen or (m.art == USTVA and all(z.wert == 0 for z in zeilen)):
        e.append({"stufe": WARNUNG, "text": "Keine Werte im Zeitraum (Nullmeldung)."})
    if not zeitraum_vorbei(m):
        e.append({"stufe": FEHLER, "text": f"Der Zeitraum endet erst am {m.bis:%d.%m.%Y}."})
    offen = _perioden_offen(m)
    if offen:
        e.append({"stufe": WARNUNG, "text": f"{offen} Buchungsperiode(n) im Zeitraum noch nicht gesperrt – "
                                            "Nachbuchungen würden eine Korrekturmeldung erfordern."})
    return e


def hat_fehler(pruefung):
    return any(p["stufe"] == FEHLER for p in pruefung)


def abweichung_seit_abgabe(m):
    """Bei abgegebenen Meldungen: haben sich die Fibu-Werte seither geändert (→ Korrektur nötig)?"""
    if m.ist_entwurf:
        return False
    return werte_pruefsumme(BERECHNUNG[m.art](m.von, m.bis)[0]) != m.werte_pruefsumme


# ================================================================== Freigabe und Abgabe

def freigabe_dokumentieren(m, stb_name, stb_datum, vermerk="", benutzer=None):
    """Freigabe durch den Steuerberater festhalten. Werte werden zuvor neu berechnet und eingefroren."""
    _nur_entwurf(m)
    if not (stb_name or "").strip() or not stb_datum:
        raise UStFehler("Name des Steuerberaters und Datum der Freigabe angeben.")
    if stb_datum > heute():
        raise UStFehler("Das Freigabedatum darf nicht in der Zukunft liegen.")
    with transaction.atomic():
        m = UStMeldung.objects.select_for_update().get(pk=m.pk)
        _nur_entwurf(m)
        _speichern(m, BERECHNUNG[m.art](m.von, m.bis))
        p = pruefen(m)
        if hat_fehler(p):
            raise UStFehler("Freigabe nicht möglich: " + "; ".join(x["text"] for x in p if x["stufe"] == FEHLER))
        m.status = UStMeldung.Status.FREIGEGEBEN
        m.stb_name, m.stb_datum, m.stb_vermerk = stb_name.strip()[:120], stb_datum, (vermerk or "").strip()[:500]
        m.freigabe_erfasst_von = benutzer if getattr(benutzer, "pk", None) else None
        m.freigabe_erfasst_am = timezone.now()
        m.save()
        protokoll(m, P.FREIGEGEBEN, f"Freigabe durch {m.stb_name} am {stb_datum:%d.%m.%Y}"
                                    f"{' – ' + m.stb_vermerk if m.stb_vermerk else ''}; Werte-SHA-256 "
                                    f"{m.werte_pruefsumme[:16]}…", benutzer)
    return m


def freigabe_zuruecknehmen(m, grund, benutzer=None):
    if m.status != UStMeldung.Status.FREIGEGEBEN:
        raise UStFehler("Nur eine freigegebene, noch nicht abgegebene Meldung kann zurückgenommen werden.")
    if not (grund or "").strip():
        raise UStFehler("Bitte den Grund angeben.")
    with transaction.atomic():
        alt = f"{m.stb_name} {m.stb_datum:%d.%m.%Y}"
        m.status = UStMeldung.Status.ENTWURF
        m.stb_name, m.stb_datum, m.stb_vermerk = "", None, ""
        m.freigabe_erfasst_von, m.freigabe_erfasst_am = None, None
        m.save()
        protokoll(m, P.FREIGABE_ZURUECK, f"Freigabe ({alt}) zurückgenommen: {grund.strip()}", benutzer)
    return m


def abgeben(m, benutzer=None, uebermittelt_am=None, transferticket=""):
    """Abgabe: Exportdateien erzeugen, mit SHA-256 archivieren und festschreiben (danach unveränderbar)."""
    if m.status != UStMeldung.Status.FREIGEGEBEN:
        raise UStFehler("Vor der Abgabe muss die Freigabe durch den Steuerberater dokumentiert sein.")
    if werte_pruefsumme(BERECHNUNG[m.art](m.von, m.bis)[0]) != m.werte_pruefsumme:
        raise UStFehler("Die Fibu-Werte haben sich seit der Freigabe geändert – Freigabe zurücknehmen, neu "
                        "berechnen und erneut freigeben lassen.")
    if uebermittelt_am and uebermittelt_am > heute():
        raise UStFehler("Das Übermittlungsdatum darf nicht in der Zukunft liegen.")
    with transaction.atomic():
        m = UStMeldung.objects.select_for_update().get(pk=m.pk)
        m.dateiname = dateiname(m)
        m.xml_datei, m.csv_datei = export_xml(m), export_csv(m)
        m.pruefsumme_xml, m.pruefsumme_csv = sha256(m.xml_datei), sha256(m.csv_datei)
        m.status = UStMeldung.Status.ABGEGEBEN
        m.abgegeben_von = benutzer if getattr(benutzer, "pk", None) else None
        m.abgegeben_am = timezone.now()
        m.uebermittelt_am = uebermittelt_am or heute()
        m.transferticket = (transferticket or "").strip()[:60]
        m.save()
        protokoll(m, P.ABGEGEBEN, f"Festgeschrieben; XML {m.pruefsumme_xml[:16]}…, CSV {m.pruefsumme_csv[:16]}…"
                                  f"{'; Transferticket ' + m.transferticket if m.transferticket else ''}", benutzer)
    return m


# ================================================================== Export

def dateiname(m):
    return f"{m.art}_{m.jahr}_{m.zeitraumtyp[0]}{m.periode:02d}_{m.nummer}".replace("/", "-")


def _betrag(wert, ganz=False):
    wert = Decimal(wert or 0)
    return str(int(wert)) if ganz else f"{wert.quantize(CENT, ROUND_HALF_UP):.2f}"


def _xml_text(root):
    ET.indent(root)
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="unicode") + "\n"


def _datenlieferant(parent, mandant):
    dl = ET.SubElement(parent, "DatenLieferant")
    for tag, wert in (("Name", mandant.name if mandant else ""), ("Strasse", mandant.strasse if mandant else ""),
                      ("PLZ", mandant.plz if mandant else ""), ("Ort", mandant.ort if mandant else "")):
        ET.SubElement(dl, tag).text = wert or ""


def export_xml(m):
    """UStVA: ELSTER-XML „Anmeldungssteuern“ (Datenteil zur Übermittlung über ERiC/Steuerberater-Software).
    ZM/OSS: strukturierte XML-Datei zur Archivierung und Weitergabe an den Steuerberater."""
    einst, mandant = UStEinstellung.laden(), Mandant.aktuell()
    zeilen = list(m.zeilen.order_by("nr"))
    if m.art == USTVA:
        root = ET.Element("Elster", xmlns="http://www.elster.de/elsterxml/schema/v11")
        th = ET.SubElement(root, "TransferHeader", version="11")
        ET.SubElement(th, "Verfahren").text = "ElsterAnmeldung"
        ET.SubElement(th, "DatenArt").text = "UStVA"
        ET.SubElement(th, "Vorgang").text = "send-Auth"
        if einst.testmerker:
            ET.SubElement(th, "Testmerker").text = "700000004"
        ET.SubElement(th, "HerstellerID").text = "00000"
        dt = ET.SubElement(root, "DatenTeil")
        nb = ET.SubElement(dt, "Nutzdatenblock")
        nh = ET.SubElement(nb, "NutzdatenHeader", version="11")
        ET.SubElement(nh, "NutzdatenTicket").text = m.nummer
        emp = ET.SubElement(nh, "Empfaenger", id="F")
        emp.text = einst.steuernummer[:4]
        ET.SubElement(nh, "Hersteller").text = SOFTWARE
        nd = ET.SubElement(nb, "Nutzdaten")
        an = ET.SubElement(nd, "Anmeldungssteuern", art="UStVA", version=f"{m.jahr}01")
        _datenlieferant(an, mandant)
        ET.SubElement(an, "Erstellungsdatum").text = heute().strftime("%Y%m%d")
        sf = ET.SubElement(ET.SubElement(an, "Steuerfall"), "Umsatzsteuervoranmeldung")
        ET.SubElement(sf, "Jahr").text = str(m.jahr)
        ET.SubElement(sf, "Zeitraum").text = elster_zeitraum(m)
        ET.SubElement(sf, "Steuernummer").text = einst.steuernummer
        ET.SubElement(sf, "Kz09").text = f"{SOFTWARE}*{einst.berater_name or (mandant.name if mandant else '')}"[:90]
        if m.ist_korrektur:
            ET.SubElement(sf, "Kz10").text = "1"
        for z in zeilen:
            if z.kennzahl == "83" or z.wert != 0:
                ganz = z.bemessung is not None
                ET.SubElement(sf, f"Kz{z.kennzahl}").text = _betrag(z.wert, ganz)
        return _xml_text(root)
    tag = "ZusammenfassendeMeldung" if m.art == ZM else "OSSMeldung"
    root = ET.Element(tag, version="1", software=SOFTWARE)
    kopf = ET.SubElement(root, "Kopf")
    ET.SubElement(kopf, "Nummer").text = m.nummer
    ET.SubElement(kopf, "UStIdNr").text = ust_id_normal(mandant.ust_id if mandant else "")
    ET.SubElement(kopf, "Name").text = mandant.name if mandant else ""
    ET.SubElement(kopf, "Jahr").text = str(m.jahr)
    ET.SubElement(kopf, "Zeitraumtyp").text = m.zeitraumtyp
    ET.SubElement(kopf, "Periode").text = str(m.periode)
    ET.SubElement(kopf, "Korrektur").text = "1" if m.ist_korrektur else "0"
    if m.ist_korrektur:
        ET.SubElement(kopf, "KorrigiertMeldung").text = m.korrektur_von.nummer
    pos = ET.SubElement(root, "Positionen")
    for z in zeilen:
        p = ET.SubElement(pos, "Position", nr=str(z.nr))
        if m.art == ZM:
            ET.SubElement(p, "Laenderkennzeichen").text = z.ust_id[:2]
            ET.SubElement(p, "UStIdNr").text = z.ust_id[2:]
            ET.SubElement(p, "Betrag").text = _betrag(z.wert, ganz=True)
            ET.SubElement(p, "ArtDerLeistung").text = z.zm_art
        else:
            ET.SubElement(p, "Mitgliedstaat").text = z.land
            ET.SubElement(p, "Steuersatz").text = f"{z.satz:.2f}"
            ET.SubElement(p, "Bemessungsgrundlage").text = _betrag(z.bemessung)
            ET.SubElement(p, "Steuerbetrag").text = _betrag(z.steuer)
    if m.art == OSS:
        ET.SubElement(root, "SummeSteuer").text = _betrag(m.summe_steuer)
    return _xml_text(root)


def export_csv(m):
    """UStVA: Kennzahlenliste (Semikolon); ZM: CSV-Import für BZStOnline (Komma, Kopfzeile);
    OSS: Semikolon-CSV je Mitgliedstaat und Steuersatz."""
    puffer = io.StringIO()
    zeilen = list(m.zeilen.order_by("nr"))
    if m.art == ZM:
        w = csv.writer(puffer, delimiter=",", lineterminator="\r\n")
        w.writerow(["Laenderkennzeichen", "USt-IdNr.", "Betrag(EUR)", "Art der Leistung"])
        for z in zeilen:
            w.writerow([z.ust_id[:2], z.ust_id[2:], _betrag(z.wert, ganz=True), z.zm_art])
        return puffer.getvalue()
    w = csv.writer(puffer, delimiter=";", lineterminator="\r\n")
    if m.art == USTVA:
        w.writerow(["Kennzahl", "Bezeichnung", "Bemessungsgrundlage exakt", "Gemeldeter Wert", "Steuer"])
        for z in zeilen:
            w.writerow([z.kennzahl, z.bezeichnung, "" if z.bemessung is None else _betrag(z.bemessung).replace(".", ","),
                        _betrag(z.wert, z.bemessung is not None).replace(".", ","),
                        "" if z.steuer is None else _betrag(z.steuer).replace(".", ",")])
        return puffer.getvalue()
    w.writerow(["Mitgliedstaat", "Steuersatz", "Bemessungsgrundlage EUR", "Steuerbetrag EUR"])
    for z in zeilen:
        w.writerow([z.land, f"{z.satz:.2f}".replace(".", ","), _betrag(z.bemessung).replace(".", ","),
                    _betrag(z.steuer).replace(".", ",")])
    return puffer.getvalue()


def export_inhalt(m, format_, benutzer=None):
    """→ (Inhalt, Dateiname, MIME-Typ). Abgegeben: archivierte Datei; sonst Vorschau."""
    if format_ not in ("xml", "csv"):
        raise UStFehler("Unbekanntes Format.")
    if m.ist_abgegeben:
        inhalt = m.xml_datei if format_ == "xml" else m.csv_datei
        if sha256(inhalt) != (m.pruefsumme_xml if format_ == "xml" else m.pruefsumme_csv):
            raise UStFehler(f"SHA-256 der archivierten {format_.upper()}-Datei von {m.nummer} stimmt nicht – "
                            "Datei wird nicht ausgeliefert.")
        name = m.dateiname
    else:
        inhalt = export_xml(m) if format_ == "xml" else export_csv(m)
        name = f"VORSCHAU_{dateiname(m)}"
    protokoll(m, P.EXPORT, f"{format_.upper()} {'Archiv' if m.ist_abgegeben else 'Vorschau'}", benutzer)
    typ = "application/xml" if format_ == "xml" else "text/csv"
    return inhalt, f"{name}.{format_}", f"{typ}; charset=utf-8"


# ================================================================== Übersicht

def fristen_uebersicht(einst=None, anzahl=6):
    """Je Meldungsart die letzten Zeiträume mit Frist und vorhandenen Meldungen (eine Abfrage)."""
    einst = einst or UStEinstellung.laden()
    arten = [USTVA, ZM] + ([OSS] if einst.oss_teilnahme else [])
    zeitraeume = {art: letzte_zeitraeume(art, anzahl, einst) for art in arten}
    jahre = {j for liste in zeitraeume.values() for j, *_ in liste}
    vorhanden = {}
    for m in UStMeldung.objects.filter(jahr__in=jahre, art__in=arten).order_by("pk"):
        vorhanden.setdefault((m.art, m.jahr, m.zeitraumtyp, m.periode), []).append(m)
    ergebnis = []
    for art in arten:
        zeilen = []
        for j, typ, p, von, bis in zeitraeume[art]:
            liste = vorhanden.get((art, j, typ, p), [])
            text = f"Q{p}/{j}" if typ == QUARTAL else f"{MONATSNAMEN[p - 1]} {j}"
            frist = abgabefrist(art, bis, einst)
            erledigt = any(x.status == UStMeldung.Status.ABGEGEBEN for x in liste)
            zeilen.append({"jahr": j, "typ": typ, "periode": p, "text": text, "frist": frist, "meldungen": liste,
                           "erledigt": erledigt, "ueberfaellig": not erledigt and frist < heute()})
        ergebnis.append({"art": art, "name": UStMeldung.Art(art).label, "zeilen": zeilen})
    return ergebnis


def zuordnung_speichern(st, zm_art, oss_land, benutzer=None):
    if zm_art and oss_land:
        raise UStFehler("Ein Steuerschlüssel kann nicht gleichzeitig ZM- und OSS-relevant sein.")
    if oss_land and st.art != Steuerschluessel.Art.UST:
        raise UStFehler("OSS-Land nur für Steuerschlüssel der Art „Umsatzsteuer (Ausgang)“ mit ausländischem Satz.")
    z, _ = Steuerzuordnung.objects.update_or_create(steuerschluessel=st,
                                                    defaults={"zm_art": zm_art or "", "oss_land": oss_land or ""})
    protokoll(None, P.EINSTELLUNG, f"Zuordnung {st.kontenrahmen} {st.code}: ZM „{zm_art or '–'}“, OSS "
                                   f"„{oss_land or '–'}“", benutzer)
    return z


def steuerschluessel_mit_zuordnung():
    zuo = _zuordnungen()
    liste = list(Steuerschluessel.objects.filter(kontenrahmen=rahmen()).order_by("code"))
    for st in liste:
        z = zuo.get(st.pk)
        st.zuordnung = z
        st.zm_wirksam = zm_art_fuer(st, z)
        st.oss_wirksam = z.oss_land if z else ""
    return liste
