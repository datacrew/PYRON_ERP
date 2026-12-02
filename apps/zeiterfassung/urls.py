from django.urls import path

from . import views

app_name = "zeiterfassung"

urlpatterns = [
    path("", views.index, name="index"),
    path("export.csv", views.export_csv, name="export_csv"),
    path("pruefen/", views.pruefen, name="pruefen"),
    path("befunde/", views.verstoesse, name="verstoesse"),
    path("befunde/<int:pk>/bewerten/", views.bewerten, name="bewerten"),
    path("mitarbeiter/<int:pk>/", views.mitarbeiter, name="mitarbeiter"),
    path("mitarbeiter/<int:pk>/leistung/", views.leistungsprofil, name="leistungsprofil"),
    path("mitarbeiter/<int:pk>/nachtragen/", views.anwesenheit_nachtragen, name="anwesenheit_nachtragen"),
    path("anwesenheiten/<int:pk>/korrigieren/", views.anwesenheit_korrigieren, name="anwesenheit_korrigieren"),
    path("korrekturen/", views.korrekturen, name="korrekturen"),
    path("meine-zeiten/", views.meine_zeiten, name="meine_zeiten"),
    path("vereinbarungen/", views.vereinbarungen, name="vereinbarungen"),
    path("vereinbarungen/neu/", views.vereinbarung_neu, name="vereinbarung_neu"),
    path("vereinbarungen/<int:pk>/", views.vereinbarung, name="vereinbarung"),
    path("vereinbarungen/<int:pk>/loeschen/", views.vereinbarung_loeschen, name="vereinbarung_loeschen"),
    path("vereinbarungen/<int:pk>/<str:aktion>/", views.vereinbarung_aktion, name="vereinbarung_aktion"),
    path("protokoll/zugriffe/", views.zugriffe, name="zugriffe"),
    path("protokoll/loeschlaeufe/", views.loeschlaeufe, name="loeschlaeufe"),
    path("loeschlauf/", views.loeschlauf, name="loeschlauf"),
]
