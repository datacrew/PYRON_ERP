from django.urls import path

from . import views

app_name = "paketversand"

urlpatterns = [
    path("", views.index, name="index"),
    path("neu/", views.neu, name="neu"),
    path("dienstleister/", views.dienstleister, name="dienstleister"),
    path("dienstleister/<int:pk>/", views.dienstleister_bearbeiten, name="dienstleister_bearbeiten"),
    path("protokoll/", views.protokoll, name="protokoll"),
    path("<int:pk>/", views.detail, name="detail"),
    path("<int:pk>/etikett/", views.etikett, name="etikett"),
    path("<int:pk>/drucken/", views.drucken, name="drucken"),
    path("<int:pk>/gedruckt/", views.gedruckt, name="gedruckt"),
    path("<int:pk>/verfolgen/", views.verfolgen, name="verfolgen"),
    path("<int:pk>/stornieren/", views.stornieren, name="stornieren"),
]
