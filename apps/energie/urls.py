from django.urls import path

from . import views

app_name = "energie"

urlpatterns = [
    path("", views.index, name="index"),
    path("neu/", views.neu, name="neu"),
    path("auswertung/", views.auswertung, name="auswertung"),
    path("protokoll/", views.protokoll, name="protokoll"),
    path("medien/", views.medien, name="medien"),
    path("medien/neu/", views.medium_bearbeiten, name="medium_neu"),
    path("medien/<int:pk>/", views.medium_bearbeiten, name="medium_bearbeiten"),
    path("messstellen/", views.messstellen, name="messstellen"),
    path("messstellen/neu/", views.messstelle_bearbeiten, name="messstelle_neu"),
    path("messstellen/<int:pk>/", views.messstelle_bearbeiten, name="messstelle_bearbeiten"),
    path("<int:pk>/", views.detail, name="detail"),
    path("<int:pk>/aufteilen/", views.aufteilen, name="aufteilen"),
    path("<int:pk>/stornieren/", views.stornieren, name="stornieren"),
]
