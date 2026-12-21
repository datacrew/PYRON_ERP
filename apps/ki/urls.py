from django.urls import path

from . import views

app_name = "ki"

urlpatterns = [
    path("", views.index, name="index"),
    path("anbieter/neu/", views.anbieter_neu, name="anbieter_neu"),
    path("anbieter/<int:pk>/", views.anbieter_bearbeiten, name="anbieter_bearbeiten"),
    path("anbieter/<int:pk>/test/", views.anbieter_test, name="anbieter_test"),
    path("anbieter/<int:pk>/freigeben/", views.anbieter_freigeben, name="anbieter_freigeben"),
    path("anbieter/<int:pk>/deaktivieren/", views.anbieter_deaktivieren, name="anbieter_deaktivieren"),
    path("anbieter/<int:pk>/loeschen/", views.anbieter_loeschen, name="anbieter_loeschen"),
    path("protokoll/", views.protokoll, name="protokoll"),
]
