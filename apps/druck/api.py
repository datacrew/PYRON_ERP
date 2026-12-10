"""REST-API Druck (P5 Feature A1). Konventionen: Filter/Suche/Sortierung, Seitenaufteilung, ungültige Parameter → 400,
Fachfehler → 409 ``{"fehler": ...}``, nur PATCH (PUT → 405).

* ``druck/drucker`` – Drucker (Pflege = Recht „aendern“); Aktionen ``pruefen``, ``testseite``, ``importieren``
* ``druck/regeln`` – Druckregeln (Standarddrucker je Belegart, Überschreibung je Benutzer)
* ``druck/auftraege`` – Druckaufträge; Anlegen mit ``quelle``+``quelle_id`` (Beleg/Mahnung) oder Raw-Druck
  (``raw_inhalt``, z. B. ZPL); Aktionen ``wiederholen``, ``abbrechen``
* ``druck/protokoll`` – unveränderliches Druckprotokoll
"""
from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import mixins, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response

from apps.core.api_standard import Filter
from apps.core.permissions import ModulRecht

from . import services
from .models import Belegart, Drucker, Druckauftrag, DruckFehler, DruckProtokoll, Druckregel

M = "druck"


class _FachfehlerMixin:
    permission_classes = [ModulRecht]
    modul_code = M

    def handle_exception(self, exc):
        if isinstance(exc, services.KeinRecht):
            exc = PermissionDenied(str(exc))
        if isinstance(exc, DruckFehler):
            return Response({"fehler": str(exc)}, status=status.HTTP_409_CONFLICT)
        return super().handle_exception(exc)

    def update(self, request, *args, **kwargs):
        if not kwargs.get("partial"):
            return Response({"fehler": "Bitte PATCH verwenden."}, status=status.HTTP_405_METHOD_NOT_ALLOWED)
        return super().update(request, *args, **kwargs)


class DruckauftragSerializer(serializers.ModelSerializer):
    drucker_name = serializers.CharField(source="drucker.name", read_only=True)
    erstellt_von_name = serializers.CharField(source="erstellt_von.username", read_only=True, default=None)

    class Meta:
        model = Druckauftrag
        fields = ["id", "belegart", "titel", "quelle", "quelle_id", "drucker", "drucker_name", "kopien", "schacht",
                  "papierformat", "raw", "dateiname", "inhaltstyp", "pruefsumme", "status", "cups_auftrag",
                  "fehler", "versuche", "job", "erstellt_von", "erstellt_von_name", "erstellt_am", "gesendet_am",
                  "abgeschlossen_am"]
        read_only_fields = fields


# ---------------------------------------------------------------- Drucker

class DruckerSerializer(serializers.ModelSerializer):
    class Meta:
        model = Drucker
        fields = ["id", "name", "warteschlange", "standort", "beschreibung", "papierformat", "schacht", "duplex",
                  "raw", "aktiv", "status", "status_text", "status_am", "angelegt_am"]
        read_only_fields = ["id", "status", "status_text", "status_am", "angelegt_am"]


class DruckerViewSet(_FachfehlerMixin, viewsets.ModelViewSet):
    """Drucker (CUPS-Warteschlangen). Anlegen/Ändern erfordert das Recht „aendern“ (Druckerverwaltung)."""
    serializer_class = DruckerSerializer
    http_method_names = ["get", "post", "patch", "delete", "head", "options"]
    recht_aktionen = {"create": "aendern", "pruefen": "aendern", "testseite": "aendern", "importieren": "aendern"}
    filter_felder = {"aktiv": Filter("aktiv", "bool"), "raw": Filter("raw", "bool"),
                     "status": Filter("status", "auswahl"), "standort": Filter("standort", "text", "icontains")}
    suche_felder = ("name", "warteschlange", "standort", "beschreibung")
    sortier_felder = ("name", "warteschlange", "standort", "status")

    def get_queryset(self):
        return Drucker.objects.order_by("name")

    def perform_create(self, serializer):
        serializer.instance = services.drucker_speichern(Drucker(**serializer.validated_data), self.request.user,
                                                         neu=True)

    def perform_update(self, serializer):
        d = serializer.instance
        for feld, wert in serializer.validated_data.items():
            setattr(d, feld, wert)
        serializer.instance = services.drucker_speichern(d, self.request.user)

    def perform_destroy(self, d):
        if d.auftraege.exists():
            raise DruckFehler(f"„{d}“ hat Druckaufträge und kann nicht gelöscht werden – bitte deaktivieren.")
        name = d.name
        d.delete()
        services.protokollieren(DruckProtokoll.Aktion.DRUCKER, name, "gelöscht", self.request.user)

    @extend_schema(request=None, responses=DruckerSerializer)
    @action(detail=True, methods=["post"])
    def pruefen(self, request, pk=None):
        """Status beim CUPS-Server abfragen."""
        return Response(DruckerSerializer(services.drucker_pruefen(self.get_object())).data)

    @extend_schema(request=None, responses={201: DruckauftragSerializer})
    @action(detail=True, methods=["post"])
    def testseite(self, request, pk=None):
        """Testseite (bzw. ZPL-Testetikett bei Raw-Druckern) drucken."""
        a = services.testseite(self.get_object(), request.user)
        return Response(DruckauftragSerializer(a).data, status=status.HTTP_201_CREATED)

    @extend_schema(request=None, responses=inline_serializer("DruckImport", {"neu": serializers.IntegerField()}))
    @action(detail=False, methods=["post"])
    def importieren(self, request):
        """Fehlende Warteschlangen des CUPS-Servers als inaktive Drucker anlegen."""
        return Response({"neu": services.drucker_importieren(request.user)})


# ---------------------------------------------------------------- Druckregeln

class DruckregelSerializer(serializers.ModelSerializer):
    drucker_name = serializers.CharField(source="drucker.name", read_only=True)
    benutzer_name = serializers.CharField(source="benutzer.username", read_only=True, default=None)

    class Meta:
        model = Druckregel
        fields = ["id", "belegart", "benutzer", "benutzer_name", "drucker", "drucker_name", "kopien", "schacht"]
        read_only_fields = ["id"]

    def validate_kopien(self, wert):
        if not 1 <= wert <= 99:
            raise serializers.ValidationError("Kopienzahl muss zwischen 1 und 99 liegen.")
        return wert

    def validate(self, daten):
        belegart = daten.get("belegart", getattr(self.instance, "belegart", None))
        benutzer = daten.get("benutzer", getattr(self.instance, "benutzer", None))
        qs = Druckregel.objects.filter(belegart=belegart, benutzer=benutzer)
        if self.instance:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise serializers.ValidationError({"belegart": "Für diese Belegart und diesen Benutzer gibt es bereits "
                                                           "eine Regel."})
        return daten


class DruckregelViewSet(_FachfehlerMixin, viewsets.ModelViewSet):
    """Standarddrucker je Belegart; ``benutzer`` leer = Standard für alle, sonst Überschreibung."""
    serializer_class = DruckregelSerializer
    http_method_names = ["get", "post", "patch", "delete", "head", "options"]
    recht_aktionen = {"create": "aendern"}
    filter_felder = {"belegart": Filter("belegart", "auswahl"), "drucker": Filter("drucker", "ganzzahl"),
                     "benutzer": Filter("benutzer", "ganzzahl"),
                     "standard": Filter("benutzer", "bool", "isnull", beschreibung="ja = nur Standardregeln.")}
    sortier_felder = ("belegart", "kopien")

    def get_queryset(self):
        return Druckregel.objects.select_related("drucker", "benutzer").order_by("belegart", "benutzer__username")

    def _protokoll(self, regel, text):
        services.protokollieren(DruckProtokoll.Aktion.REGEL, str(regel), text, self.request.user,
                                drucker=regel.drucker)

    def perform_create(self, serializer):
        self._protokoll(serializer.save(), "angelegt")

    def perform_update(self, serializer):
        self._protokoll(serializer.save(), "geändert")

    def perform_destroy(self, regel):
        text = str(regel)
        regel.delete()
        services.protokollieren(DruckProtokoll.Aktion.REGEL, text, "gelöscht", self.request.user)


# ---------------------------------------------------------------- Druckaufträge

class DruckanfrageSerializer(serializers.Serializer):
    quelle = serializers.ChoiceField(choices=[*services.QUELLEN, "raw"],
                                     help_text="beleg (Lieferschein, Rechnung …), mahnung oder raw (ZPL/EPL).")
    quelle_id = serializers.IntegerField(required=False, min_value=1, help_text="ID von Beleg bzw. Mahnung.")
    drucker = serializers.PrimaryKeyRelatedField(queryset=Drucker.objects.all(), required=False, allow_null=True,
                                                 help_text="Leer = Standarddrucker laut Druckregel.")
    kopien = serializers.IntegerField(required=False, min_value=1, max_value=99)
    schacht = serializers.CharField(required=False, allow_blank=True, max_length=40)
    raw_inhalt = serializers.CharField(required=False, help_text="Nur bei quelle=raw: Druckdaten, z. B. ZPL.")
    titel = serializers.CharField(required=False, max_length=200)
    belegart = serializers.ChoiceField(choices=Belegart.choices, required=False, default=Belegart.ETIKETT)

    def validate(self, daten):
        if daten["quelle"] == "raw":
            if not daten.get("raw_inhalt"):
                raise serializers.ValidationError({"raw_inhalt": "Bei quelle=raw sind Druckdaten erforderlich."})
            if not daten.get("drucker"):
                raise serializers.ValidationError({"drucker": "Raw-Druck braucht einen Raw-Drucker."})
        elif not daten.get("quelle_id"):
            raise serializers.ValidationError({"quelle_id": "Pflichtfeld für Beleg- und Mahnungsdruck."})
        return daten


class DruckauftragViewSet(_FachfehlerMixin, mixins.ListModelMixin, mixins.RetrieveModelMixin,
                          viewsets.GenericViewSet):
    """Druckaufträge. Anlegen = drucken (Recht „anlegen“); eigene Aufträge wiederholen/abbrechen mit „anlegen“,
    fremde mit „aendern“."""
    serializer_class = DruckauftragSerializer
    recht_aktionen = {"wiederholen": "anlegen", "abbrechen": "anlegen"}
    filter_felder = {"status": Filter("status", "auswahl"), "belegart": Filter("belegart", "auswahl"),
                     "drucker": Filter("drucker", "ganzzahl"), "quelle": Filter("quelle", "text"),
                     "quelle_id": Filter("quelle_id", "ganzzahl"), "erstellt_von": Filter("erstellt_von", "ganzzahl"),
                     "datum_von": Filter("erstellt_am__date", "datum", "gte"),
                     "datum_bis": Filter("erstellt_am__date", "datum", "lte")}
    suche_felder = ("titel", "cups_auftrag")
    sortier_felder = ("erstellt_am", "status", "belegart")

    def get_queryset(self):
        return Druckauftrag.objects.select_related("drucker", "erstellt_von").order_by("-erstellt_am", "-pk")

    @extend_schema(request=DruckanfrageSerializer, responses={201: DruckauftragSerializer})
    def create(self, request):
        anfrage = DruckanfrageSerializer(data=request.data)
        anfrage.is_valid(raise_exception=True)
        d = anfrage.validated_data
        if d["quelle"] == "raw":
            a = services.raw_drucken(d["drucker"], d["raw_inhalt"], d.get("titel") or "Raw-Druck", request.user,
                                     kopien=d.get("kopien") or 1, belegart=d["belegart"])
        else:
            a = services.quelle_drucken(d["quelle"], d["quelle_id"], request.user, drucker=d.get("drucker"),
                                        kopien=d.get("kopien"), schacht=d.get("schacht") or None)
        return Response(DruckauftragSerializer(a).data, status=status.HTTP_201_CREATED)

    def _steuerbar(self):
        a = self.get_object()
        if not services.darf_steuern(self.request.user, a):
            raise PermissionDenied("Aufträge anderer Benutzer darf nur die Druckerverwaltung steuern.")
        return a

    @extend_schema(request=None, responses=DruckauftragSerializer)
    @action(detail=True, methods=["post"])
    def wiederholen(self, request, pk=None):
        """Fehlerhaften oder abgebrochenen Auftrag erneut senden."""
        return Response(DruckauftragSerializer(services.wiederholen(self._steuerbar(), request.user)).data)

    @extend_schema(request=None, responses=DruckauftragSerializer)
    @action(detail=True, methods=["post"])
    def abbrechen(self, request, pk=None):
        """Wartenden (Job-Queue) oder gesendeten (CUPS) Auftrag abbrechen."""
        return Response(DruckauftragSerializer(services.abbrechen(self._steuerbar(), request.user)).data)


# ---------------------------------------------------------------- Protokoll

class DruckProtokollSerializer(serializers.ModelSerializer):
    benutzer_name = serializers.CharField(source="benutzer.username", read_only=True, default=None)

    class Meta:
        model = DruckProtokoll
        fields = ["id", "zeitpunkt", "aktion", "objekt", "text", "auftrag", "drucker", "benutzer", "benutzer_name"]
        read_only_fields = fields


class ProtokollViewSet(_FachfehlerMixin, viewsets.ReadOnlyModelViewSet):
    """Druckprotokoll (wer, was, wann) – nur lesen, unveränderlich."""
    serializer_class = DruckProtokollSerializer
    filter_felder = {"aktion": Filter("aktion", "auswahl"), "auftrag": Filter("auftrag", "ganzzahl"),
                     "drucker": Filter("drucker", "ganzzahl"), "benutzer": Filter("benutzer", "ganzzahl"),
                     "datum_von": Filter("zeitpunkt__date", "datum", "gte"),
                     "datum_bis": Filter("zeitpunkt__date", "datum", "lte")}
    suche_felder = ("objekt", "text")
    sortier_felder = ("zeitpunkt", "aktion")

    def get_queryset(self):
        return DruckProtokoll.objects.select_related("benutzer").order_by("-zeitpunkt", "-pk")
