"""REST-API Zoll (P5 C1) unter ``/api/v1/zoll/``. Konventionen aus Feature 19: Filter/Suche/Sortierung,
Seitenaufteilung, ungültige Parameter → 400, Fachfehler → 409 ``{"fehler": ...}``.

Rechte: Zollsätze lesen = Stammdaten/lesen, anlegen und beenden = Stammdaten/**aendern** (Stammdatenpflege).
Einfuhrkalkulationen: lesen = Einkauf/lesen, ``berechnen`` (ohne Speichern) und anlegen = Einkauf/anlegen.
Kalkulationen sind Referenzwerte (kein Zollbescheid) und nach dem Speichern unveränderbar (GoBD)."""
from decimal import Decimal

from django.db.models import Prefetch
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_serializer
from rest_framework import mixins, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from apps.core.api_standard import Filter
from apps.core.permissions import ModulRecht
from apps.einkauf.models import BestellPosition, Bestellung
from apps.stammdaten.models import Artikel, Geschaeftspartner, laendercode_pruefen

from . import services
from .models import REFERENZ_HINWEIS, Einfuhrkalkulation, Einfuhrkalkulationsposition, ZollFehler, Zollsatz


class _FachfehlerMixin:
    def handle_exception(self, exc):
        if isinstance(exc, ZollFehler):
            return Response({"fehler": str(exc)}, status=status.HTTP_409_CONFLICT)
        return super().handle_exception(exc)


# ---------------------------------------------------------------- Zollsätze

class ZollsatzSerializer(serializers.ModelSerializer):
    status = serializers.SerializerMethodField()

    class Meta:
        model = Zollsatz
        fields = ["id", "warennummer", "ursprungsland", "drittlandszollsatz", "praeferenzzollsatz", "eust_satz",
                  "gueltig_ab", "gueltig_bis", "status", "quelle", "bemerkung", "erfasst_von", "erfasst_am",
                  "geaendert_am"]
        read_only_fields = fields

    def get_status(self, obj) -> str:
        return services.status(obj)


@extend_schema_serializer(component_name="ZollsatzAnlegen")
class ZollsatzAnlegenSerializer(serializers.Serializer):
    """Neuer Satz. Gibt es für Warennummer/Land schon Sätze, beginnt er frühestens heute und beendet den laufenden
    Satz am Vortag (keine Rückwirkung)."""
    warennummer = serializers.CharField(max_length=13, help_text="2–10 Ziffern (Präfix gilt für alle Unterpositionen).")
    ursprungsland = serializers.CharField(max_length=2, required=False, allow_blank=True, default="",
                                          help_text="ISO-Code; leer = alle Drittländer (erga omnes).")
    drittlandszollsatz = serializers.DecimalField(max_digits=6, decimal_places=3, min_value=0)
    praeferenzzollsatz = serializers.DecimalField(max_digits=6, decimal_places=3, min_value=0, required=False,
                                                  allow_null=True)
    eust_satz = serializers.DecimalField(max_digits=5, decimal_places=2, min_value=0, required=False, default=19)
    gueltig_ab = serializers.DateField()
    gueltig_bis = serializers.DateField(required=False, allow_null=True)
    quelle = serializers.CharField(max_length=200, required=False, allow_blank=True, default="")
    bemerkung = serializers.CharField(max_length=300, required=False, allow_blank=True, default="")


class ZollsatzBeendenSerializer(serializers.Serializer):
    gueltig_bis = serializers.DateField(help_text="Frühestens gestern (keine Rückwirkung).")


class ZollsatzViewSet(_FachfehlerMixin, mixins.CreateModelMixin, viewsets.ReadOnlyModelViewSet):
    """Zollsätze je Warennummer/Ursprungsland mit Gültigkeitszeitraum (Referenzwerte, keine EZT-Abfrage)."""
    permission_classes = [ModulRecht]
    modul_code = "stammdaten"
    recht_aktionen = {"create": "aendern", "beenden": "aendern", "finden": "lesen"}
    http_method_names = ["get", "post", "head", "options"]
    queryset = Zollsatz.objects.all()
    filter_felder = {"warennummer": Filter("warennummer", "text", "startswith",
                                           beschreibung="Warennummer beginnt mit …"),
                     "ursprungsland": Filter("ursprungsland", "text"),
                     "gueltig_am": Filter(typ="datum", methode="filter_gueltig_am",
                                          beschreibung="Nur Sätze, die an diesem Tag gelten.")}
    suche_felder = ("warennummer", "quelle", "bemerkung")
    sortier_felder = ("warennummer", "ursprungsland", "gueltig_ab")

    def filter_gueltig_am(self, qs, wert):
        from django.db.models import Q
        return qs.filter(Q(gueltig_bis__isnull=True) | Q(gueltig_bis__gte=wert), gueltig_ab__lte=wert)

    def get_queryset(self):
        return super().get_queryset().order_by("warennummer", "ursprungsland", "-gueltig_ab")

    def get_serializer_class(self):
        if self.action == "create":
            return ZollsatzAnlegenSerializer
        if self.action == "beenden":
            return ZollsatzBeendenSerializer
        return ZollsatzSerializer

    @extend_schema(request=ZollsatzAnlegenSerializer, responses={201: ZollsatzSerializer})
    def create(self, request, *args, **kwargs):
        ser = ZollsatzAnlegenSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        satz = services.satz_anlegen(ser.validated_data, request.user)
        return Response(ZollsatzSerializer(satz).data, status=status.HTTP_201_CREATED)

    @extend_schema(request=ZollsatzBeendenSerializer, responses={200: ZollsatzSerializer})
    @action(detail=True, methods=["post"])
    def beenden(self, request, pk=None):
        ser = ZollsatzBeendenSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        satz = services.satz_beenden(self.get_object(), ser.validated_data["gueltig_bis"])
        return Response(ZollsatzSerializer(satz).data)

    @extend_schema(parameters=[
        OpenApiParameter("warennummer", OpenApiTypes.STR, required=True, description="Zolltarifnummer (8/10-stellig)."),
        OpenApiParameter("ursprungsland", OpenApiTypes.STR, description="ISO-Code des Ursprungslands."),
        OpenApiParameter("stichtag", OpenApiTypes.DATE, description="Standard: heute.")],
        responses={200: ZollsatzSerializer})
    @action(detail=False, methods=["get"])
    def finden(self, request):
        """Wirksamen Satz ermitteln (längster Präfix, landesspezifisch vor erga omnes)."""
        nummer = request.query_params.get("warennummer", "")
        stichtag = None
        if request.query_params.get("stichtag"):
            try:
                stichtag = serializers.DateField().to_internal_value(request.query_params["stichtag"])
            except ValidationError:
                raise ValidationError({"stichtag": "Ungültiges Datum (JJJJ-MM-TT)."}) from None
        if not nummer:
            raise ValidationError({"warennummer": "Pflichtparameter."})
        satz = services.satz_finden(nummer, request.query_params.get("ursprungsland", ""), stichtag)
        if not satz:
            return Response({"fehler": "Kein gültiger Zollsatz gefunden."}, status=status.HTTP_404_NOT_FOUND)
        return Response(ZollsatzSerializer(satz).data)


# ---------------------------------------------------------------- Einfuhrkalkulation

class KalkulationspositionSerializer(serializers.ModelSerializer):
    artikelnummer = serializers.CharField(source="artikel.artikelnummer", read_only=True, default=None)

    class Meta:
        model = Einfuhrkalkulationsposition
        fields = ["id", "position", "artikel", "artikelnummer", "bestellposition", "bezeichnung", "menge",
                  "warenwert", "warenwert_eur", "bruttogewicht_kg", "warennummer", "ursprungsland", "praeferenz",
                  "zollsatz", "zollsatz_manuell", "zollsatz_prozent", "eust_satz", "anteil_fracht_grenze",
                  "anteil_versicherung", "anteil_fracht_inland", "anteil_nebenkosten", "zollwert", "zoll",
                  "eust_bemessung", "eust", "einstandswert", "einstandspreis"]
        read_only_fields = fields


class EinfuhrkalkulationListeSerializer(serializers.ModelSerializer):
    nummer = serializers.CharField(read_only=True)
    bestellnummer = serializers.CharField(source="bestellung.nummer", read_only=True, default=None)
    lieferant_name = serializers.CharField(source="lieferant.name", read_only=True, default=None)

    class Meta:
        model = Einfuhrkalkulation
        fields = ["id", "nummer", "bezeichnung", "bestellung", "bestellnummer", "lieferant", "lieferant_name",
                  "stichtag", "waehrung", "kurs", "aufteilung", "fracht_grenze", "versicherung", "fracht_inland",
                  "nebenkosten", "warenwert_eur", "zollwert", "zoll", "eust_bemessung", "eust", "einstandswert",
                  "referenzwert", "erstellt_von", "erstellt_am"]
        read_only_fields = fields


class EinfuhrkalkulationSerializer(EinfuhrkalkulationListeSerializer):
    hinweis = serializers.CharField(read_only=True)
    positionen = KalkulationspositionSerializer(many=True, read_only=True)

    class Meta(EinfuhrkalkulationListeSerializer.Meta):
        fields = EinfuhrkalkulationListeSerializer.Meta.fields + ["bemerkung", "hinweis", "positionen"]
        read_only_fields = fields


class PosEingabeSerializer(serializers.Serializer):
    artikel = serializers.PrimaryKeyRelatedField(queryset=Artikel.objects, required=False, allow_null=True,
                                                 help_text="Fehlende Zollangaben werden aus dem Artikel übernommen.")
    bestellposition = serializers.PrimaryKeyRelatedField(queryset=BestellPosition.objects, required=False,
                                                         allow_null=True)
    bezeichnung = serializers.CharField(max_length=200, required=False, allow_blank=True, default="")
    menge = serializers.DecimalField(max_digits=14, decimal_places=3, min_value=Decimal("0.001"))
    warenwert = serializers.DecimalField(max_digits=14, decimal_places=2, min_value=0,
                                         help_text="Gesamtwert der Position in Rechnungswährung.")
    warennummer = serializers.CharField(max_length=13, required=False, allow_blank=True)
    ursprungsland = serializers.CharField(max_length=2, required=False, allow_blank=True)
    praeferenzberechtigt = serializers.BooleanField(required=False, allow_null=True, default=None)
    bruttogewicht_kg = serializers.DecimalField(max_digits=14, decimal_places=3, required=False, allow_null=True,
                                                help_text="Gesamtgewicht der Position (für Aufteilung nach Gewicht).")
    zollsatz_manuell = serializers.DecimalField(max_digits=6, decimal_places=3, min_value=0, required=False,
                                                allow_null=True, help_text="Überschreibt die Stammdaten (z. B. vZTA).")

    def validate_ursprungsland(self, wert):
        wert = (wert or "").upper()
        if wert:
            try:
                laendercode_pruefen(wert)
            except Exception as exc:
                raise serializers.ValidationError(" ".join(getattr(exc, "messages", [str(exc)]))) from None
        return wert


@extend_schema_serializer(component_name="EinfuhrkalkulationEingabe")
class KalkulationEingabeSerializer(serializers.Serializer):
    """Ohne ``positionen`` werden mit ``bestellung`` alle Bestellpositionen übernommen."""
    bestellung = serializers.PrimaryKeyRelatedField(queryset=Bestellung.objects.select_related("lieferant"),
                                                    required=False, allow_null=True)
    lieferant = serializers.PrimaryKeyRelatedField(queryset=Geschaeftspartner.objects, required=False,
                                                   allow_null=True)
    bezeichnung = serializers.CharField(max_length=200, required=False, allow_blank=True, default="")
    bemerkung = serializers.CharField(required=False, allow_blank=True, default="")
    stichtag = serializers.DateField(required=False, allow_null=True, help_text="Stichtag der Zollsätze; Standard heute.")
    waehrung = serializers.CharField(max_length=3, required=False, default="EUR")
    kurs = serializers.DecimalField(max_digits=12, decimal_places=6, required=False, default=Decimal(1),
                                    min_value=Decimal("0.000001"), help_text="Fremdwährung je 1 EUR.")
    aufteilung = serializers.ChoiceField(choices=Einfuhrkalkulation.Aufteilung.choices, required=False,
                                         default=Einfuhrkalkulation.Aufteilung.WERT)
    fracht_grenze = serializers.DecimalField(max_digits=14, decimal_places=2, min_value=0, required=False, default=0)
    versicherung = serializers.DecimalField(max_digits=14, decimal_places=2, min_value=0, required=False, default=0)
    fracht_inland = serializers.DecimalField(max_digits=14, decimal_places=2, min_value=0, required=False, default=0)
    nebenkosten = serializers.DecimalField(max_digits=14, decimal_places=2, min_value=0, required=False, default=0)
    positionen = PosEingabeSerializer(many=True, required=False)

    def validate(self, d):
        if not d.get("positionen") and not d.get("bestellung"):
            raise serializers.ValidationError("Bitte „positionen“ oder „bestellung“ angeben.")
        return d


class BerechnungPositionSerializer(serializers.Serializer):
    position = serializers.IntegerField()
    bezeichnung = serializers.CharField()
    warennummer = serializers.CharField()
    ursprungsland = serializers.CharField()
    zollsatz = serializers.IntegerField(allow_null=True)
    zollsatz_prozent = serializers.DecimalField(max_digits=6, decimal_places=3)
    praeferenz = serializers.BooleanField()
    eust_satz = serializers.DecimalField(max_digits=5, decimal_places=2)
    warenwert_eur = serializers.DecimalField(max_digits=14, decimal_places=2)
    zollwert = serializers.DecimalField(max_digits=14, decimal_places=2)
    zoll = serializers.DecimalField(max_digits=14, decimal_places=2)
    eust_bemessung = serializers.DecimalField(max_digits=14, decimal_places=2)
    eust = serializers.DecimalField(max_digits=14, decimal_places=2)
    einstandswert = serializers.DecimalField(max_digits=14, decimal_places=2)
    einstandspreis = serializers.DecimalField(max_digits=14, decimal_places=4)


class BerechnungSummenSerializer(serializers.Serializer):
    warenwert_eur = serializers.DecimalField(max_digits=14, decimal_places=2)
    zollwert = serializers.DecimalField(max_digits=14, decimal_places=2)
    zoll = serializers.DecimalField(max_digits=14, decimal_places=2)
    eust_bemessung = serializers.DecimalField(max_digits=14, decimal_places=2)
    eust = serializers.DecimalField(max_digits=14, decimal_places=2)
    einstandswert = serializers.DecimalField(max_digits=14, decimal_places=2)


class BerechnungSerializer(serializers.Serializer):
    referenzwert = serializers.BooleanField()
    hinweis = serializers.CharField()
    stichtag = serializers.DateField()
    hinweise = serializers.ListField(child=serializers.CharField())
    summen = BerechnungSummenSerializer()
    positionen = BerechnungPositionSerializer(many=True)


def _eingaben(daten):
    """API-Eingabe → ``PosEingabe``; fehlende Zollangaben aus dem Artikel, ohne Positionen aus der Bestellung."""
    if not daten.get("positionen"):
        return services.eingaben_aus_bestellung(daten["bestellung"])
    eingaben = []
    for i, z in enumerate(daten["positionen"], start=1):
        a = z.get("artikel")
        basis = services.eingabe_aus_artikel(a, z["menge"], z["warenwert"]) if a else None
        werte = {
            "bezeichnung": z.get("bezeichnung") or (basis.bezeichnung if basis else f"Position {i}"),
            "menge": z["menge"], "warenwert": z["warenwert"], "artikel": a,
            "bestellposition": z.get("bestellposition"),
            "warennummer": (z.get("warennummer") or (basis.warennummer if basis else "")).replace(" ", ""),
            "ursprungsland": z.get("ursprungsland") or (basis.ursprungsland if basis else ""),
            "praeferenzberechtigt": z["praeferenzberechtigt"] if z.get("praeferenzberechtigt") is not None
            else bool(basis and basis.praeferenzberechtigt),
            "bruttogewicht_kg": z.get("bruttogewicht_kg") or (basis.bruttogewicht_kg if basis else None),
            "zollsatz_manuell": z.get("zollsatz_manuell"),
        }
        eingaben.append(services.PosEingabe(**werte))
    return eingaben


def _parameter(d):
    return {k: d[k] for k in ("fracht_grenze", "versicherung", "fracht_inland", "nebenkosten", "kurs", "aufteilung")
            } | {"stichtag": d.get("stichtag")}


class EinfuhrkalkulationViewSet(_FachfehlerMixin, mixins.CreateModelMixin, viewsets.ReadOnlyModelViewSet):
    """Einfuhr-Referenzkalkulationen (Zollwert, Zoll, EUSt, Einstandspreis). Kein Ändern/Löschen (GoBD)."""
    permission_classes = [ModulRecht]
    modul_code = "einkauf"
    recht_aktionen = {"berechnen": "anlegen"}
    http_method_names = ["get", "post", "head", "options"]
    queryset = Einfuhrkalkulation.objects.select_related("bestellung", "lieferant")
    filter_felder = {"bestellung": Filter("bestellung", "ganzzahl"), "lieferant": Filter("lieferant", "ganzzahl"),
                     "artikel": Filter("positionen__artikel", "ganzzahl",
                                       beschreibung="Kalkulationen mit diesem Artikel."),
                     "stichtag_von": Filter("stichtag", "datum", "gte"),
                     "stichtag_bis": Filter("stichtag", "datum", "lte")}
    suche_felder = ("bezeichnung", "bestellung__nummer", "lieferant__name")
    sortier_felder = ("erstellt_am", "stichtag", "einstandswert")

    def get_queryset(self):
        qs = super().get_queryset().order_by("-erstellt_am", "-pk")
        if self.action == "retrieve":
            qs = qs.prefetch_related(Prefetch("positionen",
                                              Einfuhrkalkulationsposition.objects.select_related("artikel")))
        return qs.distinct() if "artikel" in self.request.query_params else qs

    def get_serializer_class(self):
        if self.action in ("create", "berechnen"):
            return KalkulationEingabeSerializer
        if self.action == "list":
            return EinfuhrkalkulationListeSerializer
        return EinfuhrkalkulationSerializer

    def _eingabe(self, request):
        ser = KalkulationEingabeSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        return ser.validated_data

    @extend_schema(request=KalkulationEingabeSerializer, responses={201: EinfuhrkalkulationSerializer})
    def create(self, request, *args, **kwargs):
        d = self._eingabe(request)
        kalk = services.kalkulation_speichern(
            _eingaben(d), benutzer=request.user, bestellung=d.get("bestellung"), lieferant=d.get("lieferant"),
            bezeichnung=d["bezeichnung"], bemerkung=d["bemerkung"], waehrung=d["waehrung"], **_parameter(d))
        kalk = self.get_queryset().prefetch_related("positionen__artikel").get(pk=kalk.pk)
        return Response(EinfuhrkalkulationSerializer(kalk).data, status=status.HTTP_201_CREATED)

    @extend_schema(request=KalkulationEingabeSerializer, responses={200: BerechnungSerializer})
    @action(detail=False, methods=["post"])
    def berechnen(self, request):
        """Rechnet ohne zu speichern (Vorschau)."""
        d = self._eingabe(request)
        lieferant = d.get("lieferant") or (d["bestellung"].lieferant if d.get("bestellung") else None)
        erg = services.berechnen(_eingaben(d), lieferant=lieferant, **_parameter(d))
        positionen = [{
            "position": z["position"], "bezeichnung": z["eingabe"].bezeichnung,
            "warennummer": z["eingabe"].warennummer or "", "ursprungsland": z["eingabe"].ursprungsland or "",
            "zollsatz": z["zollsatz"].pk if z["zollsatz"] else None, "zollsatz_prozent": z["satz"],
            "praeferenz": z["praeferenz"], "eust_satz": z["eust_satz"],
            **{k: z[k] for k in ("warenwert_eur", "zollwert", "zoll", "eust_bemessung", "eust", "einstandswert",
                                 "einstandspreis")}} for z in erg["positionen"]]
        return Response(BerechnungSerializer({
            "referenzwert": True, "hinweis": REFERENZ_HINWEIS, "stichtag": erg["stichtag"],
            "hinweise": erg["hinweise"], "summen": erg["summen"], "positionen": positionen}).data)
