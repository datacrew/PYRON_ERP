"""REST-API Umsatzsteuer-Meldungen (P5 E2) unter ``/api/v1/ustva/``. Konventionen aus Feature 19: Filter/Suche/
Sortierung, Seitenaufteilung, ungültige Parameter → 400, Fachfehler → 409 ``{"fehler": ...}``.

Rechte (Modul ``ustva``, nur Buchhaltung und Leitung): lesen = Meldungen, Zeilen, Protokoll, Prüfung, Fristen,
Exportdateien; anlegen = Meldung bzw. Korrektur erzeugen, neu berechnen; freigeben = Steuerberater-Freigabe
dokumentieren/zurücknehmen, abgeben; loeschen = Entwurf verwerfen. Abgegebene Meldungen sind unveränderbar (GoBD);
keine Direktübermittlung an ELSTER/BZSt (v1)."""
from django.http import HttpResponse
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiResponse, extend_schema, extend_schema_serializer
from rest_framework import mixins, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.core.api_standard import Filter
from apps.core.permissions import ModulRecht

from . import services
from .models import UStFehler, UStMeldezeile, UStMeldung, UStProtokoll


class _FachfehlerMixin:
    def handle_exception(self, exc):
        if isinstance(exc, UStFehler):
            return Response({"fehler": str(exc)}, status=status.HTTP_409_CONFLICT)
        return super().handle_exception(exc)


class UStMeldezeileSerializer(serializers.ModelSerializer):
    class Meta:
        model = UStMeldezeile
        fields = ["id", "meldung", "nr", "kennzahl", "bezeichnung", "land", "ust_id", "partner", "zm_art", "satz",
                  "bemessung", "wert", "steuer", "anzahl"]
        read_only_fields = fields


class UStMeldungSerializer(serializers.ModelSerializer):
    zeitraum_text = serializers.CharField(read_only=True)
    pruefsummen_ok = serializers.BooleanField(read_only=True, allow_null=True)
    korrektur_von_nummer = serializers.CharField(source="korrektur_von.nummer", read_only=True, default=None)

    class Meta:
        model = UStMeldung
        fields = ["id", "nummer", "art", "jahr", "zeitraumtyp", "periode", "zeitraum_text", "von", "bis",
                  "korrektur_von", "korrektur_von_nummer", "korrekturgrund", "status", "anzahl_zeilen",
                  "summe_bemessung", "summe_steuer", "anzahl_buchungszeilen", "werte_pruefsumme", "berechnet_am",
                  "erstellt_von", "erstellt_am", "stb_name", "stb_datum", "stb_vermerk", "freigabe_erfasst_von",
                  "freigabe_erfasst_am", "abgegeben_von", "abgegeben_am", "uebermittelt_am", "transferticket",
                  "dateiname", "pruefsumme_xml", "pruefsumme_csv", "pruefsummen_ok"]
        read_only_fields = fields


class UStProtokollSerializer(serializers.ModelSerializer):
    class Meta:
        model = UStProtokoll
        fields = ["id", "meldung", "meldung_nummer", "aktion", "text", "benutzer", "zeitpunkt"]
        read_only_fields = fields


@extend_schema_serializer(component_name="UStMeldungErzeugen")
class ErzeugenSerializer(serializers.Serializer):
    """Originalmeldung anlegen; ein vorhandener Entwurf desselben Zeitraums wird neu berechnet."""
    art = serializers.ChoiceField(choices=UStMeldung.Art.choices)
    jahr = serializers.IntegerField(min_value=2000, max_value=2100)
    periode = serializers.IntegerField(min_value=1, max_value=12, help_text="Monat (1–12) bzw. Quartal (1–4).")


@extend_schema_serializer(component_name="UStGrund")
class GrundSerializer(serializers.Serializer):
    grund = serializers.CharField(max_length=300)


@extend_schema_serializer(component_name="UStFreigabe")
class FreigabeSerializer(serializers.Serializer):
    stb_name = serializers.CharField(max_length=120)
    stb_datum = serializers.DateField()
    stb_vermerk = serializers.CharField(max_length=500, required=False, allow_blank=True, default="")


@extend_schema_serializer(component_name="UStAbgabe")
class AbgabeSerializer(serializers.Serializer):
    uebermittelt_am = serializers.DateField(required=False, allow_null=True, default=None)
    transferticket = serializers.CharField(max_length=60, required=False, allow_blank=True, default="")


@extend_schema_serializer(component_name="UStPruefpunkt")
class PruefpunktSerializer(serializers.Serializer):
    stufe = serializers.ChoiceField(choices=[services.FEHLER, services.WARNUNG])
    text = serializers.CharField()


class UStMeldungViewSet(_FachfehlerMixin, mixins.CreateModelMixin, mixins.DestroyModelMixin,
                        viewsets.ReadOnlyModelViewSet):
    """Umsatzsteuer-Voranmeldungen, Zusammenfassende Meldungen und OSS-Meldungen (Original/Korrektur)."""
    permission_classes = [ModulRecht]
    modul_code = "ustva"
    recht_aktionen = {"create": "anlegen", "neu_berechnen": "anlegen", "korrektur": "anlegen",
                      "freigabe": "freigeben", "freigabe_zuruecknehmen": "freigeben", "abgeben": "freigeben",
                      "destroy": "loeschen", "pruefung": "lesen", "xml": "lesen", "csv": "lesen"}
    http_method_names = ["get", "post", "delete", "head", "options"]
    queryset = UStMeldung.objects.select_related("korrektur_von")
    filter_felder = {"art": Filter("art", "auswahl"), "status": Filter("status", "auswahl"),
                     "zeitraumtyp": Filter("zeitraumtyp", "auswahl"), "jahr": Filter("jahr", "ganzzahl"),
                     "periode": Filter("periode", "ganzzahl")}
    suche_felder = ("nummer", "stb_name", "transferticket")
    sortier_felder = ("jahr", "periode", "nummer", "abgegeben_am", "erstellt_am")

    def get_serializer_class(self):
        return {"create": ErzeugenSerializer}.get(self.action, UStMeldungSerializer)

    @extend_schema(request=ErzeugenSerializer, responses={201: UStMeldungSerializer})
    def create(self, request, *args, **kwargs):
        ser = ErzeugenSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        d = ser.validated_data
        m = services.meldung_erzeugen(d["art"], d["jahr"], d["periode"], request.user)
        return Response(UStMeldungSerializer(m).data, status=status.HTTP_201_CREATED)

    @extend_schema(responses={204: None, 409: OpenApiResponse(description="Meldung ist kein Entwurf.")})
    def destroy(self, request, *args, **kwargs):
        services.verwerfen(self.get_object(), request.user)
        return Response(status=status.HTTP_204_NO_CONTENT)

    @extend_schema(request=None, responses={200: UStMeldungSerializer})
    @action(detail=True, methods=["post"])
    def neu_berechnen(self, request, pk=None):
        """Entwurf mit den aktuellen Fibu-Werten neu berechnen."""
        return Response(UStMeldungSerializer(services.neu_berechnen(self.get_object(), request.user)).data)

    @extend_schema(request=FreigabeSerializer, responses={200: UStMeldungSerializer})
    @action(detail=True, methods=["post"])
    def freigabe(self, request, pk=None):
        """Freigabe durch den Steuerberater dokumentieren (Werte werden neu berechnet und eingefroren)."""
        ser = FreigabeSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        d = ser.validated_data
        m = services.freigabe_dokumentieren(self.get_object(), d["stb_name"], d["stb_datum"], d["stb_vermerk"],
                                            request.user)
        return Response(UStMeldungSerializer(m).data)

    @extend_schema(request=GrundSerializer, responses={200: UStMeldungSerializer})
    @action(detail=True, methods=["post"])
    def freigabe_zuruecknehmen(self, request, pk=None):
        """Freigabe zurücknehmen (vor der Abgabe) – Meldung wird wieder ein Entwurf."""
        ser = GrundSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        m = services.freigabe_zuruecknehmen(self.get_object(), ser.validated_data["grund"], request.user)
        return Response(UStMeldungSerializer(m).data)

    @extend_schema(request=AbgabeSerializer, responses={200: UStMeldungSerializer})
    @action(detail=True, methods=["post"])
    def abgeben(self, request, pk=None):
        """Abgabe: Exportdateien erzeugen, mit SHA-256 archivieren und festschreiben."""
        ser = AbgabeSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        d = ser.validated_data
        m = services.abgeben(self.get_object(), request.user, d["uebermittelt_am"], d["transferticket"])
        return Response(UStMeldungSerializer(m).data)

    @extend_schema(request=GrundSerializer, responses={201: UStMeldungSerializer})
    @action(detail=True, methods=["post"])
    def korrektur(self, request, pk=None):
        """Korrekturmeldung (berichtigte Anmeldung, Kz 10) zu einer abgegebenen Meldung anlegen."""
        ser = GrundSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        m = services.korrektur_anlegen(self.get_object(), ser.validated_data["grund"], request.user)
        return Response(UStMeldungSerializer(m).data, status=status.HTTP_201_CREATED)

    @extend_schema(responses={200: PruefpunktSerializer(many=True)})
    @action(detail=True, methods=["get"])
    def pruefung(self, request, pk=None):
        """Plausibilitätsprüfung (Fehler verhindern Freigabe und Abgabe)."""
        return Response(PruefpunktSerializer(services.pruefen(self.get_object()), many=True).data)

    def _datei(self, art):
        inhalt, name, typ = services.export_inhalt(self.get_object(), art, self.request.user)
        antwort = HttpResponse(inhalt.encode("utf-8"), content_type=typ)
        antwort["Content-Disposition"] = f'attachment; filename="{name}"'
        return antwort

    @extend_schema(responses={(200, "application/xml"): OpenApiTypes.BINARY})
    @action(detail=True, methods=["get"])
    def xml(self, request, pk=None):
        """XML-Datei (UStVA: ELSTER-Format): archiviert (abgegeben) bzw. Vorschau."""
        return self._datei("xml")

    @extend_schema(responses={(200, "text/csv"): OpenApiTypes.BINARY})
    @action(detail=True, methods=["get"])
    def csv(self, request, pk=None):
        """CSV-Datei (ZM: BZStOnline-Import): archiviert (abgegeben) bzw. Vorschau."""
        return self._datei("csv")


class UStMeldezeileViewSet(viewsets.ReadOnlyModelViewSet):
    """Zeilen der Meldungen (Kennzahlen, USt-IdNr. bzw. Land/Steuersatz)."""
    permission_classes = [ModulRecht]
    modul_code = "ustva"
    serializer_class = UStMeldezeileSerializer
    queryset = UStMeldezeile.objects.all()
    filter_felder = {"meldung": Filter("meldung", "ganzzahl"), "kennzahl": Filter("kennzahl", "text"),
                     "land": Filter("land", "text"), "ust_id": Filter("ust_id", "text", "startswith")}
    sortier_felder = ("meldung", "nr", "kennzahl")

    def get_queryset(self):
        return super().get_queryset().order_by("meldung", "nr")


class UStProtokollViewSet(viewsets.ReadOnlyModelViewSet):
    """Unveränderliches Protokoll (Erstellung, Berechnung, Freigabe, Abgabe, Export, Einstellungen)."""
    permission_classes = [ModulRecht]
    modul_code = "ustva"
    serializer_class = UStProtokollSerializer
    queryset = UStProtokoll.objects.all()
    filter_felder = {"meldung": Filter("meldung", "ganzzahl"), "aktion": Filter("aktion", "auswahl")}
    suche_felder = ("meldung_nummer", "text")
    sortier_felder = ("zeitpunkt",)
