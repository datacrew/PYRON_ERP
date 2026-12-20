"""REST-API v1 – alle Endpunkte mit Rechteprüfung pro Modul."""
from django.urls import include, path
from rest_framework.routers import DefaultRouter

from apps.core.api_sicherheit import (MeinStatusView, RichtlinieView, SicherheitBenutzerViewSet,
                                      SicherheitsprotokollViewSet, TokenAbrufView)
from apps.belege.api import BelegViewSet
from apps.dms.api import DokumentViewSet, StapelViewSet, TagViewSet
from apps.einkauf.api import (BestellungViewSet, BestellvorschlagViewSet, LieferantenartikelViewSet, PrognoselaufViewSet,
                              PrognoseViewSet)
from apps.jobs.api import JobViewSet
from apps.fibu.api import BankumsatzViewSet, BuchungViewSet, OPViewSet, SachkontoViewSet
from apps.shopapi.api import (KanalArtikelViewSet, KanalBestellungViewSet, KanalViewSet, KlaerfallViewSet,
                              SyncLaufViewSet, VersandmeldungViewSet)
from apps.anlagen.api import AfaLaufViewSet, AnlageViewSet, AnlagenklasseViewSet, InvestitionViewSet
from apps.projekte.api import (MeilensteinViewSet, ProjektbuchungViewSet, ProjektphaseViewSet, ProjektViewSet,
                               ProjektzuordnungViewSet)
from apps.qualitaet.api import (AbweichungViewSet, LieferantenbewertungViewSet, LieferantenkennzahlenViewSet,
                                LieferantenstatusViewSet)
from apps.reporting.api import BerichtAbrufView, BerichtListeView
from apps.produktion.api import (ArbeitsgangViewSet, AusfallzeitViewSet, BetriebskalenderViewSet,
                                 FertigungsauftragViewSet, KapazitaetAuslastungView, RueckmeldungViewSet,
                                 SchichtmodellViewSet, StempelungViewSet)
from apps.lager.api import BestandViewSet, ChargeViewSet, LagerbewegungViewSet, LagerortViewSet
from apps.lager.api_inventur import InventurPositionViewSet, InventurProtokollViewSet, InventurViewSet
from apps.stammdaten.api import (
    ArtikelViewSet,
    GeschaeftspartnerViewSet,
    KontoViewSet,
    SteuersatzViewSet,
    StuecklisteViewSet,
)
from apps.versand.api import LvsViewSet, TourViewSet
from apps.vertrieb.api import (AuftragViewSet, EdiNachrichtViewSet, LeadViewSet, ShopArtikelViewSet,
                               ShopBestaendeView, ShopBestellungViewSet)
from apps.wareneingang.api import WareneingangViewSet
from apps.workflows.api import (AufgabeViewSet, VertretungViewSet, WorkflowdefinitionViewSet,
                                WorkflowinstanzViewSet)
from apps.zeiterfassung.api import (AuswertungView, BetriebsvereinbarungViewSet, MeineZeitenView, PruefungslaufViewSet,
                                    VerstossViewSet, ZeitkorrekturViewSet, ZugriffViewSet)
from apps.intercompany.api import (AbstimmungViewSet, EliminierungView, GesellschaftViewSet, ProtokollViewSet,
                                   SaldenView, VerrechnungViewSet)
from apps.druck.api import DruckauftragViewSet, DruckerViewSet, DruckregelViewSet
from apps.druck.api import ProtokollViewSet as DruckProtokollViewSet
from apps.etiketten.api import EtikettenformatViewSet, EtikettenprotokollViewSet, EtikettenvorlageViewSet
from apps.rma.api import RMAStatistikView, RueckgabegrundViewSet, RueckgabeprotokollViewSet, RueckgabeViewSet
from apps.paketversand.api import SendungViewSet, VersanddienstleisterViewSet, VersandprotokollViewSet
from apps.zoll.api import EinfuhrkalkulationViewSet, ZollsatzViewSet
from apps.intrastat.api import IntrastatmeldungViewSet, IntrastatpositionViewSet
from apps.ustva.api import UStMeldezeileViewSet, UStMeldungViewSet, UStProtokollViewSet
from apps.instandhaltung.api import (IHProtokollViewSet, StoermeldungViewSet, WartungsauftragViewSet,
                                     WartungsplanViewSet, ZaehlerstandViewSet, ZaehlerViewSet)
from apps.gefahrgut.api import (ArtikelGefahrgutViewSet, FreigabeViewSet, GGProtokollViewSet, LieferscheinViewSet,
                                PapierViewSet, PunkteViewSet, SDBViewSet, UNNummerViewSet)
from apps.preise.api import (ArtikelgruppeViewSet, ArtikelzuordnungViewSet, KundengruppeViewSet,
                             KundenzuordnungViewSet, PositionViewSet, PreisauskunftView, PreislisteViewSet,
                             PreisprotokollViewSet, RabattregelViewSet)
from apps.pruefmittel.api import (AchtDViewSet, EmpbMerkmalViewSet, EmpbViewSet, KalibrierungViewSet,
                                  KennzahlenView as PMKennzahlenView, PMProtokollViewSet, PruefmittelViewSet)
from apps.aenderungswesen.api import (AntragViewSet as ECOAntragViewSet, ECOProtokollViewSet,
                                      KennzahlenView as ECOKennzahlenView, RevisionenView as ECORevisionenView,
                                      VergleichView as ECOVergleichView)
from apps.portale.api import (BestaetigungViewSet as PortalBestaetigungViewSet, KennzahlenView as PortalKennzahlenView,
                              PortalBenutzerViewSet, ProtokollViewSet as PortalProtokollViewSet)
from apps.vertraege.api import (KennzahlenView as VTKennzahlenView, VertragProtokollViewSet, VertragsartViewSet,
                                VertragsfristViewSet, VertragViewSet)
from apps.kalkulation.api import (BABPeriodeViewSet, KalkulationViewSet, KostenartViewSet, KostenstelleViewSet,
                                  LeistungViewSet, SchluesselViewSet, StundensatzViewSet, ZuschlagssatzViewSet)
from apps.kennzahlen.api import KennzahlViewSet
from drf_spectacular.views import SpectacularAPIView, SpectacularRedocView, SpectacularSwaggerView

router = DefaultRouter()
router.register("artikel", ArtikelViewSet, basename="artikel")
router.register("partner", GeschaeftspartnerViewSet, basename="partner")
router.register("stuecklisten", StuecklisteViewSet, basename="stueckliste")
router.register("konten", KontoViewSet, basename="konto")
router.register("steuersaetze", SteuersatzViewSet, basename="steuersatz")
router.register("belege", BelegViewSet, basename="beleg")
router.register("bestellungen", BestellungViewSet, basename="bestellung")
router.register("einkauf/lieferantenartikel", LieferantenartikelViewSet, basename="lieferantenartikel")
router.register("einkauf/bestellvorschlaege", BestellvorschlagViewSet, basename="bestellvorschlag")
router.register("einkauf/prognosen", PrognoseViewSet, basename="prognose")
router.register("einkauf/prognoselaeufe", PrognoselaufViewSet, basename="prognoselauf")
router.register("wareneingaenge", WareneingangViewSet, basename="wareneingang")
router.register("qualitaet/abweichungen", AbweichungViewSet, basename="qs-abweichung")
router.register("qualitaet/lieferantenbewertungen", LieferantenbewertungViewSet, basename="lieferantenbewertung")
router.register("qualitaet/lieferantenkennzahlen", LieferantenkennzahlenViewSet, basename="lieferantenkennzahl")
router.register("qualitaet/lieferantenstatus", LieferantenstatusViewSet, basename="lieferantenstatus")
router.register("anlagen/anlagen", AnlageViewSet, basename="anlage")
router.register("anlagen/klassen", AnlagenklasseViewSet, basename="anlagenklasse")
router.register("anlagen/afa-laeufe", AfaLaufViewSet, basename="afa-lauf")
router.register("anlagen/investitionen", InvestitionViewSet, basename="investition")
router.register("projekte/projekte", ProjektViewSet, basename="projekt")
router.register("projekte/phasen", ProjektphaseViewSet, basename="projektphase")
router.register("projekte/meilensteine", MeilensteinViewSet, basename="meilenstein")
router.register("projekte/zuordnungen", ProjektzuordnungViewSet, basename="projektzuordnung")
router.register("projekte/buchungen", ProjektbuchungViewSet, basename="projektbuchung")
router.register("workflows/definitionen", WorkflowdefinitionViewSet, basename="workflowdefinition")
router.register("workflows/vorgaenge", WorkflowinstanzViewSet, basename="workflowinstanz")
router.register("workflows/aufgaben", AufgabeViewSet, basename="workflowaufgabe")
router.register("workflows/vertretungen", VertretungViewSet, basename="workflowvertretung")
router.register("zeiterfassung/vereinbarungen", BetriebsvereinbarungViewSet, basename="betriebsvereinbarung")
router.register("zeiterfassung/pruefungslaeufe", PruefungslaufViewSet, basename="arbzg-pruefungslauf")
router.register("zeiterfassung/befunde", VerstossViewSet, basename="arbzg-befund")
router.register("zeiterfassung/korrekturen", ZeitkorrekturViewSet, basename="zeitkorrektur")
router.register("zeiterfassung/zugriffe", ZugriffViewSet, basename="zeitzugriff")
router.register("intercompany/gesellschaften", GesellschaftViewSet, basename="ic-gesellschaft")
router.register("intercompany/verrechnungen", VerrechnungViewSet, basename="ic-verrechnung")
router.register("intercompany/abstimmungen", AbstimmungViewSet, basename="ic-abstimmung")
router.register("intercompany/protokoll", ProtokollViewSet, basename="ic-protokoll")
router.register("druck/drucker", DruckerViewSet, basename="druck-drucker")
router.register("druck/regeln", DruckregelViewSet, basename="druck-regel")
router.register("druck/auftraege", DruckauftragViewSet, basename="druck-auftrag")
router.register("druck/protokoll", DruckProtokollViewSet, basename="druck-protokoll")
router.register("etiketten/formate", EtikettenformatViewSet, basename="etiketten-format")
router.register("etiketten/vorlagen", EtikettenvorlageViewSet, basename="etiketten-vorlage")
router.register("etiketten/protokoll", EtikettenprotokollViewSet, basename="etiketten-protokoll")
router.register("rma/rueckgaben", RueckgabeViewSet, basename="rma-rueckgabe")
router.register("rma/gruende", RueckgabegrundViewSet, basename="rma-grund")
router.register("rma/protokoll", RueckgabeprotokollViewSet, basename="rma-protokoll")
router.register("paketversand/sendungen", SendungViewSet, basename="paketversand-sendung")
router.register("paketversand/dienstleister", VersanddienstleisterViewSet, basename="paketversand-dienstleister")
router.register("paketversand/protokoll", VersandprotokollViewSet, basename="paketversand-protokoll")
router.register("zoll/saetze", ZollsatzViewSet, basename="zoll-satz")
router.register("zoll/kalkulationen", EinfuhrkalkulationViewSet, basename="zoll-kalkulation")
router.register("intrastat/meldungen", IntrastatmeldungViewSet, basename="intrastat-meldung")
router.register("intrastat/positionen", IntrastatpositionViewSet, basename="intrastat-position")
router.register("ustva/meldungen", UStMeldungViewSet, basename="ustva-meldung")
router.register("ustva/zeilen", UStMeldezeileViewSet, basename="ustva-zeile")
router.register("ustva/protokoll", UStProtokollViewSet, basename="ustva-protokoll")
router.register("instandhaltung/zaehler", ZaehlerViewSet, basename="ih-zaehler")
router.register("instandhaltung/zaehlerstaende", ZaehlerstandViewSet, basename="ih-zaehlerstand")
router.register("instandhaltung/plaene", WartungsplanViewSet, basename="ih-plan")
router.register("instandhaltung/stoermeldungen", StoermeldungViewSet, basename="ih-stoermeldung")
router.register("instandhaltung/auftraege", WartungsauftragViewSet, basename="ih-auftrag")
router.register("instandhaltung/protokoll", IHProtokollViewSet, basename="ih-protokoll")
router.register("gefahrgut/un-nummern", UNNummerViewSet, basename="gg-un")
router.register("gefahrgut/artikel", ArtikelGefahrgutViewSet, basename="gg-artikel")
router.register("gefahrgut/sdb", SDBViewSet, basename="gg-sdb")
router.register("gefahrgut/lieferscheine", LieferscheinViewSet, basename="gg-lieferschein")
router.register("gefahrgut/punkte", PunkteViewSet, basename="gg-punkte")
router.register("gefahrgut/papiere", PapierViewSet, basename="gg-papier")
router.register("gefahrgut/freigaben", FreigabeViewSet, basename="gg-freigabe")
router.register("gefahrgut/protokoll", GGProtokollViewSet, basename="gg-protokoll")
router.register("preise/preislisten", PreislisteViewSet, basename="preis-liste")
router.register("preise/positionen", PositionViewSet, basename="preis-position")
router.register("preise/rabattregeln", RabattregelViewSet, basename="preis-rabatt")
router.register("preise/kundengruppen", KundengruppeViewSet, basename="preis-kundengruppe")
router.register("preise/artikelgruppen", ArtikelgruppeViewSet, basename="preis-artikelgruppe")
router.register("preise/kundenzuordnungen", KundenzuordnungViewSet, basename="preis-kundenzuordnung")
router.register("preise/artikelzuordnungen", ArtikelzuordnungViewSet, basename="preis-artikelzuordnung")
router.register("preise/protokoll", PreisprotokollViewSet, basename="preis-protokoll")
router.register("pruefmittel/pruefmittel", PruefmittelViewSet, basename="pm-pruefmittel")
router.register("pruefmittel/kalibrierungen", KalibrierungViewSet, basename="pm-kalibrierung")
router.register("pruefmittel/8d", AchtDViewSet, basename="pm-8d")
router.register("pruefmittel/erstmuster", EmpbViewSet, basename="pm-empb")
router.register("pruefmittel/merkmale", EmpbMerkmalViewSet, basename="pm-merkmal")
router.register("pruefmittel/protokoll", PMProtokollViewSet, basename="pm-protokoll")
router.register("aenderungswesen/antraege", ECOAntragViewSet, basename="eco-antrag")
router.register("aenderungswesen/protokoll", ECOProtokollViewSet, basename="eco-protokoll")
router.register("portale/benutzer", PortalBenutzerViewSet, basename="portal-benutzer")
router.register("portale/bestaetigungen", PortalBestaetigungViewSet, basename="portal-bestaetigung")
router.register("portale/protokoll", PortalProtokollViewSet, basename="portal-protokoll")
router.register("vertraege/vertraege", VertragViewSet, basename="vt-vertrag")
router.register("vertraege/fristen", VertragsfristViewSet, basename="vt-frist")
router.register("vertraege/arten", VertragsartViewSet, basename="vt-art")
router.register("vertraege/protokoll", VertragProtokollViewSet, basename="vt-protokoll")
router.register("kalkulation/kostenstellen", KostenstelleViewSet, basename="kalkulation-kostenstelle")
router.register("kalkulation/kostenarten", KostenartViewSet, basename="kalkulation-kostenart")
router.register("kalkulation/schluessel", SchluesselViewSet, basename="kalkulation-schluessel")
router.register("kalkulation/leistungen", LeistungViewSet, basename="kalkulation-leistung")
router.register("kalkulation/bab", BABPeriodeViewSet, basename="kalkulation-bab")
router.register("kalkulation/zuschlagssaetze", ZuschlagssatzViewSet, basename="kalkulation-zuschlagssatz")
router.register("kalkulation/stundensaetze", StundensatzViewSet, basename="kalkulation-stundensatz")
router.register("kalkulation/kalkulationen", KalkulationViewSet, basename="kalkulation-kalkulation")
router.register("kennzahlen", KennzahlViewSet, basename="kennzahl")
router.register("bestaende", BestandViewSet, basename="bestand")
router.register("lagerbewegungen", LagerbewegungViewSet, basename="lagerbewegung")
router.register("lagerorte", LagerortViewSet, basename="lagerort")
router.register("inventuren", InventurViewSet, basename="inventur")
router.register("inventurpositionen", InventurPositionViewSet, basename="inventurposition")
router.register("inventurprotokoll", InventurProtokollViewSet, basename="inventurprotokoll")
router.register("chargen", ChargeViewSet, basename="charge")
router.register("fertigungsauftraege", FertigungsauftragViewSet, basename="fertigungsauftrag")
router.register("stempelungen", StempelungViewSet, basename="stempelung")
router.register("rueckmeldungen", RueckmeldungViewSet, basename="rueckmeldung")
router.register("arbeitsgaenge", ArbeitsgangViewSet, basename="arbeitsgang")
router.register("kapazitaet/schichtmodelle", SchichtmodellViewSet, basename="schichtmodell")
router.register("kapazitaet/kalender", BetriebskalenderViewSet, basename="betriebskalender")
router.register("kapazitaet/ausfallzeiten", AusfallzeitViewSet, basename="ausfallzeit")
router.register("fibu/konten", SachkontoViewSet, basename="fibu-konto")
router.register("buchungen", BuchungViewSet, basename="buchung")
router.register("offene-posten", OPViewSet, basename="offener-posten")
router.register("bankumsaetze", BankumsatzViewSet, basename="bankumsatz")
router.register("vertrieb/auftraege", AuftragViewSet, basename="vk-auftrag")
router.register("vertrieb/leads", LeadViewSet, basename="lead")
router.register("edi/nachrichten", EdiNachrichtViewSet, basename="edi-nachricht")
router.register("versand/touren", TourViewSet, basename="tour")
router.register("versand/lvs", LvsViewSet, basename="lvs")
router.register("dms/dokumente", DokumentViewSet, basename="dms-dokument")
router.register("dms/stapel", StapelViewSet, basename="dms-stapel")
router.register("dms/tags", TagViewSet, basename="dms-tag")
router.register("jobs", JobViewSet, basename="job")
# Shop-API: Authentifizierung per Shop-Token (Header „Authorization: Shop <token>“)
router.register("shop/artikel", ShopArtikelViewSet, basename="shop-artikel")
router.register("shop/bestellungen", ShopBestellungViewSet, basename="shop-bestellung")
# Marktplatz-Anbindung (Benutzer-Token/Sitzung, Modulrecht „shopapi")
router.register("marktplaetze/kanaele", KanalViewSet, basename="mp-kanal")
router.register("marktplaetze/zuordnungen", KanalArtikelViewSet, basename="mp-zuordnung")
router.register("marktplaetze/bestellungen", KanalBestellungViewSet, basename="mp-bestellung")
router.register("marktplaetze/laeufe", SyncLaufViewSet, basename="mp-lauf")
router.register("marktplaetze/klaerfaelle", KlaerfallViewSet, basename="mp-klaerfall")
router.register("marktplaetze/versandmeldungen", VersandmeldungViewSet, basename="mp-versandmeldung")
# P5 E10: Zwei-Faktor-Anmeldung & Passwortrichtlinie (Modulrecht „verwaltung")
router.register("sicherheit/protokoll", SicherheitsprotokollViewSet, basename="sicherheitsprotokoll")
router.register("sicherheit/benutzer", SicherheitBenutzerViewSet, basename="sicherheit-benutzer")

urlpatterns = [
    # P5 E10: Token-Abruf mit Sperre, Sicherheitsprotokoll und Zwei-Faktor-Code
    path("token/", TokenAbrufView.as_view(), name="api-token"),
    path("sicherheit/richtlinie/", RichtlinieView.as_view(), name="sicherheit-richtlinie"),
    path("sicherheit/mein-status/", MeinStatusView.as_view(), name="sicherheit-mein-status"),
    path("shop/bestaende/", ShopBestaendeView.as_view(), name="shop-bestaende"),
    path("kapazitaet/auslastung/", KapazitaetAuslastungView.as_view(), name="kapazitaet-auslastung"),
    path("zeiterfassung/auswertung/", AuswertungView.as_view(), name="zeiterfassung-auswertung"),
    path("zeiterfassung/meine-zeiten/", MeineZeitenView.as_view(), name="zeiterfassung-meine-zeiten"),
    path("intercompany/salden/", SaldenView.as_view(), name="intercompany-salden"),
    path("intercompany/eliminierung/", EliminierungView.as_view(), name="intercompany-eliminierung"),
    path("preise/auskunft/", PreisauskunftView.as_view(), name="preise-auskunft"),
    path("pruefmittel/kennzahlen/", PMKennzahlenView.as_view(), name="pruefmittel-kennzahlen"),
    path("aenderungswesen/kennzahlen/", ECOKennzahlenView.as_view(), name="aenderungswesen-kennzahlen"),
    path("aenderungswesen/revisionen/", ECORevisionenView.as_view(), name="aenderungswesen-revisionen"),
    path("aenderungswesen/vergleich/", ECOVergleichView.as_view(), name="aenderungswesen-vergleich"),
    path("portale/kennzahlen/", PortalKennzahlenView.as_view(), name="portale-kennzahlen"),
    path("vertraege/kennzahlen/", VTKennzahlenView.as_view(), name="vertraege-kennzahlen"),
    path("rma/statistik/", RMAStatistikView.as_view(), name="rma-statistik"),
    path("berichte/", BerichtListeView.as_view(), name="berichte"),
    path("berichte/<str:code>/", BerichtAbrufView.as_view(), name="bericht-abruf"),
    path("schema/", SpectacularAPIView.as_view(), name="schema"),
    path("docs/", SpectacularSwaggerView.as_view(url_name="schema"), name="api-docs"),
    path("redoc/", SpectacularRedocView.as_view(url_name="schema"), name="api-redoc"),
    path("", include(router.urls)),
]
