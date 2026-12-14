"""URLs des Kunden-/Lieferantenportals (``/portal/``, Namensraum ``portal``) – getrennt von der internen
Verwaltung (``/portale/``, Namensraum ``portale``)."""
from django.urls import path

from . import portal_views as v

app_name = "portal"

urlpatterns = [
    path("", v.start, name="start"),
    path("anmelden/", v.anmelden, name="anmelden"),
    path("abmelden/", v.abmelden, name="abmelden"),
    path("passwort-vergessen/", v.passwort_vergessen, name="passwort_vergessen"),
    path("passwort/<str:token>/", v.passwort, name="passwort"),
    path("belege/", v.belege, name="belege"),
    path("belege/<int:pk>/", v.beleg, name="beleg"),
    path("belege/<int:pk>/pdf/", v.beleg_pdf, name="beleg_pdf"),
    path("auftraege/", v.auftraege, name="auftraege"),
    path("auftraege/<int:pk>/", v.auftrag, name="auftrag"),
    path("offene-posten/", v.offene_posten, name="offene_posten"),
    path("bestellungen/", v.bestellungen, name="bestellungen"),
    path("bestellungen/<int:pk>/", v.bestellung, name="bestellung"),
    path("bestaetigungen/", v.bestaetigungen, name="bestaetigungen"),
]
