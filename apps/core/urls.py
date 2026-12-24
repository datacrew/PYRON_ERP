from django.urls import path

from . import views, views_dashboard, views_fotos, views_hilfe, views_oberflaeche, views_pwa, views_sicherheit
from .generic import crud_urls
from .models import Nummernkreis

app_name = "core"

urlpatterns = [
    path("", views_dashboard.dashboard, name="dashboard"),
    path("dashboard/anpassen/", views_dashboard.dashboard_anpassen, name="dashboard_anpassen"),
    path("dashboard/widget/<slug:code>/", views_dashboard.dashboard_widget, name="dashboard_widget"),
    path("suche/", views.suche, name="suche"),
    path("freigaben/", views.freigaben, name="freigaben"),
    # PWA-Basis (Feature 15): Service Worker muss im Wurzelverzeichnis liegen, damit er für alle Seiten gilt
    path("sw.js", views_pwa.service_worker, name="service_worker"),
    path("manifest.webmanifest", views_pwa.manifest, name="manifest"),
    path("offline/", views_pwa.offline, name="offline"),
    path("hilfe/", views_hilfe.hilfe_index, name="hilfe"),
    path("hilfe/panel/", views_hilfe.hilfe_panel, name="hilfe_panel"),
    path("hilfe/<slug:slug>/", views_hilfe.hilfe_artikel, name="hilfe_artikel"),
    path("einfuehrung/", views_hilfe.einfuehrung, name="einfuehrung"),
    path("einfuehrung/aktion/", views_hilfe.einfuehrung_aktion, name="einfuehrung_aktion"),
    path("einfuehrung/schritt/<slug:code>/", views_hilfe.einfuehrung_schritt, name="einfuehrung_schritt"),
    path("modul/<slug:code>/", views.platzhalter, name="platzhalter"),
    path("verwaltung/", views.verwaltung, name="verwaltung"),
    path("verwaltung/benutzer/", views.benutzer_liste, name="benutzer_liste"),
    path("verwaltung/benutzer/neu/", views.benutzer_bearbeiten, name="benutzer_neu"),
    path("verwaltung/benutzer/<int:pk>/", views.benutzer_bearbeiten, name="benutzer_bearbeiten"),
    path("verwaltung/benutzer/<int:pk>/einfuehrung-zuruecksetzen/", views_hilfe.einfuehrung_zuruecksetzen,
         name="einfuehrung_zuruecksetzen"),
    path("verwaltung/rollen/", views.rollen_liste, name="rollen_liste"),
    path("verwaltung/rollen/neu/", views.rolle_bearbeiten, name="rolle_neu"),
    path("verwaltung/rollen/<int:pk>/", views.rolle_bearbeiten, name="rolle_bearbeiten"),
    path("verwaltung/rollen/<int:pk>/loeschen/", views.rolle_loeschen, name="rolle_loeschen"),
    path("verwaltung/module/", views.module_verwalten, name="module"),
    path("verwaltung/firma/", views.mandant_bearbeiten, name="mandant"),
    path("verwaltung/dashboards/", views_dashboard.dashboard_standards, name="dashboard_standards"),
    path("verwaltung/dashboards/<int:pk>/", views_dashboard.dashboard_standard, name="dashboard_standard"),
    path("verwaltung/audit/", views.audit_log, name="audit"),
    path("verwaltung/oberflaeche/", views_oberflaeche.oberflaeche_bearbeiten, name="oberflaeche"),
    path("oberflaeche/eigenes.css", views_oberflaeche.eigenes_css, name="eigenes_css"),
    # Fotos zu Aufträgen (Punkt 5): ziel = "auftrag" (Vertrieb) oder "fertigungsauftrag" (Produktion)
    path("fotos/<slug:ziel>/<int:objekt_id>/", views_fotos.galerie, name="foto_galerie"),
    path("fotos/<slug:ziel>/<int:objekt_id>/hochladen/", views_fotos.hochladen, name="foto_hochladen"),
    path("fotos/<int:pk>/datei/", views_fotos.datei, name="foto_datei"),
    path("fotos/<int:pk>/loeschen/", views_fotos.loeschen, name="foto_loeschen"),
    # Zwei-Faktor-Anmeldung & Passwortrichtlinie (P5 E10)
    path("konto/sicherheit/", views_sicherheit.konto_sicherheit, name="konto_sicherheit"),
    path("konto/sicherheit/einrichten/", views_sicherheit.geraet_einrichten, name="geraet_einrichten"),
    path("konto/sicherheit/geraet/<int:pk>/entfernen/", views_sicherheit.geraet_entfernen, name="geraet_entfernen"),
    path("konto/sicherheit/codes/", views_sicherheit.codes_neu, name="codes_neu"),
    path("konto/passwort/", views_sicherheit.passwort_aendern, name="passwort_aendern"),
    path("verwaltung/sicherheit/", views_sicherheit.sicherheit_uebersicht, name="sicherheit"),
    path("verwaltung/sicherheit/richtlinie/", views_sicherheit.richtlinie_bearbeiten, name="sicherheit_richtlinie"),
    path("verwaltung/sicherheit/protokoll/", views_sicherheit.sicherheitsprotokoll, name="sicherheit_protokoll"),
    path("verwaltung/sicherheit/benutzer/<int:pk>/<slug:aktion>/", views_sicherheit.benutzer_aktion,
         name="sicherheit_aktion"),
    path("verwaltung/ldap/", views.ldap_verwaltung, name="ldap"),
    path("verwaltung/ldap/neu/", views.ldap_zuordnung_bearbeiten, name="ldap_zuordnung_neu"),
    path("verwaltung/ldap/<int:pk>/", views.ldap_zuordnung_bearbeiten, name="ldap_zuordnung_bearbeiten"),
    path("verwaltung/ldap/<int:pk>/loeschen/", views.ldap_zuordnung_loeschen, name="ldap_zuordnung_loeschen"),
]

# Nummernkreise: der Zählerstand ist bewusst nicht editierbar (Lückenlosigkeit)
urlpatterns += [
    path(f"verwaltung/{p.pattern._route}", p.callback, name=p.name)
    for p in crud_urls(
        "nummernkreis", Nummernkreis, "verwaltung",
        felder=["code", "bezeichnung", "praefix", "jahresbezogen", "stellen"],
        spalten=[("Code", "code"), ("Bezeichnung", "bezeichnung"), ("Präfix", "praefix"),
                 ("Jahresbezogen", "jahresbezogen"), ("Stellen", "stellen"), ("Nächste Nummer", "naechste_nummer"),
                 ("Jahr", "aktuelles_jahr")],
        suchfelder=["code", "bezeichnung"], titel="Nummernkreis", titel_plural="Nummernkreise",
    )
]
