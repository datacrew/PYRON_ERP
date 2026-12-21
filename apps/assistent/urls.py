from django.urls import path

from . import views

app_name = "assistent"

urlpatterns = [
    path("", views.index, name="index"),
    path("protokoll/", views.protokoll, name="protokoll"),
]
