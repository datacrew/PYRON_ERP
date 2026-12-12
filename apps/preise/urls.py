from django.urls import path

from . import views

app_name = "preise"

urlpatterns = [
    path("", views.index, name="index"),
    path("listen/", views.listen, name="listen"),
    path("listen/neu/", views.liste_bearbeiten, name="liste_neu"),
    path("listen/<int:pk>/", views.liste, name="liste"),
    path("listen/<int:pk>/bearbeiten/", views.liste_bearbeiten, name="liste_bearbeiten"),
    path("positionen/<int:pk>/bearbeiten/", views.position_bearbeiten, name="position_bearbeiten"),
    path("positionen/<int:pk>/loeschen/", views.position_loeschen, name="position_loeschen"),
    path("rabatte/", views.rabatte, name="rabatte"),
    path("rabatte/neu/", views.rabatt_bearbeiten, name="rabatt_neu"),
    path("rabatte/<int:pk>/bearbeiten/", views.rabatt_bearbeiten, name="rabatt_bearbeiten"),
    path("rabatte/<int:pk>/loeschen/", views.rabatt_loeschen, name="rabatt_loeschen"),
    path("gruppen/", views.gruppen, name="gruppen"),
    path("gruppen/<str:typ>/neu/", views.gruppe_bearbeiten, name="gruppe_neu"),
    path("gruppen/<str:typ>/<int:pk>/bearbeiten/", views.gruppe_bearbeiten, name="gruppe_bearbeiten"),
    path("gruppen/<str:typ>/zuordnungen/", views.zuordnungen, name="zuordnungen"),
    path("gruppen/<str:typ>/zuordnungen/<int:pk>/loeschen/", views.zuordnung_loeschen, name="zuordnung_loeschen"),
    path("protokoll/", views.protokoll, name="protokoll"),
]
