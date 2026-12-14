"""REST-API der internen Portalverwaltung (P5 E8) unter ``/api/v1/portale/``. Die API bedient ausschließlich
interne ERP-Benutzer (Token/Session der internen Anmeldung); Portalbenutzer haben hier nie Zugriff, weil sie keine
Django-Benutzer sind. Konventionen aus Feature 19: Filter/Suche/Sortierung, Seitenaufteilung, ungültige Parameter
→ 400, Fachfehler → 409 ``{"fehler": ...}``.

Rechte (Modul ``portale``): lesen = Portalbenutzer, Bestätigungen, Protokoll, Kennzahlen; anlegen = Portalbenutzer
anlegen; aendern = bearbeiten, einladen, sperren, entsperren; freigeben = Lieferantenbestätigung übernehmen bzw.
verwerfen; loeschen = deaktivieren. Portalbenutzer, Bestätigungen und Protokoll sind nicht löschbar; Passwort-Hash
und Token werden nie ausgegeben."""
from rest_framework import mixins, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from drf_spectacular.utils import extend_schema, extend_schema_serializer

from apps.core.api_standard import Filter
from apps.core.permissions import ModulRecht, hat_recht
from apps.stammdaten.models import Geschaeftspartner

from . import services
from .models import Lieferantenbestaetigung, PortalBenutzer, PortalFehler, PortalProtokoll

MODUL = "portale"


class _FachfehlerMixin:
    def handle_exception(self, exc):
        if isinstance(exc, PortalFehler):
            return Response({"fehler": str(exc)}, status=status.HTTP_409_CONFLICT)
        return super().handle_exception(exc)


# ------------------------------------------------------------------ Serializer

@extend_schema_serializer(component_name="PortalBenutzer")
class PortalBenutzerSerializer(serializers.ModelSerializer):
    partner_nummer = serializers.CharField(source="partner.nummer", read_only=True)
    partner_name = serializers.CharField(source="partner.name", read_only=True)
    status_text = serializers.CharField(read_only=True)
    hat_passwort = serializers.BooleanField(read_only=True)
    automatisch_gesperrt = serializers.BooleanField(read_only=True)

    class Meta:
        model = PortalBenutzer
        fields = ["id", "email", "name", "rolle", "partner", "partner_nummer", "partner_name", "aktiv", "gesperrt",
                  "gesperrt_grund", "gesperrt_bis", "automatisch_gesperrt", "fehlversuche", "hat_passwort",
                  "status_text", "letzte_anmeldung", "passwort_geaendert_am", "erstellt_von", "erstellt_am"]
        read_only_fields = fields


@extend_schema_serializer(component_name="PortalBenutzerNeu")
class PortalBenutzerNeuSerializer(serializers.Serializer):
    partner = serializers.PrimaryKeyRelatedField(queryset=Geschaeftspartner.objects.filter(aktiv=True),
                                                 help_text="Kunde bzw. Lieferant (passend zur Rolle)")
    email = serializers.EmailField(max_length=200)
    name = serializers.CharField(max_length=200)
    rolle = serializers.ChoiceField(choices=PortalBenutzer.Rolle.choices)
    einladen = serializers.BooleanField(default=True, help_text="Einladungs-Link sofort per E-Mail senden")


@extend_schema_serializer(component_name="PortalBenutzerAendern")
class PortalBenutzerAendernSerializer(serializers.Serializer):
    email = serializers.EmailField(max_length=200, required=False)
    name = serializers.CharField(max_length=200, required=False)
    rolle = serializers.ChoiceField(choices=PortalBenutzer.Rolle.choices, required=False)


@extend_schema_serializer(component_name="PortalGrund")
class GrundSerializer(serializers.Serializer):
    grund = serializers.CharField(max_length=200, required=False, allow_blank=True, default="",
                                  help_text="Begründung bzw. Vermerk")


@extend_schema_serializer(component_name="PortalLinkErgebnis")
class LinkErgebnisSerializer(serializers.Serializer):
    benutzer = PortalBenutzerSerializer()
    versendet = serializers.BooleanField(help_text="E-Mail erfolgreich versendet")
    link = serializers.CharField(allow_null=True, help_text="Einmal-Link – nur ausgegeben, wenn der E-Mail-Versand "
                                                            "fehlschlug (sicher übermitteln)")


@extend_schema_serializer(component_name="PortalBestaetigung")
class BestaetigungSerializer(serializers.ModelSerializer):
    bestellung_nummer = serializers.CharField(source="bestellung.nummer", read_only=True)
    lieferant = serializers.IntegerField(source="bestellung.lieferant_id", read_only=True)
    portal_benutzer_email = serializers.CharField(source="portal_benutzer.email", read_only=True)

    class Meta:
        model = Lieferantenbestaetigung
        fields = ["id", "nummer", "bestellung", "bestellung_nummer", "lieferant", "portal_benutzer",
                  "portal_benutzer_email", "art", "liefertermin", "auftragsnummer_lieferant", "bemerkung",
                  "positionen", "status", "bearbeitet_von", "bearbeitet_am", "bearbeitung_text", "erstellt_am"]
        read_only_fields = fields


@extend_schema_serializer(component_name="PortalUebernahmeErgebnis")
class UebernahmeErgebnisSerializer(serializers.Serializer):
    bestaetigung = BestaetigungSerializer()
    geaenderte_positionen = serializers.IntegerField(help_text="Anzahl aktualisierter Positionstermine")


@extend_schema_serializer(component_name="PortalProtokoll")
class ProtokollSerializer(serializers.ModelSerializer):
    class Meta:
        model = PortalProtokoll
        fields = ["id", "zeitpunkt", "aktion", "portal_benutzer", "partner", "email", "objekt", "pfad", "ip",
                  "user_agent", "text", "benutzer"]
        read_only_fields = fields


@extend_schema_serializer(component_name="PortalKennzahlen")
class KennzahlenSerializer(serializers.Serializer):
    gesamt = serializers.IntegerField(help_text="Aktive Portalbenutzer")
    kunden = serializers.IntegerField()
    lieferanten = serializers.IntegerField()
    gesperrt = serializers.IntegerField()
    eingeladen = serializers.IntegerField(help_text="Eingeladen, Passwort noch nicht gesetzt")
    bestaetigungen_neu = serializers.IntegerField()
    fehlversuche_24h = serializers.IntegerField()


# ------------------------------------------------------------------ ViewSets

class PortalBenutzerViewSet(_FachfehlerMixin, mixins.CreateModelMixin, mixins.UpdateModelMixin,
                            viewsets.ReadOnlyModelViewSet):
    """Portalbenutzer (Kunden- und Lieferantenzugänge). Nicht löschbar – stattdessen deaktivieren."""
    permission_classes = [ModulRecht]
    modul_code = MODUL
    recht_aktionen = {"create": "anlegen", "update": "aendern", "partial_update": "aendern", "einladen": "aendern",
                      "sperren": "aendern", "entsperren": "aendern", "deaktivieren": "loeschen"}
    serializer_class = PortalBenutzerSerializer
    queryset = PortalBenutzer.objects.select_related("partner")
    filter_felder = {"rolle": Filter("rolle", "auswahl"), "partner": Filter("partner", "ganzzahl"),
                     "aktiv": Filter("aktiv", "bool"), "gesperrt": Filter("gesperrt", "bool")}
    suche_felder = ("email", "name", "partner__name", "partner__nummer")
    sortier_felder = ("email", "name", "erstellt_am", "letzte_anmeldung")

    def _daten(self, pb):
        return PortalBenutzerSerializer(self.get_queryset().get(pk=pb.pk)).data

    @extend_schema(request=PortalBenutzerNeuSerializer, responses={201: LinkErgebnisSerializer})
    def create(self, request, *args, **kwargs):
        """Portalbenutzer anlegen und optional einladen (Einmal-Link, Gültigkeit ``ERP_PORTAL_TOKEN_STUNDEN``)."""
        ser = PortalBenutzerNeuSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        d = ser.validated_data
        pb, link, versendet = services.benutzer_anlegen(d["partner"], d["email"], d["name"], d["rolle"],
                                                        benutzer=request.user, request=request,
                                                        einladen=d["einladen"])
        return Response({"benutzer": self._daten(pb), "versendet": bool(versendet),
                         "link": None if versendet else link}, status=status.HTTP_201_CREATED)

    @extend_schema(request=PortalBenutzerAendernSerializer, responses={200: PortalBenutzerSerializer})
    def update(self, request, *args, **kwargs):
        pb = self.get_object()
        ser = PortalBenutzerAendernSerializer(data=request.data, partial=kwargs.get("partial", False))
        ser.is_valid(raise_exception=True)
        services.benutzer_aendern(pb, benutzer=request.user, request=request, **ser.validated_data)
        return Response(self._daten(pb))

    @extend_schema(request=PortalBenutzerAendernSerializer, responses={200: PortalBenutzerSerializer})
    def partial_update(self, request, *args, **kwargs):
        return self.update(request, *args, partial=True, **kwargs)

    def _grund(self, request):
        ser = GrundSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        return ser.validated_data["grund"]

    @extend_schema(request=None, responses={200: LinkErgebnisSerializer})
    @action(detail=True, methods=["post"])
    def einladen(self, request, pk=None):
        """Einladung (ohne Passwort) bzw. Passwort-Rücksetzung (mit Passwort) erneut senden."""
        pb = self.get_object()
        link, versendet = services.einladung_senden(pb, request=request, benutzer=request.user)
        return Response({"benutzer": self._daten(pb), "versendet": bool(versendet),
                         "link": None if versendet else link})

    @extend_schema(request=GrundSerializer, responses={200: PortalBenutzerSerializer})
    @action(detail=True, methods=["post"])
    def sperren(self, request, pk=None):
        """Sperren; laufende Portalsitzungen werden sofort ungültig."""
        pb = self.get_object()
        services.sperren(pb, self._grund(request), benutzer=request.user, request=request)
        return Response(self._daten(pb))

    @extend_schema(request=None, responses={200: PortalBenutzerSerializer})
    @action(detail=True, methods=["post"])
    def entsperren(self, request, pk=None):
        """Manuelle bzw. automatische Sperre aufheben und Fehlversuche zurücksetzen."""
        pb = self.get_object()
        services.entsperren(pb, benutzer=request.user, request=request)
        return Response(self._daten(pb))

    @extend_schema(request=None, responses={200: PortalBenutzerSerializer})
    @action(detail=True, methods=["post"])
    def deaktivieren(self, request, pk=None):
        """Endgültig deaktivieren (statt Löschen; Protokoll bleibt erhalten)."""
        pb = self.get_object()
        services.deaktivieren(pb, benutzer=request.user, request=request)
        return Response(self._daten(pb))


class BestaetigungViewSet(_FachfehlerMixin, viewsets.ReadOnlyModelViewSet):
    """Lieferantenbestätigungen aus dem Portal. Die Bestellung bleibt unverändert, bis ein interner Benutzer die
    Bestätigung übernimmt (Recht „freigeben“): dann werden die Liefertermine der Positionen gesetzt."""
    permission_classes = [ModulRecht]
    modul_code = MODUL
    recht_aktionen = {"uebernehmen": "freigeben", "verwerfen": "freigeben"}
    serializer_class = BestaetigungSerializer
    queryset = Lieferantenbestaetigung.objects.select_related("bestellung", "portal_benutzer")
    filter_felder = {"status": Filter("status", "auswahl"), "art": Filter("art", "auswahl"),
                     "bestellung": Filter("bestellung", "ganzzahl"),
                     "portal_benutzer": Filter("portal_benutzer", "ganzzahl")}
    suche_felder = ("nummer", "bestellung__nummer", "auftragsnummer_lieferant")
    sortier_felder = ("nummer", "erstellt_am", "liefertermin")

    def _daten(self, lb):
        return BestaetigungSerializer(self.get_queryset().get(pk=lb.pk)).data

    @extend_schema(request=GrundSerializer, responses={200: UebernahmeErgebnisSerializer})
    @action(detail=True, methods=["post"])
    def uebernehmen(self, request, pk=None):
        grund = GrundSerializer(data=request.data)
        grund.is_valid(raise_exception=True)
        lb, anzahl = services.bestaetigung_uebernehmen(self.get_object(), request.user,
                                                       grund.validated_data["grund"], request=request)
        return Response({"bestaetigung": self._daten(lb), "geaenderte_positionen": anzahl})

    @extend_schema(request=GrundSerializer, responses={200: BestaetigungSerializer})
    @action(detail=True, methods=["post"])
    def verwerfen(self, request, pk=None):
        grund = GrundSerializer(data=request.data)
        grund.is_valid(raise_exception=True)
        lb = self.get_object()
        services.bestaetigung_verwerfen(lb, request.user, grund.validated_data["grund"], request=request)
        return Response(self._daten(lb))


class ProtokollViewSet(viewsets.ReadOnlyModelViewSet):
    """Unveränderliches Zugriffsprotokoll des Portals (Anmeldungen, Fehlversuche, Ansichten, Downloads,
    verweigerte Zugriffe, Verwaltungsaktionen)."""
    permission_classes = [ModulRecht]
    modul_code = MODUL
    serializer_class = ProtokollSerializer
    queryset = PortalProtokoll.objects.all()
    filter_felder = {"aktion": Filter("aktion", "auswahl"), "portal_benutzer": Filter("portal_benutzer", "ganzzahl"),
                     "partner": Filter("partner", "ganzzahl"), "von": Filter("zeitpunkt", "datum", "date__gte"),
                     "bis": Filter("zeitpunkt", "datum", "date__lte")}
    suche_felder = ("email", "objekt", "text", "pfad")
    sortier_felder = ("zeitpunkt",)


class KennzahlenView(APIView):
    """Kennzahlen der Portalübersicht."""
    permission_classes = [IsAuthenticated]

    @extend_schema(responses={200: KennzahlenSerializer})
    def get(self, request):
        if not hat_recht(request.user, MODUL):
            return Response({"detail": "Kein Leserecht im Modul „portale“."}, status=status.HTTP_403_FORBIDDEN)
        return Response(KennzahlenSerializer(services.kennzahlen()).data)
