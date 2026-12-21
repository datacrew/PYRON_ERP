from django.urls import path

from apps.core.generic import crud_urls

from . import views
from .models import Bedarf, Modellzuordnung, Schichtmodell

app_name = "schichtplanung"

urlpatterns = [
    path("", views.index, name="index"),
    path("plaene/neu/", views.plan_neu, name="plan_neu"),
    path("plaene/<int:pk>/", views.plan_detail, name="plan"),
    path("plaene/<int:pk>/bearbeiten/", views.plan_bearbeiten, name="plan_bearbeiten"),
    path("plaene/<int:pk>/einsaetze/", views.einsatz_neu, name="einsatz_neu"),
    path("plaene/<int:pk>/erzeugen/", views.plan_erzeugen, name="plan_erzeugen"),
    path("plaene/<int:pk>/pruefen/", views.plan_pruefen, name="plan_pruefen"),
    path("plaene/<int:pk>/freigeben/", views.plan_freigeben, name="plan_freigeben"),
    path("plaene/<int:pk>/version/", views.plan_version, name="plan_version"),
    path("plaene/<int:pk>/loeschen/", views.plan_loeschen, name="plan_loeschen"),
    path("plaene/<int:pk>/druck/", views.plan_druck, name="plan_druck"),
    path("plaene/<int:pk>/soll-ist/", views.soll_ist, name="soll_ist"),
    path("einsaetze/<int:pk>/loeschen/", views.einsatz_loeschen, name="einsatz_loeschen"),
    path("einsaetze/<int:einsatz>/tausch/", views.tausch_neu, name="tausch_neu"),
    path("tausch/", views.tausche, name="tausche"),
    path("tausch/<int:pk>/", views.tausch_detail, name="tausch"),
    path("tausch/<int:pk>/genehmigen/", views.tausch_entscheiden, {"entscheidung": "genehmigen"},
         name="tausch_genehmigen"),
    path("tausch/<int:pk>/ablehnen/", views.tausch_entscheiden, {"entscheidung": "ablehnen"}, name="tausch_ablehnen"),
    path("tausch/<int:pk>/zurueckziehen/", views.tausch_zurueckziehen, name="tausch_zurueckziehen"),
    path("abwesenheiten/", views.abwesenheiten, name="abwesenheiten"),
    path("abwesenheiten/neu/", views.abwesenheit_neu, name="abwesenheit_neu"),
    path("abwesenheiten/<int:pk>/", views.abwesenheit_detail, name="abwesenheit"),
    path("abwesenheiten/<int:pk>/bearbeiten/", views.abwesenheit_bearbeiten, name="abwesenheit_bearbeiten"),
    path("abwesenheiten/<int:pk>/<str:entscheidung>/", views.abwesenheit_entscheiden, name="abwesenheit_entscheiden"),
    path("protokoll/", views.protokoll, name="protokoll"),
    path("mein/", views.mein, name="mein"),
]

urlpatterns += crud_urls(
    "bedarf", Bedarf, views.MODUL,
    felder=["linie", "schicht", "arbeitsplatz", "mindestbesetzung", "mo", "di", "mi", "do", "fr", "sa", "so",
            "an_feiertagen", "aktiv", "bemerkung"],
    spalten=[("Linie", "linie"), ("Schicht", "schicht"), ("Arbeitsplatz", "arbeitsplatz"),
             ("Mindestbesetzung", "mindestbesetzung"), ("Wochentage", "wochentage_text"),
             ("Feiertage", "an_feiertagen"), ("Aktiv", "aktiv")],
    suchfelder=["linie__code", "linie__bezeichnung", "arbeitsplatz__code"],
    queryset=Bedarf.objects.select_related("linie", "schicht", "arbeitsplatz"))
urlpatterns += crud_urls(
    "modelle", Schichtmodell, views.MODUL,
    felder=["code", "bezeichnung", "folge", "aktiv", "bemerkung"],
    spalten=[("Code", "code"), ("Bezeichnung", "bezeichnung"), ("Folge", "folge"), ("Aktiv", "aktiv")],
    suchfelder=["code", "bezeichnung"])
urlpatterns += crud_urls(
    "zuordnungen", Modellzuordnung, views.MODUL,
    felder=["mitarbeiter", "modell", "linie", "arbeitsplatz", "gueltig_ab", "gueltig_bis"],
    spalten=[("Mitarbeiter", "mitarbeiter"), ("Schichtmodell", "modell"), ("Linie", "linie"),
             ("Arbeitsplatz", "arbeitsplatz"), ("Gültig ab", "gueltig_ab"), ("Gültig bis", "gueltig_bis")],
    suchfelder=["mitarbeiter__nachname", "mitarbeiter__personalnummer", "modell__code", "linie__code"],
    queryset=Modellzuordnung.objects.select_related("mitarbeiter", "modell", "linie", "arbeitsplatz"))
