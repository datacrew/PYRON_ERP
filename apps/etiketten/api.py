"""REST-API Etiketten (P5 Feature A2). Konventionen wie überall: Filter/Suche/Sortierung, Seitenaufteilung,
Fachfehler → 409 ``{"fehler": ...}``, nur PATCH (PUT → 405).

* ``etiketten/formate`` – Etikettenformate; Standardformate sind schreibgeschützt (409); Aktion ``kopieren``
* ``etiketten/vorlagen`` – Vorlagen; PATCH mit ``inhalt`` erzeugt eine neue Version; kein DELETE (``aktiv=false``);
  Aktionen ``kopieren``, ``versionen``, ``wiederherstellen``, ``vorschau`` (SVG/PDF), ``drucken``, ``variablen``
* ``etiketten/protokoll`` – unveränderliches Etikettenprotokoll

Rechte: lesen = Modul „etiketten“ (lesen); drucken = „etiketten“ (anlegen), an einen Drucker zusätzlich
„druck“ (anlegen); Formate/Vorlagen pflegen = Modul „etiketten_vorlagen“ (anlegen/aendern/loeschen).
"""
import base64

from django.core.exceptions import ValidationError as DjangoValidationError
from django.http import HttpResponse
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema, inline_serializer
from rest_framework import mixins, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response

from apps.core.api_standard import Filter
from apps.core.permissions import ModulRecht

from . import daten as D
from . import services as S
from .barcodes import SYMBOLOGIEN
from .models import Etikettendruck, Etikettenformat, EtikettenFehler, Etikettenvorlage, Kontext, VorlagenVersion

M, MV = "etiketten", "etiketten_vorlagen"


class _Basis:
    permission_classes = [ModulRecht]
    #: Aktionen, die das Pflegerecht (Modul „etiketten_vorlagen“) statt „etiketten“ prüfen
    pflege_aktionen = ()

    @property
    def modul_code(self):
        return MV if getattr(self, "action", None) in self.pflege_aktionen else M

    def handle_exception(self, exc):
        if isinstance(exc, (S.KeinRecht, D.KeinQuellrecht)):
            exc = PermissionDenied(str(exc))
        elif isinstance(exc, EtikettenFehler):
            return Response({"fehler": str(exc)}, status=status.HTTP_409_CONFLICT)
        return super().handle_exception(exc)

    def update(self, request, *args, **kwargs):
        if not kwargs.get("partial"):
            return Response({"fehler": "Bitte PATCH verwenden."}, status=status.HTTP_405_METHOD_NOT_ALLOWED)
        return super().update(request, *args, **kwargs)


# ---------------------------------------------------------------- Formate

class EtikettenformatSerializer(serializers.ModelSerializer):
    je_seite = serializers.IntegerField(read_only=True)

    class Meta:
        model = Etikettenformat
        fields = ["id", "name", "beschreibung", "art", "breite_mm", "hoehe_mm", "seite_breite_mm", "seite_hoehe_mm",
                  "spalten", "zeilen", "abstand_x_mm", "abstand_y_mm", "rand_oben_mm", "rand_links_mm", "je_seite",
                  "standard", "aktiv", "angelegt_am"]
        read_only_fields = ["id", "standard", "angelegt_am", "je_seite"]

    def validate(self, daten):
        for feld in ("breite_mm", "hoehe_mm"):
            if feld in daten and not 5 <= daten[feld] <= 500:
                raise serializers.ValidationError({feld: "Zwischen 5 und 500 mm."})
        for feld in ("spalten", "zeilen"):
            if feld in daten and not 1 <= daten[feld] <= 20:
                raise serializers.ValidationError({feld: "Zwischen 1 und 20."})
        probe = Etikettenformat(**{f.name: getattr(self.instance, f.name) for f in Etikettenformat._meta.concrete_fields}
                                if self.instance else {})
        for k, v in daten.items():
            setattr(probe, k, v)
        try:
            probe.clean()
        except DjangoValidationError as exc:
            raise serializers.ValidationError({"format": exc.messages}) from None
        daten["spalten"], daten["zeilen"] = probe.spalten, probe.zeilen
        return daten


class EtikettenformatViewSet(_Basis, viewsets.ModelViewSet):
    """Etikettenformate (Größe in mm, Rolle oder Bogen mit Raster, Ränder, Abstände). Mitgelieferte
    Standardformate können nicht geändert oder gelöscht, aber kopiert werden."""
    serializer_class = EtikettenformatSerializer
    http_method_names = ["get", "post", "patch", "delete", "head", "options"]
    pflege_aktionen = ("create", "partial_update", "update", "destroy", "kopieren")
    recht_aktionen = {"kopieren": "anlegen"}
    filter_felder = {"art": Filter("art", "auswahl"), "standard": Filter("standard", "bool"),
                     "aktiv": Filter("aktiv", "bool")}
    suche_felder = ("name", "beschreibung")
    sortier_felder = ("name", "breite_mm", "hoehe_mm")

    def get_queryset(self):
        return Etikettenformat.objects.order_by("-standard", "name")

    def partial_update(self, request, *args, **kwargs):
        S.format_pruefen_aenderbar(self.get_object())  # Standardformat → 409 vor der Feldvalidierung
        return super().partial_update(request, *args, **kwargs)

    def perform_update(self, serializer):
        S.format_pruefen_aenderbar(serializer.instance)
        serializer.save()

    def perform_destroy(self, fmt):
        S.format_loeschen(fmt)

    @extend_schema(request=inline_serializer("EtikettenformatKopie", {"name": serializers.CharField(required=False)}),
                   responses={201: EtikettenformatSerializer})
    @action(detail=True, methods=["post"])
    def kopieren(self, request, pk=None):
        """Format (auch Standardformat) als bearbeitbare Kopie anlegen."""
        neu = S.format_kopieren(self.get_object(), request.data.get("name"))
        return Response(EtikettenformatSerializer(neu).data, status=status.HTTP_201_CREATED)


# ---------------------------------------------------------------- Vorlagen

class EtikettenvorlageSerializer(serializers.ModelSerializer):
    format_name = serializers.CharField(source="format.name", read_only=True)
    geaendert_von_name = serializers.CharField(source="geaendert_von.username", read_only=True, default=None)
    kommentar = serializers.CharField(write_only=True, required=False, allow_blank=True, max_length=255,
                                      help_text="Änderungskommentar für die neue Version.")
    inhalt = serializers.JSONField(required=False, help_text='Versioniertes JSON: {"schema": 1, "elemente": [...]}.')

    class Meta:
        model = Etikettenvorlage
        fields = ["id", "name", "beschreibung", "kontext", "format", "format_name", "inhalt", "version", "standard",
                  "aktiv", "kopie_von", "angelegt_am", "geaendert_am", "geaendert_von", "geaendert_von_name",
                  "kommentar"]
        read_only_fields = ["id", "version", "standard", "kopie_von", "angelegt_am", "geaendert_am",
                            "geaendert_von"]


class EtikettenvorlageListeSerializer(EtikettenvorlageSerializer):
    class Meta(EtikettenvorlageSerializer.Meta):
        fields = [f for f in EtikettenvorlageSerializer.Meta.fields if f not in ("inhalt", "kommentar")]


class VorlagenVersionSerializer(serializers.ModelSerializer):
    erstellt_von_name = serializers.CharField(source="erstellt_von.username", read_only=True, default=None)

    class Meta:
        model = VorlagenVersion
        fields = ["id", "version", "schema_version", "inhalt", "format_name", "pruefsumme", "kommentar",
                  "erstellt_von", "erstellt_von_name", "erstellt_am"]
        read_only_fields = fields


class EtikettendruckAnfrageSerializer(serializers.Serializer):
    ids = serializers.ListField(child=serializers.IntegerField(min_value=1), required=False, default=list,
                                help_text="IDs der Quelldatensätze (Artikel, Lagerplatz, Charge, Wareneingang, "
                                          "Lieferung); leer bei Kontext FREI.")
    anzahl = serializers.IntegerField(required=False, default=1, min_value=1, help_text="Etiketten je Datensatz.")
    startposition = serializers.IntegerField(required=False, default=1, min_value=1,
                                             help_text="Nur Bogen: erstes freies Etikett (1 = links oben).")
    ausgabe = serializers.ChoiceField(choices=Etikettendruck.Ausgabe.choices, required=False,
                                      default=Etikettendruck.Ausgabe.PDF)
    ziel = serializers.ChoiceField(choices=[("datei", "Datei (Base64)"), ("drucker", "Drucker")], required=False,
                                   default="datei")
    drucker = serializers.IntegerField(required=False, allow_null=True,
                                       help_text="Nur ziel=drucker; leer = Druckregel „Etikett“.")
    menge = serializers.CharField(required=False, allow_blank=True, max_length=40,
                                  help_text="Wert für die Variable {menge}, falls die Quelle keine liefert.")


class EtikettendruckErgebnisSerializer(serializers.Serializer):
    protokoll = serializers.IntegerField()
    etiketten = serializers.IntegerField()
    ausgabe = serializers.CharField()
    hinweise = serializers.ListField(child=serializers.CharField())
    dateiname = serializers.CharField()
    inhaltstyp = serializers.CharField()
    daten_base64 = serializers.CharField(allow_null=True, help_text="Nur ziel=datei.")
    druckauftrag = serializers.IntegerField(allow_null=True, help_text="Nur ziel=drucker.")
    druckauftrag_status = serializers.CharField(allow_null=True)


class EtikettenvorlageViewSet(_Basis, mixins.ListModelMixin, mixins.RetrieveModelMixin, mixins.CreateModelMixin,
                              mixins.UpdateModelMixin, viewsets.GenericViewSet):
    """Etikettenvorlagen. Jede inhaltliche Änderung (PATCH mit ``inhalt`` oder ``format``) erzeugt eine neue,
    unveränderliche Version. Standardvorlagen sind schreibgeschützt (409), aber kopierbar. Vorlagen werden nicht
    gelöscht, sondern mit ``aktiv=false`` deaktiviert."""
    http_method_names = ["get", "post", "patch", "head", "options"]
    pflege_aktionen = ("create", "partial_update", "update", "kopieren", "wiederherstellen")
    recht_aktionen = {"kopieren": "anlegen", "wiederherstellen": "aendern", "drucken": "anlegen",
                      "versionen": "lesen", "vorschau": "lesen", "variablen": "lesen"}
    filter_felder = {"kontext": Filter("kontext", "auswahl"), "format": Filter("format", "ganzzahl"),
                     "standard": Filter("standard", "bool"), "aktiv": Filter("aktiv", "bool")}
    suche_felder = ("name", "beschreibung")
    sortier_felder = ("name", "kontext", "geaendert_am", "version")

    def get_queryset(self):
        return (Etikettenvorlage.objects.select_related("format", "geaendert_von")
                .order_by("kontext", "-standard", "name"))

    def get_serializer_class(self):
        return EtikettenvorlageListeSerializer if self.action == "list" else EtikettenvorlageSerializer

    def perform_create(self, serializer):
        d = serializer.validated_data
        serializer.instance = S.vorlage_anlegen(
            name=d["name"], kontext=d.get("kontext", Kontext.ARTIKEL), format=d["format"], benutzer=self.request.user,
            inhalt=d.get("inhalt"), beschreibung=d.get("beschreibung", ""), kommentar=d.get("kommentar") or "Angelegt")

    def perform_update(self, serializer):
        d = dict(serializer.validated_data)
        inhalt, kommentar = d.pop("inhalt", None), d.pop("kommentar", "")
        serializer.instance, _ = S.vorlage_speichern(serializer.instance, self.request.user, inhalt=inhalt,
                                                     kommentar=kommentar or "Über die API geändert", **d)

    @extend_schema(request=inline_serializer("EtikettenvorlageKopie", {"name": serializers.CharField(required=False)}),
                   responses={201: EtikettenvorlageSerializer})
    @action(detail=True, methods=["post"])
    def kopieren(self, request, pk=None):
        """Vorlage (auch Standardvorlage) als bearbeitbare Kopie anlegen."""
        neu = S.vorlage_kopieren(self.get_object(), request.user, name=request.data.get("name"))
        return Response(EtikettenvorlageSerializer(neu).data, status=status.HTTP_201_CREATED)

    @extend_schema(responses=VorlagenVersionSerializer(many=True))
    @action(detail=True, methods=["get"])
    def versionen(self, request, pk=None):
        """Versionshistorie (neueste zuerst, unveränderlich)."""
        qs = self.get_object().versionen.select_related("erstellt_von").order_by("-version")
        seite = self.paginate_queryset(qs)
        if seite is not None:
            return self.get_paginated_response(VorlagenVersionSerializer(seite, many=True).data)
        return Response(VorlagenVersionSerializer(qs, many=True).data)

    @extend_schema(request=inline_serializer("EtikettenWiederherstellen", {"version": serializers.IntegerField()}),
                   responses=EtikettenvorlageSerializer)
    @action(detail=True, methods=["post"])
    def wiederherstellen(self, request, pk=None):
        """Inhalt einer älteren Version als neue Version übernehmen."""
        try:
            version = int(request.data.get("version"))
        except (TypeError, ValueError):
            return Response({"version": ["Ganze Zahl erforderlich."]}, status=status.HTTP_400_BAD_REQUEST)
        v, _ = S.version_wiederherstellen(self.get_object(), version, request.user)
        return Response(EtikettenvorlageSerializer(v).data)

    @extend_schema(parameters=[OpenApiParameter("art", str, enum=["svg", "pdf"], description="Standard: svg"),
                               OpenApiParameter("version", int, description="Ältere Version anzeigen")],
                   responses={(200, "image/svg+xml"): OpenApiTypes.STR, (200, "application/pdf"): OpenApiTypes.BINARY})
    @action(detail=True, methods=["get"])
    def vorschau(self, request, pk=None):
        """Vorschau mit Beispieldaten als SVG (ein Etikett) oder PDF (Seite im Format der Vorlage)."""
        v = self.get_object()
        art = request.query_params.get("art", "svg")
        version = request.query_params.get("version", "")
        if version:
            if not version.isdigit():
                return Response({"version": ["Ganze Zahl erforderlich."]}, status=status.HTTP_400_BAD_REQUEST)
            alt = v.versionen.filter(version=int(version)).first()
            if alt is None:
                return Response({"fehler": f"Version {version} existiert nicht."}, status=status.HTTP_404_NOT_FOUND)
            v.inhalt = alt.inhalt
        if art == "svg":
            svg, _ = S.vorschau_svg(v)
            return HttpResponse(svg, content_type="image/svg+xml; charset=utf-8")
        if art == "pdf":
            return HttpResponse(S.vorschau_pdf(v), content_type="application/pdf")
        return Response({"art": ["svg oder pdf."]}, status=status.HTTP_400_BAD_REQUEST)

    @extend_schema(request=EtikettendruckAnfrageSerializer, responses={201: EtikettendruckErgebnisSerializer})
    @action(detail=True, methods=["post"])
    def drucken(self, request, pk=None):
        """Etiketten erzeugen: als Datei (PDF/ZPL Base64) oder über das Druckmodul an einen Drucker. Jede Ausgabe
        wird im Etikettenprotokoll festgehalten."""
        anfrage = EtikettendruckAnfrageSerializer(data=request.data)
        anfrage.is_valid(raise_exception=True)
        d = anfrage.validated_data
        drucker = None
        if d["ziel"] == "drucker" and d.get("drucker"):
            from apps.druck.models import Drucker

            drucker = Drucker.objects.filter(pk=d["drucker"], aktiv=True).first()
            if drucker is None:
                return Response({"drucker": ["Unbekannter oder inaktiver Drucker."]},
                                status=status.HTTP_400_BAD_REQUEST)
        e = S.drucken(self.get_object(), d["ids"], request.user, anzahl=d["anzahl"],
                      startposition=d["startposition"], ausgabe=d["ausgabe"], drucker=drucker,
                      an_drucker=d["ziel"] == "drucker", menge=d.get("menge") or None)
        a = e["auftrag"]
        return Response({"protokoll": e["protokoll"].pk, "etiketten": e["etiketten"], "ausgabe": e["ausgabe"],
                         "hinweise": e["hinweise"], "dateiname": e["dateiname"], "inhaltstyp": e["inhaltstyp"],
                         "daten_base64": None if a else base64.b64encode(e["daten"]).decode("ascii"),
                         "druckauftrag": a.pk if a else None, "druckauftrag_status": a.status if a else None},
                        status=status.HTTP_201_CREATED)

    @extend_schema(responses=inline_serializer("EtikettenVariablen", {
        "variablen": serializers.DictField(child=serializers.DictField(child=serializers.CharField())),
        "symbologien": serializers.DictField(child=serializers.CharField()),
        "schema_version": serializers.IntegerField()}))
    @action(detail=False, methods=["get"])
    def variablen(self, request):
        """Katalog: Variablen je Datenkontext und unterstützte Barcode-Typen."""
        from .models import SCHEMA_VERSION

        return Response({"variablen": {str(k): v for k, v in D.VARIABLEN.items()}, "symbologien": SYMBOLOGIEN,
                         "schema_version": SCHEMA_VERSION})


# ---------------------------------------------------------------- Protokoll

class EtikettendruckSerializer(serializers.ModelSerializer):
    benutzer_name = serializers.CharField(source="benutzer.username", read_only=True, default=None)

    class Meta:
        model = Etikettendruck
        fields = ["id", "zeitpunkt", "benutzer", "benutzer_name", "vorlage", "vorlage_name", "vorlage_version",
                  "kontext", "objekte", "anzahl", "startposition", "ausgabe", "gedruckt", "druckauftrag",
                  "pruefsumme"]
        read_only_fields = fields


class EtikettenprotokollViewSet(_Basis, viewsets.ReadOnlyModelViewSet):
    """Etikettenprotokoll (wer hat wann welche Etiketten mit welcher Vorlagenversion ausgegeben) – nur lesen."""
    serializer_class = EtikettendruckSerializer
    filter_felder = {"kontext": Filter("kontext", "auswahl"), "ausgabe": Filter("ausgabe", "auswahl"),
                     "vorlage": Filter("vorlage", "ganzzahl"), "benutzer": Filter("benutzer", "ganzzahl"),
                     "gedruckt": Filter("gedruckt", "bool"),
                     "datum_von": Filter("zeitpunkt__date", "datum", "gte"),
                     "datum_bis": Filter("zeitpunkt__date", "datum", "lte")}
    suche_felder = ("vorlage_name", "objekte")
    sortier_felder = ("zeitpunkt", "anzahl")

    def get_queryset(self):
        return Etikettendruck.objects.select_related("benutzer").order_by("-zeitpunkt", "-pk")
