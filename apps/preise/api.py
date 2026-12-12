"""REST-API Preise (P5 E5) unter ``/api/v1/preise/``. Konventionen aus Feature 19: Filter/Suche/Sortierung,
Seitenaufteilung, ungültige Parameter → 400.

Rechte (Modul ``preise``): lesen = alles ansehen und Preisauskunft; anlegen/aendern/loeschen = Preise pflegen.
Die Belegerfassung (Vertrieb/Belege) braucht kein Pflegerecht – die Preisfindung läuft dort automatisch.
Jede Änderung wird im unveränderbaren Preisprotokoll festgehalten (DB-Trigger)."""
from django.core.exceptions import ValidationError as DjangoValidationError
from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_serializer
from rest_framework import generics, serializers, status, viewsets
from rest_framework.response import Response

from apps.core.api_standard import Filter
from apps.core.middleware import benutzer_setzen
from apps.core.permissions import ModulRecht
from apps.stammdaten.models import Artikel, Geschaeftspartner

from .models import (Artikelgruppe, ArtikelgruppeZuordnung, Kundengruppe, KundengruppeZuordnung, Preisliste,
                     Preislistenposition, Preisprotokoll, Rabattregel)
from .preisfindung import preis_ermitteln

MODUL = "preise"


class _ModellPruefungMixin:
    """Ruft ``full_clean`` des Modells auf (Gültigkeit, Kunde-oder-Gruppe …) und liefert Fehler als 400."""

    def validate(self, attrs):
        attrs = super().validate(attrs)
        instanz = self.Meta.model(**{**({f.name: getattr(self.instance, f.name) for f in self.Meta.model._meta
                                         .concrete_fields} if self.instance else {}), **attrs})
        try:
            instanz.full_clean(validate_unique=False)
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.message_dict if hasattr(exc, "error_dict")
                                              else {"non_field_errors": exc.messages}) from None
        return attrs


class BenutzerMixin:
    """DRF authentifiziert erst in der View – den Benutzer für das Preisprotokoll hier nachtragen."""

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        benutzer_setzen(request.user)


class KundengruppeSerializer(serializers.ModelSerializer):
    class Meta:
        model = Kundengruppe
        fields = ["id", "code", "name", "bemerkung"]


class ArtikelgruppeSerializer(serializers.ModelSerializer):
    class Meta:
        model = Artikelgruppe
        fields = ["id", "code", "name", "bemerkung"]


class KundenzuordnungSerializer(serializers.ModelSerializer):
    partner_name = serializers.CharField(source="partner.name", read_only=True)
    gruppe_code = serializers.CharField(source="gruppe.code", read_only=True)

    class Meta:
        model = KundengruppeZuordnung
        fields = ["id", "partner", "partner_name", "gruppe", "gruppe_code"]


class ArtikelzuordnungSerializer(serializers.ModelSerializer):
    artikelnummer = serializers.CharField(source="artikel.artikelnummer", read_only=True)
    gruppe_code = serializers.CharField(source="gruppe.code", read_only=True)

    class Meta:
        model = ArtikelgruppeZuordnung
        fields = ["id", "artikel", "artikelnummer", "gruppe", "gruppe_code"]


class PreislisteSerializer(_ModellPruefungMixin, serializers.ModelSerializer):
    ebene = serializers.CharField(read_only=True)

    class Meta:
        model = Preisliste
        fields = ["id", "code", "name", "partner", "kundengruppe", "ebene", "gueltig_ab", "gueltig_bis",
                  "prioritaet", "rabatt_erlaubt", "aktiv", "bemerkung"]


class PreislistenpositionSerializer(serializers.ModelSerializer):
    preisliste_code = serializers.CharField(source="preisliste.code", read_only=True)
    artikelnummer = serializers.CharField(source="artikel.artikelnummer", read_only=True)

    class Meta:
        model = Preislistenposition
        fields = ["id", "preisliste", "preisliste_code", "artikel", "artikelnummer", "ab_menge", "preis"]


class RabattregelSerializer(_ModellPruefungMixin, serializers.ModelSerializer):
    kundenseite = serializers.CharField(read_only=True)
    artikelseite = serializers.CharField(read_only=True)

    class Meta:
        model = Rabattregel
        fields = ["id", "partner", "kundengruppe", "artikel", "artikelgruppe", "kundenseite", "artikelseite",
                  "ab_menge", "rabatt_prozent", "gueltig_ab", "gueltig_bis", "aktiv", "bemerkung"]


class PreisprotokollSerializer(serializers.ModelSerializer):
    class Meta:
        model = Preisprotokoll
        fields = ["id", "aktion", "objekt", "objekt_id", "bezug", "alt", "neu", "benutzer", "zeitpunkt"]
        read_only_fields = fields


@extend_schema_serializer(component_name="PreisauskunftAnfrage")
class AuskunftAnfrageSerializer(serializers.Serializer):
    partner = serializers.PrimaryKeyRelatedField(queryset=Geschaeftspartner.objects.all(), required=False,
                                                 allow_null=True, default=None)
    artikel = serializers.PrimaryKeyRelatedField(queryset=Artikel.objects.all())
    menge = serializers.DecimalField(max_digits=12, decimal_places=3, min_value=0, required=False, default=1)
    datum = serializers.DateField(required=False, allow_null=True, default=None)


@extend_schema_serializer(component_name="Preisauskunft")
class AuskunftSerializer(serializers.Serializer):
    partner = serializers.IntegerField(allow_null=True)
    artikel = serializers.IntegerField()
    menge = serializers.DecimalField(max_digits=12, decimal_places=3)
    datum = serializers.DateField()
    preis = serializers.DecimalField(max_digits=12, decimal_places=4)
    rabatt_prozent = serializers.DecimalField(max_digits=5, decimal_places=2)
    herkunft = serializers.CharField()
    preis_quelle = serializers.CharField(help_text="KUNDENPREIS_KUNDE, PREISLISTE_KUNDE, PREISLISTE_GRUPPE, "
                                                   "PREISLISTE_ALLE, STAFFEL oder LISTENPREIS")
    rabatt_quelle = serializers.CharField()
    kundengruppe = serializers.CharField(allow_null=True)
    artikelgruppe = serializers.CharField(allow_null=True)


def _vs(modell_serializer, qs, filter_felder=None, suche=(), sortierung=(), doc=""):
    attrs = {"permission_classes": [ModulRecht], "modul_code": MODUL, "serializer_class": modell_serializer,
             "queryset": qs, "filter_felder": filter_felder or {}, "suche_felder": suche,
             "sortier_felder": sortierung, "__doc__": doc}
    return type(f"{modell_serializer.Meta.model.__name__}ViewSet", (BenutzerMixin, viewsets.ModelViewSet), attrs)


GUELTIG = {"aktiv": Filter("aktiv", "bool"), "gueltig_am": Filter(typ="datum", methode="filter_gueltig_am",
                                                                  beschreibung="Nur am Stichtag gültige Einträge.")}


class _GueltigMixin:
    def filter_gueltig_am(self, qs, wert):
        from django.db.models import Q

        return qs.filter(Q(gueltig_ab__isnull=True) | Q(gueltig_ab__lte=wert)).filter(
            Q(gueltig_bis__isnull=True) | Q(gueltig_bis__gte=wert))


KundengruppeViewSet = _vs(KundengruppeSerializer, Kundengruppe.objects.all(), suche=("code", "name"),
                          sortierung=("code", "name"), doc="Kundengruppen der Preisfindung.")
ArtikelgruppeViewSet = _vs(ArtikelgruppeSerializer, Artikelgruppe.objects.all(), suche=("code", "name"),
                           sortierung=("code", "name"), doc="Artikelgruppen der Preisfindung (Rabattmatrix).")
KundenzuordnungViewSet = _vs(KundenzuordnungSerializer, KundengruppeZuordnung.objects.select_related(
    "partner", "gruppe"), {"gruppe": Filter("gruppe", "ganzzahl"), "partner": Filter("partner", "ganzzahl")},
    ("partner__name",), ("partner__name",), "Zuordnung Kunde → Kundengruppe (höchstens eine je Kunde).")
ArtikelzuordnungViewSet = _vs(ArtikelzuordnungSerializer, ArtikelgruppeZuordnung.objects.select_related(
    "artikel", "gruppe"), {"gruppe": Filter("gruppe", "ganzzahl"), "artikel": Filter("artikel", "ganzzahl")},
    ("artikel__artikelnummer",), ("artikel__artikelnummer",), "Zuordnung Artikel → Artikelgruppe.")
PositionViewSet = _vs(PreislistenpositionSerializer, Preislistenposition.objects.select_related("preisliste", "artikel"),
                      {"preisliste": Filter("preisliste", "ganzzahl"), "artikel": Filter("artikel", "ganzzahl")},
                      ("artikel__artikelnummer", "preisliste__code"), ("artikel__artikelnummer", "ab_menge"),
                      "Staffelpreise der Preislisten.")


class PreislisteViewSet(BenutzerMixin, _GueltigMixin, viewsets.ModelViewSet):
    """Preislisten (Kunde | Kundengruppe | alle) mit Gültigkeit und Priorität."""
    permission_classes = [ModulRecht]
    modul_code = MODUL
    serializer_class = PreislisteSerializer
    queryset = Preisliste.objects.select_related("partner", "kundengruppe")
    filter_felder = {**GUELTIG, "partner": Filter("partner", "ganzzahl"),
                     "kundengruppe": Filter("kundengruppe", "ganzzahl"),
                     "rabatt_erlaubt": Filter("rabatt_erlaubt", "bool")}
    suche_felder = ("code", "name", "partner__name")
    sortier_felder = ("prioritaet", "code", "gueltig_ab")


class RabattregelViewSet(BenutzerMixin, _GueltigMixin, viewsets.ModelViewSet):
    """Rabattmatrix (Kunde | Kundengruppe | alle) × (Artikel | Artikelgruppe | alle)."""
    permission_classes = [ModulRecht]
    modul_code = MODUL
    serializer_class = RabattregelSerializer
    queryset = Rabattregel.objects.select_related("partner", "kundengruppe", "artikel", "artikelgruppe")
    filter_felder = {**GUELTIG, "partner": Filter("partner", "ganzzahl"),
                     "kundengruppe": Filter("kundengruppe", "ganzzahl"), "artikel": Filter("artikel", "ganzzahl"),
                     "artikelgruppe": Filter("artikelgruppe", "ganzzahl")}
    suche_felder = ("partner__name", "kundengruppe__code", "artikel__artikelnummer", "artikelgruppe__code")
    sortier_felder = ("rabatt_prozent", "ab_menge", "gueltig_ab")


class PreisprotokollViewSet(viewsets.ReadOnlyModelViewSet):
    """Unveränderbares Preisprotokoll (Vorher/Nachher je Änderung)."""
    permission_classes = [ModulRecht]
    modul_code = MODUL
    serializer_class = PreisprotokollSerializer
    queryset = Preisprotokoll.objects.all()
    filter_felder = {"aktion": Filter("aktion", "auswahl"), "objekt": Filter("objekt", "text"),
                     "objekt_id": Filter("objekt_id", "ganzzahl"), "ab": Filter("zeitpunkt", "datum", "date__gte")}
    suche_felder = ("objekt", "bezug")
    sortier_felder = ("zeitpunkt",)


class PreisauskunftView(BenutzerMixin, generics.GenericAPIView):
    """Preisauskunft: Preis, Rabatt und Preisherkunft nach der dokumentierten Preisfindungsreihenfolge."""
    permission_classes = [ModulRecht]
    modul_code = MODUL
    serializer_class = AuskunftSerializer

    @extend_schema(parameters=[OpenApiParameter("partner", OpenApiTypes.INT), OpenApiParameter(
        "artikel", OpenApiTypes.INT, required=True), OpenApiParameter("menge", OpenApiTypes.DECIMAL),
        OpenApiParameter("datum", OpenApiTypes.DATE)], responses={200: AuskunftSerializer})
    def get(self, request):
        ser = AuskunftAnfrageSerializer(data=request.query_params)
        ser.is_valid(raise_exception=True)
        d = ser.validated_data
        datum = d["datum"] or timezone.localdate()
        e = preis_ermitteln(d["partner"], d["artikel"], d["menge"], datum)
        daten = {"partner": d["partner"].pk if d["partner"] else None, "artikel": d["artikel"].pk,
                 "menge": d["menge"], "datum": datum, "preis": e.preis, "rabatt_prozent": e.rabatt_prozent,
                 "herkunft": e.herkunft, "preis_quelle": e.preis_quelle, "rabatt_quelle": e.rabatt_quelle,
                 "kundengruppe": e.kundengruppe.code if e.kundengruppe else None,
                 "artikelgruppe": e.artikelgruppe.code if e.artikelgruppe else None}
        return Response(AuskunftSerializer(daten).data, status=status.HTTP_200_OK)


__all__ = ["ArtikelgruppeViewSet", "ArtikelzuordnungViewSet", "KundengruppeViewSet", "KundenzuordnungViewSet",
           "PositionViewSet", "PreisauskunftView", "PreislisteViewSet", "PreisprotokollViewSet",
           "RabattregelViewSet"]
