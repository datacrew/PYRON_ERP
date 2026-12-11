"""REST-API Intrastat (P5 C2) unter ``/api/v1/intrastat/``. Konventionen aus Feature 19: Filter/Suche/Sortierung,
Seitenaufteilung, ungültige Parameter → 400, Fachfehler → 409 ``{"fehler": ...}``.

Rechte (Modul ``intrastat``): lesen = Meldungen, Positionen, Prüfung, Schwellen, Exportdateien; anlegen = Meldung
bzw. Berichtigung erzeugen, neu erfassen; aendern = Position korrigieren; freigeben = abschließen; loeschen = Entwurf
verwerfen. Abgeschlossene Meldungen sind unveränderbar (GoBD); keine direkte Übermittlung an Destatis."""
from django.http import HttpResponse
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema, extend_schema_serializer
from rest_framework import mixins, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from apps.core.api_standard import Filter
from apps.core.permissions import ModulRecht

from . import services
from .models import PARTNERLAENDER, IntrastatFehler, Intrastatmeldung, Intrastatposition


class _FachfehlerMixin:
    def handle_exception(self, exc):
        if isinstance(exc, IntrastatFehler):
            return Response({"fehler": str(exc)}, status=status.HTTP_409_CONFLICT)
        return super().handle_exception(exc)


class IntrastatpositionSerializer(serializers.ModelSerializer):
    masse_gerundet = serializers.IntegerField(read_only=True)
    betrag_gerundet = serializers.IntegerField(read_only=True)

    class Meta:
        model = Intrastatposition
        fields = ["id", "meldung", "nr", "warennummer", "warenbezeichnung", "partnerland", "ursprungsland",
                  "art_des_geschaefts", "verkehrszweig", "region", "partner_ust_id", "lieferbedingung", "masse_kg",
                  "masse_gerundet", "besondere_einheit", "menge_besondere_einheit", "rechnungsbetrag",
                  "betrag_gerundet", "statistischer_wert", "anzahl_quellen", "manuell_geaendert"]
        read_only_fields = ["id", "meldung", "nr", "lieferbedingung", "anzahl_quellen", "manuell_geaendert"]

    def validate_warennummer(self, wert):
        wert = services.kn8(wert)
        if len(wert) != 8 or not wert.isdigit():
            raise serializers.ValidationError("Warennummer 8-stellig (KN) angeben.")
        return wert

    def validate_partnerland(self, wert):
        wert = (wert or "").upper()
        if wert not in PARTNERLAENDER:
            raise serializers.ValidationError("Partnerland muss ein anderer EU-Mitgliedstaat sein.")
        return wert


class IntrastatmeldungSerializer(serializers.ModelSerializer):
    bezugsmonat = serializers.CharField(read_only=True)
    pruefsummen_ok = serializers.BooleanField(read_only=True, allow_null=True)
    berichtigt_nummer = serializers.CharField(source="berichtigt.nummer", read_only=True, default=None)

    class Meta:
        model = Intrastatmeldung
        fields = ["id", "nummer", "richtung", "jahr", "monat", "bezugsmonat", "art", "berichtigt",
                  "berichtigt_nummer", "berichtigungsgrund", "status", "anzahl_positionen", "summe_masse_kg",
                  "summe_rechnungsbetrag", "erstellt_von", "erstellt_am", "erfasst_am", "abgeschlossen_von",
                  "abgeschlossen_am", "dateiname", "pruefsumme_xml", "pruefsumme_csv", "pruefsummen_ok"]
        read_only_fields = fields


@extend_schema_serializer(component_name="IntrastatmeldungErzeugen")
class ErzeugenSerializer(serializers.Serializer):
    """Originalmeldung anlegen; ein vorhandener Entwurf desselben Monats wird neu erfasst."""
    richtung = serializers.ChoiceField(choices=Intrastatmeldung.Richtung.choices)
    jahr = serializers.IntegerField(min_value=2000, max_value=2100)
    monat = serializers.IntegerField(min_value=1, max_value=12)


class BerichtigenSerializer(serializers.Serializer):
    grund = serializers.CharField(max_length=300)


class PruefpunktSerializer(serializers.Serializer):
    stufe = serializers.ChoiceField(choices=[services.FEHLER, services.WARNUNG])
    nr = serializers.IntegerField(allow_null=True, help_text="Positionsnummer oder null (Meldung).")
    text = serializers.CharField()


class SchwelleSerializer(serializers.Serializer):
    richtung = serializers.CharField()
    label = serializers.CharField()
    schwelle = serializers.DecimalField(max_digits=14, decimal_places=2)
    vorjahr = serializers.DecimalField(max_digits=16, decimal_places=2)
    laufend = serializers.DecimalField(max_digits=16, decimal_places=2)
    pflicht_ab = serializers.IntegerField(allow_null=True, help_text="Monat, ab dem Meldepflicht besteht.")
    grund = serializers.CharField()


class IntrastatmeldungViewSet(_FachfehlerMixin, mixins.CreateModelMixin, mixins.DestroyModelMixin,
                              viewsets.ReadOnlyModelViewSet):
    """Intrastat-Monatsmeldungen je Richtung (Original/Berichtigung, Entwurf/abgeschlossen)."""
    permission_classes = [ModulRecht]
    modul_code = "intrastat"
    recht_aktionen = {"create": "anlegen", "aktualisieren": "anlegen", "berichtigen": "anlegen",
                      "abschliessen": "freigeben", "destroy": "loeschen", "pruefung": "lesen", "schwellen": "lesen",
                      "xml": "lesen", "csv": "lesen"}
    http_method_names = ["get", "post", "delete", "head", "options"]
    queryset = Intrastatmeldung.objects.select_related("berichtigt")
    filter_felder = {"richtung": Filter("richtung", "auswahl"), "status": Filter("status", "auswahl"),
                     "art": Filter("art", "auswahl"), "jahr": Filter("jahr", "ganzzahl"),
                     "monat": Filter("monat", "ganzzahl")}
    suche_felder = ("nummer",)
    sortier_felder = ("jahr", "monat", "nummer", "abgeschlossen_am")

    def get_serializer_class(self):
        return {"create": ErzeugenSerializer, "berichtigen": BerichtigenSerializer}.get(
            self.action, IntrastatmeldungSerializer)

    @extend_schema(request=ErzeugenSerializer, responses={201: IntrastatmeldungSerializer})
    def create(self, request, *args, **kwargs):
        ser = ErzeugenSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        d = ser.validated_data
        m = services.meldung_erzeugen(d["richtung"], d["jahr"], d["monat"], request.user)
        return Response(IntrastatmeldungSerializer(m).data, status=status.HTTP_201_CREATED)

    @extend_schema(responses={204: None, 409: OpenApiResponse(description="Meldung ist abgeschlossen.")})
    def destroy(self, request, *args, **kwargs):
        services.verwerfen(self.get_object())
        return Response(status=status.HTTP_204_NO_CONTENT)

    @extend_schema(request=None, responses={200: IntrastatmeldungSerializer})
    @action(detail=True, methods=["post"])
    def aktualisieren(self, request, pk=None):
        """Entwurf mit aktuellen Daten neu erfassen (manuelle Korrekturen gehen verloren)."""
        return Response(IntrastatmeldungSerializer(services.aktualisieren(self.get_object())).data)

    @extend_schema(request=None, responses={200: IntrastatmeldungSerializer})
    @action(detail=True, methods=["post"])
    def abschliessen(self, request, pk=None):
        """Plausibilitätsprüfung, Exportdateien erzeugen, mit SHA-256 archivieren und festschreiben."""
        return Response(IntrastatmeldungSerializer(services.abschliessen(self.get_object(), request.user)).data)

    @extend_schema(request=BerichtigenSerializer, responses={201: IntrastatmeldungSerializer})
    @action(detail=True, methods=["post"])
    def berichtigen(self, request, pk=None):
        """Berichtigungsmeldung zu einer abgeschlossenen Meldung anlegen (neuer Entwurf mit Verweis)."""
        ser = BerichtigenSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        m = services.berichtigung_anlegen(self.get_object(), ser.validated_data["grund"], request.user)
        return Response(IntrastatmeldungSerializer(m).data, status=status.HTTP_201_CREATED)

    @extend_schema(responses={200: PruefpunktSerializer(many=True)})
    @action(detail=True, methods=["get"])
    def pruefung(self, request, pk=None):
        """Plausibilitätsprüfung (Fehler verhindern den Abschluss)."""
        return Response(PruefpunktSerializer(services.pruefen(self.get_object()), many=True).data)

    @extend_schema(parameters=[OpenApiParameter("jahr", OpenApiTypes.INT, description="Standard: laufendes Jahr.")],
                   responses={200: SchwelleSerializer(many=True)})
    @action(detail=False, methods=["get"])
    def schwellen(self, request):
        """Schwellenprüfung je Richtung (Vorjahr und laufendes Jahr)."""
        try:
            jahr = int(request.query_params.get("jahr") or services.heute().year)
        except ValueError:
            raise ValidationError({"jahr": "Ganze Zahl erwartet."}) from None
        return Response(SchwelleSerializer(services.schwellenpruefung(jahr), many=True).data)

    def _datei(self, art):
        inhalt, name, typ = services.export_inhalt(self.get_object(), art)
        antwort = HttpResponse(inhalt.encode("utf-8"), content_type=typ)
        antwort["Content-Disposition"] = f'attachment; filename="{name}"'
        return antwort

    @extend_schema(responses={(200, "application/xml"): OpenApiTypes.BINARY})
    @action(detail=True, methods=["get"])
    def xml(self, request, pk=None):
        """INSTAT/XML-Datei: archiviert (abgeschlossen) bzw. Vorschau (Entwurf)."""
        return self._datei("xml")

    @extend_schema(responses={(200, "text/csv"): OpenApiTypes.BINARY})
    @action(detail=True, methods=["get"])
    def csv(self, request, pk=None):
        """CSV-Datei (Semikolon, Kopfzeile): archiviert (abgeschlossen) bzw. Vorschau (Entwurf)."""
        return self._datei("csv")


class IntrastatpositionViewSet(_FachfehlerMixin, mixins.UpdateModelMixin, viewsets.ReadOnlyModelViewSet):
    """Aggregierte Positionen; Korrektur (PATCH) nur im Entwurf."""
    permission_classes = [ModulRecht]
    modul_code = "intrastat"
    http_method_names = ["get", "patch", "head", "options"]
    serializer_class = IntrastatpositionSerializer
    queryset = Intrastatposition.objects.all()
    filter_felder = {"meldung": Filter("meldung", "ganzzahl"), "warennummer": Filter("warennummer", "text", "startswith"),
                     "partnerland": Filter("partnerland", "text")}
    sortier_felder = ("meldung", "nr", "warennummer")

    def get_queryset(self):
        return super().get_queryset().order_by("meldung", "nr")

    def perform_update(self, serializer):
        pos = self.get_object()
        serializer.instance = services.position_aendern(pos, serializer.validated_data)
