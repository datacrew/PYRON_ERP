from django.urls import path

from . import views

app_name = "druck"

urlpatterns = [
    path("", views.index, name="index"),
    path("drucker/", views.drucker_liste, name="drucker"),
    path("drucker/neu/", views.drucker_neu, name="drucker_neu"),
    path("drucker/import/", views.drucker_importieren, name="drucker_importieren"),
    path("drucker/<int:pk>/", views.drucker_bearbeiten, name="drucker_bearbeiten"),
    path("drucker/<int:pk>/pruefen/", views.drucker_pruefen, name="drucker_pruefen"),
    path("drucker/<int:pk>/testseite/", views.drucker_testseite, name="drucker_testseite"),
    path("drucker/<int:pk>/loeschen/", views.drucker_loeschen, name="drucker_loeschen"),
    path("regeln/", views.regeln, name="regeln"),
    path("regeln/neu/", views.regel_neu, name="regel_neu"),
    path("regeln/<int:pk>/", views.regel_bearbeiten, name="regel_bearbeiten"),
    path("regeln/<int:pk>/loeschen/", views.regel_loeschen, name="regel_loeschen"),
    path("auftraege/", views.auftraege, name="auftraege"),
    path("auftraege/<int:pk>/", views.auftrag, name="auftrag"),
    path("auftraege/<int:pk>/datei/", views.auftrag_datei, name="auftrag_datei"),
    path("auftraege/<int:pk>/<str:aktion>/", views.auftrag_aktion, name="auftrag_aktion"),
    path("protokoll/", views.protokoll, name="protokoll"),
    path("drucken/<str:quelle>/<int:pk>/", views.drucken, name="drucken"),
]
