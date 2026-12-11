from django.urls import path

from . import views

app_name = "kalkulation"
urlpatterns = [path("", views.index, name="index")]
