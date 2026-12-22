from django.urls import path

from . import views

app_name = "szenarioplanung"

urlpatterns = [
    path("", views.index, name="index"),
    path("neu/", views.neu, name="neu"),
    path("protokoll/", views.protokoll, name="protokoll"),
    path("lauf/<int:pk>/", views.lauf, name="lauf"),
    path("<int:pk>/", views.detail, name="detail"),
    path("<int:pk>/bearbeiten/", views.bearbeiten, name="bearbeiten"),
    path("<int:pk>/kopieren/", views.kopieren, name="kopieren"),
    path("<int:pk>/rechnen/", views.rechnen, name="rechnen"),
    path("<int:pk>/status/", views.status, name="status"),
    path("<int:pk>/annahme/neu/", views.annahme_neu, name="annahme_neu"),
    path("<int:pk>/annahme/<int:annahme_pk>/", views.annahme_bearbeiten, name="annahme_bearbeiten"),
    path("<int:pk>/annahme/<int:annahme_pk>/entfernen/", views.annahme_entfernen, name="annahme_entfernen"),
]
