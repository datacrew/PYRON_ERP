"""REST-API Anlagen & Investitionen (P3 Feature 2). Konventionen aus Feature 19: Filter/Suche/Sortierung,
Seitenaufteilung, ungültige Parameter → 400, Fachfehler → 409 ``{"fehler": …}``. Gelöscht wird nie."""
from django.core.exceptions import ValidationError as DjangoValidationError
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema, inline_serializer
from rest_framework import mixins, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from apps.core.api_standard import Filter
from apps.core.permissions import ModulRecht

from . import afa, services
from .models import NULL, AfaLauf, AfaPosition, Anlage, Anlagenklasse, AnlagenFehler, Investition


class _FachfehlerMixin:
    def handle_exception(self, exc):
        if isinstance(exc, AnlagenFehler):
            return Response({"fehler": str(exc)}, status=status.HTTP_409_CONFLICT)
        if isinstance(exc, DjangoValidationError):
            exc = ValidationError(exc.message_dict if hasattr(exc, "message_dict") else {"fehler": exc.messages})
        return super().handle_exception(exc)


# ---------------------------------------------------------------- Anlagenklassen

class AnlagenklasseSerializer(serializers.ModelSerializer):
    bestandskonto_nummer = serializers.CharField(source="bestandskonto.nummer", read_only=True)
    afa_konto_nummer = serializers.CharField(source="afa_konto.nummer", read_only=True)

    class Meta:
        model = Anlagenklasse
        fields = ["id", "code", "bezeichnung", "bestandskonto", "bestandskonto_nummer", "afa_konto",
                  "afa_konto_nummer", "methode", "nutzungsdauer_monate", "aktiv"]
        read_only_fields = fields


class AnlagenklasseViewSet(viewsets.ReadOnlyModelViewSet):
    """Anlagenklassen (Pflege im Django-Admin)."""
    permission_classes = [ModulRecht]
    modul_code = "anlagen"
    serializer_class = AnlagenklasseSerializer
    queryset = Anlagenklasse.objects.select_related("bestandskonto", "afa_konto")
    filter_felder = {"aktiv": Filter("aktiv", "bool"), "methode": Filter("methode", "auswahl")}
    suche_felder = ("code", "bezeichnung")
    sortier_felder = ("code", "bezeichnung")


# ---------------------------------------------------------------- Anlagen

class AnlageSerializer(serializers.ModelSerializer):
    klasse_code = serializers.CharField(source="klasse.code", read_only=True)
    buchwert = serializers.DecimalField(max_digits=14, decimal_places=2, read_only=True)

    class Meta:
        model = Anlage
        fields = ["id", "inventarnummer", "bezeichnung", "status", "klasse", "klasse_code", "bestandskonto",
                  "kostenstelle", "standort", "seriennummer", "bemerkung", "anschaffungsdatum", "anschaffungskosten",
                  "lieferant", "eingangsrechnung", "bestellung", "investition", "methode", "nutzungsdauer_monate",
                  "degressiv_satz", "uebernahme_bis", "afa_uebernahme", "afa_bis", "afa_kumuliert", "buchwert",
                  "abgangsdatum", "abgangsart", "erloes", "abgang_afa", "abgang_restbuchwert", "abgang_buchung",
                  "erstellt_am", "geaendert_am"]
        read_only_fields = fields


class AnlageAnlegenSerializer(serializers.ModelSerializer):
    """Leere Felder werden aus Anlagenklasse bzw. Eingangsrechnung vorbelegt (Methode leer = automatisch)."""
    methode = serializers.ChoiceField(choices=Anlage._meta.get_field("methode").choices, required=False,
                                      allow_blank=True)
    anschaffungsdatum = serializers.DateField(required=False, allow_null=True)
    anschaffungskosten = serializers.DecimalField(max_digits=14, decimal_places=2, required=False, allow_null=True)
    nutzungsdauer_monate = serializers.IntegerField(required=False, min_value=0, default=0)
    afa_uebernahme = serializers.DecimalField(max_digits=14, decimal_places=2, required=False, default=NULL)

    class Meta:
        model = Anlage
        fields = ["bezeichnung", "klasse", "kostenstelle", "standort", "seriennummer", "bemerkung",
                  "anschaffungsdatum", "anschaffungskosten", "lieferant", "eingangsrechnung", "bestellung",
                  "investition", "methode", "nutzungsdauer_monate", "degressiv_satz", "uebernahme_bis",
                  "afa_uebernahme"]


class AnlageBearbeitenSerializer(serializers.ModelSerializer):
    class Meta:
        model = Anlage
        fields = list(services.BEWERTUNGSFELDER + services.FREIE_FELDER) + ["investition"]


class AbgangSerializer(serializers.Serializer):
    datum = serializers.DateField()
    abgangsart = serializers.ChoiceField(choices=Anlage.Abgangsart.choices)
    erloes = serializers.DecimalField(max_digits=14, decimal_places=2, required=False, default=NULL, min_value=0)
    bemerkung = serializers.CharField(required=False, allow_blank=True, default="", max_length=200)


class AnlagenGrundSerializer(serializers.Serializer):
    grund = serializers.CharField(max_length=250)


class PlanZeileSerializer(serializers.Serializer):
    jahr = serializers.IntegerField()
    monate = serializers.IntegerField()
    afa = serializers.DecimalField(max_digits=14, decimal_places=2)
    gebucht = serializers.DecimalField(max_digits=14, decimal_places=2)
    buchwert_ende = serializers.DecimalField(max_digits=14, decimal_places=2)


class AnlageViewSet(_FachfehlerMixin, mixins.CreateModelMixin, mixins.UpdateModelMixin,
                    viewsets.ReadOnlyModelViewSet):
    """Anlagen. Abgang und Storno über Aktionen; AfA-Plan je Jahr über ``afa_plan``."""
    permission_classes = [ModulRecht]
    modul_code = "anlagen"
    recht_aktionen = {"abgang": "freigeben", "abgang_stornieren": "loeschen"}
    http_method_names = ["get", "post", "patch", "head", "options"]
    queryset = Anlage.objects.select_related("klasse")
    filter_felder = {"status": Filter("status", "auswahl"), "klasse": Filter("klasse", "ganzzahl"),
                     "methode": Filter("methode", "auswahl"), "kostenstelle": Filter("kostenstelle", "text"),
                     "investition": Filter("investition", "ganzzahl"),
                     "eingangsrechnung": Filter("eingangsrechnung", "ganzzahl"),
                     "angeschafft_von": Filter("anschaffungsdatum", "datum", "gte"),
                     "angeschafft_bis": Filter("anschaffungsdatum", "datum", "lte")}
    suche_felder = ("inventarnummer", "bezeichnung", "seriennummer", "standort")
    sortier_felder = ("inventarnummer", "anschaffungsdatum", "anschaffungskosten", "bezeichnung")

    def get_serializer_class(self):
        return {"create": AnlageAnlegenSerializer,
                "partial_update": AnlageBearbeitenSerializer}.get(self.action, AnlageSerializer)

    def _antwort(self, a, code=status.HTTP_200_OK):
        return Response(AnlageSerializer(Anlage.objects.select_related("klasse").get(pk=a.pk)).data, status=code)

    @extend_schema(responses={201: AnlageSerializer})
    def create(self, request, *args, **kwargs):
        s = AnlageAnlegenSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        return self._antwort(services.anlage_anlegen(request.user, **s.validated_data), status.HTTP_201_CREATED)

    @extend_schema(responses={200: AnlageSerializer})
    def partial_update(self, request, *args, **kwargs):
        a = self.get_object()
        s = AnlageBearbeitenSerializer(a, data=request.data, partial=True)
        s.is_valid(raise_exception=True)
        return self._antwort(services.anlage_bearbeiten(a, s.validated_data, request.user))

    def update(self, request, *args, **kwargs):
        if not kwargs.get("partial"):
            return Response({"fehler": "Bitte PATCH verwenden."}, status=status.HTTP_405_METHOD_NOT_ALLOWED)
        return super().update(request, *args, **kwargs)

    @extend_schema(responses={200: PlanZeileSerializer(many=True)})
    @action(detail=True, methods=["get"], url_path="afa-plan")
    def afa_plan(self, request, pk=None):
        """AfA-Plan je Kalenderjahr mit gebuchtem Anteil und Buchwert zum Jahresende."""
        return Response(PlanZeileSerializer(afa.plan_tabelle(self.get_object()), many=True).data)

    @extend_schema(request=AbgangSerializer, responses={200: AnlageSerializer})
    @action(detail=True, methods=["post"])
    def abgang(self, request, pk=None):
        """Abgang buchen: AfA bis zum Abgangsmonat und Restbuchwert als Anlagenabgang (Erlös nur informativ)."""
        s = AbgangSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        return self._antwort(services.abgang_buchen(self.get_object(), d["datum"], d["abgangsart"], d["erloes"],
                                                    request.user, bemerkung=d["bemerkung"]))

    @extend_schema(request=AnlagenGrundSerializer, responses={200: AnlageSerializer})
    @action(detail=True, methods=["post"], url_path="abgang-stornieren")
    def abgang_stornieren(self, request, pk=None):
        s = AnlagenGrundSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        return self._antwort(services.abgang_stornieren(self.get_object(), request.user, s.validated_data["grund"]))


# ---------------------------------------------------------------- AfA-Läufe

class AfaPositionSerializer(serializers.ModelSerializer):
    inventarnummer = serializers.CharField(source="anlage.inventarnummer", read_only=True)

    class Meta:
        model = AfaPosition
        fields = ["anlage", "inventarnummer", "von", "bis", "betrag", "buchwert_vorher", "buchwert_nachher"]
        read_only_fields = fields


class AfaLaufSerializer(serializers.ModelSerializer):
    buchung_nummer = serializers.CharField(source="buchung.nummer", read_only=True, default=None)

    class Meta:
        model = AfaLauf
        fields = ["id", "jahr", "monat", "status", "summe", "anzahl", "buchung", "buchung_nummer", "gebucht_am",
                  "storno_buchung", "storniert_am", "storno_grund"]
        read_only_fields = fields


class AfaLaufDetailSerializer(AfaLaufSerializer):
    positionen = AfaPositionSerializer(many=True, read_only=True)

    class Meta(AfaLaufSerializer.Meta):
        fields = AfaLaufSerializer.Meta.fields + ["positionen"]
        read_only_fields = fields


class MonatSerializer(serializers.Serializer):
    jahr = serializers.IntegerField(min_value=2000, max_value=2100)
    monat = serializers.IntegerField(min_value=1, max_value=12)


VorschauSerializer = inline_serializer("AfaVorschau", {
    "jahr": serializers.IntegerField(), "monat": serializers.IntegerField(),
    "summe": serializers.DecimalField(max_digits=14, decimal_places=2), "anzahl": serializers.IntegerField(),
    "zeilen": inline_serializer("AfaVorschauZeile", {
        "anlage": serializers.IntegerField(), "inventarnummer": serializers.CharField(),
        "von": serializers.DateField(), "monate": serializers.IntegerField(),
        "betrag": serializers.DecimalField(max_digits=14, decimal_places=2),
        "buchwert_nachher": serializers.DecimalField(max_digits=14, decimal_places=2)}, many=True)})


class AfaLaufViewSet(_FachfehlerMixin, viewsets.ReadOnlyModelViewSet):
    """Monatliche AfA-Läufe (Sammelbuchung in der Fibu). Korrektur nur per Storno des letzten Laufs."""
    permission_classes = [ModulRecht]
    modul_code = "anlagen"
    recht_aktionen = {"buchen": "freigeben", "stornieren": "loeschen"}
    queryset = AfaLauf.objects.select_related("buchung")
    filter_felder = {"jahr": Filter("jahr", "ganzzahl"), "monat": Filter("monat", "ganzzahl"),
                     "status": Filter("status", "auswahl")}
    sortier_felder = ("jahr", "monat", "gebucht_am", "summe")

    def get_queryset(self):
        qs = super().get_queryset()
        if self.action == "retrieve":
            qs = qs.prefetch_related("positionen__anlage")
        return qs

    def get_serializer_class(self):
        return AfaLaufDetailSerializer if self.action == "retrieve" else AfaLaufSerializer

    @extend_schema(parameters=[OpenApiParameter("jahr", OpenApiTypes.INT, required=True),
                               OpenApiParameter("monat", OpenApiTypes.INT, required=True)],
                   responses={200: VorschauSerializer})
    @action(detail=False, methods=["get"])
    def vorschau(self, request):
        """Fällige AfA bis einschließlich Monat (inkl. Nachholung), ohne zu buchen."""
        s = MonatSerializer(data=request.query_params)
        s.is_valid(raise_exception=True)
        j, m = s.validated_data["jahr"], s.validated_data["monat"]
        zeilen = services.vorschau(j, m)
        return Response({"jahr": j, "monat": m, "summe": str(sum((z.betrag for z in zeilen), NULL)),
                         "anzahl": len(zeilen),
                         "zeilen": [{"anlage": z.anlage.pk, "inventarnummer": z.anlage.inventarnummer, "von": z.von,
                                     "monate": z.monate, "betrag": str(z.betrag),
                                     "buchwert_nachher": str(z.buchwert_nachher)} for z in zeilen]})

    @extend_schema(request=MonatSerializer, responses={201: AfaLaufDetailSerializer})
    @action(detail=False, methods=["post"])
    def buchen(self, request):
        s = MonatSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        lauf = services.afa_buchen(s.validated_data["jahr"], s.validated_data["monat"], request.user)
        return Response(AfaLaufDetailSerializer(self.get_queryset().prefetch_related("positionen__anlage")
                                                .get(pk=lauf.pk)).data, status=status.HTTP_201_CREATED)

    @extend_schema(request=AnlagenGrundSerializer, responses={200: AfaLaufSerializer})
    @action(detail=True, methods=["post"])
    def stornieren(self, request, pk=None):
        s = AnlagenGrundSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        lauf = services.afa_stornieren(self.get_object(), request.user, s.validated_data["grund"])
        return Response(AfaLaufSerializer(lauf).data)


# ---------------------------------------------------------------- Investitionen

class InvestitionSerializer(serializers.ModelSerializer):
    ist = serializers.DecimalField(max_digits=14, decimal_places=2, read_only=True)

    class Meta:
        model = Investition
        fields = ["id", "nummer", "titel", "beschreibung", "jahr", "monat", "kostenstelle", "klasse", "planbetrag",
                  "prioritaet", "status", "verantwortlich", "bestellung", "ist", "genehmigt_von", "genehmigt_am",
                  "erstellt_am", "geaendert_am"]
        read_only_fields = ["id", "nummer", "status", "ist", "genehmigt_von", "genehmigt_am", "erstellt_am",
                            "geaendert_am"]


class InvestitionSchreibenSerializer(serializers.ModelSerializer):
    class Meta:
        model = Investition
        fields = list(services.INVESTITION_FELDER)


class InvestitionViewSet(_FachfehlerMixin, mixins.CreateModelMixin, mixins.UpdateModelMixin,
                         viewsets.ReadOnlyModelViewSet):
    """Investitionsplan mit Genehmigungsworkflow (Vier-Augen-Prinzip, ERP_ANLAGEN_VIER_AUGEN)."""
    permission_classes = [ModulRecht]
    modul_code = "anlagen"
    recht_aktionen = {code: recht for code, (_v, _z, recht, _g) in services.INV_AKTIONEN.items()}
    http_method_names = ["get", "post", "patch", "head", "options"]
    queryset = Investition.objects.all()
    filter_felder = {"jahr": Filter("jahr", "ganzzahl"), "status": Filter("status", "auswahl"),
                     "kostenstelle": Filter("kostenstelle", "text"), "prioritaet": Filter("prioritaet", "auswahl"),
                     "klasse": Filter("klasse", "ganzzahl")}
    suche_felder = ("nummer", "titel", "beschreibung")
    sortier_felder = ("jahr", "monat", "nummer", "planbetrag", "prioritaet", "status")

    def get_queryset(self):
        return services.investitionen_mit_ist(super().get_queryset())

    def get_serializer_class(self):
        return InvestitionSchreibenSerializer if self.action in ("create", "partial_update") \
            else InvestitionSerializer

    def _antwort(self, inv, code=status.HTTP_200_OK):
        return Response(InvestitionSerializer(self.get_queryset().get(pk=inv.pk)).data, status=code)

    @extend_schema(responses={201: InvestitionSerializer})
    def create(self, request, *args, **kwargs):
        s = InvestitionSchreibenSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        return self._antwort(services.investition_anlegen(request.user, **s.validated_data), status.HTTP_201_CREATED)

    @extend_schema(responses={200: InvestitionSerializer})
    def partial_update(self, request, *args, **kwargs):
        inv = self.get_object()
        s = InvestitionSchreibenSerializer(inv, data=request.data, partial=True)
        s.is_valid(raise_exception=True)
        return self._antwort(services.investition_bearbeiten(inv, s.validated_data, request.user))

    def update(self, request, *args, **kwargs):
        if not kwargs.get("partial"):
            return Response({"fehler": "Bitte PATCH verwenden."}, status=status.HTTP_405_METHOD_NOT_ALLOWED)
        return super().update(request, *args, **kwargs)

    def _status(self, request, aktion):
        grund = ""
        if services.INV_AKTIONEN[aktion][3]:
            s = AnlagenGrundSerializer(data=request.data)
            s.is_valid(raise_exception=True)
            grund = s.validated_data["grund"]
        return self._antwort(services.investition_status(self.get_object(), aktion, request.user, grund=grund))

    @extend_schema(request=None, responses={200: InvestitionSerializer})
    @action(detail=True, methods=["post"])
    def genehmigen(self, request, pk=None):
        """Genehmigen (nicht durch den Ersteller, wenn ERP_ANLAGEN_VIER_AUGEN=1)."""
        return self._status(request, "genehmigen")

    @extend_schema(request=AnlagenGrundSerializer, responses={200: InvestitionSerializer})
    @action(detail=True, methods=["post"])
    def zurueckstellen(self, request, pk=None):
        return self._status(request, "zurueckstellen")

    @extend_schema(request=None, responses={200: InvestitionSerializer})
    @action(detail=True, methods=["post"])
    def bestellt(self, request, pk=None):
        return self._status(request, "bestellt")

    @extend_schema(request=AnlagenGrundSerializer, responses={200: InvestitionSerializer})
    @action(detail=True, methods=["post"])
    def verwerfen(self, request, pk=None):
        return self._status(request, "verwerfen")

    @extend_schema(request=None, responses={200: InvestitionSerializer})
    @action(detail=True, methods=["post"])
    def wiederaufnehmen(self, request, pk=None):
        return self._status(request, "wiederaufnehmen")

    @extend_schema(request=None, responses={200: InvestitionSerializer})
    @action(detail=True, methods=["post"])
    def aktivieren(self, request, pk=None):
        """Abschließen – setzt mindestens eine verknüpfte Anlage voraus."""
        return self._status(request, "aktivieren")
