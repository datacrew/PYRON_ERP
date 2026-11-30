from django.urls import path

from . import views

app_name = "postfach"

urlpatterns = [
    path("", views.index, name="index"),
    path("postfaecher/", views.postfaecher, name="postfaecher"),
    path("postfaecher/neu/", views.postfach_neu, name="postfach_neu"),
    path("postfaecher/<int:pk>/", views.postfach_bearbeiten, name="postfach_bearbeiten"),
    path("postfaecher/<int:pk>/loeschen/", views.postfach_loeschen, name="postfach_loeschen"),
    path("postfaecher/<int:pk>/test/", views.postfach_test, name="postfach_test"),
]
