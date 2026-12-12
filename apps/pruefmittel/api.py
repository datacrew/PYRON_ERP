"""REST-API Prüfmittel & QS-Dokumentation (P5 E6) unter ``/api/v1/pruefmittel/``. Konventionen aus Feature 19:
Filter/Suche/Sortierung, Seitenaufteilung, ungültige Parameter → 400, Fachfehler → 409 ``{"fehler": ...}``.

Rechte (Modul ``pruefmittel``): lesen = alles ansehen und PDFs; anlegen = Kalibrierung erfassen, 8D-Report und
Erstmusterprüfbericht anlegen; aendern = Prüfmittel pflegen, 8D bearbeiten/Stufe vor und zurück, EMPB-Kopf und
Merkmale pflegen, Fälligkeitsprüfung; freigeben = 8D abschließen, EMPB entscheiden, sperren/entsperren;
loeschen = ausmustern, stornieren. Kalibriernachweise, abgeschlossene Berichte und das Protokoll sind unveränderbar."""
from django.db import transaction
from django.http import HttpResponse
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema, extend_schema_serializer
from rest_framework import mixins, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.api_standard import Filter
from apps.core.permissions import ModulRecht, hat_recht

from . import pdf, services
from .models import AchtDReport, EmpbMerkmal, Erstmusterbericht, Kalibrierung, PMFehler, PMProtokoll, Pruefmittel

MODUL = "pruefmittel"
PDF_SCHEMA = {(200, "application/pdf"): OpenApiTypes.BINARY}


class _FachfehlerMixin:
    def handle_exception(self, exc):
        if isinstance(exc, PMFehler):
            return Response({"fehler": str(exc)}, status=status.HTTP_409_CONFLICT)
        return super().handle_exception(exc)


def _pdf(inhalt, dateiname):
    antwort = HttpResponse(inhalt, content_type="application/pdf")
    antwort["Content-Disposition"] = f'attachment; filename="{dateiname}"'
    return antwort


# ------------------------------------------------------------------ Serializer

class PruefmittelSerializer(serializers.ModelSerializer):
    ampel = serializers.CharField(source="ampel_heute", read_only=True,
                                  help_text="ok · bald · ueberfaellig · gesperrt · ausgemustert")

    class Meta:
        model = Pruefmittel
        fields = ["id", "nummer", "bezeichnung", "art", "hersteller", "typ", "seriennummer", "messbereich",
                  "standort", "verantwortlich", "intervall_monate", "warn_tage", "extern", "status", "sperrgrund",
                  "letzte_kalibrierung", "naechste_faelligkeit", "ampel", "bemerkung", "erstellt_am", "geaendert_am"]
        read_only_fields = ["status", "sperrgrund", "letzte_kalibrierung", "erstellt_am", "geaendert_am"]
        extra_kwargs = {"nummer": {"required": False, "allow_blank": True,
                                   "help_text": "Leer = Vergabe aus dem Nummernkreis PRUEFMITTEL."}}

    def validate(self, attrs):
        attrs = super().validate(attrs)
        if self.instance is not None:
            if "nummer" in attrs and attrs["nummer"] != self.instance.nummer:
                raise serializers.ValidationError({"nummer": "Die Prüfmittelnummer kann nicht geändert werden."})
            if "naechste_faelligkeit" in attrs and self.instance.letzte_kalibrierung:
                raise serializers.ValidationError({"naechste_faelligkeit": "Ergibt sich aus der Kalibrierung."})
        return attrs


class KalibrierungSerializer(serializers.ModelSerializer):
    pruefmittel_nummer = serializers.CharField(source="pruefmittel.nummer", read_only=True)
    nachweis_ok = serializers.BooleanField(read_only=True, allow_null=True)

    class Meta:
        model = Kalibrierung
        fields = ["id", "nummer", "pruefmittel", "pruefmittel_nummer", "datum", "ergebnis", "durchgefuehrt_von",
                  "zertifikat_nr", "normal", "messwerte", "bemerkung", "naechste_faelligkeit", "benutzer",
                  "erfasst_am", "nachweis_pruefsumme", "nachweis_ok"]
        read_only_fields = fields


@extend_schema_serializer(component_name="PMKalibrieren")
class KalibrierenSerializer(serializers.Serializer):
    datum = serializers.DateField(required=False, allow_null=True, default=None)
    ergebnis = serializers.ChoiceField(choices=Kalibrierung.Ergebnis.choices)
    durchgefuehrt_von = serializers.CharField(max_length=150)
    zertifikat_nr = serializers.CharField(max_length=80, required=False, allow_blank=True, default="")
    normal = serializers.CharField(max_length=150, required=False, allow_blank=True, default="")
    messwerte = serializers.CharField(required=False, allow_blank=True, default="")
    bemerkung = serializers.CharField(required=False, allow_blank=True, default="")


@extend_schema_serializer(component_name="PMGrund")
class GrundSerializer(serializers.Serializer):
    grund = serializers.CharField(max_length=300)


@extend_schema_serializer(component_name="PMFaelligkeitErgebnis")
class FaelligkeitErgebnisSerializer(serializers.Serializer):
    geprueft = serializers.IntegerField()
    gesperrt = serializers.ListField(child=serializers.CharField())
    bald = serializers.ListField(child=serializers.CharField())
    meldung = serializers.CharField()


class AchtDSerializer(serializers.ModelSerializer):
    abweichung_nummer = serializers.CharField(source="abweichung.nummer", read_only=True, default=None)
    rueckgabe_nummer = serializers.CharField(source="rueckgabe.nummer", read_only=True, default=None)
    nachweis_ok = serializers.BooleanField(read_only=True, allow_null=True)
    fehlende_pflichtfelder = serializers.SerializerMethodField()

    class Meta:
        model = AchtDReport
        fields = ["id", "nummer", "titel", "art", "status", "abweichung", "abweichung_nummer", "rueckgabe",
                  "rueckgabe_nummer", "partner", "artikel", "referenz", "teamleiter", "eroeffnet_am", "zieltermin",
                  *services.ACHTD_TEXTFELDER, "fehlende_pflichtfelder", "abgeschlossen_am", "abgeschlossen_von",
                  "stornogrund", "nachweis_pruefsumme", "nachweis_ok", "erstellt_von", "erstellt_am"]
        read_only_fields = ["nummer", "status", "eroeffnet_am", "abgeschlossen_am", "abgeschlossen_von",
                            "stornogrund", "nachweis_pruefsumme", "erstellt_von", "erstellt_am"]
        extra_kwargs = {"titel": {"required": False, "allow_blank": True}}

    def get_fehlende_pflichtfelder(self, obj) -> list[str]:
        return [str(f) for f in obj.fehlende_pflichtfelder()] if obj.ist_offen else []

    def validate(self, attrs):
        attrs = super().validate(attrs)
        if self.instance is not None and ({"abweichung", "rueckgabe"} & set(attrs)):
            raise serializers.ValidationError("Die Reklamationsverknüpfung wird beim Anlegen festgelegt.")
        return attrs


class EmpbMerkmalSerializer(serializers.ModelSerializer):
    untergrenze = serializers.DecimalField(max_digits=16, decimal_places=4, read_only=True, allow_null=True)
    obergrenze = serializers.DecimalField(max_digits=16, decimal_places=4, read_only=True, allow_null=True)
    ergebnis = serializers.ChoiceField(choices=EmpbMerkmal.Ergebnis.choices, required=False,
                                       help_text="Nur bei attributiven Merkmalen; messende werden automatisch "
                                                 "gegen Soll ± Toleranz bewertet.")

    class Meta:
        model = EmpbMerkmal
        fields = ["id", "bericht", "position", "merkmal", "art", "sollwert", "toleranz_unten", "toleranz_oben",
                  "untergrenze", "obergrenze", "einheit", "vorgabe", "istwert", "befund", "pruefmittel", "ergebnis"]
        read_only_fields = ["bericht"]
        extra_kwargs = {"position": {"required": False}}


class EmpbSerializer(serializers.ModelSerializer):
    merkmale = EmpbMerkmalSerializer(many=True, read_only=True)
    nachweis_ok = serializers.BooleanField(read_only=True, allow_null=True)

    class Meta:
        model = Erstmusterbericht
        fields = ["id", "nummer", *services.EMPB_KOPFFELDER, "status", "entscheidung", "begruendung",
                  "abgeschlossen_am", "abgeschlossen_von", "stornogrund", "nachweis_pruefsumme", "nachweis_ok",
                  "merkmale", "erstellt_von", "erstellt_am"]
        read_only_fields = ["nummer", "status", "entscheidung", "begruendung", "abgeschlossen_am",
                            "abgeschlossen_von", "stornogrund", "nachweis_pruefsumme", "erstellt_von", "erstellt_am"]


@extend_schema_serializer(component_name="PMEmpbEntscheidung")
class EntscheidungSerializer(serializers.Serializer):
    entscheidung = serializers.ChoiceField(choices=Erstmusterbericht.Entscheidung.choices)
    begruendung = serializers.CharField(required=False, allow_blank=True, default="")


class PMProtokollSerializer(serializers.ModelSerializer):
    class Meta:
        model = PMProtokoll
        fields = ["id", "aktion", "pruefmittel", "achtd", "empb", "bezug", "text", "benutzer", "zeitpunkt"]
        read_only_fields = fields


# ------------------------------------------------------------------ ViewSets

class PruefmittelViewSet(_FachfehlerMixin, mixins.CreateModelMixin, mixins.UpdateModelMixin,
                         viewsets.ReadOnlyModelViewSet):
    """Prüfmittel mit Kalibrierintervall, Fälligkeit (Ampel) und Sperrstatus."""
    permission_classes = [ModulRecht]
    modul_code = MODUL
    recht_aktionen = {"create": "aendern", "kalibrieren": "anlegen", "sperren": "freigeben",
                      "entsperren": "freigeben", "ausmustern": "loeschen", "faelligkeit": "aendern",
                      "kalibrierungen": "lesen"}
    serializer_class = PruefmittelSerializer
    queryset = Pruefmittel.objects.all()
    filter_felder = {"status": Filter("status", "auswahl"), "art": Filter("art", "auswahl"),
                     "extern": Filter("extern", "bool"), "verantwortlich": Filter("verantwortlich", "ganzzahl"),
                     "faellig_bis": Filter("naechste_faelligkeit", "datum", "lte")}
    suche_felder = ("nummer", "bezeichnung", "seriennummer", "standort")
    sortier_felder = ("nummer", "bezeichnung", "naechste_faelligkeit", "letzte_kalibrierung")

    def create(self, request, *args, **kwargs):
        ser = PruefmittelSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        pm = services.pruefmittel_anlegen(benutzer=request.user, **ser.validated_data)
        return Response(PruefmittelSerializer(pm).data, status=status.HTTP_201_CREATED)

    def perform_update(self, serializer):
        with transaction.atomic():
            services.pruefmittel_geaendert(serializer.instance, sorted(serializer.validated_data),
                                           benutzer=self.request.user)
            serializer.save()

    @extend_schema(request=KalibrierenSerializer, responses={201: KalibrierungSerializer})
    @action(detail=True, methods=["post"])
    def kalibrieren(self, request, pk=None):
        """Kalibriernachweis erfassen (unveränderbar); „NIO“ sperrt, „IO“/„IO_JUSTIERT“ hebt eine Sperre auf."""
        ser = KalibrierenSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        k = services.kalibrieren(self.get_object(), benutzer=request.user, **ser.validated_data)
        return Response(KalibrierungSerializer(k).data, status=status.HTTP_201_CREATED)

    @extend_schema(responses={200: KalibrierungSerializer(many=True)})
    @action(detail=True, methods=["get"])
    def kalibrierungen(self, request, pk=None):
        qs = self.get_object().kalibrierungen.select_related("pruefmittel")
        return Response(KalibrierungSerializer(qs, many=True).data)

    @extend_schema(request=GrundSerializer, responses={200: PruefmittelSerializer})
    @action(detail=True, methods=["post"])
    def sperren(self, request, pk=None):
        ser = GrundSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        pm = services.sperren(self.get_object(), ser.validated_data["grund"], benutzer=request.user)
        return Response(PruefmittelSerializer(pm).data)

    @extend_schema(request=None, responses={200: PruefmittelSerializer})
    @action(detail=True, methods=["post"])
    def entsperren(self, request, pk=None):
        return Response(PruefmittelSerializer(services.entsperren(self.get_object(), benutzer=request.user)).data)

    @extend_schema(request=GrundSerializer, responses={200: PruefmittelSerializer})
    @action(detail=True, methods=["post"])
    def ausmustern(self, request, pk=None):
        ser = GrundSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        pm = services.ausmustern(self.get_object(), ser.validated_data["grund"], benutzer=request.user)
        return Response(PruefmittelSerializer(pm).data)

    @extend_schema(request=None, responses={200: FaelligkeitErgebnisSerializer})
    @action(detail=False, methods=["post"])
    def faelligkeit(self, request):
        """Fälligkeitsprüfung sofort ausführen (sperrt überfällige aktive Prüfmittel)."""
        erg = services.faelligkeiten_pruefen(benutzer=request.user)
        return Response({**erg.als_dict(), "meldung": erg.meldung})


class KalibrierungViewSet(viewsets.ReadOnlyModelViewSet):
    """Kalibriernachweise (unveränderbar, SHA-256). Erfassen über ``pruefmittel/{id}/kalibrieren/``."""
    permission_classes = [ModulRecht]
    modul_code = MODUL
    recht_aktionen = {"pdf": "lesen"}
    serializer_class = KalibrierungSerializer
    queryset = Kalibrierung.objects.select_related("pruefmittel")
    filter_felder = {"pruefmittel": Filter("pruefmittel", "ganzzahl"), "ergebnis": Filter("ergebnis", "auswahl"),
                     "datum_ab": Filter("datum", "datum", "gte"), "datum_bis": Filter("datum", "datum", "lte")}
    suche_felder = ("nummer", "zertifikat_nr", "durchgefuehrt_von")
    sortier_felder = ("datum", "nummer")

    @extend_schema(responses=PDF_SCHEMA)
    @action(detail=True, methods=["get"])
    def pdf(self, request, pk=None):
        k = self.get_object()
        return _pdf(pdf.kalibrierung_pdf(k), f"Kalibriernachweis_{k.nummer}.pdf")


class AchtDViewSet(_FachfehlerMixin, mixins.CreateModelMixin, mixins.UpdateModelMixin,
                   viewsets.ReadOnlyModelViewSet):
    """8D-Reports (D1–D8) mit Statuskette; verknüpfbar mit Lieferanten- (``abweichung``) und Kundenreklamation
    (``rueckgabe``)."""
    permission_classes = [ModulRecht]
    modul_code = MODUL
    recht_aktionen = {"create": "anlegen", "weiter": "aendern", "zurueck": "aendern", "abschliessen": "freigeben",
                      "stornieren": "loeschen", "pdf": "lesen"}
    serializer_class = AchtDSerializer
    queryset = AchtDReport.objects.select_related("abweichung", "rueckgabe")
    filter_felder = {"status": Filter("status", "auswahl"), "art": Filter("art", "auswahl"),
                     "partner": Filter("partner", "ganzzahl"), "artikel": Filter("artikel", "ganzzahl"),
                     "abweichung": Filter("abweichung", "ganzzahl"), "rueckgabe": Filter("rueckgabe", "ganzzahl"),
                     "ziel_bis": Filter("zieltermin", "datum", "lte")}
    suche_felder = ("nummer", "titel", "referenz")
    sortier_felder = ("nummer", "eroeffnet_am", "zieltermin")

    def create(self, request, *args, **kwargs):
        ser = AchtDSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        d = dict(ser.validated_data)
        r = services.achtd_anlegen(benutzer=request.user, abweichung=d.pop("abweichung", None),
                                   rueckgabe=d.pop("rueckgabe", None), **d)
        return Response(AchtDSerializer(r).data, status=status.HTTP_201_CREATED)

    def update(self, request, *args, **kwargs):
        r = self.get_object()
        ser = AchtDSerializer(r, data=request.data, partial=kwargs.get("partial", False))
        ser.is_valid(raise_exception=True)
        r = services.achtd_bearbeiten(r, ser.validated_data, benutzer=request.user)
        return Response(AchtDSerializer(r).data)

    def _schritt(self, funktion):
        funktion(self.get_object(), benutzer=self.request.user)
        return Response(AchtDSerializer(self.get_queryset().get(pk=self.kwargs["pk"])).data)

    @extend_schema(request=None, responses={200: AchtDSerializer})
    @action(detail=True, methods=["post"])
    def weiter(self, request, pk=None):
        """Nächste Stufe (Pflichtfelder der aktuellen Stufe müssen gefüllt sein)."""
        return self._schritt(services.achtd_weiter)

    @extend_schema(request=None, responses={200: AchtDSerializer})
    @action(detail=True, methods=["post"])
    def zurueck(self, request, pk=None):
        return self._schritt(services.achtd_zurueck)

    @extend_schema(request=None, responses={200: AchtDSerializer})
    @action(detail=True, methods=["post"])
    def abschliessen(self, request, pk=None):
        """Abschluss auf D8: Report wird mit SHA-256 festgeschrieben (danach unveränderbar)."""
        return self._schritt(services.achtd_abschliessen)

    @extend_schema(request=GrundSerializer, responses={200: AchtDSerializer})
    @action(detail=True, methods=["post"])
    def stornieren(self, request, pk=None):
        ser = GrundSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        r = services.achtd_stornieren(self.get_object(), ser.validated_data["grund"], benutzer=request.user)
        return Response(AchtDSerializer(r).data)

    @extend_schema(responses=PDF_SCHEMA)
    @action(detail=True, methods=["get"])
    def pdf(self, request, pk=None):
        r = self.get_object()
        return _pdf(pdf.achtd_pdf(r), f"8D-Report_{r.nummer}.pdf")


class EmpbViewSet(_FachfehlerMixin, mixins.CreateModelMixin, mixins.UpdateModelMixin,
                  viewsets.ReadOnlyModelViewSet):
    """Erstmusterprüfberichte mit Merkmalen und Entscheidung (freigegeben / bedingt / abgelehnt)."""
    permission_classes = [ModulRecht]
    modul_code = MODUL
    recht_aktionen = {"create": "anlegen", "merkmal": "aendern", "abschliessen": "freigeben",
                      "stornieren": "loeschen", "pdf": "lesen"}
    serializer_class = EmpbSerializer
    queryset = Erstmusterbericht.objects.prefetch_related("merkmale")
    filter_felder = {"status": Filter("status", "auswahl"), "entscheidung": Filter("entscheidung", "auswahl"),
                     "richtung": Filter("richtung", "auswahl"), "artikel": Filter("artikel", "ganzzahl"),
                     "partner": Filter("partner", "ganzzahl"), "abweichung": Filter("abweichung", "ganzzahl")}
    suche_felder = ("nummer", "zeichnung", "los")
    sortier_felder = ("nummer", "pruef_datum")

    def create(self, request, *args, **kwargs):
        ser = EmpbSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        b = services.empb_anlegen(benutzer=request.user, **ser.validated_data)
        return Response(EmpbSerializer(b).data, status=status.HTTP_201_CREATED)

    def update(self, request, *args, **kwargs):
        b = self.get_object()
        ser = EmpbSerializer(b, data=request.data, partial=kwargs.get("partial", False))
        ser.is_valid(raise_exception=True)
        services.empb_bearbeiten(b, ser.validated_data, benutzer=request.user)
        return Response(EmpbSerializer(self.get_queryset().get(pk=b.pk)).data)

    @extend_schema(request=EmpbMerkmalSerializer, responses={201: EmpbMerkmalSerializer})
    @action(detail=True, methods=["post"])
    def merkmal(self, request, pk=None):
        """Merkmal hinzufügen (Position leer = fortlaufend); nur verwendbare Prüfmittel."""
        ser = EmpbMerkmalSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        d = dict(ser.validated_data)
        m = services.merkmal_hinzufuegen(self.get_object(), benutzer=request.user, ergebnis=d.pop("ergebnis", None),
                                         position=d.pop("position", None), **d)
        return Response(EmpbMerkmalSerializer(m).data, status=status.HTTP_201_CREATED)

    @extend_schema(request=EntscheidungSerializer, responses={200: EmpbSerializer})
    @action(detail=True, methods=["post"])
    def abschliessen(self, request, pk=None):
        """Entscheidung festschreiben (SHA-256); „FREIGEGEBEN“ nur, wenn alle Merkmale i. O. sind."""
        ser = EntscheidungSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        d = ser.validated_data
        b = services.empb_abschliessen(self.get_object(), d["entscheidung"], d["begruendung"], benutzer=request.user)
        return Response(EmpbSerializer(self.get_queryset().get(pk=b.pk)).data)

    @extend_schema(request=GrundSerializer, responses={200: EmpbSerializer})
    @action(detail=True, methods=["post"])
    def stornieren(self, request, pk=None):
        ser = GrundSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        b = services.empb_stornieren(self.get_object(), ser.validated_data["grund"], benutzer=request.user)
        return Response(EmpbSerializer(self.get_queryset().get(pk=b.pk)).data)

    @extend_schema(responses=PDF_SCHEMA)
    @action(detail=True, methods=["get"])
    def pdf(self, request, pk=None):
        b = self.get_object()
        return _pdf(pdf.empb_pdf(b), f"Erstmusterpruefbericht_{b.nummer}.pdf")


class EmpbMerkmalViewSet(_FachfehlerMixin, mixins.UpdateModelMixin, mixins.DestroyModelMixin,
                         viewsets.ReadOnlyModelViewSet):
    """Merkmale der Erstmusterprüfberichte: Messwert/Befund erfassen (neu bewerten) oder entfernen – nur bei
    offenem Bericht."""
    permission_classes = [ModulRecht]
    modul_code = MODUL
    recht_aktionen = {"destroy": "aendern"}
    serializer_class = EmpbMerkmalSerializer
    queryset = EmpbMerkmal.objects.all()
    filter_felder = {"bericht": Filter("bericht", "ganzzahl"), "ergebnis": Filter("ergebnis", "auswahl"),
                     "pruefmittel": Filter("pruefmittel", "ganzzahl"), "art": Filter("art", "auswahl")}
    suche_felder = ("merkmal",)
    sortier_felder = ("position",)

    def update(self, request, *args, **kwargs):
        m = self.get_object()
        ser = EmpbMerkmalSerializer(m, data=request.data, partial=kwargs.get("partial", False))
        ser.is_valid(raise_exception=True)
        d = dict(ser.validated_data)
        d.pop("position", None)
        m = services.merkmal_erfassen(m, benutzer=request.user, ergebnis=d.pop("ergebnis", None), **d)
        return Response(EmpbMerkmalSerializer(m).data)

    def perform_destroy(self, instance):
        services.merkmal_entfernen(instance, benutzer=self.request.user)


class PMProtokollViewSet(viewsets.ReadOnlyModelViewSet):
    """Unveränderliches Prüfmittel-/QS-Protokoll."""
    permission_classes = [ModulRecht]
    modul_code = MODUL
    serializer_class = PMProtokollSerializer
    queryset = PMProtokoll.objects.all()
    filter_felder = {"aktion": Filter("aktion", "auswahl"), "pruefmittel": Filter("pruefmittel", "ganzzahl"),
                     "achtd": Filter("achtd", "ganzzahl"), "empb": Filter("empb", "ganzzahl")}
    suche_felder = ("bezug", "text")
    sortier_felder = ("zeitpunkt",)


@extend_schema_serializer(component_name="PMKennzahlen")
class KennzahlenSerializer(serializers.Serializer):
    aktiv = serializers.IntegerField()
    gesperrt = serializers.IntegerField()
    ueberfaellig = serializers.IntegerField()
    bald = serializers.IntegerField()
    achtd_offen = serializers.IntegerField()
    achtd_ueberfaellig = serializers.IntegerField()
    empb_offen = serializers.IntegerField()


class KennzahlenView(APIView):
    """Kennzahlen der Übersicht (Fälligkeiten, offene 8D-Reports und Erstmuster)."""
    permission_classes = [IsAuthenticated]

    @extend_schema(responses={200: KennzahlenSerializer})
    def get(self, request):
        if not hat_recht(request.user, MODUL):
            return Response({"detail": "Kein Leserecht im Modul „pruefmittel“."}, status=status.HTTP_403_FORBIDDEN)
        return Response(KennzahlenSerializer(services.kennzahlen()).data)
