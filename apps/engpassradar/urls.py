from django.urls import path

from . import views

app_name = "engpassradar"

urlpatterns = [
    path("", views.index, name="index"),
]
