from django.urls import path

from . import views

app_name = "shopapi"

urlpatterns = [
    path("", views.index, name="index"),
    path("kanaele/neu/", views.kanal_neu, name="kanal_neu"),
    path("kanaele/<int:pk>/", views.kanal_detail, name="kanal_detail"),
    path("kanaele/<int:pk>/bearbeiten/", views.kanal_bearbeiten, name="kanal_bearbeiten"),
    path("kanaele/<int:pk>/loeschen/", views.kanal_loeschen, name="kanal_loeschen"),
    path("kanaele/<int:pk>/testen/", views.kanal_testen, name="kanal_testen"),
    path("kanaele/<int:pk>/synchronisieren/", views.kanal_synchronisieren, name="kanal_synchronisieren"),
    path("zuordnungen/", views.zuordnungen, name="zuordnungen"),
    path("zuordnungen/neu/", views.zuordnung_neu, name="zuordnung_neu"),
    path("zuordnungen/<int:pk>/", views.zuordnung_bearbeiten, name="zuordnung_bearbeiten"),
    path("zuordnungen/<int:pk>/loeschen/", views.zuordnung_loeschen, name="zuordnung_loeschen"),
    path("bestellungen/", views.bestellungen, name="bestellungen"),
    path("bestellungen/<int:pk>/", views.bestellung_detail, name="bestellung_detail"),
    path("bestellungen/<int:pk>/wiederholen/", views.bestellung_wiederholen, name="bestellung_wiederholen"),
    path("protokoll/", views.laeufe, name="laeufe"),
    path("protokoll/<int:pk>/", views.lauf_detail, name="lauf_detail"),
    path("klaerfaelle/", views.klaerfaelle, name="klaerfaelle"),
    path("klaerfaelle/<int:pk>/erledigen/", views.klaerfall_erledigen, name="klaerfall_erledigen"),
    path("klaerfaelle/<int:pk>/zuordnen/", views.klaerfall_zuordnen, name="klaerfall_zuordnen"),
    path("versand/", views.versandmeldungen, name="versandmeldungen"),
    path("versand/<int:pk>/tracking/", views.versand_tracking, name="versand_tracking"),
    path("webhook/shopify/<int:pk>/", views.webhook_shopify, name="webhook_shopify"),
]
