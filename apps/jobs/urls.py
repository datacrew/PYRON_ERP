from django.urls import path

from . import views

app_name = "jobs"

urlpatterns = [
    path("", views.liste, name="liste"),
    path("meine/", views.meine, name="meine"),
    path("<int:pk>/", views.detail, name="detail"),
    path("<int:pk>/abbrechen/", views.abbrechen, name="abbrechen"),
    path("<int:pk>/erneut/", views.erneut, name="erneut"),
    path("<int:pk>/datei/", views.datei, name="datei"),
    path("zeitplaene/", views.zeitplaene, name="zeitplaene"),
    path("zeitplaene/<int:pk>/", views.zeitplaene, name="zeitplan"),
    path("zeitplaene/<int:pk>/jetzt/", views.zeitplan_jetzt, name="zeitplan_jetzt"),
]
