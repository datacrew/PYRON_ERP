from django.urls import path

from apps.core.generic import crud_urls
from apps.core.permissions import recht_erforderlich

from . import views
from .models import Linienzuordnung, Schicht

app_name = "schichtbuch"

urlpatterns = [
    path("", views.index, name="index"),
    path("eintraege/neu/", views.eintrag_neu, name="eintrag_neu"),
    path("eintraege/<int:pk>/", views.eintrag_detail, name="eintrag"),
    path("eintraege/<int:pk>/entwurf/", views.entwurf_bearbeiten, name="entwurf"),
    path("eintraege/<int:pk>/freigeben/", views.freigeben, name="freigeben"),
    path("eintraege/<int:pk>/korrektur/", views.korrektur, name="korrektur"),
    path("eintraege/<int:pk>/entwurf-loeschen/", views.entwurf_loeschen, name="entwurf_loeschen"),
    path("eintraege/<int:pk>/bearbeiten/", views.bearbeiten, name="bearbeiten"),
    path("eintraege/<int:pk>/gelesen/", views.gelesen, name="gelesen"),
    path("uebergaben/", views.uebergaben, name="uebergaben"),
    path("uebergaben/neu/", views.uebergabe_neu, name="uebergabe_neu"),
    path("uebergaben/<int:pk>/", views.uebergabe_detail, name="uebergabe"),
    path("uebergaben/<int:pk>/abschliessen/", views.uebergabe_abschliessen, name="uebergabe_abschliessen"),
    path("uebergaben/<int:pk>/uebernehmen/", views.uebergabe_uebernehmen, name="uebergabe_uebernehmen"),
    path("uebergaben/<int:pk>/loeschen/", views.uebergabe_loeschen, name="uebergabe_loeschen"),
]


def _schichtleitung(muster):
    """Grunddaten (Schichten, Linienzuordnungen) pflegt nur die Schichtleitung: zusätzlich zum Recht der
    jeweiligen Aktion (lesen/anlegen/ändern/löschen) wird das Recht „freigeben“ verlangt."""
    return [path(str(p.pattern), recht_erforderlich(views.MODUL, "freigeben")(p.callback), name=p.name)
            for p in muster]


urlpatterns += _schichtleitung(crud_urls(
    "schichten", Schicht, views.MODUL, felder=["code", "bezeichnung", "beginn", "ende", "reihenfolge", "aktiv"],
    spalten=[("Code", "code"), ("Bezeichnung", "bezeichnung"), ("Beginn", "beginn"), ("Ende", "ende"),
             ("Reihenfolge", "reihenfolge"), ("Aktiv", "aktiv")],
    suchfelder=["code", "bezeichnung"]))
urlpatterns += _schichtleitung(crud_urls(
    "linienzuordnungen", Linienzuordnung, views.MODUL, felder=["benutzer", "linie"],
    spalten=[("Produktionslinie", "linie"), ("Benutzer", "benutzer")],
    suchfelder=["benutzer__username", "benutzer__last_name", "linie__code"],
    queryset=Linienzuordnung.objects.select_related("benutzer", "linie"),
    feldhilfen={"linie": "Der Benutzer sieht Einträge und Übergaben dieser Linie (inkl. ihrer Arbeitsplätze).",
                "benutzer": "Schichtleitung (Recht „freigeben“) sieht ohnehin alle Linien."}))
