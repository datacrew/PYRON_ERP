"""REST-API Workflows / Freigabeketten (P3 Feature 10). Konventionen aus Feature 19: Filter/Suche/Sortierung,
Seitenaufteilung, ungültige Parameter → 400, Fachfehler → 409 ``{"fehler": ...}``, nur PATCH (PUT → 405).

* ``workflows/definitionen`` – Freigabeketten inkl. Stufen (Modulrecht „workflows“)
* ``workflows/vorgaenge`` – Freigabevorgänge lesen (Modulrecht „workflows“ lesen); ``anfordern`` mit dem Recht des
  Fachmoduls, ``abbrechen``/``ausfuehren`` für Antragsteller oder Recht „freigeben“
* ``workflows/aufgaben`` – eigene offene Freigabestufen (jeder angemeldete Benutzer); ``genehmigen``/``ablehnen``
* ``workflows/vertretungen`` – eigene Vertretungen (mit Recht „aendern“ alle)
"""
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.db.models import Q
from drf_spectacular.utils import extend_schema
from rest_framework import mixins, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from apps.core.api_standard import Filter
from apps.core.permissions import ModulRecht, hat_recht

from . import services
from .models import (Definitionsschritt, Genehmigerart, Instanzschritt, Vertretung, WorkflowFehler,
                     Workflowdefinition, Workflowinstanz, Workflowprotokoll)
from .prozesse import auswahl, holen

M = "workflows"


class _FachfehlerMixin:
    permission_classes = [ModulRecht]
    modul_code = M

    def handle_exception(self, exc):
        if isinstance(exc, WorkflowFehler):
            return Response({"fehler": str(exc)}, status=status.HTTP_409_CONFLICT)
        if isinstance(exc, DjangoValidationError):
            exc = ValidationError(exc.message_dict if hasattr(exc, "message_dict") else {"fehler": exc.messages})
        return super().handle_exception(exc)

    def update(self, request, *args, **kwargs):
        if not kwargs.get("partial"):
            return Response({"fehler": "Bitte PATCH verwenden."}, status=status.HTTP_405_METHOD_NOT_ALLOWED)
        return super().update(request, *args, **kwargs)


class KommentarSerializer(serializers.Serializer):
    kommentar = serializers.CharField(required=False, allow_blank=True, default="", max_length=2000)


class AbbruchgrundSerializer(serializers.Serializer):
    grund = serializers.CharField(required=False, allow_blank=True, default="", max_length=500)


# ---------------------------------------------------------------- Definitionen

class DefinitionsschrittSerializer(serializers.ModelSerializer):
    class Meta:
        model = Definitionsschritt
        fields = ["id", "reihenfolge", "name", "art", "benutzer", "gruppe", "betrag_ab", "frist_stunden",
                  "eskalation_benutzer", "eskalation_gruppe"]
        read_only_fields = ["id"]

    def validate(self, daten):
        if daten.get("art") == Genehmigerart.BENUTZER and not daten.get("benutzer"):
            raise ValidationError({"benutzer": "Bitte einen Benutzer wählen."})
        if daten.get("art", Genehmigerart.GRUPPE) == Genehmigerart.GRUPPE and not daten.get("gruppe"):
            raise ValidationError({"gruppe": "Bitte ein Profil bzw. eine Gruppe wählen."})
        return daten


class WorkflowdefinitionSerializer(serializers.ModelSerializer):
    schritte = DefinitionsschrittSerializer(many=True)
    prozess = serializers.ChoiceField(choices=[])
    prozess_name = serializers.CharField(source="prozess_text", read_only=True)

    class Meta:
        model = Workflowdefinition
        fields = ["id", "name", "prozess", "prozess_name", "beschreibung", "aktiv", "betrag_ab", "kostenstelle",
                  "selbstfreigabe_verboten", "automatisch_ausfuehren", "schritte", "erstellt_am", "geaendert_am"]
        read_only_fields = ["id", "erstellt_am", "geaendert_am"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["prozess"].choices = auswahl()

    def validate_schritte(self, schritte):
        if not schritte:
            raise ValidationError("Bitte mindestens eine Freigabestufe angeben.")
        return schritte

    def _schritte_speichern(self, definition, schritte):
        definition.schritte.all().delete()
        Definitionsschritt.objects.bulk_create(Definitionsschritt(definition=definition, **s) for s in schritte)

    @transaction.atomic
    def create(self, daten):
        schritte = daten.pop("schritte")
        definition = Workflowdefinition.objects.create(erstellt_von=self.context["request"].user, **daten)
        self._schritte_speichern(definition, schritte)
        return definition

    @transaction.atomic
    def update(self, definition, daten):
        schritte = daten.pop("schritte", None)
        for feld, wert in daten.items():
            setattr(definition, feld, wert)
        definition.save()
        if schritte is not None:
            self._schritte_speichern(definition, schritte)
        return definition


class WorkflowdefinitionViewSet(_FachfehlerMixin, viewsets.ModelViewSet):
    """Freigabeketten. Stufen werden beim Ändern vollständig ersetzt (wirkt nur auf neue Vorgänge)."""
    serializer_class = WorkflowdefinitionSerializer
    http_method_names = ["get", "post", "patch", "delete", "head", "options"]
    filter_felder = {"prozess": Filter("prozess", "text"), "aktiv": Filter("aktiv", "bool")}
    suche_felder = ("name", "beschreibung")
    sortier_felder = ("name", "prozess", "betrag_ab")

    def get_queryset(self):
        return Workflowdefinition.objects.prefetch_related("schritte").order_by("prozess", "name", "pk")

    def perform_destroy(self, definition):
        if definition.instanzen.exists():
            raise WorkflowFehler("Die Freigabekette wurde bereits verwendet – bitte deaktivieren statt löschen.")
        definition.delete()


# ---------------------------------------------------------------- Vorgänge

class InstanzschrittSerializer(serializers.ModelSerializer):
    genehmiger = serializers.SerializerMethodField()
    erledigt_von_name = serializers.CharField(source="erledigt_von.username", read_only=True, default=None)
    ueberfaellig = serializers.BooleanField(read_only=True)

    class Meta:
        model = Instanzschritt
        fields = ["id", "reihenfolge", "name", "art", "benutzer", "gruppe", "modul", "genehmiger", "betrag_ab",
                  "status", "aktiviert_am", "faellig_am", "ueberfaellig", "eskaliert_am", "eskalation_benutzer",
                  "eskalation_gruppe", "erledigt_von", "erledigt_von_name", "vertretung_fuer", "erledigt_am",
                  "kommentar"]
        read_only_fields = fields

    def get_genehmiger(self, s) -> str:
        return s.genehmiger_text()


class WorkflowinstanzSerializer(serializers.ModelSerializer):
    prozess_name = serializers.CharField(source="prozess_text", read_only=True)
    definition_name = serializers.CharField(source="definition.name", read_only=True)
    objekt_url = serializers.CharField(read_only=True)
    schritte = InstanzschrittSerializer(many=True, read_only=True)

    class Meta:
        model = Workflowinstanz
        fields = ["id", "nummer", "prozess", "prozess_name", "definition", "definition_name", "objekt_id",
                  "objekt_text", "objekt_url", "betrag", "kostenstelle", "status", "kommentar", "gestartet_von",
                  "gestartet_am", "abgeschlossen_am", "ausgefuehrt_am", "ausfuehrung_fehler", "schritte"]
        read_only_fields = fields


class WorkflowprotokollSerializer(serializers.ModelSerializer):
    benutzer_name = serializers.CharField(source="benutzer.username", read_only=True, default=None)

    class Meta:
        model = Workflowprotokoll
        fields = ["id", "zeitpunkt", "aktion", "schritt", "benutzer", "benutzer_name", "text", "daten"]
        read_only_fields = fields


class AnfordernSerializer(serializers.Serializer):
    prozess = serializers.ChoiceField(choices=[])
    objekt_id = serializers.IntegerField(min_value=1)
    kommentar = serializers.CharField(required=False, allow_blank=True, default="", max_length=2000)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["prozess"].choices = auswahl()


class WorkflowinstanzViewSet(_FachfehlerMixin, viewsets.ReadOnlyModelViewSet):
    """Freigabevorgänge mit Stufen; Protokoll unter ``/protokoll/``."""
    OFFENE_AKTIONEN = ("anfordern", "abbrechen", "ausfuehren")
    filter_felder = {"status": Filter("status", "auswahl"), "prozess": Filter("prozess", "text"),
                     "objekt_id": Filter("objekt_id", "ganzzahl"), "gestartet_von": Filter("gestartet_von", "ganzzahl"),
                     "gestartet_von_datum": Filter("gestartet_am", "datum", "date__gte"),
                     "gestartet_bis_datum": Filter("gestartet_am", "datum", "date__lte")}
    suche_felder = ("nummer", "objekt_text")
    sortier_felder = ("nummer", "gestartet_am", "betrag", "status")
    serializer_class = WorkflowinstanzSerializer

    def get_permissions(self):
        if self.action in self.OFFENE_AKTIONEN:
            return [IsAuthenticated()]
        return super().get_permissions()

    def get_queryset(self):
        return (Workflowinstanz.objects.select_related("definition").prefetch_related("schritte__erledigt_von",
                                                                                        "schritte__benutzer",
                                                                                        "schritte__gruppe")
                .order_by("-gestartet_am", "-pk"))

    def _antwort(self, instanz, code=status.HTTP_200_OK):
        return Response(WorkflowinstanzSerializer(self.get_queryset().get(pk=instanz.pk)).data, status=code)

    @extend_schema(request=AnfordernSerializer, responses={201: WorkflowinstanzSerializer})
    @action(detail=False, methods=["post"])
    def anfordern(self, request):
        """Freigabe für ein Fachobjekt anfordern (Recht des Fachmoduls, z. B. Einkauf „aendern“)."""
        ser = AnfordernSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        prozess = holen(ser.validated_data["prozess"])
        if not hat_recht(request.user, prozess.modul, prozess.recht_start):
            raise PermissionDenied(f"Kein Recht „{prozess.recht_start}“ im Modul „{prozess.modul}“.")
        obj = prozess.objekt(ser.validated_data["objekt_id"])
        if obj is None:
            raise ValidationError({"objekt_id": "Vorgang nicht gefunden."})
        instanz = services.starten(obj, prozess.code, request.user, ser.validated_data["kommentar"])
        return self._antwort(instanz, status.HTTP_201_CREATED)

    def _eigene_instanz(self, request, pk):
        instanz = Workflowinstanz.objects.filter(pk=pk).first()
        if instanz is None:
            from django.http import Http404

            raise Http404
        return instanz

    @extend_schema(request=AbbruchgrundSerializer, responses=WorkflowinstanzSerializer)
    @action(detail=True, methods=["post"])
    def abbrechen(self, request, pk=None):
        ser = AbbruchgrundSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        instanz = self._eigene_instanz(request, pk)
        if not (instanz.gestartet_von_id == request.user.pk or hat_recht(request.user, M, "freigeben")):
            raise PermissionDenied("Nur der Antragsteller oder ein Workflow-Verantwortlicher kann abbrechen.")
        return self._antwort(services.abbrechen(instanz, request.user, ser.validated_data["grund"]))

    @extend_schema(request=None, responses=WorkflowinstanzSerializer)
    @action(detail=True, methods=["post"])
    def ausfuehren(self, request, pk=None):
        """Aktion nach der Genehmigung (erneut) ausführen, z. B. nach behobenem Fehler."""
        instanz = self._eigene_instanz(request, pk)
        if not (instanz.gestartet_von_id == request.user.pk or hat_recht(request.user, M, "freigeben")):
            raise PermissionDenied("Nur der Antragsteller oder ein Workflow-Verantwortlicher kann ausführen.")
        prozess = holen(instanz.prozess)
        if prozess and not hat_recht(request.user, prozess.modul, prozess.recht_start):
            raise PermissionDenied(f"Kein Recht „{prozess.recht_start}“ im Modul „{prozess.modul}“.")
        services.ausfuehren(instanz, request.user)
        return self._antwort(instanz)

    @extend_schema(responses=WorkflowprotokollSerializer(many=True))
    @action(detail=True, methods=["get"])
    def protokoll(self, request, pk=None):
        instanz = self.get_object()
        qs = instanz.protokoll.select_related("benutzer").order_by("zeitpunkt", "pk")
        seite = self.paginate_queryset(qs)
        return self.get_paginated_response(WorkflowprotokollSerializer(seite, many=True).data)


# ---------------------------------------------------------------- Aufgaben

class AufgabeSerializer(InstanzschrittSerializer):
    vorgang = serializers.IntegerField(source="instanz_id", read_only=True)
    nummer = serializers.CharField(source="instanz.nummer", read_only=True)
    prozess = serializers.CharField(source="instanz.prozess", read_only=True)
    objekt_text = serializers.CharField(source="instanz.objekt_text", read_only=True)
    betrag = serializers.DecimalField(source="instanz.betrag", max_digits=14, decimal_places=2, read_only=True)
    antragsteller = serializers.IntegerField(source="instanz.gestartet_von_id", read_only=True, allow_null=True)

    class Meta(InstanzschrittSerializer.Meta):
        fields = ["vorgang", "nummer", "prozess", "objekt_text", "betrag", "antragsteller",
                  *InstanzschrittSerializer.Meta.fields]
        read_only_fields = fields


class AufgabeViewSet(_FachfehlerMixin, viewsets.ReadOnlyModelViewSet):
    """Offene Freigabestufen des angemeldeten Benutzers (direkt, als Vertreter oder Eskalationsziel)."""
    permission_classes = [IsAuthenticated]
    serializer_class = AufgabeSerializer
    filter_felder = {"prozess": Filter("instanz__prozess", "text")}
    suche_felder = ("instanz__nummer", "instanz__objekt_text")
    sortier_felder = ("faellig_am", "instanz__gestartet_am")

    def get_queryset(self):
        return services.meine_aufgaben(self.request.user).select_related("erledigt_von")

    def _entscheiden(self, request, pk, genehmigen):
        ser = KommentarSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        schritt = self.get_object()
        schritt = services.entscheiden(schritt, request.user, genehmigen, ser.validated_data["kommentar"])
        instanz = Workflowinstanz.objects.select_related("definition").prefetch_related("schritte").get(
            pk=schritt.instanz_id)
        return Response(WorkflowinstanzSerializer(instanz).data)

    @extend_schema(request=KommentarSerializer, responses=WorkflowinstanzSerializer)
    @action(detail=True, methods=["post"])
    def genehmigen(self, request, pk=None):
        return self._entscheiden(request, pk, True)

    @extend_schema(request=KommentarSerializer, responses=WorkflowinstanzSerializer)
    @action(detail=True, methods=["post"])
    def ablehnen(self, request, pk=None):
        """Ablehnen (Kommentar ist Pflicht) – beendet den Vorgang."""
        return self._entscheiden(request, pk, False)


# ---------------------------------------------------------------- Vertretungen

class VertretungSerializer(serializers.ModelSerializer):
    class Meta:
        model = Vertretung
        fields = ["id", "benutzer", "vertreter", "von", "bis", "grund", "aktiv", "erstellt_von", "erstellt_am"]
        read_only_fields = ["id", "aktiv", "erstellt_von", "erstellt_am"]
        extra_kwargs = {"benutzer": {"required": False}}

    def validate(self, daten):
        request = self.context["request"]
        benutzer = daten.get("benutzer") or request.user
        if benutzer.pk != request.user.pk and not hat_recht(request.user, M, "aendern"):
            raise PermissionDenied("Vertretungen für andere Benutzer erfordern das Recht „aendern“ (Workflows).")
        if benutzer.pk == daten["vertreter"].pk:
            raise ValidationError({"vertreter": "Man kann sich nicht selbst vertreten."})
        if daten["bis"] < daten["von"]:
            raise ValidationError({"bis": "Das Ende liegt vor dem Beginn."})
        daten["benutzer"] = benutzer
        return daten


class VertretungViewSet(_FachfehlerMixin, mixins.CreateModelMixin, viewsets.ReadOnlyModelViewSet):
    """Vertretungen (Abwesenheit). Beenden statt löschen (Nachvollziehbarkeit)."""
    permission_classes = [IsAuthenticated]
    serializer_class = VertretungSerializer
    filter_felder = {"benutzer": Filter("benutzer", "ganzzahl"), "vertreter": Filter("vertreter", "ganzzahl"),
                     "aktiv": Filter("aktiv", "bool")}
    sortier_felder = ("von", "bis")

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return Vertretung.objects.none()
        qs = Vertretung.objects.order_by("-von", "-pk")
        if not hat_recht(self.request.user, M, "aendern"):
            qs = qs.filter(Q(benutzer=self.request.user) | Q(vertreter=self.request.user))
        return qs

    def perform_create(self, serializer):
        serializer.save(erstellt_von=self.request.user)

    @extend_schema(request=None, responses=VertretungSerializer)
    @action(detail=True, methods=["post"])
    def beenden(self, request, pk=None):
        v = self.get_object()
        if v.benutzer_id != request.user.pk and not hat_recht(request.user, M, "aendern"):
            raise PermissionDenied("Nur die eigene Vertretung kann beendet werden.")
        Vertretung.objects.filter(pk=v.pk).update(aktiv=False)
        v.refresh_from_db()
        return Response(VertretungSerializer(v, context=self.get_serializer_context()).data)
