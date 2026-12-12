"""REST-API Gefahrgut (P5 E4) unter ``/api/v1/gefahrgut/``. Konventionen aus Feature 19: Filter/Suche/Sortierung,
Seitenaufteilung, ungültige Parameter → 400, Fachfehler → 409 ``{"fehler": ...}``.

Rechte (Modul ``gefahrgut``): lesen = alles ansehen, Lieferscheine prüfen, Punkte berechnen; anlegen =
Beförderungspapier erzeugen; aendern = „Gefahrgutdaten pflegen“ (UN-Stamm inkl. CSV-Import, Gefahrgutdaten am
Artikel, Sicherheitsdatenblätter, Dienstleister-Freigaben); loeschen = Beförderungspapier stornieren, Gefahrgutdaten
eines Artikels entfernen. SDB-Versionen, Beförderungspapiere und das Protokoll sind unveränderbar (DB-Trigger).

Rechtlicher Hinweis: Stand ADR 2025 – Prüfung durch den Gefahrgutbeauftragten vor dem Produktivbetrieb."""
from django.core.exceptions import ValidationError as DjangoValidationError
from django.http import HttpResponse
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema, extend_schema_serializer
from rest_framework import mixins, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response

from apps.core.api_standard import Filter
from apps.core.permissions import ModulRecht
from apps.stammdaten.models import Artikel

from . import services
from .models import (ArtikelGefahrgut, Befoerderungspapier, DienstleisterFreigabe, GGFehler, GGProtokoll,
                     Sicherheitsdatenblatt, Sprache, UNNummer)

MODUL = "gefahrgut"
ADR_FELDER = ["un_nummer", "benennung", "klasse", "klassifizierungscode", "nebengefahren", "verpackungsgruppe",
              "gefahrzettel", "tunnelcode", "befoerderungskategorie", "lq_grenze", "lq_einheit", "eq_code",
              "umweltgefaehrdend", "sondervorschriften"]


class _FachfehlerMixin:
    def handle_exception(self, exc):
        if isinstance(exc, GGFehler):
            return Response({"fehler": str(exc)}, status=status.HTTP_409_CONFLICT)
        if isinstance(exc, DjangoValidationError):
            detail = exc.message_dict if hasattr(exc, "error_dict") else {"non_field_errors": exc.messages}
            return Response(detail, status=status.HTTP_400_BAD_REQUEST)
        return super().handle_exception(exc)


def _un_pruefen(wert):
    try:
        return services.un_normalisieren(wert)
    except GGFehler as exc:
        raise serializers.ValidationError(str(exc)) from None


# ------------------------------------------------------------------ Serializer

class UNNummerSerializer(serializers.ModelSerializer):
    muster = serializers.CharField(source="muster_text", read_only=True)

    class Meta:
        model = UNNummer
        fields = ["id", *ADR_FELDER, "variante", "muster", "aktiv", "bemerkung", "geaendert_am"]
        read_only_fields = ["geaendert_am"]

    def validate_un_nummer(self, wert):
        return _un_pruefen(wert)

    def validate_benennung(self, wert):
        return wert.upper()


@extend_schema_serializer(component_name="GGImport")
class ImportSerializer(serializers.Serializer):
    datei = serializers.FileField(help_text="CSV (UTF-8 oder Windows-1252, Trenner „;“ oder „,“).")


@extend_schema_serializer(component_name="GGImportErgebnis")
class ImportErgebnisSerializer(serializers.Serializer):
    angelegt = serializers.IntegerField()
    aktualisiert = serializers.IntegerField()
    fehler = serializers.ListField(child=serializers.DictField(), help_text="[{zeile, meldung}]")
    meldung = serializers.CharField()


class ArtikelGefahrgutSerializer(serializers.ModelSerializer):
    artikelnummer = serializers.CharField(source="artikel.artikelnummer", read_only=True)
    artikelbezeichnung = serializers.CharField(source="artikel.bezeichnung", read_only=True)
    befoerderungstext = serializers.CharField(read_only=True)
    muster = serializers.CharField(source="muster_text", read_only=True)

    class Meta:
        model = ArtikelGefahrgut
        fields = ["id", "artikel", "artikelnummer", "artikelbezeichnung", "un_eintrag", *ADR_FELDER,
                  "technische_benennung", "menge_je_einheit", "mengeneinheit", "brutto_kg_je_einheit", "verpackung",
                  "lq", "eq", "aktiv", "muster", "befoerderungstext", "geaendert_am"]
        read_only_fields = ["geaendert_am"]
        extra_kwargs = {f: {"required": False} for f in ADR_FELDER}

    def validate_un_nummer(self, wert):
        return _un_pruefen(wert)

    def validate(self, attrs):
        attrs = super().validate(attrs)
        eintrag = attrs.get("un_eintrag")
        if self.instance is None and not eintrag:
            fehlend = [f for f in ("un_nummer", "benennung", "klasse") if not attrs.get(f)]
            if fehlend:
                raise serializers.ValidationError({f: "Pflichtfeld (oder „un_eintrag“ angeben)." for f in fehlend})
        return attrs

    def _speichern(self, gg, attrs):
        eintrag = attrs.pop("un_eintrag", None)
        if eintrag is not None:
            gg.von_un_eintrag(eintrag)  # Vorlage aus dem UN-Stamm; explizit übergebene Felder haben Vorrang
        for k, v in attrs.items():
            setattr(gg, k, v)
        return services.artikel_speichern(gg, benutzer=self.context["request"].user)

    def create(self, validated_data):
        artikel = validated_data["artikel"]
        if ArtikelGefahrgut.objects.filter(artikel=artikel).exists():
            raise GGFehler(f"Für {artikel} sind bereits Gefahrgutdaten erfasst – bitte ändern (PATCH).")
        return self._speichern(ArtikelGefahrgut(artikel=artikel), validated_data)

    def update(self, instance, validated_data):
        validated_data.pop("artikel", None)
        return self._speichern(instance, validated_data)


class SDBSerializer(serializers.ModelSerializer):
    artikelnummer = serializers.CharField(source="artikel.artikelnummer", read_only=True)
    dokument_nummer = serializers.CharField(source="dokument.nummer", read_only=True)
    pruefen_bis = serializers.DateField(read_only=True)
    veraltet = serializers.SerializerMethodField()

    class Meta:
        model = Sicherheitsdatenblatt
        fields = ["id", "artikel", "artikelnummer", "version", "ausgabedatum", "sprache", "hersteller",
                  "gueltig_bis", "ueberpruefung_monate", "pruefen_bis", "veraltet", "dokument", "dokument_nummer",
                  "sha256", "bemerkung", "erstellt_von", "erstellt_am"]
        read_only_fields = fields

    def get_veraltet(self, obj) -> bool:
        return obj.veraltet()


@extend_schema_serializer(component_name="GGSDBUpload")
class SDBUploadSerializer(serializers.Serializer):
    artikel = serializers.PrimaryKeyRelatedField(queryset=Artikel.objects.all())
    datei = serializers.FileField(help_text="Sicherheitsdatenblatt als PDF.")
    version = serializers.CharField(max_length=30)
    ausgabedatum = serializers.DateField()
    sprache = serializers.ChoiceField(choices=Sprache.choices, default=Sprache.DE)
    gueltig_bis = serializers.DateField(required=False, allow_null=True, default=None)
    ueberpruefung_monate = serializers.IntegerField(required=False, allow_null=True, default=None, min_value=1,
                                                    max_value=120)
    hersteller = serializers.CharField(max_length=200, required=False, allow_blank=True, default="")
    bemerkung = serializers.CharField(max_length=300, required=False, allow_blank=True, default="")


@extend_schema_serializer(component_name="GGSDBStatus")
class SDBStatusSerializer(serializers.Serializer):
    artikel = serializers.IntegerField(source="artikel.pk")
    artikelnummer = serializers.CharField(source="artikel.artikelnummer")
    bezeichnung = serializers.CharField(source="artikel.bezeichnung")
    status = serializers.CharField(help_text="OK, BALD, VERALTET oder FEHLT")
    text = serializers.CharField()
    sdb = serializers.IntegerField(source="sdb.pk", allow_null=True, default=None)
    version = serializers.CharField(source="sdb.version", allow_null=True, default=None)
    pruefen_bis = serializers.DateField(allow_null=True)


class FreigabeSerializer(serializers.ModelSerializer):
    dienstleister_name = serializers.CharField(source="dienstleister.name", read_only=True)

    class Meta:
        model = DienstleisterFreigabe
        fields = ["id", "dienstleister", "dienstleister_name", "gefahrgut_erlaubt", "lq_erlaubt", "eq_erlaubt",
                  "bemerkung", "geaendert_am"]
        read_only_fields = ["geaendert_am"]


class PapierSerializer(serializers.ModelSerializer):
    lieferschein = serializers.CharField(source="lieferung.nummer", read_only=True)
    dokument_nummer = serializers.CharField(source="dokument.nummer", read_only=True)
    inhalt_ok = serializers.BooleanField(read_only=True)
    daten = serializers.JSONField(read_only=True)

    class Meta:
        model = Befoerderungspapier
        fields = ["id", "nummer", "lieferung", "lieferschein", "status", "punkte", "freistellung", "inhalt_sha256",
                  "inhalt_ok", "pdf_sha256", "dokument", "dokument_nummer", "erstellt_von", "erstellt_am",
                  "storno_grund", "storniert_von", "storniert_am", "daten"]
        read_only_fields = fields


@extend_schema_serializer(component_name="GGPapierErzeugen")
class PapierErzeugenSerializer(serializers.Serializer):
    lieferung = serializers.IntegerField(help_text="ID des Lieferscheins (vertrieb.Lieferung).")


@extend_schema_serializer(component_name="GGGrund")
class GrundSerializer(serializers.Serializer):
    grund = serializers.CharField(max_length=300)


@extend_schema_serializer(component_name="GGPunkteZeile")
class PunkteZeileSerializer(serializers.Serializer):
    kategorie = serializers.IntegerField(min_value=0, max_value=4, help_text="Beförderungskategorie 0–4")
    menge = serializers.DecimalField(max_digits=14, decimal_places=3, min_value=0,
                                     help_text="kg bzw. Liter nach ADR 1.1.3.6.3")
    lq = serializers.BooleanField(required=False, default=False)
    eq = serializers.BooleanField(required=False, default=False)
    brutto_kg = serializers.DecimalField(max_digits=14, decimal_places=3, required=False, default=0, min_value=0)


@extend_schema_serializer(component_name="GGPunkteAnfrage")
class PunkteAnfrageSerializer(serializers.Serializer):
    zeilen = PunkteZeileSerializer(many=True, allow_empty=False)


@extend_schema_serializer(component_name="GGPunkteergebnis")
class PunkteergebnisSerializer(serializers.Serializer):
    je_kategorie = serializers.DictField(child=serializers.DecimalField(max_digits=14, decimal_places=3))
    punkte = serializers.DecimalField(max_digits=14, decimal_places=3, allow_null=True,
                                      help_text="null = Kategorie 0 enthalten (unbegrenzt)")
    kategorie0 = serializers.BooleanField()
    freistellung = serializers.BooleanField()
    lq_brutto_kg = serializers.DecimalField(max_digits=14, decimal_places=3)
    lq_positionen = serializers.IntegerField()
    eq_positionen = serializers.IntegerField()
    lq_fahrzeug_kennzeichnung = serializers.BooleanField()
    text = serializers.CharField()


@extend_schema_serializer(component_name="GGLieferschein")
class LieferscheinSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    nummer = serializers.CharField()
    name = serializers.CharField()
    ort = serializers.CharField()
    lieferdatum = serializers.DateField(allow_null=True)
    status = serializers.CharField()
    papier = serializers.SerializerMethodField()

    def get_papier(self, obj) -> str:
        papiere = list(obj.befoerderungspapiere.all())
        return papiere[0].nummer if papiere else ""


@extend_schema_serializer(component_name="GGPruefung")
class PruefungSerializer(serializers.Serializer):
    lieferung = serializers.IntegerField(source="lieferung.pk")
    lieferschein = serializers.CharField(source="lieferung.nummer")
    hat_gefahrgut = serializers.BooleanField()
    ok = serializers.BooleanField()
    positionen = serializers.SerializerMethodField()
    ergebnis = PunkteergebnisSerializer()
    absender = serializers.DictField()
    empfaenger = serializers.DictField()
    fehler = serializers.ListField(child=serializers.CharField())
    warnungen = serializers.ListField(child=serializers.CharField())

    def get_positionen(self, obj) -> list:
        return [p.als_dict() for p in obj.positionen]


class GGProtokollSerializer(serializers.ModelSerializer):
    class Meta:
        model = GGProtokoll
        fields = ["id", "aktion", "bezug", "text", "benutzer", "zeitpunkt"]
        read_only_fields = fields


def _pdf_antwort(daten, name):
    antwort = HttpResponse(daten, content_type="application/pdf")
    antwort["Content-Disposition"] = f'inline; filename="{name}"'
    return antwort


# ------------------------------------------------------------------ ViewSets

class UNNummerViewSet(_FachfehlerMixin, mixins.CreateModelMixin, mixins.UpdateModelMixin,
                      viewsets.ReadOnlyModelViewSet):
    """Stamm der UN-Nummern (Auszug ADR Tabelle A, pflegbar; Deaktivieren statt Löschen)."""
    permission_classes = [ModulRecht]
    modul_code = MODUL
    recht_aktionen = {"create": "aendern", "importieren": "aendern"}
    serializer_class = UNNummerSerializer
    queryset = UNNummer.objects.all()
    parser_classes = [JSONParser, MultiPartParser, FormParser]
    filter_felder = {"un_nummer": Filter("un_nummer", "text"), "klasse": Filter("klasse", "text"),
                     "verpackungsgruppe": Filter("verpackungsgruppe", "auswahl"),
                     "befoerderungskategorie": Filter("befoerderungskategorie", "ganzzahl"),
                     "tunnelcode": Filter("tunnelcode", "auswahl"), "aktiv": Filter("aktiv", "bool"),
                     "umweltgefaehrdend": Filter("umweltgefaehrdend", "bool")}
    suche_felder = ("un_nummer", "benennung")
    sortier_felder = ("un_nummer", "benennung", "klasse", "befoerderungskategorie")

    def perform_create(self, serializer):
        u = serializer.save()
        services.protokollieren(GGProtokoll.Aktion.UN, f"UN {u.un_nummer}", f"angelegt (API): {u}", self.request.user)

    def perform_update(self, serializer):
        u = serializer.save()
        services.protokollieren(GGProtokoll.Aktion.UN, f"UN {u.un_nummer}", f"geändert (API): {u}", self.request.user)

    @extend_schema(request={"multipart/form-data": ImportSerializer}, responses={200: ImportErgebnisSerializer})
    @action(detail=False, methods=["post"], url_path="import")
    def importieren(self, request):
        """CSV-Import; gültige Zeilen werden angelegt/aktualisiert, fehlerhafte mit Zeilennummer gemeldet."""
        ser = ImportSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        erg = services.un_csv_importieren(ser.validated_data["datei"].read(), benutzer=request.user)
        return Response({"angelegt": erg.angelegt, "aktualisiert": erg.aktualisiert, "meldung": erg.meldung,
                         "fehler": [{"zeile": nr, "meldung": m} for nr, m in erg.fehler]})


class ArtikelGefahrgutViewSet(_FachfehlerMixin, mixins.CreateModelMixin, mixins.UpdateModelMixin,
                              mixins.DestroyModelMixin, viewsets.ReadOnlyModelViewSet):
    """Gefahrgutdaten je Artikel; mit ``un_eintrag`` werden die ADR-Felder aus dem UN-Stamm übernommen."""
    permission_classes = [ModulRecht]
    modul_code = MODUL
    recht_aktionen = {"create": "aendern"}
    serializer_class = ArtikelGefahrgutSerializer
    queryset = ArtikelGefahrgut.objects.select_related("artikel")
    filter_felder = {"artikel": Filter("artikel", "ganzzahl"), "un_nummer": Filter("un_nummer", "text"),
                     "klasse": Filter("klasse", "text"),
                     "befoerderungskategorie": Filter("befoerderungskategorie", "ganzzahl"),
                     "lq": Filter("lq", "bool"), "eq": Filter("eq", "bool"), "aktiv": Filter("aktiv", "bool"),
                     "umweltgefaehrdend": Filter("umweltgefaehrdend", "bool")}
    suche_felder = ("artikel__artikelnummer", "artikel__bezeichnung", "un_nummer", "benennung")
    sortier_felder = ("artikel__artikelnummer", "un_nummer", "befoerderungskategorie", "geaendert_am")

    def perform_destroy(self, instance):
        services.artikel_entfernen(instance, benutzer=self.request.user)


class SDBViewSet(_FachfehlerMixin, mixins.CreateModelMixin, viewsets.ReadOnlyModelViewSet):
    """Sicherheitsdatenblätter (Versionen unveränderbar, Datei revisionssicher im DMS)."""
    permission_classes = [ModulRecht]
    modul_code = MODUL
    recht_aktionen = {"create": "aendern", "status_liste": "lesen", "datei": "lesen"}
    queryset = Sicherheitsdatenblatt.objects.select_related("artikel", "dokument")
    parser_classes = [MultiPartParser, FormParser, JSONParser]
    filter_felder = {"artikel": Filter("artikel", "ganzzahl"), "sprache": Filter("sprache", "auswahl"),
                     "ausgabe_ab": Filter("ausgabedatum", "datum", "gte"),
                     "ausgabe_bis": Filter("ausgabedatum", "datum", "lte"),
                     "aktuell": Filter(typ="bool", methode="filter_aktuell",
                                       beschreibung="Nur die maßgebliche Version je Artikel und Sprache.")}
    suche_felder = ("artikel__artikelnummer", "version", "hersteller")
    sortier_felder = ("ausgabedatum", "erstellt_am", "artikel__artikelnummer")

    def filter_aktuell(self, qs, wert):
        aktuelle = Sicherheitsdatenblatt.objects.aktuell().values("pk")
        return qs.filter(pk__in=aktuelle) if wert else qs.exclude(pk__in=aktuelle)

    def get_serializer_class(self):
        return SDBUploadSerializer if self.action == "create" else SDBSerializer

    @extend_schema(request={"multipart/form-data": SDBUploadSerializer}, responses={201: SDBSerializer})
    def create(self, request, *args, **kwargs):
        ser = SDBUploadSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        d = dict(ser.validated_data)
        datei = d.pop("datei")
        artikel = d.pop("artikel")
        sdb = services.sdb_anlegen(artikel, datei.read(), datei.name, benutzer=request.user, **d)
        return Response(SDBSerializer(sdb).data, status=status.HTTP_201_CREATED)

    @extend_schema(responses={200: SDBStatusSerializer(many=True)},
                   description="SDB-Status je aktivem Gefahrgutartikel (OK, BALD, VERALTET, FEHLT). Parameter "
                               "``nur_warnungen=1`` liefert nur veraltete/fehlende.")
    @action(detail=False, methods=["get"], url_path="status")
    def status_liste(self, request):
        stati = services.sdb_status()
        if request.query_params.get("nur_warnungen") in ("1", "true", "ja"):
            stati = [s for s in stati if s.warnung]
        stati.sort(key=lambda s: s.artikel.artikelnummer)
        return Response(SDBStatusSerializer(stati, many=True).data)

    @extend_schema(responses={(200, "application/pdf"): OpenApiTypes.BINARY})
    @action(detail=True, methods=["get"])
    def datei(self, request, pk=None):
        """SDB-Datei aus dem DMS (Prüfsumme wird kontrolliert)."""
        return _pdf_antwort(*services.sdb_datei(self.get_object()))


class LieferscheinViewSet(_FachfehlerMixin, viewsets.ReadOnlyModelViewSet):
    """Lieferscheine mit Gefahrgutpositionen und deren ADR-Prüfung (Pflichtangaben, SDB, 1000 Punkte)."""
    permission_classes = [ModulRecht]
    modul_code = MODUL
    serializer_class = LieferscheinSerializer
    filter_felder = {"status": Filter("status", "text"), "lieferdatum_ab": Filter("lieferdatum", "datum", "gte"),
                     "lieferdatum_bis": Filter("lieferdatum", "datum", "lte")}
    suche_felder = ("beleg__nummer", "name")
    sortier_felder = ("lieferdatum", "id")

    def get_queryset(self):
        from apps.vertrieb.models import Lieferung

        return services.lieferungen_mit_gefahrgut(
            Lieferung.objects.exclude(status=Lieferung.Status.STORNIERT)).order_by("-lieferdatum", "-pk")

    @extend_schema(responses={200: PruefungSerializer})
    @action(detail=True, methods=["get"])
    def pruefung(self, request, pk=None):
        """Prüfung nach ADR 5.4.1 mit 1000-Punkte-Berechnung (1.1.3.6) und SDB-Warnungen."""
        from apps.vertrieb.models import Lieferung

        lf = Lieferung.objects.select_related("beleg").filter(pk=pk).first()
        if lf is None:
            return Response({"detail": "Nicht gefunden."}, status=status.HTTP_404_NOT_FOUND)
        return Response(PruefungSerializer(services.lieferung_pruefen(lf)).data)


class PunkteViewSet(_FachfehlerMixin, viewsets.GenericViewSet):
    """Freie 1000-Punkte-Berechnung nach ADR 1.1.3.6 (Faktoren Kat. 0/1/2/3/4 → unbegrenzt/50/3/1/0)."""
    permission_classes = [ModulRecht]
    modul_code = MODUL
    recht_aktionen = {"create": "lesen"}
    serializer_class = PunkteAnfrageSerializer

    @extend_schema(request=PunkteAnfrageSerializer, responses={200: PunkteergebnisSerializer})
    def create(self, request):
        ser = PunkteAnfrageSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        erg = services.punkte_berechnen(ser.validated_data["zeilen"])
        return Response(PunkteergebnisSerializer(erg).data)


class PapierViewSet(_FachfehlerMixin, mixins.CreateModelMixin, viewsets.ReadOnlyModelViewSet):
    """Beförderungspapiere nach ADR 5.4.1 (PDF im DMS mit SHA-256, unveränderbar, nur Storno)."""
    permission_classes = [ModulRecht]
    modul_code = MODUL
    recht_aktionen = {"create": "anlegen", "stornieren": "loeschen", "pdf": "lesen"}
    queryset = Befoerderungspapier.objects.select_related("lieferung__beleg", "dokument")
    filter_felder = {"status": Filter("status", "auswahl"), "lieferung": Filter("lieferung", "ganzzahl"),
                     "freistellung": Filter("freistellung", "bool"),
                     "erstellt_ab": Filter("erstellt_am", "datum", "date__gte"),
                     "erstellt_bis": Filter("erstellt_am", "datum", "date__lte")}
    suche_felder = ("nummer", "lieferung__beleg__nummer")
    sortier_felder = ("erstellt_am", "nummer")

    def get_serializer_class(self):
        return PapierErzeugenSerializer if self.action == "create" else PapierSerializer

    @extend_schema(request=PapierErzeugenSerializer, responses={201: PapierSerializer})
    def create(self, request, *args, **kwargs):
        from apps.vertrieb.models import Lieferung

        ser = PapierErzeugenSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        lf = Lieferung.objects.filter(pk=ser.validated_data["lieferung"]).first()
        if lf is None:
            raise serializers.ValidationError({"lieferung": "Unbekannter Lieferschein."})
        papier = services.papier_erzeugen(lf, benutzer=request.user)
        return Response(PapierSerializer(papier).data, status=status.HTTP_201_CREATED)

    @extend_schema(request=GrundSerializer, responses={200: PapierSerializer})
    @action(detail=True, methods=["post"])
    def stornieren(self, request, pk=None):
        ser = GrundSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        papier = services.papier_stornieren(self.get_object(), ser.validated_data["grund"], benutzer=request.user)
        return Response(PapierSerializer(papier).data)

    @extend_schema(responses={(200, "application/pdf"): OpenApiTypes.BINARY})
    @action(detail=True, methods=["get"])
    def pdf(self, request, pk=None):
        """Archiviertes PDF (Prüfsumme wird kontrolliert)."""
        return _pdf_antwort(*services.papier_pdf(self.get_object()))


class FreigabeViewSet(mixins.CreateModelMixin, mixins.UpdateModelMixin, viewsets.ReadOnlyModelViewSet):
    """Gefahrgut-/LQ-/EQ-Freigaben je Versanddienstleister (Grundlage der Versandsperre im Paketversand)."""
    permission_classes = [ModulRecht]
    modul_code = MODUL
    recht_aktionen = {"create": "aendern"}
    serializer_class = FreigabeSerializer
    queryset = DienstleisterFreigabe.objects.select_related("dienstleister")
    filter_felder = {"dienstleister": Filter("dienstleister", "ganzzahl"),
                     "gefahrgut_erlaubt": Filter("gefahrgut_erlaubt", "bool"), "lq_erlaubt": Filter("lq_erlaubt",
                                                                                                    "bool")}
    sortier_felder = ("dienstleister__name",)

    def _protokoll(self, fg):
        services.protokollieren(GGProtokoll.Aktion.FREIGABE, fg.dienstleister.code,
                                f"(API) Gefahrgut {'ja' if fg.gefahrgut_erlaubt else 'nein'}, LQ "
                                f"{'ja' if fg.lq_erlaubt else 'nein'}, EQ {'ja' if fg.eq_erlaubt else 'nein'}",
                                self.request.user)

    def perform_create(self, serializer):
        self._protokoll(serializer.save())

    def perform_update(self, serializer):
        self._protokoll(serializer.save())


class GGProtokollViewSet(viewsets.ReadOnlyModelViewSet):
    """Unveränderliches Gefahrgutprotokoll."""
    permission_classes = [ModulRecht]
    modul_code = MODUL
    serializer_class = GGProtokollSerializer
    queryset = GGProtokoll.objects.all()
    filter_felder = {"aktion": Filter("aktion", "auswahl"), "bezug": Filter("bezug", "text"),
                     "ab": Filter("zeitpunkt", "datum", "date__gte")}
    suche_felder = ("bezug", "text")
    sortier_felder = ("zeitpunkt",)


__all__ = ["ArtikelGefahrgutViewSet", "FreigabeViewSet", "GGProtokollViewSet", "LieferscheinViewSet",
           "PapierViewSet", "PunkteViewSet", "SDBViewSet", "UNNummerViewSet"]
