from django.urls import path

from . import views

app_name = "werkzeuge"

urlpatterns = [
    path("", views.index, name="index"),
    path("verfuegbarkeit/", views.verfuegbarkeit, name="verfuegbarkeit"),
    path("reservierungen/", views.reservierungen, name="reservierungen"),
    path("reservierungen/<int:pk>/", views.reservierung_bearbeiten, name="reservierung"),
    path("protokoll/", views.protokoll, name="protokoll"),
    path("neu/", views.neu, name="neu"),
    path("<int:pk>/", views.detail, name="detail"),
    path("<int:pk>/bearbeiten/", views.bearbeiten, name="bearbeiten"),
    path("<int:pk>/reservieren/", views.reservieren, name="reservieren"),
    path("<int:pk>/aktion/<str:name>/", views.aktion, name="aktion"),
]
