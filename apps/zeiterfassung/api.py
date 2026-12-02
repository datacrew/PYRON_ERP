"""REST-API Zeiterfassungs-Compliance (P4 Feature 11). Konventionen aus Feature 19: Filter/Suche/Sortierung,
Seitenaufteilung, ungültige Parameter → 400, Fachfehler → 409 ``{"fehler": ...}``, nur PATCH (PUT → 405).

* ``zeiterfassung/vereinbarungen`` – Betriebsvereinbarungen (Modulrecht „zeiterfassung“); ``in-kraft``/``beenden``
  mit Recht „freigeben“; PATCH/DELETE nur für Entwürfe
* ``zeiterfassung/auswertung`` – anonymisierte Gruppenwerte ab Mindestgruppe (Recht „zeiterfassung“ lesen)
* ``zeiterfassung/pruefungslaeufe`` – ArbZG-Prüfläufe lesen, POST startet einen Lauf (Recht „anlegen“)
* ``zeiterfassung/befunde`` und ``zeiterfassung/korrekturen`` – personenbezogen: Recht „zeitdaten“ lesen und
  Pflichtparameter ``zweck``; jeder Abruf wird im Zugriffsprotokoll festgehalten. ``bewerten`` zusätzlich mit
  Recht „zeiterfassung“ ändern
* ``zeiterfassung/zugriffe`` – Zugriffsprotokoll (Recht „zeiterfassung“ lesen)
* ``zeiterfassung/meine-zeiten`` – eigene Arbeitstage und Korrekturen (jeder angemeldete Benutzer)
"""
from datetime import date, timedelta

from django.core.exceptions import ValidationError as DjangoValidationError
from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema, inline_serializer
from rest_framework import mixins, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.api_standard import Filter
from apps.core.permissions import ModulRecht, hat_recht

from . import services
from .models import Betriebsvereinbarung, Pruefungslauf, Verstoss, ZeitFehler, Zeitkorrektur, Zugriff

M, PD = "zeiterfassung", "zeitdaten"

ZEITRAUM_PARAMETER = [
    OpenApiParameter("von", OpenApiTypes.DATE, description="Beginn (JJJJ-MM-TT); Standard: Monatsanfang vor 2 Monaten"),
    OpenApiParameter("bis", OpenApiTypes.DATE, description="Ende (JJJJ-MM-TT); Standard: heute"),
]
ZWECK_PARAMETER = OpenApiParameter(
    "zweck", OpenApiTypes.STR, required=True, enum=Zugriff.Zweck.values,
    description="Pflicht: Zweck des Zugriffs (Zweckbindung, wird protokolliert). LEISTUNG nur mit Betriebsvereinbarung.")


def _zeitraum(params, standard=None):
    von, bis = standard or services.standardzeitraum()
    fehler = {}
    for name in ("von", "bis"):
        roh = (params.get(name) or "").strip()
        if roh:
            try:
                wert = date.fromisoformat(roh)
            except ValueError:
                fehler[name] = [f"Ungültiges Datum „{roh}“ – erwartet JJJJ-MM-TT."]
                continue
            von, bis = (wert, bis) if name == "von" else (von, wert)
    if not fehler and von > bis:
        fehler["bis"] = ["Das Ende liegt vor dem Beginn."]
    if not fehler and (bis - von).days > 400:
        fehler["bis"] = ["Bitte höchstens 400 Tage auf einmal abfragen."]
    if fehler:
        raise ValidationError(fehler)
    return von, bis


class _FachfehlerMixin:
    permission_classes = [ModulRecht]
    modul_code = M

    def handle_exception(self, exc):
        if isinstance(exc, ZeitFehler):
            return Response({"fehler": str(exc)}, status=status.HTTP_409_CONFLICT)
        if isinstance(exc, DjangoValidationError):
            exc = ValidationError(exc.message_dict if hasattr(exc, "message_dict") else {"fehler": exc.messages})
        return super().handle_exception(exc)

    def update(self, request, *args, **kwargs):
        if not kwargs.get("partial"):
            return Response({"fehler": "Bitte PATCH verwenden."}, status=status.HTTP_405_METHOD_NOT_ALLOWED)
        return super().update(request, *args, **kwargs)


# ---------------------------------------------------------------- Betriebsvereinbarungen

class BetriebsvereinbarungSerializer(serializers.ModelSerializer):
    gilt_heute = serializers.SerializerMethodField()

    class Meta:
        model = Betriebsvereinbarung
        fields = ["id", "bezeichnung", "aktenzeichen", "gueltig_ab", "gueltig_bis", "status", "gilt_heute",
                  "leistungsprofile", "terminal_warnungen", "pausen_pauschal", "mindestgruppe", "frist_anwesenheit",
                  "frist_verstoesse", "frist_zugriffe", "frist_korrekturen", "bemerkung", "erstellt_von",
                  "erstellt_am", "in_kraft_von", "in_kraft_am", "beendet_am"]
        read_only_fields = ["id", "status", "gilt_heute", "erstellt_von", "erstellt_am", "in_kraft_von",
                            "in_kraft_am", "beendet_am"]

    def get_gilt_heute(self, bv) -> bool:
        return bv.gilt_am()

    def validate(self, daten):
        probe = Betriebsvereinbarung(**{**({f.name: getattr(self.instance, f.name) for f in
                                             Betriebsvereinbarung._meta.concrete_fields} if self.instance else {}),
                                        **daten})
        try:
            probe.clean()
        except DjangoValidationError as exc:
            raise ValidationError(exc.message_dict) from exc
        return daten


class BetriebsvereinbarungViewSet(_FachfehlerMixin, viewsets.ModelViewSet):
    """Betriebsvereinbarungen. Anlage als Entwurf; in Kraft gesetzte Fassungen sind unveränderlich (409)."""
    serializer_class = BetriebsvereinbarungSerializer
    http_method_names = ["get", "post", "patch", "delete", "head", "options"]
    recht_aktionen = {"in_kraft": "freigeben", "beenden": "freigeben"}
    filter_felder = {"status": Filter("status", "auswahl")}
    suche_felder = ("bezeichnung", "aktenzeichen")
    sortier_felder = ("gueltig_ab", "bezeichnung", "status")

    def get_queryset(self):
        return Betriebsvereinbarung.objects.order_by("-gueltig_ab", "-pk")

    def perform_create(self, serializer):
        serializer.save(erstellt_von=self.request.user)

    def perform_update(self, serializer):
        if serializer.instance.status != Betriebsvereinbarung.Status.ENTWURF:
            raise ZeitFehler("Eine in Kraft gesetzte oder beendete Betriebsvereinbarung ist unveränderlich – "
                             "bitte eine neue Fassung anlegen.")
        serializer.save()

    @extend_schema(request=None, responses=BetriebsvereinbarungSerializer)
    @action(detail=True, methods=["post"], url_path="in-kraft")
    def in_kraft(self, request, pk=None):
        """Entwurf in Kraft setzen; eine bisher gültige Vereinbarung endet dabei (Recht „freigeben“)."""
        bv = services.bv_in_kraft_setzen(self.get_object(), request.user)
        return Response(BetriebsvereinbarungSerializer(bv).data)

    @extend_schema(request=None, responses=BetriebsvereinbarungSerializer)
    @action(detail=True, methods=["post"])
    def beenden(self, request, pk=None):
        bv = services.bv_beenden(self.get_object(), request.user)
        return Response(BetriebsvereinbarungSerializer(bv).data)


# ---------------------------------------------------------------- Anonymisierte Auswertung

def _json_auswertung(daten):
    return {**daten, "von": daten["von"].isoformat(), "bis": daten["bis"].isoformat()}


class AuswertungView(APIView):
    """Befunde je Gruppe (Lohngruppe) und Regel – ohne Personenbezug, Gruppen unter der Mindestgruppengröße
    zusammengefasst bzw. unterdrückt (Export für den Betriebsrat)."""
    permission_classes = [ModulRecht]
    modul_code = M

    @extend_schema(parameters=ZEITRAUM_PARAMETER, responses=inline_serializer("ZeitAuswertung", {
        "von": serializers.DateField(), "bis": serializers.DateField(), "mindestgruppe": serializers.IntegerField(),
        "personen": serializers.IntegerField(), "auswertbar": serializers.BooleanField(),
        "regeln": serializers.ListField(child=serializers.DictField()),
        "gruppen": serializers.ListField(child=serializers.DictField()), "gesamt": serializers.DictField(),
        "monate": serializers.ListField(child=serializers.DictField()), "unterdrueckt": serializers.IntegerField()}))
    def get(self, request):
        von, bis = _zeitraum(request.query_params)
        return Response(_json_auswertung(services.aggregiert(von, bis)))


# ---------------------------------------------------------------- Prüfläufe

class PruefungslaufSerializer(serializers.ModelSerializer):
    gestartet_von_name = serializers.CharField(source="gestartet_von.username", read_only=True, default=None)

    class Meta:
        model = Pruefungslauf
        fields = ["id", "von", "bis", "gestartet_am", "gestartet_von", "gestartet_von_name", "beendet_am", "tage",
                  "neu", "entfallen"]
        read_only_fields = fields


class PruefungStartSerializer(serializers.Serializer):
    von = serializers.DateField(required=False, allow_null=True, default=None)
    bis = serializers.DateField(required=False, allow_null=True, default=None)


class PruefungslaufViewSet(_FachfehlerMixin, mixins.CreateModelMixin, viewsets.ReadOnlyModelViewSet):
    """ArbZG-Prüfläufe. POST prüft den Zeitraum (Standard: letzte 14 Tage) synchron und gleicht die Befunde ab."""
    serializer_class = PruefungslaufSerializer
    filter_felder = {"datum_von": Filter("gestartet_am", "datum", "date__gte"),
                     "datum_bis": Filter("gestartet_am", "datum", "date__lte")}
    sortier_felder = ("gestartet_am",)

    def get_queryset(self):
        return Pruefungslauf.objects.select_related("gestartet_von").order_by("-gestartet_am", "-pk")

    @extend_schema(request=PruefungStartSerializer, responses={201: PruefungslaufSerializer})
    def create(self, request, *args, **kwargs):
        ser = PruefungStartSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        lauf = services.pruefung_ausfuehren(ser.validated_data["von"], ser.validated_data["bis"], request.user)
        return Response(PruefungslaufSerializer(self.get_queryset().get(pk=lauf.pk)).data,
                        status=status.HTTP_201_CREATED)


# ---------------------------------------------------------------- Personenbezogen (Zweckbindung)

class _ZweckMixin(_FachfehlerMixin):
    """Recht „zeitdaten“ + Pflichtparameter ``zweck``; jeder Abruf (Liste/Detail) wird protokolliert."""
    modul_code = PD
    bereich = Zugriff.Bereich.API

    def _zweck(self, request):
        zweck = (request.query_params.get("zweck") or "").strip()
        if not zweck:
            raise ValidationError({"zweck": ["Pflichtangabe: Zweck des Zugriffs (" + ", ".join(Zugriff.Zweck.values)
                                             + ")."]})
        if zweck not in Zugriff.Zweck.values:
            raise ValidationError({"zweck": [f"Ungültiger Zweck „{zweck}“ – zulässig: "
                                             + ", ".join(Zugriff.Zweck.values) + "."]})
        if zweck == Zugriff.Zweck.LEISTUNG and not services.leistungsprofile_erlaubt():
            raise ValidationError({"zweck": ["Leistungsbeurteilungen sind ohne Betriebsvereinbarung mit dieser "
                                             "Funktion unzulässig."]})
        return zweck

    def _protokollieren(self, request, mitarbeiter=None, **zusatz):
        zweck = self._zweck(request)
        parameter = {k: v for k, v in request.query_params.items() if k != "zweck"}
        services.zugriff_protokollieren(request.user, self.bereich, zweck, mitarbeiter=mitarbeiter,
                                        parameter={"pfad": request.path, **parameter, **zusatz})

    def list(self, request, *args, **kwargs):
        self._zweck(request)
        antwort = super().list(request, *args, **kwargs)
        ma = request.query_params.get("mitarbeiter", "")
        self._protokollieren(request, mitarbeiter=self._ma(ma))
        return antwort

    def retrieve(self, request, *args, **kwargs):
        self._zweck(request)
        obj = self.get_object()
        self._protokollieren(request, mitarbeiter=obj.mitarbeiter)
        return Response(self.get_serializer(obj).data)

    @staticmethod
    def _ma(roh):
        from apps.stammdaten.models import Mitarbeiter

        return Mitarbeiter.objects.filter(pk=int(roh)).first() if roh.isdigit() else None


class VerstossSerializer(serializers.ModelSerializer):
    personalnummer = serializers.CharField(source="mitarbeiter.personalnummer", read_only=True)
    mitarbeiter_name = serializers.SerializerMethodField()
    paragraf = serializers.CharField(read_only=True)
    schwere = serializers.CharField(read_only=True, help_text="WARNUNG oder VERSTOSS")
    bearbeitet_von_name = serializers.CharField(source="bearbeitet_von.username", read_only=True, default=None)

    class Meta:
        model = Verstoss
        fields = ["id", "mitarbeiter", "personalnummer", "mitarbeiter_name", "datum", "regel", "paragraf", "schwere",
                  "wert", "grenzwert", "text", "status", "stellungnahme", "bearbeitet_von", "bearbeitet_von_name",
                  "bearbeitet_am", "erkannt_am", "lauf"]
        read_only_fields = fields

    def get_mitarbeiter_name(self, v) -> str:
        return f"{v.mitarbeiter.vorname} {v.mitarbeiter.nachname}"


class BewertungSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=Verstoss.Status.choices)
    stellungnahme = serializers.CharField(required=False, allow_blank=True, default="", max_length=500)


class VerstossViewSet(_ZweckMixin, viewsets.ReadOnlyModelViewSet):
    """ArbZG-Befunde je Mitarbeiter (personenbezogen). Pflichtparameter ``zweck``."""
    serializer_class = VerstossSerializer
    recht_aktionen = {"bewerten": "lesen"}
    filter_felder = {"mitarbeiter": Filter("mitarbeiter", "ganzzahl"), "regel": Filter("regel", "auswahl"),
                     "schwere": Filter("schwere", "auswahl"), "status": Filter("status", "auswahl"),
                     "datum_von": Filter("datum", "datum", "gte"), "datum_bis": Filter("datum", "datum", "lte")}
    suche_felder = ("mitarbeiter__personalnummer", "mitarbeiter__nachname", "text")
    sortier_felder = ("datum", "regel", "status")

    def get_queryset(self):
        return Verstoss.objects.select_related("mitarbeiter", "bearbeitet_von").order_by("-datum", "mitarbeiter_id",
                                                                                         "regel")

    @extend_schema(parameters=[ZWECK_PARAMETER])
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    @extend_schema(parameters=[ZWECK_PARAMETER])
    def retrieve(self, request, *args, **kwargs):
        return super().retrieve(request, *args, **kwargs)

    @extend_schema(request=BewertungSerializer, responses=VerstossSerializer)
    @action(detail=True, methods=["post"])
    def bewerten(self, request, pk=None):
        """Stellungnahme zum Befund (BEGRUENDET/ERLEDIGT mit Pflichttext; OFFEN setzt zurück) – zusätzlich Recht
        „zeiterfassung“ ändern."""
        if not hat_recht(request.user, M, "aendern"):
            raise PermissionDenied("Kein Recht „aendern“ im Modul „zeiterfassung“.")
        ser = BewertungSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        v = services.befund_bewerten(self.get_object(), ser.validated_data["status"],
                                     ser.validated_data["stellungnahme"], request.user)
        return Response(VerstossSerializer(self.get_queryset().get(pk=v.pk)).data)


class ZeitkorrekturSerializer(serializers.ModelSerializer):
    personalnummer = serializers.CharField(source="mitarbeiter.personalnummer", read_only=True)

    class Meta:
        model = Zeitkorrektur
        fields = ["id", "zeitpunkt", "objekt", "objekt_id", "aktion", "mitarbeiter", "personalnummer", "vorher",
                  "nachher", "grund", "benutzername", "vorgaenger_pruefsumme", "pruefsumme"]
        read_only_fields = fields


class ZeitkorrekturViewSet(_ZweckMixin, viewsets.ReadOnlyModelViewSet):
    """Unveränderliches Korrekturprotokoll (Hash-Kette). Pflichtparameter ``zweck``."""
    serializer_class = ZeitkorrekturSerializer
    filter_felder = {"mitarbeiter": Filter("mitarbeiter", "ganzzahl"), "objekt": Filter("objekt", "auswahl"),
                     "aktion": Filter("aktion", "auswahl"),
                     "datum_von": Filter("zeitpunkt", "datum", "date__gte"),
                     "datum_bis": Filter("zeitpunkt", "datum", "date__lte")}
    sortier_felder = ("zeitpunkt",)

    def get_queryset(self):
        return Zeitkorrektur.objects.select_related("mitarbeiter").order_by("-zeitpunkt", "-pk")

    @extend_schema(parameters=[ZWECK_PARAMETER])
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    @extend_schema(parameters=[ZWECK_PARAMETER])
    def retrieve(self, request, *args, **kwargs):
        return super().retrieve(request, *args, **kwargs)


# ---------------------------------------------------------------- Zugriffsprotokoll

class ZugriffSerializer(serializers.ModelSerializer):
    class Meta:
        model = Zugriff
        fields = ["id", "zeitpunkt", "benutzer", "benutzername", "bereich", "zweck", "mitarbeiter", "parameter"]
        read_only_fields = fields


class ZugriffViewSet(_FachfehlerMixin, viewsets.ReadOnlyModelViewSet):
    """Zugriffsprotokoll personenbezogener Auswertungen (unveränderlich)."""
    serializer_class = ZugriffSerializer
    filter_felder = {"bereich": Filter("bereich", "auswahl"), "zweck": Filter("zweck", "auswahl"),
                     "benutzer": Filter("benutzer", "ganzzahl"), "mitarbeiter": Filter("mitarbeiter", "ganzzahl"),
                     "datum_von": Filter("zeitpunkt", "datum", "date__gte"),
                     "datum_bis": Filter("zeitpunkt", "datum", "date__lte")}
    suche_felder = ("benutzername",)
    sortier_felder = ("zeitpunkt",)

    def get_queryset(self):
        return Zugriff.objects.order_by("-zeitpunkt", "-pk")


# ---------------------------------------------------------------- Meine Arbeitszeiten

class MeineZeitenView(APIView):
    """Eigene Arbeitstage (Beginn, Ende, Arbeitszeit, Pausen, Befunde) und Korrekturen – nur für Benutzer mit
    verknüpftem Personalstamm (sonst 404)."""
    permission_classes = [IsAuthenticated]

    @extend_schema(parameters=ZEITRAUM_PARAMETER, responses=inline_serializer("MeineZeiten", {
        "mitarbeiter": serializers.CharField(), "von": serializers.DateField(), "bis": serializers.DateField(),
        "summe_h": serializers.FloatField(), "tage": serializers.ListField(child=serializers.DictField()),
        "korrekturen": serializers.ListField(child=serializers.DictField())}))
    def get(self, request):
        ma = getattr(request.user, "mitarbeiter", None)
        if ma is None:
            return Response({"fehler": "Ihrem Benutzerkonto ist kein Mitarbeiter zugeordnet."},
                            status=status.HTTP_404_NOT_FOUND)
        heute = timezone.localdate()
        von, bis = _zeitraum(request.query_params, (heute - timedelta(days=30), heute))
        u = services.tagesuebersicht(ma, von, bis)
        tage = [{"datum": z["datum"].isoformat(), "beginn": z["beginn"].isoformat(), "ende": z["ende"].isoformat(),
                 "arbeit_h": z["arbeit_h"], "pause_min": z["pause_min"],
                 "befunde": [{"regel": b.regel, "paragraf": b.paragraf, "schwere": b.schwere, "text": b.text}
                             for b in z["befunde"]]} for z in u["zeilen"]]
        korrekturen = [{"zeitpunkt": k.zeitpunkt.isoformat(), "objekt": k.objekt, "aktion": k.aktion,
                        "vorher": k.vorher, "nachher": k.nachher, "grund": k.grund, "benutzer": k.benutzername}
                       for k in Zeitkorrektur.objects.filter(mitarbeiter=ma).order_by("-zeitpunkt")[:50]]
        return Response({"mitarbeiter": ma.personalnummer, "von": von.isoformat(), "bis": bis.isoformat(),
                         "summe_h": u["summe_h"], "tage": tage, "korrekturen": korrekturen})

