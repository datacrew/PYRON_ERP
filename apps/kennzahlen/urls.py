from django.urls import path

from . import views

app_name = "kennzahlen"

urlpatterns = [
    path("", views.index, name="index"),
]
