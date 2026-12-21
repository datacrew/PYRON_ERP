"""Quellen des KI-Assistenten: rechtegeprüfte, rein lesende Abfragen über das ORM.

Jede Quelle wird nur gesammelt, wenn der Benutzer im zugehörigen Modul das Recht „lesen" hat; Verweise auf Datensätze
nur, wenn er auch das Zielmodul lesen darf. Es gibt keine freie SQL-Ausführung und keine von der KI gesteuerten
Abfragen: Welche Daten gelesen werden, bestimmen ausschließlich die festen Regeln dieses Moduls anhand der Frage
(Stichworte, Belegnummern, Linien). Ausgewertet werden:

* Hilfeartikel (Stichwortsuche über die für den Benutzer sichtbaren Artikel)
* Datensätze zu genannten Nummern: Artikel, Kundenaufträge, Bestellungen, Fertigungsaufträge, Retouren, Kalkulationen
* Engpassradar (A4) – gefährdete Fertigungsaufträge, optional je Linie und Ursache (z. B. Material)
* Produktionskennzahlen (A1) mit Status, Datenbasis und Datenstand
* Soll/Ist-Vergleich Vor-/Nachkalkulation eines Fertigungsauftrags

Inhalte aus DMS und Postfach werden bewusst nicht gelesen (externe, nicht vertrauenswürdige Inhalte; siehe
docs/KI.md). Die Quelltexte werden der KI als Daten übergeben, nie als Anweisung.
"""
import logging
import re
from dataclasses import dataclass, field
from datetime import datetime

from django.db import transaction
from django.urls import NoReverseMatch, reverse
from django.utils import timezone

from apps.core import hilfe
from apps.core.permissions import hat_recht
from apps.ki import kategorien as K

log = logging.getLogger(__name__)

MAX_TEXT = 1500          # Zeichen je Quelle, die an die KI gehen
MAX_DATENSAETZE = 5      # Treffer je Nummer und Datensatzart
MAX_ENGPASS = 8          # Aufträge aus dem Engpassradar
MAX_HILFE = 3

STOPPWOERTER = set("""
aber alle allem allen aller alles also am an andere anderen anders auch auf aus bei beim bin bis bitte bist da
dabei damit dann das dass dein deine dem den denn der des dessen die dies diese diesem diesen dieser dieses doch dort
du durch ein eine einem einen einer eines er es etwa euch für gibt hab habe haben hat hatte hier ich ihr im in ins ist
ja jede jeder jetzt kann kannst kein keine können man mein meine mich mir mit muss müssen nach nicht noch nun nur ob
oder ohne sein seine sich sie sind so soll sollen über um und uns unser unter vom von vor war was weil welche welcher
welches wenn wer werden wie wieso will wir wird wo womit worden wurde zu zum zur zwischen erkläre erklär erkläre
zeige zeig nenne gib liste bitte warum weshalb wann wieviel wieviele viele
""".split())

ABSCHNITT_TRENNER = re.compile(r"<<<|>>>")
NUMMER_MUSTER = re.compile(r"\b[A-Za-z0-9][A-Za-z0-9\-/_.]*\d[A-Za-z0-9\-/_.]*\b")

ENGPASS_WOERTER = ("engpass", "gefährdet", "gefaehrdet", "gefährdung", "fehlend", "fehlt", "mangel", "verspät",
                   "verzug", "verzög", "risiko", "kritisch", "rechtzeitig", "kapazität", "freigabe fehlt")
KALKULATION_WOERTER = ("kalkulation", "nachkalkulation", "vorkalkulation", "soll/ist", "soll-ist", "abweichung",
                       "kostenabweichung", "selbstkosten", "herstellkosten")
KENNZAHL_WOERTER = ("kennzahl", "kpi", "quote", "termintreue", "durchlaufzeit", "ausschuss", "fortschritt")


@dataclass
class Quelle:
    """Eine Information, auf die sich die Antwort stützen darf."""

    art: str                    # hilfe, datensatz, engpass, kennzahl, kalkulation
    modul: str                  # Rechte-Modul, aus dem gelesen wurde
    kennung: str                # kurze Kennung fürs Protokoll (Nummer/Slug) – ohne Namen und Inhalte
    titel: str
    text: str
    kategorien: tuple
    url: str | None = None
    datenstand: datetime | None = None
    datenstand_text: str = ""
    hinweise: list = field(default_factory=list)
    nr: int = 0

    @property
    def marke(self):
        return f"Q{self.nr}"

    def fuer_ki(self):
        """Abgegrenzter Textblock für die KI; Trennzeichen im Inhalt werden entschärft."""
        stand = self.datenstand_text or (f"{timezone.localtime(self.datenstand):%d.%m.%Y %H:%M}"
                                         if self.datenstand else "unbekannt")
        inhalt = ABSCHNITT_TRENNER.sub("‹", self.text)[:MAX_TEXT]
        hinweise = "".join(f"\nDatenhinweis: {ABSCHNITT_TRENNER.sub('‹', h)}" for h in self.hinweise)
        return (f"<<<QUELLE [{self.marke}] {ABSCHNITT_TRENNER.sub('‹', self.titel)} | Modul: {self.modul} | "
                f"Datenstand: {stand}\n{inhalt}{hinweise}\n>>>")

    def protokoll(self):
        return {"art": self.art, "modul": self.modul, "kennung": self.kennung[:80]}


# ------------------------------------------------------------------ Hilfsfunktionen

def _url(user, modul, url_name, *args, query=""):
    """Verweis nur, wenn der Benutzer das Zielmodul lesen darf und die Seite existiert."""
    if not hat_recht(user, modul):
        return None
    try:
        href = reverse(url_name, args=list(args))
    except NoReverseMatch:
        return None
    return f"{href}?{query}" if query else href


def _d(tag):
    return f"{tag:%d.%m.%Y}" if tag else "–"


def _zahl(wert):
    if wert is None:
        return "–"
    text = f"{wert:,.3f}".rstrip("0").rstrip(".") if not isinstance(wert, int) else f"{wert:,}"
    return text.replace(",", "X").replace(".", ",").replace("X", ".")


def woerter(frage):
    """Suchwörter: klein geschrieben, ohne Satzzeichen und Stoppwörter, mindestens 3 Zeichen."""
    roh = re.findall(r"[\wäöüß/\-]+", (frage or "").lower())
    return [w.strip("-/") for w in roh if len(w.strip("-/")) >= 3 and w.strip("-/") not in STOPPWOERTER]


def nummern(frage):
    """Kandidaten für Beleg-/Artikelnummern (Zeichenfolgen mit mindestens einer Ziffer)."""
    gesehen = []
    for n in NUMMER_MUSTER.findall(frage or ""):
        n = n.strip(".-/_")
        if len(n) >= 2 and n.lower() not in (x.lower() for x in gesehen):
            gesehen.append(n)
    return gesehen[:5]


def _stamm(wort):
    """Einfache Wortstammbildung für die Hilfesuche (Retoure → retour, anlegen → anleg)."""
    for endung in ("ungen", "ung", "en", "er", "es", "e", "n", "s"):
        if len(wort) - len(endung) >= 4 and wort.endswith(endung):
            return wort[: -len(endung)]
    return wort


def _enthaelt(frage_klein, woerter_liste):
    return any(w in frage_klein for w in woerter_liste)


# ------------------------------------------------------------------ Hilfe

def hilfe_quellen(user, frage):
    staemme = [_stamm(w) for w in woerter(frage)]
    if not staemme:
        return []
    treffer = []
    for a in hilfe.sichtbare(user):
        titel, stich, text = a.titel.lower(), " ".join(a.stichworte).lower(), a.klartext.lower()
        gefunden = [s for s in staemme if s in titel or s in stich or s in text]
        if not gefunden:
            continue
        punkte = sum(10 * (s in titel) + 6 * (s in stich) + min(text.count(s), 5) for s in gefunden)
        punkte += 5 * len(gefunden)   # mehrere verschiedene Begriffe wiegen mehr als häufige Einzelbegriffe
        treffer.append((punkte, len(gefunden), a))
    if not treffer:
        return []
    treffer.sort(key=lambda t: (-t[0], t[2].reihenfolge, t[2].titel))
    beste = treffer[0][0]
    quellen = []
    for punkte, _, a in treffer[:MAX_HILFE]:
        if punkte < max(12, beste / 3):
            break
        quellen.append(Quelle(
            art="hilfe", modul="hilfe", kennung=f"hilfe:{a.slug}", titel=f"Hilfe: {a.titel}",
            text=_hilfe_ausschnitt(a, staemme), kategorien=(K.HILFE,),
            url=reverse("core:hilfe_artikel", args=[a.slug]), datenstand_text="aktuelle Hilfe-Version"))
    return quellen


def _hilfe_ausschnitt(artikel, staemme):
    """Die Abschnitte des Artikels mit den meisten Suchbegriffen (Markdown-Rohtext, gekürzt)."""
    abschnitte = re.split(r"\n(?=## )", artikel.text)
    bewertet = sorted(((sum(a.lower().count(s) for s in staemme), i, a) for i, a in enumerate(abschnitte)),
                      key=lambda t: (-t[0], t[1]))
    auswahl = sorted(bewertet[:2], key=lambda t: t[1])
    text = "\n\n".join(a for _, _, a in auswahl if a.strip()) or artikel.klartext
    return text[:MAX_TEXT]


# ------------------------------------------------------------------ Datensätze zu Nummern

def _artikel_quellen(user, nummer):
    from apps.stammdaten.models import Artikel

    quellen = []
    for a in Artikel.objects.select_related("einheit").filter(artikelnummer__iexact=nummer)[:1]:
        zeilen = [f"Artikel {a.artikelnummer}: {a.bezeichnung}", f"Artikelart: {a.get_art_display()}",
                  f"Einheit: {a.einheit.code}", f"Aktiv: {'ja' if a.aktiv else 'nein'}"]
        kategorien = [K.ARTIKEL]
        if hat_recht(user, "lager"):
            from django.db.models import Sum

            from apps.lager.models import Bestand

            summe = Bestand.objects.filter(artikel=a).aggregate(s=Sum("menge"))["s"]
            zeilen.append(f"Lagerbestand gesamt (alle Lagerorte): {_zahl(summe or 0)} {a.einheit.code}")
            kategorien.append(K.LAGER)
        quellen.append(Quelle("datensatz", "stammdaten", a.artikelnummer, f"Artikel {a.artikelnummer}",
                              "\n".join(zeilen), tuple(kategorien),
                              _url(user, "stammdaten", "stammdaten:artikel_bearbeiten", a.pk),
                              datenstand=timezone.now()))
    return quellen


def _fa_text(fa):
    return "\n".join([
        f"Fertigungsauftrag {fa.nummer}: {fa.artikel.artikelnummer} {fa.artikel.bezeichnung}",
        f"Status: {fa.get_status_display()}", f"Menge: {_zahl(fa.menge)} {fa.artikel.einheit.code}, "
                                              f"fertig gemeldet: {_zahl(fa.gut_menge)}",
        f"Starttermin: {_d(fa.starttermin)}, Endtermin: {_d(fa.termin)}",
        f"Geplantes Ende (Feinplanung): {_d(timezone.localtime(fa.plan_ende)) if fa.plan_ende else '–'}",
    ])


def _fa_quellen(user, nummer):
    from apps.produktion.models import Fertigungsauftrag

    qs = Fertigungsauftrag.objects.select_related("artikel__einheit").filter(nummer__iexact=nummer)
    return [Quelle("datensatz", "produktion", fa.nummer, f"Fertigungsauftrag {fa.nummer}", _fa_text(fa),
                   (K.PRODUKTION, K.ARTIKEL), _url(user, "produktion", "produktion:detail", fa.pk),
                   datenstand=timezone.now()) for fa in qs[:MAX_DATENSAETZE]]


def _auftrag_quellen(user, nummer):
    from apps.vertrieb.models import Auftrag

    quellen = []
    for au in Auftrag.objects.select_related("partner").filter(nummer__iexact=nummer)[:MAX_DATENSAETZE]:
        positionen = [f"- Pos. {p.position}: {p.artikel.artikelnummer} {p.bezeichnung or p.artikel.bezeichnung}, "
                      f"Menge {_zahl(p.menge)}, geliefert "
                      f"{_zahl(p.menge_geliefert)}, Liefertermin {_d(p.liefertermin or au.liefertermin)}"
                      for p in au.positionen.select_related("artikel").order_by("position")[:20]]
        text = "\n".join([f"Kundenauftrag {au.nummer} für {au.partner.name}", f"Status: {au.get_status_display()}",
                          f"Auftragsdatum: {_d(au.bestelldatum)}, Wunschliefertermin: {_d(au.liefertermin)}",
                          "Positionen:", *positionen])
        quellen.append(Quelle("datensatz", "vertrieb", au.nummer, f"Kundenauftrag {au.nummer}", text,
                              (K.BELEGE, K.ARTIKEL), _url(user, "vertrieb", "vertrieb:auftrag", au.pk),
                              datenstand=timezone.now()))
    return quellen


def _bestellung_quellen(user, nummer):
    from apps.einkauf.models import Bestellung

    quellen = []
    for b in Bestellung.objects.select_related("lieferant").filter(nummer__iexact=nummer)[:MAX_DATENSAETZE]:
        text = "\n".join([f"{b.get_typ_display()} {b.nummer} an {b.lieferant.name}",
                          f"Status: {b.get_status_display()}", f"Datum: {_d(b.datum)}, "
                                                               f"gewünschter Liefertermin: {_d(b.liefertermin)}",
                          f"Summe netto: {_zahl(b.summe_netto)} €"])
        quellen.append(Quelle("datensatz", "einkauf", b.nummer, f"Bestellung {b.nummer}", text, (K.BELEGE,),
                              _url(user, "einkauf", "einkauf:detail", b.pk), datenstand=timezone.now()))
    return quellen


def _rma_quellen(user, nummer):
    from apps.rma.models import Rueckgabe

    quellen = []
    for r in Rueckgabe.objects.select_related("kunde").filter(nummer__iexact=nummer)[:MAX_DATENSAETZE]:
        text = "\n".join([f"Retoure {r.nummer} von {r.kunde.name}", f"Status: {r.get_status_display()}",
                          f"Antragsdatum: {_d(r.datum)}"])
        quellen.append(Quelle("datensatz", "rma", r.nummer, f"Retoure {r.nummer}", text, (K.BELEGE,),
                              _url(user, "rma", "rma:detail", r.pk), datenstand=timezone.now()))
    return quellen


def _kalkulation_quellen(user, nummer, soll_ist_gewuenscht):
    from apps.kalkulation.models import Kalkulation

    quellen = []
    qs = Kalkulation.objects.select_related("artikel", "fertigungsauftrag").filter(nummer__iexact=nummer)
    for k in qs[:MAX_DATENSAETZE]:
        quellen.append(_kalkulation_quelle(user, k, soll_ist_gewuenscht))
    return quellen


def _kalkulation_quelle(user, k, soll_ist_gewuenscht=True):
    from apps.kalkulation import services as kalk

    zeilen = [f"Kalkulation {k.nummer} ({k.get_art_display()}, {k.get_status_display()}) für Artikel "
              f"{k.artikel.artikelnummer} {k.artikel.bezeichnung}",
              f"Menge: {_zahl(k.menge)}, Stichtag der Sätze: {_d(k.stichtag)}",
              f"Selbstkosten gesamt (Vorkalkulation): {_zahl(k.selbstkosten)} €"]
    hinweise = []
    art = "datensatz"
    if k.fertigungsauftrag_id:
        zeilen.append(f"Fertigungsauftrag: {k.fertigungsauftrag.nummer} ({k.fertigungsauftrag.get_status_display()})")
        if soll_ist_gewuenscht:
            try:
                vergleich = kalk.soll_ist(k)
            except Exception:   # unvollständige Kalkulationsdaten dürfen den Assistenten nicht abbrechen
                log.exception("Soll/Ist für Kalkulation %s nicht ermittelbar", k.nummer)
                vergleich = None
                hinweise.append("Soll/Ist-Vergleich konnte nicht berechnet werden (Daten unvollständig).")
            if vergleich:
                art = "kalkulation"
                zeilen.append(f"Soll/Ist-Vergleich Vor- zu Nachkalkulation, Basis: {vergleich['basis']} "
                              f"({_zahl(vergleich['vergleichsmenge'])}):")
                for z in vergleich["zeilen"]:
                    prozent = f" ({_zahl(z['prozent'])} %)" if z["prozent"] is not None else ""
                    zeilen.append(f"- {z['name']}: Soll {_zahl(z['soll'])} €, Ist {_zahl(z['ist'])} €, "
                                  f"Abweichung {_zahl(z['abweichung'])} €{prozent}")
                if k.fertigungsauftrag.status != k.fertigungsauftrag.Status.ABGESCHLOSSEN:
                    hinweise.append("Fertigungsauftrag noch nicht abgeschlossen – Ist-Kosten sind vorläufig.")
    else:
        hinweise.append("Kalkulation ohne Fertigungsauftrag – kein Soll/Ist-Vergleich möglich.")
    return Quelle(art, "kalkulation", k.nummer, f"Kalkulation {k.nummer}", "\n".join(zeilen),
                  (K.PRODUKTION, K.ARTIKEL), _url(user, "kalkulation", "kalkulation:kalkulation_detail", k.pk),
                  datenstand=timezone.now(), hinweise=hinweise)


def datensatz_quellen(user, frage):
    """Datensätze zu den in der Frage genannten Nummern – nur aus Modulen mit Leserecht."""
    klein = frage.lower()
    soll_ist = _enthaelt(klein, KALKULATION_WOERTER)
    quellen = []
    for nummer in nummern(frage):
        if hat_recht(user, "stammdaten"):
            quellen += _artikel_quellen(user, nummer)
        if hat_recht(user, "produktion"):
            quellen += _fa_quellen(user, nummer)
        if hat_recht(user, "vertrieb"):
            quellen += _auftrag_quellen(user, nummer)
        if hat_recht(user, "einkauf"):
            quellen += _bestellung_quellen(user, nummer)
        if hat_recht(user, "rma"):
            quellen += _rma_quellen(user, nummer)
        if hat_recht(user, "kalkulation"):
            quellen += _kalkulation_quellen(user, nummer, soll_ist)
            if soll_ist:   # Frage nach der Abweichung eines Fertigungsauftrags → dessen Kalkulationen
                from apps.kalkulation.models import Kalkulation

                for k in (Kalkulation.objects.select_related("artikel", "fertigungsauftrag")
                          .filter(fertigungsauftrag__nummer__iexact=nummer).order_by("-erstellt_am")[:2]):
                    quellen.append(_kalkulation_quelle(user, k, True))
    return quellen


# ------------------------------------------------------------------ Engpassradar (A4)

def _linie(frage):
    """Produktionslinie aus der Frage: Code als eigenes Wort oder Bezeichnung im Text."""
    from apps.hallenmonitor.models import Produktionslinie

    klein = frage.lower()
    tokens = set(re.findall(r"[\wäöüß\-]+", klein))
    for linie in Produktionslinie.objects.filter(aktiv=True).order_by("code"):
        if linie.code.lower() in tokens or (len(linie.bezeichnung) >= 4 and linie.bezeichnung.lower() in klein):
            return linie
    return None


def engpass_quellen(user, frage, heute=None):
    from apps.engpassradar import services as radar

    klein = frage.lower()
    if not hat_recht(user, radar.MODUL) or not _enthaelt(klein, ENGPASS_WOERTER):
        return []
    heute = heute or timezone.localdate()
    linie = _linie(frage)   # Liniencode/-bezeichnung sind keine geschützten Daten
    ursache = ""
    if "material" in klein or "fehlend" in klein or "bestand" in klein:
        ursache = radar.MATERIAL
    elif "kapazit" in klein:
        ursache = radar.KAPAZITAET
    elif "freigabe" in klein or "änderung" in klein:
        ursache = radar.FREIGABE
    elif "termin" in klein or "verspät" in klein or "verzug" in klein:
        ursache = radar.TERMIN
    f = radar.RadarFilter.standard(heute, linie_id=linie.pk if linie else None)
    ergebnis, stand = radar.berechnen(f, heute=heute)
    zeilen = radar.filtern(ergebnis, ursache=ursache)
    rahmen = (f"Zeitraum {_d(ergebnis['von'])} bis {_d(ergebnis['bis'])}"
              + (f", Linie {linie.code} {linie.bezeichnung}" if linie else ", alle Linien")
              + (f", Ursache {radar.URSACHEN[ursache]}" if ursache else ", alle Ursachen"))
    radar_url = _url(user, radar.MODUL, "engpassradar:index",
                     query=f"linie={linie.pk}" if linie else "")
    uebersicht = [f"Engpassradar-Auswertung: {rahmen}.",
                  f"Geprüfte Fertigungsaufträge: {ergebnis['geprueft']}; davon mit passendem Befund: {len(zeilen)}."]
    if ergebnis["abgeschnitten"]:
        uebersicht.append("Achtung: Auswertung auf die maximale Auftragszahl begrenzt – nicht alle Aufträge geprüft.")
    for z in zeilen[:MAX_ENGPASS]:
        uebersicht.append(f"- {z['nummer']}: {z['artikel']} {z['artikel_bezeichnung']} "
                          f"(Schwere: {radar.SCHWEREN.get(z['schwere'], 'nur Datenhinweis')})")
    quellen = [Quelle("engpass", radar.MODUL, f"radar:{linie.code if linie else 'alle'}:{ursache or 'alle'}",
                      "Engpassradar – Übersicht", "\n".join(uebersicht), (K.PRODUKTION, K.LAGER), radar_url,
                      datenstand=stand,
                      hinweise=[] if linie or "linie" not in klein else
                      ["Die in der Frage genannte Linie wurde nicht erkannt – ausgewertet wurden alle Linien."])]
    for z in zeilen[:MAX_ENGPASS]:
        befunde = [b for b in z["befunde"] if not ursache or b["art"] == ursache]
        text = [f"Fertigungsauftrag {z['nummer']} ({z['status_label']}): {z['artikel']} {z['artikel_bezeichnung']}",
                f"Endtermin: {_d(z['termin'])}"]
        text += [f"- [{b['art_label']}, {radar.SCHWEREN.get(b['schwere'], b['schwere'])}] {b['text']} "
                 f"(Quelle: {b['quelle']}{', Datenstand ' + _d(timezone.localtime(b['datenstand'])) if b['datenstand'] else ''})"
                 for b in befunde]
        hinweise = [h["text"] for h in z["hinweise"]]
        if any(b["veraltet"] for b in befunde):
            hinweise.append("Mindestens ein Befund beruht auf veralteten Daten.")
        url = (_url(user, "produktion", "produktion:detail", z["fa_id"])
               or _url(user, radar.MODUL, "engpassradar:index", query=f"auftrag={z['nummer']}"))
        quellen.append(Quelle("engpass", radar.MODUL, z["nummer"], f"Engpassradar: {z['nummer']}", "\n".join(text),
                              (K.PRODUKTION, K.LAGER), url, datenstand=stand, hinweise=hinweise))
    return quellen


# ------------------------------------------------------------------ Kennzahlen (A1)

def kennzahl_quellen(user, frage, heute=None):
    from apps.kennzahlen import registry
    from apps.kennzahlen.filter import KennzahlFilter

    klein = frage.lower()
    sichtbar = registry.sichtbar(user)
    if not sichtbar:
        return []
    staemme = [_stamm(w) for w in woerter(frage)]
    passend = [k for k in sichtbar
               if any(s in k.name.lower() or s in k.schluessel for s in staemme if len(s) >= 5)]
    if not passend and _enthaelt(klein, ("kennzahl", "kpi")):
        passend = sichtbar
    if not passend:
        return []
    f = KennzahlFilter.standard(heute)
    quellen = []
    for k in passend[:6]:
        e = registry.berechnen(k.schluessel, f, cache=True)
        wert = f"{_zahl(e.wert)} {k.einheit}" if e.wert is not None else "kein Wert (nicht ermittelbar)"
        text = "\n".join([f"Kennzahl {k.name}: {wert}", f"Status: {e.status_text}",
                          f"Zeitraum: {_d(f.von)} bis {_d(f.bis)}", f"Datenbasis: {e.basis} {k.basis_einheit}",
                          f"Formel: {k.formel}", f"Beschreibung: {k.beschreibung}"])
        quellen.append(Quelle("kennzahl", "kennzahlen", k.schluessel, f"Kennzahl {k.name}", text, (K.PRODUKTION,),
                              _url(user, "kennzahlen", "kennzahlen:index"), datenstand=e.datenstand,
                              datenstand_text="" if e.datenstand else "keine Daten im Zeitraum",
                              hinweise=list(e.hinweise)))
    return quellen


# ------------------------------------------------------------------ Gesamt

def sammeln(user, frage, heute=None, maximal=12):
    """Alle Quellen zur Frage, nummeriert (Q1 …), Datensätze vor Auswertungen vor Hilfe; höchstens ``maximal``.

    Eine fehlerhafte Einzelquelle bricht den Assistenten nicht ab, sondern wird als Hinweis gemeldet.
    """
    quellen, fehler = [], []
    for name, sammler in (("Datensätze", lambda: datensatz_quellen(user, frage)),
                          ("Engpassradar", lambda: engpass_quellen(user, frage, heute)),
                          ("Kennzahlen", lambda: kennzahl_quellen(user, frage, heute)),
                          ("Hilfe", lambda: hilfe_quellen(user, frage))):
        try:
            with transaction.atomic():   # eigener Sicherungspunkt: ein Datenbankfehler betrifft nur diese Quelle
                quellen += sammler()
        except Exception:
            log.exception("Assistent: Quelle %s fehlgeschlagen", name)
            fehler.append(f"Die Quelle „{name}“ konnte nicht ausgewertet werden.")
    eindeutig, gesehen = [], set()
    for q in quellen:
        schluessel = (q.art, q.modul, q.kennung)
        if schluessel not in gesehen:
            gesehen.add(schluessel)
            eindeutig.append(q)
    abgeschnitten = len(eindeutig) > maximal
    eindeutig = eindeutig[:maximal]
    for i, q in enumerate(eindeutig, 1):
        q.nr = i
    return eindeutig, fehler, abgeschnitten
