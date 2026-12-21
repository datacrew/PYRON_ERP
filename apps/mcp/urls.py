from django.urls import path

from . import views

app_name = "mcp"

urlpatterns = [
    path("", views.index, name="index"),
    path("api/", views.api, name="api"),
    path("zugang/neu/", views.zugang_neu, name="zugang_neu"),
    path("zugang/<int:pk>/", views.zugang_detail, name="zugang_detail"),
    path("zugang/<int:pk>/bearbeiten/", views.zugang_bearbeiten, name="zugang_bearbeiten"),
    path("zugang/<int:pk>/<str:aktion>/", views.zugang_aktion, name="zugang_aktion"),
    path("protokoll/", views.protokoll, name="protokoll"),
]
