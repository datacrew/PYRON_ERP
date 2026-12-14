from django.urls import path

from . import views

app_name = "kalkulation"

urlpatterns = [
    path("", views.index, name="index"),
    path("grundlagen/", views.grundlagen, name="grundlagen"),
    path("grundlagen/<str:typ>/neu/", views.grundlage_bearbeiten, name="grundlage_neu"),
    path("grundlagen/<str:typ>/<int:pk>/", views.grundlage_bearbeiten, name="grundlage_bearbeiten"),
    path("bab/", views.perioden, name="perioden"),
    path("bab/neu/", views.periode_neu, name="periode_neu"),
    path("bab/<int:pk>/", views.periode_detail, name="periode_detail"),
    path("bab/<int:pk>/einstellungen/", views.periode_bearbeiten, name="periode_bearbeiten"),
    path("bab/<int:periode_pk>/kosten/neu/", views.kostenzeile, name="kostenzeile_neu"),
    path("bab/<int:periode_pk>/kosten/<int:pk>/", views.kostenzeile, name="kostenzeile"),
    path("saetze/", views.saetze, name="saetze"),
    path("saetze/<str:typ>/<int:pk>/", views.satz_bearbeiten, name="satz_bearbeiten"),
    path("kalkulationen/", views.kalkulationen, name="kalkulationen"),
    path("kalkulationen/neu/", views.kalkulation_neu, name="kalkulation_neu"),
    path("kalkulationen/<int:pk>/", views.kalkulation_detail, name="kalkulation_detail"),
    path("kalkulationen/<int:pk>/bearbeiten/", views.kalkulation_bearbeiten, name="kalkulation_bearbeiten"),
]
