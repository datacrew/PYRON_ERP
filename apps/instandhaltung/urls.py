from django.urls import path

from . import views

app_name = "instandhaltung"

urlpatterns = [
    path("", views.index, name="index"),
    path("melden/", views.melden, name="melden"),
    path("stoermeldungen/", views.stoermeldungen, name="stoermeldungen"),
    path("auftraege/", views.auftraege, name="auftraege"),
    path("auftraege/neu/", views.auftrag_neu, name="auftrag_neu"),
    path("auftraege/<int:pk>/", views.auftrag_detail, name="auftrag_detail"),
    path("auftraege/<int:pk>/nachweis/", views.nachweis, name="nachweis"),
    path("plaene/", views.plaene, name="plaene"),
    path("plaene/neu/", views.plan_bearbeiten, name="plan_neu"),
    path("plaene/<int:pk>/", views.plan_detail, name="plan_detail"),
    path("plaene/<int:pk>/bearbeiten/", views.plan_bearbeiten, name="plan_bearbeiten"),
    path("zaehler/", views.zaehler, name="zaehler"),
    path("zaehler/neu/", views.zaehler_bearbeiten, name="zaehler_neu"),
    path("zaehler/<int:pk>/bearbeiten/", views.zaehler_bearbeiten, name="zaehler_bearbeiten"),
    path("protokoll/", views.protokoll, name="protokoll"),
]
