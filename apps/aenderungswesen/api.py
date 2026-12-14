"""REST-API Stücklistenrevisionen & Änderungswesen (P5 E7) unter ``/api/v1/aenderungswesen/``. Konventionen aus
Feature 19: Filter/Suche/Sortierung, Seitenaufteilung, ungültige Parameter → 400, Fachfehler → 409
``{"fehler": ...}``.

Rechte (Modul ``aenderungswesen``): lesen = Anträge, Revisionen, Vergleich, Protokoll, PDF; anlegen bzw. aendern =
Antrag anlegen, Entwurf bearbeiten (Kopf, Komponenten, Arbeitsgänge), beantragen, zurückziehen; freigeben =
freigeben, ablehnen, zur Überarbeitung zurückgeben. Beantragen und Freigeben sind getrennte Rechte; zusätzlich gilt
das Vier-Augen-Prinzip (``ERP_ECO_VIER_AUGEN``). Anträge sind nicht löschbar; freigegebene Revisionen und das
Protokoll sind unveränderbar."""
from decimal import Decimal

from django.http import HttpResponse
from django.shortcuts import get_object_or_404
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
from apps.stammdaten.models import Arbeitsplan, Arbeitsplatz, Artikel, Lohnart, Stueckliste, gueltige_revision

from . import pdf, services
from .models import Aenderungsantrag, AenderungsProtokoll, ECOFehler

MODUL = "aenderungswesen"
PDF_SCHEMA = {(200, "application/pdf"): OpenApiTypes.BINARY}


# Revisionsarten für Vergleich/Revisionsauswahl (auch für stabile Enum-Namen im OpenAPI-Schema)
REVISIONSARTEN = [("stueckliste", "Stückliste"), ("arbeitsplan", "Arbeitsplan")]

class ECORecht(ModulRecht):
    """Wie ``ModulRecht``; die Pseudo-Aktion „bearbeiten“ ist mit dem Recht „anlegen“ oder „aendern“ erlaubt."""

    def has_permission(self, request, view):
        if getattr(view, "recht_aktionen", {}).get(getattr(view, "action", None)) == "bearbeiten":
            return hat_recht(request.user, MODUL, "anlegen") or hat_recht(request.user, MODUL, "aendern")
        return super().has_permission(request, view)


class _FachfehlerMixin:
    def handle_exception(self, exc):
        if isinstance(exc, ECOFehler):
            return Response({"fehler": str(exc)}, status=status.HTTP_409_CONFLICT)
        return super().handle_exception(exc)


def _lesen_pruefen(request):
    if not hat_recht(request.user, MODUL):
        return Response({"detail": "Kein Leserecht im Modul „aenderungswesen“."}, status=status.HTTP_403_FORBIDDEN)
    return None


# ------------------------------------------------------------------ Serializer

@extend_schema_serializer(component_name="ECOAntrag")
class AntragSerializer(serializers.ModelSerializer):
    artikel_nummer = serializers.CharField(source="artikel.artikelnummer", read_only=True)
    stueckliste_alt_version = serializers.IntegerField(source="stueckliste_alt.version", read_only=True,
                                                       default=None)
    stueckliste_neu_version = serializers.IntegerField(source="stueckliste_neu.version", read_only=True,
                                                       default=None)
    arbeitsplan_alt_version = serializers.IntegerField(source="arbeitsplan_alt.version", read_only=True,
                                                       default=None)
    arbeitsplan_neu_version = serializers.IntegerField(source="arbeitsplan_neu.version", read_only=True,
                                                       default=None)
    nachweis_ok = serializers.BooleanField(read_only=True, allow_null=True)

    class Meta:
        model = Aenderungsantrag
        fields = ["id", "nummer", "titel", "artikel", "artikel_nummer", "grund", "prioritaet", "beschreibung",
                  "referenz", "status", "gueltig_ab", "gueltig_ab_charge", "entwuerfe_umstellen",
                  "stueckliste_alt", "stueckliste_alt_version", "stueckliste_neu", "stueckliste_neu_version",
                  "arbeitsplan_alt", "arbeitsplan_alt_version", "arbeitsplan_neu", "arbeitsplan_neu_version",
                  "beantragt_am", "beantragt_von", "entschieden_am", "entschieden_von", "entscheidung_text",
                  "nachweis_pruefsumme", "nachweis_ok", "erstellt_von", "erstellt_am"]
        read_only_fields = [f for f in fields if f not in services.KOPF_FELDER and f != "artikel"]


@extend_schema_serializer(component_name="ECOAntragNeu")
class AntragNeuSerializer(serializers.Serializer):
    artikel = serializers.PrimaryKeyRelatedField(queryset=Artikel.objects.all())
    titel = serializers.CharField(max_length=200)
    stueckliste = serializers.BooleanField(default=True, help_text="Neue Stücklistenrevision anlegen")
    arbeitsplan = serializers.BooleanField(default=False, help_text="Neue Arbeitsplanrevision anlegen")
    grund = serializers.ChoiceField(choices=Aenderungsantrag.Grund.choices, required=False)
    prioritaet = serializers.ChoiceField(choices=Aenderungsantrag.Prioritaet.choices, required=False)
    beschreibung = serializers.CharField(required=False, allow_blank=True)
    referenz = serializers.CharField(max_length=100, required=False, allow_blank=True)
    gueltig_ab = serializers.DateField(required=False, allow_null=True)
    gueltig_ab_charge = serializers.CharField(max_length=60, required=False, allow_blank=True)
    entwuerfe_umstellen = serializers.BooleanField(required=False)


@extend_schema_serializer(component_name="ECOAntragKopf")
class AntragKopfSerializer(serializers.Serializer):
    titel = serializers.CharField(max_length=200, required=False)
    grund = serializers.ChoiceField(choices=Aenderungsantrag.Grund.choices, required=False)
    prioritaet = serializers.ChoiceField(choices=Aenderungsantrag.Prioritaet.choices, required=False)
    beschreibung = serializers.CharField(required=False, allow_blank=True)
    referenz = serializers.CharField(max_length=100, required=False, allow_blank=True)
    gueltig_ab = serializers.DateField(required=False, allow_null=True)
    gueltig_ab_charge = serializers.CharField(max_length=60, required=False, allow_blank=True)
    entwuerfe_umstellen = serializers.BooleanField(required=False)
    basismenge = serializers.DecimalField(max_digits=12, decimal_places=3, min_value=Decimal("0.001"),
                                          required=False, help_text="Basismenge des Stücklistenentwurfs")
    stueckliste_bezeichnung = serializers.CharField(max_length=200, required=False, allow_blank=True)
    arbeitsplan_bezeichnung = serializers.CharField(max_length=200, required=False, allow_blank=True)


@extend_schema_serializer(component_name="ECOPosition")
class PositionSerializer(serializers.Serializer):
    pos_id = serializers.IntegerField(required=False, allow_null=True, help_text="Leer = neue Komponente")
    position = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    komponente = serializers.PrimaryKeyRelatedField(queryset=Artikel.objects.all())
    menge = serializers.DecimalField(max_digits=12, decimal_places=3, min_value=Decimal("0.001"))
    bemerkung = serializers.CharField(max_length=200, required=False, allow_blank=True, default="")


@extend_schema_serializer(component_name="ECOArbeitsgang")
class ArbeitsgangSerializer(serializers.Serializer):
    ag_id = serializers.IntegerField(required=False, allow_null=True, help_text="Leer = neuer Arbeitsgang")
    position = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    bezeichnung = serializers.CharField(max_length=200)
    arbeitsplatz = serializers.PrimaryKeyRelatedField(queryset=Arbeitsplatz.objects.all(), required=False,
                                                      allow_null=True)
    ruestzeit_min = serializers.DecimalField(max_digits=8, decimal_places=2, min_value=Decimal("0"), default=0)
    stueckzeit_min = serializers.DecimalField(max_digits=8, decimal_places=3, min_value=Decimal("0"), default=0)
    lohngruppe = serializers.CharField(max_length=20, required=False, allow_blank=True, default="")
    lohnart = serializers.ChoiceField(choices=Lohnart.choices, default=Lohnart.AKKORD)


@extend_schema_serializer(component_name="ECOEintragEntfernen")
class EntfernenSerializer(serializers.Serializer):
    id = serializers.IntegerField(help_text="ID der Komponente bzw. des Arbeitsgangs im Entwurf")


@extend_schema_serializer(component_name="ECORevisionsart")
class RevisionsartSerializer(serializers.Serializer):
    art = serializers.ChoiceField(choices=REVISIONSARTEN)


@extend_schema_serializer(component_name="ECOText")
class TextSerializer(serializers.Serializer):
    text = serializers.CharField(max_length=500, required=False, allow_blank=True, default="",
                                 help_text="Bemerkung bzw. Begründung (bei Ablehnen/Zurückweisen Pflicht)")


@extend_schema_serializer(component_name="ECOFreigabeErgebnis")
class FreigabeErgebnisSerializer(serializers.Serializer):
    antrag = AntragSerializer()
    umgestellte_fertigungsauftraege = serializers.ListField(child=serializers.CharField())


@extend_schema_serializer(component_name="ECORevisionKurz")
class _RevisionKurzSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    version = serializers.IntegerField()
    bezeichnung = serializers.CharField()
    status = serializers.CharField()
    gueltig_ab = serializers.DateField(allow_null=True)
    gueltig_ab_charge = serializers.CharField()


@extend_schema_serializer(component_name="ECORevision")
class RevisionSerializer(_RevisionKurzSerializer):
    aktiv = serializers.BooleanField()
    freigegeben_am = serializers.DateTimeField(allow_null=True)
    anzahl = serializers.IntegerField(help_text="Komponenten bzw. Arbeitsgänge")
    heute_gueltig = serializers.BooleanField()
    antrag = serializers.SerializerMethodField()

    def get_antrag(self, obj) -> str | None:
        return obj.antrag.nummer if getattr(obj, "antrag", None) else None


@extend_schema_serializer(component_name="ECORevisionen")
class RevisionenSerializer(serializers.Serializer):
    artikel = serializers.IntegerField()
    stichtag = serializers.DateField()
    charge = serializers.CharField()
    stueckliste_gueltig = serializers.IntegerField(allow_null=True,
                                                   help_text="Gültige Stücklistenrevision zu Stichtag/Charge")
    arbeitsplan_gueltig = serializers.IntegerField(allow_null=True,
                                                   help_text="Gültige Arbeitsplanrevision zu Stichtag/Charge")
    stuecklisten = RevisionSerializer(many=True)
    arbeitsplaene = RevisionSerializer(many=True)


@extend_schema_serializer(component_name="ECOVergleichZeile")
class _VergleichZeileSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=[(s, s) for s in ("neu", "entfallen", "geaendert", "gleich")])
    position = serializers.IntegerField()
    komponente = serializers.IntegerField(allow_null=True)
    aenderungen = serializers.ListField(child=serializers.CharField())
    alt = serializers.DictField(child=serializers.CharField(allow_null=True))
    neu = serializers.DictField(child=serializers.CharField(allow_null=True))


@extend_schema_serializer(component_name="ECOVergleichKopf")
class _VergleichKopfSerializer(serializers.Serializer):
    feld = serializers.CharField()
    alt = serializers.CharField(allow_null=True)
    neu = serializers.CharField(allow_null=True)


@extend_schema_serializer(component_name="ECOVergleich")
class VergleichSerializer(serializers.Serializer):
    art = serializers.ChoiceField(choices=REVISIONSARTEN)
    a = _RevisionKurzSerializer(allow_null=True)
    b = _RevisionKurzSerializer(allow_null=True)
    kopf = _VergleichKopfSerializer(many=True)
    zeilen = _VergleichZeileSerializer(many=True)
    anzahl = serializers.DictField(child=serializers.IntegerField())
    unterschiede = serializers.IntegerField()


def _vergleich_daten(v):
    def rev(r):
        return None if r is None else {"id": r.pk, "version": r.version, "bezeichnung": r.bezeichnung,
                                       "status": r.status, "gueltig_ab": r.gueltig_ab,
                                       "gueltig_ab_charge": r.gueltig_ab_charge}
    return VergleichSerializer({
        "art": v["art"], "a": rev(v["a"]), "b": rev(v["b"]), "kopf": v["kopf"], "anzahl": v["anzahl"],
        "unterschiede": v["unterschiede"],
        "zeilen": [{"status": z["status"], "position": z["position"], "aenderungen": [str(x) for x in z["aenderungen"]],
                    "komponente": z["komponente"].pk if z["komponente"] is not None else None,
                    "alt": {k: (None if w is None else str(w)) for k, w in z["alt"].items()},
                    "neu": {k: (None if w is None else str(w)) for k, w in z["neu"].items()}} for z in v["zeilen"]],
    }).data


@extend_schema_serializer(component_name="ECOProtokoll")
class ECOProtokollSerializer(serializers.ModelSerializer):
    class Meta:
        model = AenderungsProtokoll
        fields = ["id", "aktion", "antrag", "artikel", "bezug", "text", "benutzer", "zeitpunkt"]
        read_only_fields = fields


# ------------------------------------------------------------------ ViewSets

class AntragViewSet(_FachfehlerMixin, mixins.CreateModelMixin, mixins.UpdateModelMixin,
                    viewsets.ReadOnlyModelViewSet):
    """Änderungsanträge (ECO) mit Revisionsentwürfen und Freigabe-Workflow Entwurf → Beantragt → Freigegeben
    (bzw. Abgelehnt / Zurückgezogen). Anträge sind nicht löschbar."""
    permission_classes = [ECORecht]
    modul_code = MODUL
    recht_aktionen = {
        "create": "anlegen", "update": "bearbeiten", "partial_update": "bearbeiten", "position": "bearbeiten",
        "position_entfernen": "bearbeiten", "arbeitsgang": "bearbeiten", "arbeitsgang_entfernen": "bearbeiten",
        "revision_ergaenzen": "bearbeiten", "revision_entfernen": "bearbeiten", "beantragen": "bearbeiten",
        "zurueckziehen": "bearbeiten", "freigeben": "freigeben", "ablehnen": "freigeben",
        "zurueckweisen": "freigeben", "vergleich": "lesen", "pdf": "lesen"}
    serializer_class = AntragSerializer
    queryset = Aenderungsantrag.objects.select_related("artikel", "stueckliste_alt", "stueckliste_neu",
                                                       "arbeitsplan_alt", "arbeitsplan_neu")
    filter_felder = {"status": Filter("status", "auswahl"), "grund": Filter("grund", "auswahl"),
                     "prioritaet": Filter("prioritaet", "auswahl"), "artikel": Filter("artikel", "ganzzahl"),
                     "gueltig_ab_von": Filter("gueltig_ab", "datum", "gte"),
                     "gueltig_ab_bis": Filter("gueltig_ab", "datum", "lte")}
    suche_felder = ("nummer", "titel", "referenz", "artikel__artikelnummer")
    sortier_felder = ("nummer", "erstellt_am", "gueltig_ab", "entschieden_am")

    def _antwort(self, antrag, code=status.HTTP_200_OK):
        return Response(AntragSerializer(self.get_queryset().get(pk=antrag.pk)).data, status=code)

    @extend_schema(request=AntragNeuSerializer, responses={201: AntragSerializer})
    def create(self, request, *args, **kwargs):
        """Antrag anlegen: kopiert die heute gültige Revision als neuen Revisionsentwurf (Version + 1)."""
        ser = AntragNeuSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        d = dict(ser.validated_data)
        a = services.antrag_anlegen(d.pop("artikel"), d.pop("titel"), stueckliste=d.pop("stueckliste"),
                                    arbeitsplan=d.pop("arbeitsplan"), benutzer=request.user, **d)
        return self._antwort(a, status.HTTP_201_CREATED)

    @extend_schema(request=AntragKopfSerializer, responses={200: AntragSerializer})
    def update(self, request, *args, **kwargs):
        """Kopfdaten bzw. Basismenge/Bezeichnung der Entwürfe ändern (nur im Status „Entwurf“)."""
        a = self.get_object()
        ser = AntragKopfSerializer(data=request.data, partial=kwargs.get("partial", False))
        ser.is_valid(raise_exception=True)
        return self._antwort(services.antrag_bearbeiten(a, benutzer=request.user, **ser.validated_data))

    @extend_schema(request=AntragKopfSerializer, responses={200: AntragSerializer})
    def partial_update(self, request, *args, **kwargs):
        return self.update(request, *args, partial=True, **kwargs)

    @extend_schema(request=PositionSerializer, responses={200: AntragSerializer})
    @action(detail=True, methods=["post"])
    def position(self, request, pk=None):
        """Komponente im Stücklistenentwurf anlegen (ohne ``pos_id``) oder ändern."""
        ser = PositionSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        a = self.get_object()
        services.position_speichern(a, benutzer=request.user, **ser.validated_data)
        return self._antwort(a)

    @extend_schema(request=EntfernenSerializer, responses={200: AntragSerializer})
    @action(detail=True, methods=["post"], url_path="position-entfernen")
    def position_entfernen(self, request, pk=None):
        ser = EntfernenSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        a = self.get_object()
        services.position_entfernen(a, ser.validated_data["id"], benutzer=request.user)
        return self._antwort(a)

    @extend_schema(request=ArbeitsgangSerializer, responses={200: AntragSerializer})
    @action(detail=True, methods=["post"])
    def arbeitsgang(self, request, pk=None):
        """Arbeitsgang im Arbeitsplanentwurf anlegen (ohne ``ag_id``) oder ändern."""
        ser = ArbeitsgangSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        a = self.get_object()
        services.arbeitsgang_speichern(a, benutzer=request.user, **ser.validated_data)
        return self._antwort(a)

    @extend_schema(request=EntfernenSerializer, responses={200: AntragSerializer})
    @action(detail=True, methods=["post"], url_path="arbeitsgang-entfernen")
    def arbeitsgang_entfernen(self, request, pk=None):
        ser = EntfernenSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        a = self.get_object()
        services.arbeitsgang_entfernen(a, ser.validated_data["id"], benutzer=request.user)
        return self._antwort(a)

    @extend_schema(request=RevisionsartSerializer, responses={200: AntragSerializer})
    @action(detail=True, methods=["post"], url_path="revision-ergaenzen")
    def revision_ergaenzen(self, request, pk=None):
        """Stückliste bzw. Arbeitsplan nachträglich in den Entwurf aufnehmen."""
        ser = RevisionsartSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        a = self.get_object()
        services.revision_ergaenzen(a, ser.validated_data["art"], benutzer=request.user)
        return self._antwort(a)

    @extend_schema(request=RevisionsartSerializer, responses={200: AntragSerializer})
    @action(detail=True, methods=["post"], url_path="revision-entfernen")
    def revision_entfernen(self, request, pk=None):
        ser = RevisionsartSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        a = self.get_object()
        services.revision_entfernen(a, ser.validated_data["art"], benutzer=request.user)
        return self._antwort(a)

    def _text(self, request):
        ser = TextSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        return ser.validated_data["text"]

    @extend_schema(request=TextSerializer, responses={200: AntragSerializer})
    @action(detail=True, methods=["post"])
    def beantragen(self, request, pk=None):
        """Entwurf zur Freigabe beantragen (jede Revision muss sich von der Ausgangsrevision unterscheiden)."""
        return self._antwort(services.beantragen(self.get_object(), benutzer=request.user, text=self._text(request)))

    @extend_schema(request=TextSerializer, responses={200: AntragSerializer})
    @action(detail=True, methods=["post"])
    def zurueckziehen(self, request, pk=None):
        return self._antwort(services.zurueckziehen(self.get_object(), benutzer=request.user,
                                                    grund=self._text(request)))

    @extend_schema(request=TextSerializer, responses={200: FreigabeErgebnisSerializer})
    @action(detail=True, methods=["post"])
    def freigeben(self, request, pk=None):
        """Freigabe (Recht „freigeben“, Vier-Augen-Prinzip): Revisionen werden unveränderbar und gelten ab
        „gültig ab“ bzw. Charge; FA-Entwürfe werden optional umgestellt, laufende Aufträge nie."""
        a, umgestellt = services.freigeben(self.get_object(), benutzer=request.user, text=self._text(request))
        return Response({"antrag": AntragSerializer(self.get_queryset().get(pk=a.pk)).data,
                         "umgestellte_fertigungsauftraege": [fa.nummer for fa in umgestellt]})

    @extend_schema(request=TextSerializer, responses={200: AntragSerializer})
    @action(detail=True, methods=["post"])
    def ablehnen(self, request, pk=None):
        return self._antwort(services.ablehnen(self.get_object(), benutzer=request.user, grund=self._text(request)))

    @extend_schema(request=TextSerializer, responses={200: AntragSerializer})
    @action(detail=True, methods=["post"])
    def zurueckweisen(self, request, pk=None):
        """Zur Überarbeitung zurück in den Entwurf."""
        return self._antwort(services.zurueckweisen(self.get_object(), benutzer=request.user,
                                                    grund=self._text(request)))

    @extend_schema(responses={200: VergleichSerializer(many=True)})
    @action(detail=True, methods=["get"])
    def vergleich(self, request, pk=None):
        """Vergleich Ausgangsrevision ↔ neue Revision je Revisionsart."""
        return Response([_vergleich_daten(v) for v in services.antrag_vergleiche(self.get_object()).values()])

    @extend_schema(responses=PDF_SCHEMA)
    @action(detail=True, methods=["get"])
    def pdf(self, request, pk=None):
        a = self.get_object()
        antwort = HttpResponse(pdf.antrag_pdf(a), content_type="application/pdf")
        antwort["Content-Disposition"] = f'attachment; filename="Aenderungsantrag_{a.nummer}.pdf"'
        return antwort


class ECOProtokollViewSet(viewsets.ReadOnlyModelViewSet):
    """Unveränderliche Änderungshistorie (Anträge, Entwürfe, Statuswechsel, Freigaben, FA-Umstellungen)."""
    permission_classes = [ModulRecht]
    modul_code = MODUL
    serializer_class = ECOProtokollSerializer
    queryset = AenderungsProtokoll.objects.all()
    filter_felder = {"aktion": Filter("aktion", "auswahl"), "antrag": Filter("antrag", "ganzzahl"),
                     "artikel": Filter("artikel", "ganzzahl")}
    suche_felder = ("bezug", "text")
    sortier_felder = ("zeitpunkt",)


class RevisionenView(APIView):
    """Revisionen (Stücklisten und Arbeitspläne) eines Erzeugnisses und die zu Stichtag/Charge gültige Revision –
    dieselbe Auswahl, die ein neuer Fertigungsauftrag verwendet."""
    permission_classes = [IsAuthenticated]

    @extend_schema(parameters=[
        OpenApiParameter("artikel", int, required=True, description="Erzeugnis (Artikel-ID)"),
        OpenApiParameter("stichtag", OpenApiTypes.DATE, description="Stichtag (Standard: heute)"),
        OpenApiParameter("charge", str, description="Charge des Erzeugnisses (für „gültig ab Charge“)")],
        responses={200: RevisionenSerializer})
    def get(self, request):
        verweigert = _lesen_pruefen(request)
        if verweigert:
            return verweigert
        p = request.query_params
        if not str(p.get("artikel", "")).isdigit():
            raise ValidationError({"artikel": "Pflichtparameter (Artikel-ID)."})
        stichtag = None
        if p.get("stichtag"):
            try:
                stichtag = serializers.DateField().run_validation(p.get("stichtag"))
            except serializers.ValidationError:
                raise ValidationError({"stichtag": "Datum im Format JJJJ-MM-TT erwartet."})
        artikel = get_object_or_404(Artikel, pk=int(p["artikel"]))
        charge = (p.get("charge") or "").strip()
        r = services.revisionen(artikel)
        stl = gueltige_revision(artikel.stuecklisten.all(), stichtag, charge)
        ap = gueltige_revision(artikel.arbeitsplaene.all(), stichtag, charge)
        return Response(RevisionenSerializer({
            "artikel": artikel.pk, "stichtag": stichtag or timezone.localdate(), "charge": charge,
            "stueckliste_gueltig": stl.pk if stl else None, "arbeitsplan_gueltig": ap.pk if ap else None,
            "stuecklisten": r["stuecklisten"], "arbeitsplaene": r["arbeitsplaene"]}).data)


class VergleichView(APIView):
    """Vergleich zweier Revisionen: ``?stueckliste_a=&stueckliste_b=`` oder ``?arbeitsplan_a=&arbeitsplan_b=``."""
    permission_classes = [IsAuthenticated]

    @extend_schema(parameters=[OpenApiParameter(n, int) for n in ("stueckliste_a", "stueckliste_b",
                                                                   "arbeitsplan_a", "arbeitsplan_b")],
                   responses={200: VergleichSerializer})
    def get(self, request):
        verweigert = _lesen_pruefen(request)
        if verweigert:
            return verweigert
        p = request.query_params
        art, modell = (("arbeitsplan", Arbeitsplan) if (p.get("arbeitsplan_a") or p.get("arbeitsplan_b"))
                       else ("stueckliste", Stueckliste))
        revs = []
        for seite in ("a", "b"):
            wert = p.get(f"{art}_{seite}")
            if wert in (None, ""):
                revs.append(None)
            elif not str(wert).isdigit():
                raise ValidationError({f"{art}_{seite}": "Ganzzahl erwartet."})
            else:
                revs.append(get_object_or_404(modell, pk=int(wert)))
        try:
            v = services.vergleich(*revs)
        except ECOFehler as exc:
            return Response({"fehler": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(_vergleich_daten(v))


@extend_schema_serializer(component_name="ECOKennzahlen")
class KennzahlenSerializer(serializers.Serializer):
    entwurf = serializers.IntegerField()
    beantragt = serializers.IntegerField()
    freigegeben_30 = serializers.IntegerField(help_text="Freigaben der letzten 30 Tage")
    gesamt = serializers.IntegerField()
    erzeugnisse = serializers.IntegerField(help_text="Erzeugnisse unter Änderungswesen")
    kuenftig_gueltig = serializers.IntegerField(help_text="Freigegebene Revisionen mit späterem Gültigkeitsbeginn")


class KennzahlenView(APIView):
    """Kennzahlen der Übersicht des Änderungswesens."""
    permission_classes = [IsAuthenticated]

    @extend_schema(responses={200: KennzahlenSerializer})
    def get(self, request):
        verweigert = _lesen_pruefen(request)
        if verweigert:
            return verweigert
        return Response(KennzahlenSerializer(services.kennzahlen()).data)
