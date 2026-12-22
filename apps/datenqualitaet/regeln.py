"""Prüfregeln des Datenqualitäts-Cockpits (P6 D4).

Jede Regel ist eine Funktion, die die Fachmodule **nur liest** und für jede betroffene Stelle einen ``Treffer``
liefert – mit Ursache (warum ist das ein Problem, was ist zu tun) und Verweis (Link auf die betroffene Stelle).
Registrierung über ``@regel(...)``; der Prüflauf (``services.pruefen``) gleicht die Treffer mit den gespeicherten
Befunden ab.

Bereiche:

* **Stammdaten** – fehlende oder widersprüchliche Artikel-, Partner- und Arbeitsplatzdaten
* **Einstellungen** – Firmendaten, Nummernkreise, Versandpostfach, Hintergrund-Worker
* **Integrität** – die bestehenden Prüfungen aus ``erp_pruefen`` (GoBD-Trigger, Hash-Ketten, Prüfsummen), gebündelt.
  Archiv-PDFs der Belege, DMS-Dateien und Lohn-Exportdateien werden hier nicht gelesen (Dateizugriff, Laufzeit) –
  dafür bleibt ``python manage.py erp_pruefen`` ohne ``--ohne-pdf`` zuständig.

Neue Regeln: Funktion mit ``@regel`` versehen, Treffer mit eindeutigem ``schluessel`` (je betroffener Stelle stabil,
z. B. die Datenbank-ID) liefern, Test ergänzen und in ``docs/Datenqualitaet.md`` aufführen.
"""
import hashlib
import logging
from dataclasses import dataclass, field

from django.conf import settings
from django.db import connection
from django.db.models import Count, Exists, OuterRef
from django.db.models.functions import Upper
from django.urls import NoReverseMatch, reverse
from django.utils import timezone

from .models import Bereich, Stufe

logger = logging.getLogger(__name__)

# EU-Mitgliedstaaten (ISO 3166-1 alpha-2, Griechenland als „GR“ wie in den Adressen)
EU_LAENDER = {"AT", "BE", "BG", "CY", "CZ", "DE", "DK", "EE", "ES", "FI", "FR", "GR", "HR", "HU", "IE", "IT", "LT",
              "LU", "LV", "MT", "NL", "PL", "PT", "RO", "SE", "SI", "SK"}


@dataclass
class Treffer:
    """Eine betroffene Stelle. ``schluessel`` ist je Regel eindeutig und stabil (z. B. die ID des Datensatzes)."""
    schluessel: str
    ursache: str
    url: str = ""
    objekt_text: str = ""
    titel: str = ""          # leer = Titel der Regel
    stufe: str = ""          # leer = Stufe der Regel


@dataclass
class Regel:
    code: str
    titel: str
    bereich: str
    quellmodul: str
    stufe: str
    beschreibung: str
    funktion: object = field(repr=False)
    integritaet: bool = False  # Hash-Ketten/Prüfsummen: abschaltbar über ERP_DQ_INTEGRITAET

    @property
    def aktiv(self):
        return not self.integritaet or settings.ERP_DQ_INTEGRITAET

    def get_bereich_display(self):
        return Bereich(self.bereich).label

    def get_stufe_display(self):
        return Stufe(self.stufe).label


REGELN = {}


def regel(code, titel, bereich, quellmodul, stufe=Stufe.WARNUNG, beschreibung="", integritaet=False):
    """Registriert eine Prüfregel. ``quellmodul`` ist das Rechte-Modul der betroffenen Stelle: nur Benutzer mit
    Leserecht dort sehen die Befunde der Regel."""
    def deco(fn):
        if code in REGELN:
            raise ValueError(f"Prüfregel {code} ist doppelt registriert.")
        REGELN[code] = Regel(code, titel, bereich, quellmodul, stufe, beschreibung, fn, integritaet)
        return fn

    return deco


def link(name, *args):
    """URL zur betroffenen Stelle; fehlt die Route (Modul nicht installiert), bleibt der Verweis leer."""
    try:
        return reverse(name, args=args)
    except NoReverseMatch:
        return ""


def _kurz(text, laenge=12):
    return hashlib.sha256(text.encode()).hexdigest()[:laenge]


# ====================================================================== Stammdaten

def _aktive_artikel():
    from apps.stammdaten.models import Artikel

    return Artikel.objects.filter(aktiv=True).only("pk", "artikelnummer", "bezeichnung").order_by("artikelnummer")


def _artikel_treffer(qs, ursache):
    for a in qs:
        yield Treffer(str(a.pk), ursache, link("stammdaten:artikel_bearbeiten", a.pk),
                      f"Artikel {a.artikelnummer} {a.bezeichnung}"[:200])


@regel("artikel_ohne_ek", "Einkaufsartikel ohne Einkaufspreis", Bereich.STAMMDATEN, "stammdaten",
       beschreibung="Aktive Rohstoffe, Handelswaren und Betriebsmittel mit Einkaufspreis 0 – Bestellvorschläge, "
                    "Lagerbewertung und Kalkulation rechnen dann mit 0 €.")
def artikel_ohne_ek():
    from apps.stammdaten.models import Artikel

    qs = _aktive_artikel().filter(einkaufspreis=0, art__in=[Artikel.Art.ROHSTOFF, Artikel.Art.HANDELSWARE,
                                                            Artikel.Art.BETRIEBSMITTEL])
    yield from _artikel_treffer(qs, "Einkaufspreis ist 0 – Lagerbewertung, Bestellvorschlag und Kalkulation sind "
                                    "dadurch zu niedrig. Einkaufspreis im Artikel pflegen.")


@regel("artikel_ohne_vk", "Verkaufsartikel ohne Verkaufspreis", Bereich.STAMMDATEN, "stammdaten",
       beschreibung="Aktive Fertigartikel und Handelswaren mit Verkaufspreis 0 – Angebote und Aufträge ohne "
                    "Kundenpreis werden mit 0 € vorgeschlagen.")
def artikel_ohne_vk():
    from apps.stammdaten.models import Artikel

    qs = _aktive_artikel().filter(verkaufspreis=0, art__in=[Artikel.Art.FERTIGARTIKEL, Artikel.Art.HANDELSWARE])
    yield from _artikel_treffer(qs, "Verkaufspreis ist 0 – ohne Kundenpreis wird der Artikel in Angeboten und "
                                    "Aufträgen mit 0 € vorgeschlagen. Verkaufspreis im Artikel pflegen.")


def _erzeugnisse_ohne(related):
    from apps.stammdaten.models import REVISION_VERWENDBAR, Arbeitsplan, Artikel, Stueckliste

    modell = Stueckliste if related == "stueckliste" else Arbeitsplan
    vorhanden = modell.objects.filter(artikel=OuterRef("pk"), aktiv=True, status__in=REVISION_VERWENDBAR)
    return (_aktive_artikel().filter(art__in=[Artikel.Art.FERTIGARTIKEL, Artikel.Art.HALBZEUG])
            .filter(~Exists(vorhanden)))


@regel("erzeugnis_ohne_stueckliste", "Erzeugnis ohne Stückliste", Bereich.STAMMDATEN, "stammdaten",
       beschreibung="Aktive Fertigartikel und Halbzeuge ohne aktive, verwendbare Stückliste – Fertigungsaufträge "
                    "erhalten keine Materialpositionen, die Bedarfsplanung kennt keinen Sekundärbedarf.")
def erzeugnis_ohne_stueckliste():
    yield from _artikel_treffer(_erzeugnisse_ohne("stueckliste"),
                                "Keine aktive, verwendbare Stückliste (ohne Änderungswesen oder freigegeben) – "
                                "Materialbedarf und Fertigungsaufträge bleiben leer. Stückliste anlegen oder den "
                                "Artikel als Handelsware führen.")


@regel("erzeugnis_ohne_arbeitsplan", "Erzeugnis ohne Arbeitsplan", Bereich.STAMMDATEN, "stammdaten",
       stufe=Stufe.HINWEIS,
       beschreibung="Aktive Fertigartikel und Halbzeuge ohne aktiven, verwendbaren Arbeitsplan – keine "
                    "Kapazitätsplanung, Vorgabezeiten oder Fertigungskalkulation.")
def erzeugnis_ohne_arbeitsplan():
    yield from _artikel_treffer(_erzeugnisse_ohne("arbeitsplan"),
                                "Kein aktiver, verwendbarer Arbeitsplan – Kapazitätsplanung, Vorgabezeiten und "
                                "Fertigungskalkulation fehlen. Arbeitsplan anlegen.")


@regel("artikel_ean_doppelt", "EAN/GTIN mehrfach vergeben", Bereich.STAMMDATEN, "stammdaten", stufe=Stufe.KRITISCH,
       beschreibung="Dieselbe EAN/GTIN an mehreren Artikeln – Scanner, EDI und Shop-Schnittstelle können den "
                    "Artikel nicht eindeutig zuordnen.")
def artikel_ean_doppelt():
    from apps.stammdaten.models import Artikel

    doppelt = (Artikel.objects.exclude(ean="").values("ean").annotate(n=Count("pk")).filter(n__gt=1)
               .values_list("ean", flat=True))
    qs = Artikel.objects.filter(ean__in=list(doppelt)).order_by("ean", "artikelnummer")
    gruppen = {}
    for a in qs:
        gruppen.setdefault(a.ean, []).append(a)
    for ean, liste in gruppen.items():
        for a in liste:
            andere = ", ".join(x.artikelnummer for x in liste if x.pk != a.pk)
            yield Treffer(str(a.pk), f"EAN {ean} ist auch an {andere} vergeben – Scanner und EDI ordnen nicht "
                                     "eindeutig zu. EAN korrigieren.",
                          link("stammdaten:artikel_bearbeiten", a.pk), f"Artikel {a.artikelnummer} {a.bezeichnung}"[:200])


@regel("artikel_gewicht_widerspruch", "Nettogewicht größer als Bruttogewicht", Bereich.STAMMDATEN, "stammdaten",
       beschreibung="Widersprüchliche Gewichte (z. B. aus Importen, die die Formularprüfung umgehen) – Zoll, "
                    "Intrastat und Versand rechnen mit falschen Werten.")
def artikel_gewicht_widerspruch():
    from django.db.models import F

    qs = (_aktive_artikel().only("pk", "artikelnummer", "bezeichnung", "gewicht_kg", "nettogewicht_kg")
          .filter(gewicht_kg__isnull=False, nettogewicht_kg__gt=F("gewicht_kg")))
    for a in qs:
        yield Treffer(str(a.pk), f"Nettogewicht {a.nettogewicht_kg} kg ist größer als das Bruttogewicht "
                                 f"{a.gewicht_kg} kg – Zoll-, Intrastat- und Versandgewichte sind falsch.",
                      link("stammdaten:artikel_bearbeiten", a.pk), f"Artikel {a.artikelnummer} {a.bezeichnung}"[:200])


@regel("artikel_ursprung_ohne_zolltarif", "Drittlandsware ohne Zolltarifnummer", Bereich.STAMMDATEN, "stammdaten",
       stufe=Stufe.HINWEIS,
       beschreibung="Aktive Artikel mit Ursprungsland außerhalb der EU ohne Zolltarifnummer – Einfuhrkalkulation, "
                    "Zollsätze und Ausfuhranmeldungen sind nicht möglich.")
def artikel_ursprung_ohne_zolltarif():
    qs = (_aktive_artikel().only("pk", "artikelnummer", "bezeichnung", "ursprungsland")
          .exclude(ursprungsland="").exclude(ursprungsland__in=EU_LAENDER).filter(zolltarifnummer=""))
    for a in qs:
        yield Treffer(str(a.pk), f"Ursprungsland {a.ursprungsland} liegt außerhalb der EU, die Zolltarifnummer "
                                 "fehlt – Zollsatz und Einfuhrkalkulation können nicht ermittelt werden.",
                      link("stammdaten:artikel_bearbeiten", a.pk), f"Artikel {a.artikelnummer} {a.bezeichnung}"[:200])


def _aktive_partner():
    from apps.stammdaten.models import Geschaeftspartner

    return Geschaeftspartner.objects.filter(aktiv=True).order_by("nummer")


def _partner_treffer(p, ursache, schluessel=None):
    return Treffer(schluessel or str(p.pk), ursache, link("stammdaten:partner_bearbeiten", p.pk),
                   f"Partner {p.nummer} {p.name}".strip()[:200])


@regel("partner_ohne_adresse", "Geschäftspartner ohne Adresse", Bereich.STAMMDATEN, "stammdaten",
       stufe=Stufe.KRITISCH,
       beschreibung="Aktive Kunden und Lieferanten ohne jede Adresse – Belege, Rechnungen (E-Rechnung) und "
                    "Versand haben keine Anschrift.")
def partner_ohne_adresse():
    from apps.stammdaten.models import Adresse

    qs = _aktive_partner().filter(~Exists(Adresse.objects.filter(partner=OuterRef("pk"))))
    for p in qs:
        yield _partner_treffer(p, "Keine Adresse hinterlegt – Belege und E-Rechnungen haben keine Anschrift, der "
                                  "Versand kein Ziel. Hauptadresse im Partner erfassen.")


@regel("kunde_ohne_zahlungsbedingung", "Kunde ohne Zahlungsbedingung", Bereich.STAMMDATEN, "stammdaten",
       stufe=Stufe.HINWEIS,
       beschreibung="Aktive Kunden ohne Zahlungsbedingung – neue Belege erhalten keinen Vorschlag, Fälligkeiten "
                    "und Mahnwesen rechnen mit dem Standard.")
def kunde_ohne_zahlungsbedingung():
    for p in _aktive_partner().filter(ist_kunde=True, zahlungsbedingung__isnull=True):
        yield _partner_treffer(p, "Keine Zahlungsbedingung – Belege erhalten keinen Vorschlag, Fälligkeit und "
                                  "Mahnwesen nutzen den Standard. Zahlungsbedingung im Partner wählen.")


@regel("lieferant_ohne_iban", "Lieferant ohne Bankverbindung", Bereich.STAMMDATEN, "stammdaten",
       stufe=Stufe.HINWEIS,
       beschreibung="Aktive Lieferanten ohne IBAN – SEPA-Überweisungen und Zahlungsabgleich sind nicht möglich.")
def lieferant_ohne_iban():
    for p in _aktive_partner().filter(ist_lieferant=True, iban=""):
        yield _partner_treffer(p, "Keine IBAN – der Lieferant kann nicht in SEPA-Zahlungsläufe aufgenommen werden. "
                                  "Bankverbindung im Partner erfassen.")


@regel("kunde_eu_ohne_ustid", "EU-Kunde ohne USt-IdNr.", Bereich.STAMMDATEN, "stammdaten",
       beschreibung="Aktive Kunden mit Haupt- oder Rechnungsadresse in einem anderen EU-Staat ohne USt-IdNr. – "
                    "steuerfreie innergemeinschaftliche Lieferungen und die Zusammenfassende Meldung erfordern sie.")
def kunde_eu_ohne_ustid():
    from apps.stammdaten.models import Adresse

    ausland = Adresse.objects.filter(partner=OuterRef("pk"), typ__in=["HAUPT", "RECHNUNG"],
                                     land__in=EU_LAENDER - {"DE"})
    for p in _aktive_partner().filter(ist_kunde=True, ust_id="").filter(Exists(ausland)):
        yield _partner_treffer(p, "Adresse in einem anderen EU-Staat, aber keine USt-IdNr. – innergemeinschaftliche "
                                  "Lieferungen können nicht steuerfrei fakturiert und nicht in der ZM gemeldet werden. "
                                  "USt-IdNr. erfassen (und qualifiziert bestätigen lassen).")


@regel("partner_name_doppelt", "Geschäftspartner möglicherweise doppelt", Bereich.STAMMDATEN, "stammdaten",
       stufe=Stufe.HINWEIS,
       beschreibung="Mehrere aktive Partner mit gleichem Namen – Dubletten führen zu getrennten Offenen Posten, "
                    "Umsätzen und Lieferantenbewertungen.")
def partner_name_doppelt():
    # order_by() leeren, sonst gruppiert die Standardsortierung (nummer) mit und es gäbe nie Dubletten
    namen = (_aktive_partner().order_by().annotate(n_gross=Upper("name")).values("n_gross")
             .annotate(n=Count("pk")).filter(n__gt=1).values_list("n_gross", flat=True))
    namen = list(namen)
    if not namen:
        return
    gruppen = {}
    for p in _aktive_partner().annotate(n_gross=Upper("name")).filter(n_gross__in=namen):
        gruppen.setdefault(p.n_gross, []).append(p)
    for liste in gruppen.values():
        for p in liste:
            andere = ", ".join(x.nummer for x in liste if x.pk != p.pk)
            yield _partner_treffer(p, f"Gleicher Name wie {andere} – mögliche Dublette (getrennte Offene Posten und "
                                      "Auswertungen). Prüfen und ggf. einen Partner deaktivieren.")


@regel("arbeitsplatz_ohne_kostensatz", "Arbeitsplatz ohne Platzkostensatz", Bereich.STAMMDATEN, "stammdaten",
       stufe=Stufe.HINWEIS,
       beschreibung="Aktive Arbeitsplätze mit Platzkostensatz 0 – Fertigungskalkulation und Nachkalkulation "
                    "setzen keine Fertigungskosten an.")
def arbeitsplatz_ohne_kostensatz():
    from apps.stammdaten.models import Arbeitsplatz

    for ap in Arbeitsplatz.objects.filter(aktiv=True, stundensatz=0).order_by("code"):
        yield Treffer(str(ap.pk), "Platzkostensatz ist 0 € – Kalkulation und Nachkalkulation enthalten keine "
                                  "Fertigungskosten für diesen Arbeitsplatz. Kostensatz pflegen.",
                      link("stammdaten:arbeitsplatz_bearbeiten", ap.pk), f"Arbeitsplatz {ap.code} {ap.bezeichnung}")


# ====================================================================== Einstellungen

@regel("mandant_unvollstaendig", "Firmendaten unvollständig", Bereich.EINSTELLUNGEN, "verwaltung",
       stufe=Stufe.KRITISCH,
       beschreibung="Pflichtangaben der eigenen Firma für Rechnungen (§ 14 UStG), E-Rechnung und SEPA: Name, "
                    "Anschrift, USt-IdNr. oder Steuernummer, IBAN.")
def mandant_unvollstaendig():
    from apps.core.models import Mandant

    m = Mandant.aktuell()
    verweis = link("core:mandant")
    if m is None:
        yield Treffer("fehlt", "Es sind keine Firmendaten angelegt – Belege, PDFs und E-Rechnungen haben keinen "
                               "Absender. Firmendaten unter Verwaltung → Firma erfassen.", verweis, "Firmendaten")
        return
    pruefungen = [
        ("anschrift", not (m.name and m.strasse and m.plz and m.ort),
         "Name oder Anschrift fehlt – Pflichtangabe auf Rechnungen (§ 14 Abs. 4 UStG) und in der E-Rechnung."),
        ("steuer", not (m.ust_id or m.steuernummer),
         "Weder USt-IdNr. noch Steuernummer – Pflichtangabe auf Rechnungen (§ 14 Abs. 4 Nr. 2 UStG)."),
        ("iban", not m.iban,
         "Keine IBAN – Zahlungsinformationen in Rechnungen, E-Rechnung und SEPA-Läufe fehlen."),
    ]
    for code, fehlt, ursache in pruefungen:
        if fehlt:
            yield Treffer(code, ursache + " Unter Verwaltung → Firma ergänzen.", verweis, f"Firmendaten {m.name}")


@regel("nummernkreis_fehlt", "Nummernkreis fehlt", Bereich.EINSTELLUNGEN, "verwaltung", stufe=Stufe.KRITISCH,
       beschreibung="Mitgelieferte Nummernkreise, die in der Datenbank fehlen – Belege bzw. Vorgänge dieser Art "
                    "können nicht nummeriert werden.")
def nummernkreis_fehlt():
    from apps.core.management.commands.erp_grunddaten import NUMMERNKREISE
    from apps.core.models import Nummernkreis

    vorhanden = set(Nummernkreis.objects.values_list("code", flat=True))
    for code, bez, *_ in NUMMERNKREISE:
        if code not in vorhanden:
            yield Treffer(code, f"Nummernkreis {code} ({bez}) fehlt – Vorgänge dieser Art können nicht nummeriert "
                                "werden. „python manage.py erp_grunddaten“ ausführen (legt nur Fehlendes an).",
                          link("core:nummernkreis_liste"), f"Nummernkreis {code} {bez}")


@regel("kein_versandpostfach", "Kein aktives Versandpostfach", Bereich.EINSTELLUNGEN, "postfach",
       beschreibung="Ohne aktives Versandpostfach werden Belege, Mahnungen, Workflow- und Fristen-E-Mails nicht "
                    "versendet.")
def kein_versandpostfach():
    from apps.postfach.models import Postfach

    if Postfach.standard_versand() is None:
        yield Treffer("standard", "Kein aktives Postfach für den Versand – Belegversand, Mahnungen und E-Mail-"
                                  "Benachrichtigungen schlagen fehl. Postfach anlegen und „für Versand“ aktivieren.",
                      link("postfach:postfaecher"), "Postfächer")


@regel("worker_inaktiv", "Kein aktiver Hintergrund-Worker", Bereich.EINSTELLUNGEN, "jobs", stufe=Stufe.KRITISCH,
       beschreibung="Aktive Zeitpläne, aber kein Worker mit aktuellem Lebenszeichen – Hintergrundaufträge und "
                    "Zeitpläne (Fristen, Abgleiche, Prüfungen) laufen nicht.")
def worker_inaktiv():
    from apps.jobs.models import Worker, Zeitplan

    if not Zeitplan.objects.filter(aktiv=True).exists():
        return
    grenze = timezone.now() - timezone.timedelta(minutes=settings.ERP_DQ_WORKER_MINUTEN)
    if not Worker.objects.filter(beendet=False, heartbeat_am__gte=grenze).exists():
        yield Treffer("worker", f"Kein Worker mit Lebenszeichen in den letzten {settings.ERP_DQ_WORKER_MINUTEN} "
                                "Minuten – Zeitpläne und Hintergrundaufträge bleiben liegen. Dienst „erp-worker“ "
                                "prüfen (systemctl status erp-worker).", link("jobs:liste"), "Hintergrundaufträge")


# ====================================================================== Integrität (Bündelung von erp_pruefen)

@regel("gobd_trigger", "GoBD-Trigger fehlt oder ist deaktiviert", Bereich.INTEGRITAET, "verwaltung",
       stufe=Stufe.KRITISCH,
       beschreibung="Prüft alle Pflicht-Trigger aus erp_pruefen (Unveränderbarkeit, Hash-Ketten, Schutz "
                    "festgeschriebener Daten). Ein fehlender Trigger hebt den GoBD-Schutz der Tabelle auf.")
def gobd_trigger():
    if connection.vendor != "postgresql":
        return
    from apps.core.management.commands.erp_pruefen import PFLICHT_TRIGGER

    with connection.cursor() as cur:
        cur.execute("""SELECT t.tgname, t.tgenabled FROM pg_trigger t WHERE NOT t.tgisinternal""")
        vorhanden = dict(cur.fetchall())
    for name, tabelle in PFLICHT_TRIGGER.items():
        if name not in vorhanden:
            ursache = (f"Trigger {name} fehlt – Tabelle {tabelle} ist nicht mehr gegen Änderungen geschützt. "
                       "Ursache meist unvollständige Migration oder Wiederherstellung: „python manage.py migrate“ "
                       "und „python manage.py erp_pruefen --ohne-pdf“ ausführen.")
        elif vorhanden[name] == "D":
            ursache = (f"Trigger {name} ist deaktiviert – Tabelle {tabelle} ist nicht gegen Änderungen geschützt. "
                       f"Mit „ALTER TABLE {tabelle} ENABLE TRIGGER {name}“ wieder aktivieren und den Vorgang "
                       "dokumentieren.")
        else:
            continue
        yield Treffer(name, ursache, "", f"Tabelle {tabelle}, Trigger {name}")


def _ketten_treffer(fehler, url, objekt):
    for text in fehler:
        yield Treffer(_kurz(text), f"{text} Die gespeicherten Daten weichen von der Prüfsumme bzw. Verkettung ab – "
                                   "möglicher Eingriff an der Datenbank vorbei. Nicht korrigieren, sondern Ursache "
                                   "klären und dokumentieren (GoBD).", url, objekt)


def _belege_kette_ohne_pdf():
    """Wie ``erp_pruefen --ohne-pdf``: Belegkette ohne Dateizugriff prüfen."""
    from apps.belege import services as belege
    from apps.belege.models import Beleg

    fehler, vorher = [], ""
    for b in Beleg.objects.exclude(ketten_index=None).order_by("ketten_index").prefetch_related("positionen"):
        if b.vorgaenger_pruefsumme != vorher:
            fehler.append(f"{b}: Verkettung unterbrochen.")
        if belege.pruefsumme_berechnen(b) != b.pruefsumme:
            fehler.append(f"{b}: Prüfsumme abweichend.")
        vorher = b.pruefsumme
    return fehler


@regel("kette_belege", "Hash-Kette Belege", Bereich.INTEGRITAET, "verwaltung", stufe=Stufe.KRITISCH,
       integritaet=True, beschreibung="Verkettung und Prüfsummen der festgeschriebenen Belege (ohne Archiv-PDFs).")
def kette_belege():
    yield from _ketten_treffer(_belege_kette_ohne_pdf(), link("belege:kette"), "Belegkette")


def _kette_regel(code, titel, quellmodul, pfad, url_name, objekt, beschreibung, **kwargs):
    """Registriert eine Regel, die eine bestehende Prüffunktion ``modul.funktion`` → (Anzahl, [Fehler]) bündelt."""
    modul_pfad, funktion = pfad.rsplit(".", 1)

    def pruefen():
        from importlib import import_module

        _, fehler = getattr(import_module(modul_pfad), funktion)(**kwargs)
        yield from _ketten_treffer(fehler, link(url_name), objekt)

    pruefen.__name__ = code
    regel(code, titel, Bereich.INTEGRITAET, quellmodul, Stufe.KRITISCH, beschreibung, integritaet=True)(pruefen)


_kette_regel("kette_fibu", "Hash-Kette Fibu-Buchungen", "fibu", "apps.fibu.services.kette_pruefen", "fibu:kette",
             "Buchungsjournal", "Verkettung und Prüfsummen des festgeschriebenen Buchungsjournals.")
_kette_regel("kette_zeiterfassung", "Hash-Kette Korrekturprotokoll Zeiterfassung", "zeiterfassung",
             "apps.zeiterfassung.services.kette_pruefen", "zeiterfassung:korrekturen", "Korrekturprotokoll",
             "Verkettung und Prüfsummen des Korrekturprotokolls der Zeiterfassung.")
_kette_regel("kette_sicherheit", "Hash-Kette Sicherheitsprotokoll", "verwaltung", "apps.core.sicherheit.kette_pruefen",
             "core:sicherheit_protokoll", "Sicherheitsprotokoll",
             "Verkettung und Prüfsummen des Sicherheitsprotokolls (Anmeldungen, Rechteänderungen).")
_kette_regel("pruefsummen_schichtbuch", "Prüfsummen Schichtübergabebuch", "schichtbuch",
             "apps.schichtbuch.services.integritaet_pruefen", "schichtbuch:index", "Schichtübergabebuch",
             "Prüfsummen der abgeschlossenen Schichtübergaben.")
_kette_regel("pruefsummen_personal", "Prüfsummen/Hash-Kette Personal", "personal",
             "apps.personal.services.integritaet_pruefen", "personal:protokoll", "Personalprotokoll",
             "Hash-Kette des Personalprotokolls und Prüfsummen freigegebener Vertragsstände.")
_kette_regel("pruefsummen_qualifikationen", "Prüfsummen/Hash-Kette Qualifikationen", "qualifikationen",
             "apps.qualifikationen.services.integritaet_pruefen", "qualifikationen:protokoll",
             "Qualifikationsprotokoll", "Hash-Kette und Prüfsummen der Qualifikationsnachweise.")
_kette_regel("pruefsummen_schichtplanung", "Prüfsummen/Hash-Kette Schichtplanung", "schichtplanung",
             "apps.schichtplanung.services.integritaet_pruefen", "schichtplanung:protokoll",
             "Schichtplanungsprotokoll", "Hash-Kette und Prüfsummen veröffentlichter Schichtpläne.")
_kette_regel("pruefsummen_lohnvorbereitung", "Prüfsummen/Hash-Kette Lohnvorbereitung", "lohnvorbereitung",
             "apps.lohnvorbereitung.services.integritaet_pruefen", "lohnvorbereitung:protokoll",
             "Lohnvorbereitungsprotokoll",
             "Hash-Kette und Prüfsummen der Lohnperioden (ohne Exportdateien).", mit_dateien=False)
_kette_regel("pruefsummen_materialbereitstellung", "Prüfsummen/Lagerabgleich Materialbereitstellung",
             "materialbereitstellung", "apps.materialbereitstellung.services.integritaet_pruefen",
             "materialbereitstellung:index", "Materialbereitstellung",
             "Prüfsummen abgeschlossener Bereitstellungslisten und Abgleich mit den Lagerbewegungen.")


def regeln_fuer(codes=None):
    """Registrierte Regeln (optional nur die angegebenen Codes), sortiert nach Bereich und Titel."""
    reihenfolge = list(Bereich.values)
    liste = [r for c, r in REGELN.items() if codes is None or c in codes]
    return sorted(liste, key=lambda r: (reihenfolge.index(r.bereich), r.titel))


__all__ = ["REGELN", "Regel", "Treffer", "regel", "regeln_fuer", "link", "EU_LAENDER"]
