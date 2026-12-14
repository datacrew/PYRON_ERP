"""REST-API Vertragsverwaltung (P5 E9) unter ``/api/v1/vertraege/``. Konventionen aus Feature 19:
Filter/Suche/Sortierung, Seitenaufteilung, ungültige Parameter → 400, Fachfehler → 409 ``{"fehler": ...}``.

Rechte (Modul ``vertraege``): lesen = Verträge, Fristen, Versionen, Dokumente, Kalender, Kennzahlen, Protokoll, PDF;
anlegen = Vertrag anlegen, DMS-Dokument verknüpfen; aendern = Vertrag ändern (neue Version), kündigen, verlängern,
beenden, Fristen anlegen/erledigen, Vertragsarten pflegen; freigeben = freigeben (ggf. erst nach genehmigtem
Workflow „vertraege.freigabe“); loeschen = Entwurf stornieren. Verträge, Versionen und Protokoll sind nicht löschbar.
"""
import json

from django.db.models import Q
from django.http import HttpResponse
from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_serializer
from rest_framework import mixins, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.api_standard import Filter
from apps.core.permissions import ModulRecht, hat_recht

from . import pdf, services
from .models import (Vertrag, Vertragsart, VertragDokument, VertragFehler, Vertragsfrist, VertragProtokoll,
                     VertragVersion)

MODUL = "vertraege"
PDF_SCHEMA = {(200, "application/pdf"): OpenApiTypes.BINARY}


class _FachfehlerMixin:
    def handle_exception(self, exc):
        if isinstance(exc, VertragFehler):
            return Response({"fehler": str(exc)}, status=status.HTTP_409_CONFLICT)
        return super().handle_exception(exc)


def _lesen_pruefen(request):
    if not hat_recht(request.user, MODUL):
        return Response({"detail": "Kein Leserecht im Modul „vertraege“."}, status=status.HTTP_403_FORBIDDEN)
    return None


# ------------------------------------------------------------------ Serializer

@extend_schema_serializer(component_name="Vertrag")
class VertragSerializer(serializers.ModelSerializer):
    partner_name = serializers.CharField(read_only=True)
    art_code = serializers.CharField(source="art.code", read_only=True)
    kuendigungsfrist_text = serializers.CharField(read_only=True)
    jahreswert = serializers.DecimalField(max_digits=16, decimal_places=2, read_only=True)
    nachweis_ok = serializers.BooleanField(read_only=True, allow_null=True)
    naechster_kuendigungstermin = serializers.SerializerMethodField()
    letzter_kuendigungstag = serializers.SerializerMethodField()

    class Meta:
        model = Vertrag
        fields = ["id", "nummer", *services.STAMMFELDER, "gruppen", "partner_name", "art_code", "status", "version",
                  "kuendigungsfrist_text", "jahreswert", "naechster_kuendigungstermin", "letzter_kuendigungstag",
                  "gekuendigt_am", "gekuendigt_durch", "kuendigung_zum", "kuendigung_grund", "beendet_am",
                  "freigegeben_am", "freigegeben_von", "nachweis_pruefsumme", "nachweis_ok", "erstellt_von",
                  "erstellt_am", "geaendert_am"]
        read_only_fields = [f for f in fields if f not in (*services.STAMMFELDER, "gruppen")]
        extra_kwargs = {"gruppen": {"required": False}}

    def _termin(self, obj):
        if obj.status != Vertrag.Status.AKTIV:
            return None
        cache = self.context.setdefault("_termine", {})
        if obj.pk not in cache:
            cache[obj.pk] = services.kuendigungstermin(obj)
        return cache[obj.pk]

    def get_naechster_kuendigungstermin(self, obj) -> str | None:
        t = self._termin(obj)
        return t[0].isoformat() if t else None

    def get_letzter_kuendigungstag(self, obj) -> str | None:
        t = self._termin(obj)
        return t[1].isoformat() if t else None


@extend_schema_serializer(component_name="VertragAenderung")
class VertragAenderungSerializer(VertragSerializer):
    anlass = serializers.CharField(max_length=200, required=False, allow_blank=True, write_only=True,
                                   help_text="Anlass der Änderung für die Versionshistorie (z. B. Nachtrag Nr. 2)")

    class Meta(VertragSerializer.Meta):
        fields = [*VertragSerializer.Meta.fields, "anlass"]


@extend_schema_serializer(component_name="VertragKuendigung")
class KuendigungSerializer(serializers.Serializer):
    durch = serializers.ChoiceField(choices=Vertrag.Kuendiger.choices, default=Vertrag.Kuendiger.EIGEN)
    am = serializers.DateField(required=False, allow_null=True, help_text="Zugang der Kündigung (Standard: heute)")
    zum = serializers.DateField(required=False, allow_null=True,
                                help_text="Wirksam zum (Standard: nächstmöglicher fristgerechter Termin)")
    grund = serializers.CharField(max_length=300, required=False, allow_blank=True, default="")


@extend_schema_serializer(component_name="VertragVerlaengerung")
class VerlaengerungSerializer(serializers.Serializer):
    monate = serializers.IntegerField(min_value=1, max_value=600, required=False, allow_null=True,
                                      help_text="Standard: Verlängerungsmonate des Vertrags")


@extend_schema_serializer(component_name="VertragBeendigung")
class BeendenSerializer(serializers.Serializer):
    datum = serializers.DateField(required=False, allow_null=True)
    grund = serializers.CharField(max_length=300, required=False, allow_blank=True, default="")


@extend_schema_serializer(component_name="VertragGrund")
class GrundSerializer(serializers.Serializer):
    grund = serializers.CharField(max_length=300)


@extend_schema_serializer(component_name="Vertragsfrist")
class FristSerializer(serializers.ModelSerializer):
    vertrag_nummer = serializers.CharField(source="vertrag.nummer", read_only=True)
    ampel = serializers.SerializerMethodField()

    class Meta:
        model = Vertragsfrist
        fields = ["id", "vertrag", "vertrag_nummer", "art", "datum", "bezeichnung", "erinnern_ab", "automatisch",
                  "erinnert_am", "erledigt", "erledigt_am", "erledigt_von", "bemerkung", "ampel"]
        read_only_fields = fields

    def get_ampel(self, obj) -> str:
        return obj.ampel()


@extend_schema_serializer(component_name="VertragsfristNeu")
class FristNeuSerializer(serializers.Serializer):
    art = serializers.ChoiceField(choices=[(Vertragsfrist.Art.SONSTIG, Vertragsfrist.Art.SONSTIG.label),
                                           (Vertragsfrist.Art.WIEDERVORLAGE, Vertragsfrist.Art.WIEDERVORLAGE.label)],
                                  default=Vertragsfrist.Art.SONSTIG)
    datum = serializers.DateField()
    bezeichnung = serializers.CharField(max_length=200)
    erinnern_ab = serializers.DateField(required=False, allow_null=True)
    bemerkung = serializers.CharField(max_length=300, required=False, allow_blank=True, default="")


@extend_schema_serializer(component_name="VertragsfristErledigen")
class FristErledigenSerializer(serializers.Serializer):
    bemerkung = serializers.CharField(max_length=300, required=False, allow_blank=True, default="")


@extend_schema_serializer(component_name="VertragVersion")
class VersionSerializer(serializers.ModelSerializer):
    pruefsumme_ok = serializers.BooleanField(read_only=True)
    stand = serializers.SerializerMethodField()

    class Meta:
        model = VertragVersion
        fields = ["id", "version", "anlass", "aenderungen", "stand", "vorgaenger_pruefsumme", "pruefsumme",
                  "pruefsumme_ok", "benutzer", "zeitpunkt"]
        read_only_fields = fields

    def get_stand(self, obj) -> dict:
        return json.loads(obj.inhalt)


@extend_schema_serializer(component_name="VertragDokument")
class DokumentSerializer(serializers.ModelSerializer):
    dokument_nummer = serializers.CharField(source="dokument.nummer", read_only=True)
    dokument_titel = serializers.CharField(source="dokument.titel", read_only=True)

    class Meta:
        model = VertragDokument
        fields = ["id", "dokument", "dokument_nummer", "dokument_titel", "bemerkung", "verknuepft_von",
                  "verknuepft_am"]
        read_only_fields = ["id", "dokument_nummer", "dokument_titel", "verknuepft_von", "verknuepft_am"]


@extend_schema_serializer(component_name="Vertragsart")
class VertragsartSerializer(serializers.ModelSerializer):
    class Meta:
        model = Vertragsart
        fields = ["id", "code", "bezeichnung", "typ", "beschreibung", "aktiv", "sortierung"]


@extend_schema_serializer(component_name="VertragProtokoll")
class ProtokollSerializer(serializers.ModelSerializer):
    class Meta:
        model = VertragProtokoll
        fields = ["id", "aktion", "vertrag", "bezug", "text", "benutzer", "zeitpunkt"]
        read_only_fields = fields


@extend_schema_serializer(component_name="VertragKennzahlen")
class KennzahlenSerializer(serializers.Serializer):
    entwurf = serializers.IntegerField()
    aktiv = serializers.IntegerField()
    gekuendigt = serializers.IntegerField()
    endet_90 = serializers.IntegerField(help_text="Laufende Verträge ohne Verlängerungsautomatik, die in 90 Tagen "
                                                  "enden")
    fristen_ueberfaellig = serializers.IntegerField()
    fristen_bald = serializers.IntegerField(help_text="Offene Fristen im Erinnerungszeitraum")
    jahreswert_kunden = serializers.DecimalField(max_digits=16, decimal_places=2,
                                                 help_text="Jahreswert laufender Kundenverträge (nur EUR)")
    jahreswert_lieferanten = serializers.DecimalField(max_digits=16, decimal_places=2,
                                                      help_text="Jahreswert laufender Lieferanten- und sonstiger "
                                                                "Verträge (nur EUR)")


# ------------------------------------------------------------------ ViewSets

class VertragViewSet(_FachfehlerMixin, mixins.CreateModelMixin, mixins.UpdateModelMixin,
                     viewsets.ReadOnlyModelViewSet):
    """Verträge mit Status Entwurf → Aktiv → Gekündigt → Beendet (bzw. Storniert). Jede Änderung schreibt eine
    unveränderliche Version (Hashkette); Verträge sind nicht löschbar."""
    permission_classes = [ModulRecht]
    modul_code = MODUL
    recht_aktionen = {
        "create": "anlegen", "update": "aendern", "partial_update": "aendern", "freigeben": "freigeben",
        "kuendigen": "aendern", "verlaengern": "aendern", "beenden": "aendern", "stornieren": "loeschen",
        "fristen": "lesen", "frist_anlegen": "aendern", "versionen": "lesen", "dokumente": "lesen",
        "dokument_verknuepfen": "anlegen", "pdf": "lesen"}
    serializer_class = VertragSerializer
    queryset = Vertrag.objects.select_related("art", "partner").prefetch_related("gruppen")
    filter_felder = {"status": Filter("status", "auswahl"), "typ": Filter("typ", "auswahl"),
                     "art": Filter("art", "ganzzahl"), "partner": Filter("partner", "ganzzahl"),
                     "verantwortlich": Filter("verantwortlich", "ganzzahl"),
                     "automatische_verlaengerung": Filter("automatische_verlaengerung", "bool"),
                     "ende_von": Filter("ende", "datum", "gte"), "ende_bis": Filter("ende", "datum", "lte")}
    suche_felder = ("nummer", "titel", "referenz", "partner__name", "partner_text")
    sortier_felder = ("nummer", "beginn", "ende", "wert", "erstellt_am", "geaendert_am")

    def get_queryset(self):
        return services.sichtbare_vertraege(self.request.user, super().get_queryset())

    def _antwort(self, v, code=status.HTTP_200_OK):
        return Response(VertragSerializer(self.get_queryset().get(pk=v.pk)).data, status=code)

    def _daten(self, klasse, request):
        ser = klasse(data=request.data)
        ser.is_valid(raise_exception=True)
        return ser.validated_data

    @extend_schema(request=VertragSerializer, responses={201: VertragSerializer})
    def create(self, request, *args, **kwargs):
        """Vertrag als Entwurf anlegen – die Nummer kommt aus dem Nummernkreis „VERTRAG“."""
        ser = VertragSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        felder = {k: v for k, v in ser.validated_data.items() if k in services.STAMMFELDER or k == "gruppen"}
        return self._antwort(services.vertrag_anlegen(benutzer=request.user, **felder), status.HTTP_201_CREATED)

    @extend_schema(request=VertragAenderungSerializer, responses={200: VertragSerializer})
    def update(self, request, *args, **kwargs):
        """Stammdaten ändern (Entwurf, aktiv, gekündigt) – jede Änderung erzeugt eine neue Version."""
        v = self.get_object()
        ser = VertragAenderungSerializer(v, data=request.data, partial=kwargs.get("partial", False))
        ser.is_valid(raise_exception=True)
        d = dict(ser.validated_data)
        anlass = d.pop("anlass", "")
        return self._antwort(services.vertrag_aendern(v, d, benutzer=request.user, anlass=anlass))

    @extend_schema(request=VertragAenderungSerializer, responses={200: VertragSerializer})
    def partial_update(self, request, *args, **kwargs):
        return self.update(request, *args, partial=True, **kwargs)

    @extend_schema(request=None, responses={200: VertragSerializer})
    @action(detail=True, methods=["post"])
    def freigeben(self, request, pk=None):
        """Entwurf → aktiv (Freigabe-Nachweis mit SHA-256). Mit aktiver Workflow-Definition „vertraege.freigabe“
        nur nach genehmigter Freigabe."""
        return self._antwort(services.freigeben(self.get_object(), benutzer=request.user))

    @extend_schema(request=KuendigungSerializer, responses={200: VertragSerializer})
    @action(detail=True, methods=["post"])
    def kuendigen(self, request, pk=None):
        d = self._daten(KuendigungSerializer, request)
        return self._antwort(services.kuendigen(self.get_object(), benutzer=request.user, **d))

    @extend_schema(request=VerlaengerungSerializer, responses={200: VertragSerializer})
    @action(detail=True, methods=["post"])
    def verlaengern(self, request, pk=None):
        d = self._daten(VerlaengerungSerializer, request)
        return self._antwort(services.verlaengern(self.get_object(), monate=d.get("monate"), benutzer=request.user))

    @extend_schema(request=BeendenSerializer, responses={200: VertragSerializer})
    @action(detail=True, methods=["post"])
    def beenden(self, request, pk=None):
        d = self._daten(BeendenSerializer, request)
        return self._antwort(services.beenden(self.get_object(), datum=d.get("datum"), benutzer=request.user,
                                              grund=d.get("grund", "")))

    @extend_schema(request=GrundSerializer, responses={200: VertragSerializer})
    @action(detail=True, methods=["post"])
    def stornieren(self, request, pk=None):
        d = self._daten(GrundSerializer, request)
        return self._antwort(services.stornieren(self.get_object(), d["grund"], benutzer=request.user))

    @extend_schema(responses={200: FristSerializer(many=True)})
    @action(detail=True, methods=["get"])
    def fristen(self, request, pk=None):
        v = self.get_object()
        return Response(FristSerializer(v.fristen.select_related("vertrag").order_by("datum", "pk"), many=True).data)

    @extend_schema(request=FristNeuSerializer, responses={201: FristSerializer})
    @fristen.mapping.post
    def frist_anlegen(self, request, pk=None):
        """Sonstige Frist oder Wiedervorlage manuell anlegen."""
        d = self._daten(FristNeuSerializer, request)
        f = services.frist_anlegen(self.get_object(), benutzer=request.user, **d)
        return Response(FristSerializer(f).data, status=status.HTTP_201_CREATED)

    @extend_schema(responses={200: VersionSerializer(many=True)})
    @action(detail=True, methods=["get"])
    def versionen(self, request, pk=None):
        """Versionshistorie (neueste zuerst) mit vollständigem Vertragsstand und Prüfsummen."""
        v = self.get_object()
        return Response(VersionSerializer(v.versionen.order_by("-version"), many=True).data)

    @extend_schema(responses={200: DokumentSerializer(many=True)})
    @action(detail=True, methods=["get"])
    def dokumente(self, request, pk=None):
        v = self.get_object()
        return Response(DokumentSerializer(v.dokumente.select_related("dokument"), many=True).data)

    @extend_schema(request=DokumentSerializer, responses={201: DokumentSerializer})
    @dokumente.mapping.post
    def dokument_verknuepfen(self, request, pk=None):
        """Vorhandenes DMS-Dokument (ID) mit dem Vertrag verknüpfen."""
        ser = DokumentSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        vd = services.dokument_verknuepfen(self.get_object(), ser.validated_data["dokument"], benutzer=request.user,
                                           bemerkung=ser.validated_data.get("bemerkung", ""))
        return Response(DokumentSerializer(vd).data, status=status.HTTP_201_CREATED)

    @extend_schema(responses=PDF_SCHEMA)
    @action(detail=True, methods=["get"])
    def pdf(self, request, pk=None):
        v = self.get_object()
        antwort = HttpResponse(pdf.vertragsblatt_pdf(v), content_type="application/pdf")
        antwort["Content-Disposition"] = f'attachment; filename="Vertragsblatt_{v.nummer}.pdf"'
        return antwort


class VertragsfristViewSet(_FachfehlerMixin, viewsets.ReadOnlyModelViewSet):
    """Fristen aller Verträge (Fristenkalender): Kündigungs-, Verlängerungs-, End-, Wiedervorlage- und sonstige
    Termine. ``faellig=true`` liefert offene Fristen laufender Verträge im Erinnerungszeitraum oder überfällig."""
    permission_classes = [ModulRecht]
    modul_code = MODUL
    recht_aktionen = {"erledigen": "aendern"}
    serializer_class = FristSerializer
    queryset = Vertragsfrist.objects.select_related("vertrag").exclude(vertrag__status__in=Vertrag.ENDSTATI)
    filter_felder = {"art": Filter("art", "auswahl"), "erledigt": Filter("erledigt", "bool"),
                     "automatisch": Filter("automatisch", "bool"), "vertrag": Filter("vertrag", "ganzzahl"),
                     "verantwortlich": Filter("vertrag__verantwortlich", "ganzzahl"),
                     "datum_von": Filter("datum", "datum", "gte"), "datum_bis": Filter("datum", "datum", "lte"),
                     "faellig": Filter(typ="bool", methode="_faellig",
                                       beschreibung="Nur offene Fristen im Erinnerungszeitraum bzw. überfällig")}
    suche_felder = ("bezeichnung", "vertrag__nummer", "vertrag__titel")
    sortier_felder = ("datum", "erinnern_ab")

    def get_queryset(self):
        return super().get_queryset().filter(services.sichtbar_q(self.request.user, "vertrag__"))

    @staticmethod
    def _faellig(queryset, wert):
        if not wert:
            return queryset
        return queryset.filter(erledigt=False, erinnern_ab__lte=timezone.localdate(),
                               vertrag__status__in=Vertrag.LAUFENDE_STATI)

    @extend_schema(request=FristErledigenSerializer, responses={200: FristSerializer})
    @action(detail=True, methods=["post"])
    def erledigen(self, request, pk=None):
        ser = FristErledigenSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        f = services.frist_erledigen(self.get_object(), benutzer=request.user,
                                     bemerkung=ser.validated_data["bemerkung"])
        return Response(FristSerializer(f).data)


class VertragsartViewSet(mixins.CreateModelMixin, mixins.UpdateModelMixin, viewsets.ReadOnlyModelViewSet):
    """Vertragsarten (Stammdaten). Nicht löschbar – nicht mehr benötigte Arten deaktivieren."""
    permission_classes = [ModulRecht]
    modul_code = MODUL
    recht_aktionen = {"create": "aendern", "update": "aendern", "partial_update": "aendern"}
    serializer_class = VertragsartSerializer
    queryset = Vertragsart.objects.all()
    filter_felder = {"typ": Filter("typ", "auswahl"), "aktiv": Filter("aktiv", "bool")}
    suche_felder = ("code", "bezeichnung")
    sortier_felder = ("sortierung", "code", "bezeichnung")


class VertragProtokollViewSet(viewsets.ReadOnlyModelViewSet):
    """Unveränderliches Änderungsprotokoll der Vertragsverwaltung."""
    permission_classes = [ModulRecht]
    modul_code = MODUL
    serializer_class = ProtokollSerializer
    queryset = VertragProtokoll.objects.all()

    def get_queryset(self):
        return super().get_queryset().filter(
            Q(vertrag__isnull=True) | services.sichtbar_q(self.request.user, "vertrag__"))
    filter_felder = {"aktion": Filter("aktion", "auswahl"), "vertrag": Filter("vertrag", "ganzzahl")}
    suche_felder = ("bezug", "text")
    sortier_felder = ("zeitpunkt",)


class KennzahlenView(APIView):
    """Kennzahlen der Vertragsübersicht."""
    permission_classes = [IsAuthenticated]

    @extend_schema(parameters=[OpenApiParameter("stichtag", OpenApiTypes.DATE, description="Standard: heute")],
                   responses={200: KennzahlenSerializer})
    def get(self, request):
        verweigert = _lesen_pruefen(request)
        if verweigert:
            return verweigert
        stichtag = None
        if request.query_params.get("stichtag"):
            try:
                stichtag = serializers.DateField().run_validation(request.query_params["stichtag"])
            except serializers.ValidationError:
                raise ValidationError({"stichtag": "Datum im Format JJJJ-MM-TT erwartet."})
        return Response(KennzahlenSerializer(services.kennzahlen(stichtag, benutzer=request.user)).data)
