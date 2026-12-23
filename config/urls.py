from django.conf import settings
from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import include, path

admin.site.site_header = "ERP Mittelstand – Administration"
admin.site.site_title = "ERP Admin"
admin.site.index_title = "Systemverwaltung"

from apps.core.views import gesundheit
from apps.core.views_sicherheit import AnmeldenView, zweiter_faktor

urlpatterns = [
    path("gesundheit/", gesundheit, name="gesundheit"),
    # Anmeldung mit Sperre, Passwortrichtlinie und Zwei-Faktor-Schritt (P5 E10)
    path("anmelden/", AnmeldenView.as_view(), name="login"),
    path("anmelden/zweiter-faktor/", zweiter_faktor, name="login_zweiter_faktor"),
    path("abmelden/", auth_views.LogoutView.as_view(), name="logout"),
    path("admin/", admin.site.urls),
    path("api/v1/", include("config.api_urls")),
    path("stammdaten/", include("apps.stammdaten.urls")),
    path("belege/", include("apps.belege.urls")),
    path("lager/", include("apps.lager.urls")),
    path("einkauf/", include("apps.einkauf.urls")),
    path("produktion/", include("apps.produktion.urls")),
    path("wareneingang/", include("apps.wareneingang.urls")),
    path("qualitaet/", include("apps.qualitaet.urls")),
    path("anlagen/", include("apps.anlagen.urls")),
    path("projekte/", include("apps.projekte.urls")),
    path("workflows/", include("apps.workflows.urls")),
    path("zeiterfassung/", include("apps.zeiterfassung.urls")),
    path("intercompany/", include("apps.intercompany.urls")),
    path("druck/", include("apps.druck.urls")),
    path("etiketten/", include("apps.etiketten.urls")),
    path("rma/", include("apps.rma.urls")),
    path("paketversand/", include("apps.paketversand.urls")),
    path("zoll/", include("apps.zoll.urls")),
    path("intrastat/", include("apps.intrastat.urls")),
    path("ustva/", include("apps.ustva.urls")),
    path("instandhaltung/", include("apps.instandhaltung.urls")),
    path("gefahrgut/", include("apps.gefahrgut.urls")),
    path("preise/", include("apps.preise.urls")),
    path("pruefmittel/", include("apps.pruefmittel.urls")),
    path("aenderungswesen/", include("apps.aenderungswesen.urls")),
    # Kunden-/Lieferantenportal (P5 E8): eigener Bereich mit eigener Sitzung (siehe apps/portale/sitzung.py)
    path("portal/", include("apps.portale.portal_urls")),
    path("portale/", include("apps.portale.urls")),
    path("vertraege/", include("apps.vertraege.urls")),
    path("kalkulation/", include("apps.kalkulation.urls")),
    path("kennzahlen/", include("apps.kennzahlen.urls")),
    path("hallenmonitor/", include("apps.hallenmonitor.urls")),
    path("schichtbuch/", include("apps.schichtbuch.urls")),
    path("personal/", include("apps.personal.urls")),
    path("qualifikationen/", include("apps.qualifikationen.urls")),
    path("schichtplanung/", include("apps.schichtplanung.urls")),
    path("lohnvorbereitung/", include("apps.lohnvorbereitung.urls")),
    path("engpassradar/", include("apps.engpassradar.urls")),
    path("materialbereitstellung/", include("apps.materialbereitstellung.urls")),
    path("ausschuss/", include("apps.ausschuss.urls")),
    path("werkzeuge/", include("apps.werkzeuge.urls")),
    path("benachrichtigungen/", include("apps.benachrichtigungen.urls")),
    path("datenqualitaet/", include("apps.datenqualitaet.urls")),
    path("szenarioplanung/", include("apps.szenarioplanung.urls")),
    path("energie/", include("apps.energie.urls")),
    path("ki/", include("apps.ki.urls")),
    path("assistent/", include("apps.assistent.urls")),
    path("mcp/", include("apps.mcp.urls")),
    path("ki-aktionen/", include("apps.ki_aktionen.urls")),
    path("fibu/sepa/", include("apps.fibu_sepa.urls")),
    path("fibu/", include("apps.fibu.urls")),
    path("vertrieb/", include("apps.vertrieb.urls")),
    path("versand/", include("apps.versand.urls")),
    path("marktplaetze/", include("apps.shopapi.urls")),
    path("reporting/", include("apps.reporting.urls")),
    path("dms/", include("apps.dms.urls")),
    path("postfach/", include("apps.postfach.urls")),
    path("jobs/", include("apps.jobs.urls")),
    path("", include("apps.core.urls")),
]

if getattr(settings, "ERP_DEBUG_TOOLBAR", False):  # nur Entwicklung (siehe settings.py)
    urlpatterns.insert(0, path("__debug__/", include("debug_toolbar.urls")))
