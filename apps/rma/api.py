"""REST-API Retouren/RMA (P5 Feature B1) unter ``/api/v1/rma/``. Konventionen aus Feature 19: Filter/Suche/Sortierung,
Seitenaufteilung, ungültige Parameter → 400, Fachfehler → 409 ``{"fehler": …}``. Rechte (Modul ``rma``): Antrag,
Wareneingang und Befund = anlegen, Genehmigen/Ablehnen = freigeben, Entscheidung/Erledigung = aendern, Storno = loeschen.
Es wird nie gelöscht; das Protokoll ist nur lesbar (GoBD)."""
from django.db.models import Prefetch
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_serializer
from rest_framework import mixins, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.api_standard import Filter
from apps.core.permissions import ModulRecht
from apps.lager.models import Charge, Lagerort
from apps.stammdaten.models import Artikel, Geschaeftspartner
from apps.vertrieb.models import Lieferung, LieferPosition

from . import services
from .models import RMAFehler, Rueckgabe, Rueckgabegrund, Rueckgabeposition, Rueckgabeprotokoll


class _FachfehlerMixin:
    def handle_exception(self, exc):
        if isinstance(exc, RMAFehler):
            return Response({"fehler": str(exc)}, status=status.HTTP_409_CONFLICT)
        return super().handle_exception(exc)


# ---------------------------------------------------------------- Gründe

class RueckgabegrundSerializer(serializers.ModelSerializer):
    class Meta:
        model = Rueckgabegrund
        fields = ["id", "code", "bezeichnung", "lieferantenbezug", "aktiv", "reihenfolge"]
        read_only_fields = fields


class RueckgabegrundViewSet(viewsets.ReadOnlyModelViewSet):
    """Katalog der Rückgabegründe (Pflege im Admin)."""
    permission_classes = [ModulRecht]
    modul_code = "rma"
    serializer_class = RueckgabegrundSerializer
    queryset = Rueckgabegrund.objects.all()
    filter_felder = {"aktiv": Filter("aktiv", "bool")}
    suche_felder = ("code", "bezeichnung")
    sortier_felder = ("reihenfolge", "code", "bezeichnung")


# ---------------------------------------------------------------- Retouren

class RueckgabepositionSerializer(serializers.ModelSerializer):
    artikelnummer = serializers.CharField(source="artikel.artikelnummer", read_only=True)
    chargennummer = serializers.CharField(source="charge.chargennummer", read_only=True, default=None)
    grund_code = serializers.CharField(source="grund.code", read_only=True)
    abweichung_nummer = serializers.CharField(source="abweichung.nummer", read_only=True, default=None)
    wert = serializers.DecimalField(max_digits=14, decimal_places=2, read_only=True)

    class Meta:
        model = Rueckgabeposition
        fields = ["id", "position", "artikel", "artikelnummer", "menge", "einheit", "charge", "chargennummer",
                  "lieferposition", "grund", "grund_code", "fehlerbeschreibung", "einzelpreis", "wert", "befund",
                  "entscheidung", "lieferant", "abweichung", "abweichung_nummer", "bewegung_eingang",
                  "bewegung_entscheidung", "bewegung_erledigung"]
        read_only_fields = fields


class RueckgabeListeSerializer(serializers.ModelSerializer):
    kunde_name = serializers.CharField(source="kunde.name", read_only=True)
    lieferschein = serializers.CharField(source="lieferung.beleg.nummer", read_only=True, default=None)
    rechnung_nummer = serializers.CharField(source="rechnung.nummer", read_only=True, default=None)
    gutschrift_nummer = serializers.CharField(source="gutschrift.nummer", read_only=True, default=None)

    class Meta:
        model = Rueckgabe
        fields = ["id", "nummer", "status", "datum", "kunde", "kunde_name", "auftrag", "lieferung", "lieferschein",
                  "rechnung", "rechnung_nummer", "kunde_referenz", "lieferdatum", "gewaehrleistung_bis", "kulanz",
                  "erledigungsart", "warenwert", "gutschrift", "gutschrift_nummer", "gutschrift_betrag", "kosten",
                  "ersatzauftrag", "erstellt_am", "geaendert_am"]
        read_only_fields = fields


class RueckgabeSerializer(RueckgabeListeSerializer):
    positionen = RueckgabepositionSerializer(many=True, read_only=True)
    lagerort_code = serializers.CharField(source="lagerort.code", read_only=True, default=None)

    class Meta(RueckgabeListeSerializer.Meta):
        fields = RueckgabeListeSerializer.Meta.fields + [
            "beschreibung", "lagerort", "lagerort_code", "ablehngrund", "bemerkung", "genehmigt_von", "genehmigt_am",
            "eingegangen_am", "geprueft_am", "erledigt_am", "erstellt_von", "positionen"]
        read_only_fields = fields


class PositionAnlegenSerializer(serializers.Serializer):
    lieferposition = serializers.PrimaryKeyRelatedField(
        queryset=LieferPosition.objects.select_related("auftrag_position__artikel__einheit", "charge"),
        required=False, allow_null=True, help_text="Lieferscheinposition (Menge wird gegen die Liefermenge geprüft).")
    artikel = serializers.PrimaryKeyRelatedField(queryset=Artikel.objects.select_related("einheit"), required=False,
                                                 allow_null=True)
    menge = serializers.DecimalField(max_digits=12, decimal_places=3)
    grund = serializers.SlugRelatedField(slug_field="code", queryset=Rueckgabegrund.objects.filter(aktiv=True),
                                         help_text="Kürzel aus dem Gründe-Katalog, z. B. DEFEKT.")
    charge = serializers.PrimaryKeyRelatedField(queryset=Charge.objects, required=False, allow_null=True)
    chargennummer = serializers.CharField(required=False, allow_blank=True, max_length=60,
                                          help_text="Alternativ zur Charge-ID: Chargen- bzw. Seriennummer.")
    fehlerbeschreibung = serializers.CharField(required=False, allow_blank=True, max_length=300)
    einzelpreis = serializers.DecimalField(max_digits=12, decimal_places=4, required=False, allow_null=True)

    def validate(self, d):
        if not d.get("lieferposition") and not d.get("artikel"):
            raise serializers.ValidationError("Bitte „lieferposition“ oder „artikel“ angeben.")
        return {k: v for k, v in d.items() if v not in (None, "")}


@extend_schema_serializer(component_name="RueckgabeAnlegen")
class RueckgabeAnlegenSerializer(serializers.Serializer):
    """Mit ``lieferung`` werden Kunde, Auftrag, Rechnung, Lieferdatum, Chargen und Preise übernommen."""
    kunde = serializers.PrimaryKeyRelatedField(queryset=Geschaeftspartner.objects, required=False, allow_null=True)
    lieferung = serializers.PrimaryKeyRelatedField(queryset=Lieferung.objects, required=False, allow_null=True)
    datum = serializers.DateField(required=False, allow_null=True)
    kunde_referenz = serializers.CharField(required=False, allow_blank=True, max_length=50, default="")
    beschreibung = serializers.CharField(required=False, allow_blank=True, default="")
    positionen = PositionAnlegenSerializer(many=True, allow_empty=False)


class RMAGrundSerializer(serializers.Serializer):
    grund = serializers.CharField(max_length=300)


class RMAWareneingangSerializer(serializers.Serializer):
    datum = serializers.DateField(required=False, allow_null=True)
    lagerort = serializers.PrimaryKeyRelatedField(queryset=Lagerort.objects.filter(aktiv=True), required=False,
                                                  allow_null=True, help_text="Standard: Retourenlager.")


class BefundSerializer(serializers.Serializer):
    position = serializers.IntegerField(help_text="ID der Rückgabeposition.")
    befund = serializers.CharField()


class EntscheidungSerializer(serializers.Serializer):
    position = serializers.IntegerField(help_text="ID der Rückgabeposition.")
    entscheidung = serializers.ChoiceField(choices=Rueckgabeposition.Entscheidung.choices)
    lieferant = serializers.PrimaryKeyRelatedField(queryset=Geschaeftspartner.objects.filter(ist_lieferant=True),
                                                   required=False, allow_null=True,
                                                   help_text="Nur bei LIEFERANT; Standard: Lieferant der Charge "
                                                             "bzw. Hauptlieferant.")


class EntscheidenSerializer(serializers.Serializer):
    entscheidungen = EntscheidungSerializer(many=True, allow_empty=False)


class ErledigenSerializer(serializers.Serializer):
    art = serializers.ChoiceField(choices=Rueckgabe.Erledigungsart.choices)
    bemerkung = serializers.CharField(required=False, allow_blank=True, default="")
    kosten = serializers.DecimalField(max_digits=12, decimal_places=2, required=False, allow_null=True,
                                      min_value=0)


class RueckgabeViewSet(_FachfehlerMixin, mixins.CreateModelMixin, viewsets.ReadOnlyModelViewSet):
    """Retouren/RMA-Vorgänge mit Statusaktionen. Löschen gibt es nicht – Storno über ``stornieren``."""
    permission_classes = [ModulRecht]
    modul_code = "rma"
    recht_aktionen = {"genehmigen": "freigeben", "ablehnen": "freigeben", "stornieren": "loeschen",
                      "wareneingang": "anlegen", "befund": "anlegen", "entscheiden": "aendern",
                      "erledigen": "aendern"}
    http_method_names = ["get", "post", "head", "options"]
    queryset = Rueckgabe.objects.select_related("kunde", "lieferung__beleg", "rechnung", "gutschrift")
    filter_felder = {"status": Filter("status", "auswahl"), "kunde": Filter("kunde", "ganzzahl"),
                     "lieferung": Filter("lieferung", "ganzzahl"), "auftrag": Filter("auftrag", "ganzzahl"),
                     "erledigungsart": Filter("erledigungsart", "auswahl"), "kulanz": Filter("kulanz", "bool"),
                     "artikel": Filter("positionen__artikel", "ganzzahl", beschreibung="Retouren mit diesem Artikel."),
                     "grund": Filter("positionen__grund__code", "text",
                                     beschreibung="Retouren mit diesem Rückgabegrund (Kürzel)."),
                     "datum_von": Filter("datum", "datum", "gte"), "datum_bis": Filter("datum", "datum", "lte"),
                     "offen": Filter(typ="bool", methode="filter_offen",
                                     beschreibung="Nur offene (ja) bzw. abgeschlossene (nein) Retouren.")}
    suche_felder = ("nummer", "kunde_referenz", "kunde__name", "lieferung__beleg__nummer")
    sortier_felder = ("datum", "nummer", "status", "warenwert")

    def filter_offen(self, qs, wert):
        return qs.filter(status__in=Rueckgabe.OFFENE_STATI) if wert else qs.exclude(status__in=Rueckgabe.OFFENE_STATI)

    def get_queryset(self):
        qs = super().get_queryset()
        if self.action != "list":
            qs = qs.select_related("lagerort").prefetch_related(Prefetch(
                "positionen", Rueckgabeposition.objects.select_related("artikel", "charge", "grund", "abweichung")))
        return qs.distinct() if any(k in self.request.query_params for k in ("artikel", "grund")) else qs

    def get_serializer_class(self):
        if self.action == "list":
            return RueckgabeListeSerializer
        if self.action == "create":
            return RueckgabeAnlegenSerializer
        return RueckgabeSerializer

    def _antwort(self, r, code=status.HTTP_200_OK):
        return Response(RueckgabeSerializer(self.get_queryset().get(pk=r.pk)).data, status=code)

    def _daten(self, klasse):
        s = klasse(data=self.request.data)
        s.is_valid(raise_exception=True)
        return s.validated_data

    @extend_schema(responses={201: RueckgabeSerializer})
    def create(self, request, *args, **kwargs):
        d = self._daten(RueckgabeAnlegenSerializer)
        r = services.rueckgabe_anlegen(positionen=d.pop("positionen"), benutzer=request.user, **d)
        return self._antwort(r, status.HTTP_201_CREATED)

    @extend_schema(request=None, responses={200: RueckgabeSerializer})
    @action(detail=True, methods=["post"])
    def genehmigen(self, request, pk=None):
        """Antrag genehmigen (ggf. erst nach Freigabekette „rma.genehmigung“)."""
        return self._antwort(services.genehmigen(self.get_object(), request.user))

    @extend_schema(request=RMAGrundSerializer, responses={200: RueckgabeSerializer})
    @action(detail=True, methods=["post"])
    def ablehnen(self, request, pk=None):
        return self._antwort(services.ablehnen(self.get_object(), request.user, self._daten(RMAGrundSerializer)["grund"]))

    @extend_schema(request=RMAGrundSerializer, responses={200: RueckgabeSerializer})
    @action(detail=True, methods=["post"])
    def stornieren(self, request, pk=None):
        return self._antwort(services.stornieren(self.get_object(), request.user,
                                                 self._daten(RMAGrundSerializer)["grund"]))

    @extend_schema(request=RMAWareneingangSerializer, responses={200: RueckgabeSerializer})
    @action(detail=True, methods=["post"])
    def wareneingang(self, request, pk=None):
        """Wareneingang in den Sperrbestand des Retourenlagers buchen."""
        d = self._daten(RMAWareneingangSerializer)
        return self._antwort(services.wareneingang_buchen(self.get_object(), request.user, d.get("datum"),
                                                          d.get("lagerort")))

    @extend_schema(request=BefundSerializer, responses={200: RueckgabeSerializer})
    @action(detail=True, methods=["post"])
    def befund(self, request, pk=None):
        d = self._daten(BefundSerializer)
        r = self.get_object()
        pos = r.positionen.filter(pk=d["position"]).first()
        if pos is None:
            raise ValidationError({"position": ["Position gehört nicht zu dieser Retoure."]})
        services.befund_erfassen(pos, d["befund"], request.user)
        return self._antwort(r)

    @extend_schema(request=EntscheidenSerializer, responses={200: RueckgabeSerializer})
    @action(detail=True, methods=["post"])
    def entscheiden(self, request, pk=None):
        """Entscheidung für alle Positionen mit Lagerbuchung (Wiedereinlagerung, Sperrlager, Abgang, Regress)."""
        d = self._daten(EntscheidenSerializer)
        werte = {e["position"]: (e["entscheidung"], e.get("lieferant")) for e in d["entscheidungen"]}
        return self._antwort(services.entscheiden(self.get_object(), werte, request.user))

    @extend_schema(request=ErledigenSerializer, responses={200: RueckgabeSerializer})
    @action(detail=True, methods=["post"])
    def erledigen(self, request, pk=None):
        """Abschluss per Gutschrift (Belegweg inkl. Fibu), Ersatzlieferung, Reparatur oder Ablehnung."""
        d = self._daten(ErledigenSerializer)
        return self._antwort(services.erledigen(self.get_object(), d["art"], request.user, d["bemerkung"],
                                                d.get("kosten")))


# ---------------------------------------------------------------- Protokoll

class RueckgabeprotokollSerializer(serializers.ModelSerializer):
    rueckgabe_nummer = serializers.CharField(source="rueckgabe.nummer", read_only=True)
    benutzer_name = serializers.CharField(source="benutzer.username", read_only=True, default=None)

    class Meta:
        model = Rueckgabeprotokoll
        fields = ["id", "rueckgabe", "rueckgabe_nummer", "zeitpunkt", "aktion", "status_vorher", "status_nachher",
                  "benutzer", "benutzer_name", "text", "daten"]
        read_only_fields = fields


class RueckgabeprotokollViewSet(viewsets.ReadOnlyModelViewSet):
    """Unveränderliches Protokoll aller Statuswechsel, Befunde und Drucke (GoBD-Trigger)."""
    permission_classes = [ModulRecht]
    modul_code = "rma"
    serializer_class = RueckgabeprotokollSerializer
    queryset = Rueckgabeprotokoll.objects.select_related("rueckgabe", "benutzer")
    filter_felder = {"rueckgabe": Filter("rueckgabe", "ganzzahl"), "aktion": Filter("aktion", "auswahl"),
                     "von": Filter("zeitpunkt", "datum", "date__gte"), "bis": Filter("zeitpunkt", "datum", "date__lte")}
    suche_felder = ("text", "rueckgabe__nummer")
    sortier_felder = ("zeitpunkt",)


# ---------------------------------------------------------------- Statistik

STATISTIK_PARAMETER = {
    "von": Filter(typ="datum", beschreibung="Zeitraum von (JJJJ-MM-TT), Standard: heute vor 12 Monaten."),
    "bis": Filter(typ="datum", beschreibung="Zeitraum bis (JJJJ-MM-TT), Standard: heute."),
}

_ZAHL = {"max_digits": 16, "decimal_places": 3, "allow_null": True}
_QUOTE = {"max_digits": 7, "decimal_places": 1, "allow_null": True}
_EURO = {"max_digits": 16, "decimal_places": 2}


class RMAKennzahlenSerializer(serializers.Serializer):
    rueckgaben = serializers.IntegerField()
    warenwert = serializers.DecimalField(**_EURO)
    gutschrift = serializers.DecimalField(**_EURO)
    kosten = serializers.DecimalField(**_EURO)
    geliefert = serializers.DecimalField(**_ZAHL)
    retourniert = serializers.DecimalField(**_ZAHL)
    quote = serializers.DecimalField(**_QUOTE)
    offen = serializers.DictField(child=serializers.IntegerField(), help_text="Offene Retouren je Status.")


class RMAQuoteArtikelSerializer(serializers.Serializer):
    artikel_id = serializers.IntegerField()
    artikelnummer = serializers.CharField()
    bezeichnung = serializers.CharField()
    retourniert = serializers.DecimalField(**_ZAHL)
    geliefert = serializers.DecimalField(**_ZAHL)
    quote = serializers.DecimalField(**_QUOTE)
    rueckgaben = serializers.IntegerField()


class RMAQuoteKundeSerializer(serializers.Serializer):
    kunde_id = serializers.IntegerField()
    kundennummer = serializers.CharField()
    kunde = serializers.CharField()
    rueckgaben = serializers.IntegerField()
    lieferungen = serializers.IntegerField()
    retourniert = serializers.DecimalField(**_ZAHL)
    geliefert = serializers.DecimalField(**_ZAHL)
    quote = serializers.DecimalField(**_QUOTE)
    warenwert = serializers.DecimalField(**_EURO)
    gutschrift = serializers.DecimalField(**_EURO)
    kosten = serializers.DecimalField(**_EURO)


class RMAGrundStatistikSerializer(serializers.Serializer):
    code = serializers.CharField()
    grund = serializers.CharField()
    positionen = serializers.IntegerField()
    menge = serializers.DecimalField(**_ZAHL)
    anteil = serializers.DecimalField(**_QUOTE)
    warenwert = serializers.DecimalField(**_EURO)


class RMAStatistikSerializer(serializers.Serializer):
    von = serializers.DateField()
    bis = serializers.DateField()
    kennzahlen = RMAKennzahlenSerializer()
    artikel = RMAQuoteArtikelSerializer(many=True)
    kunden = RMAQuoteKundeSerializer(many=True)
    gruende = RMAGrundStatistikSerializer(many=True)


class RMAStatistikView(APIView):
    """Retourenquote je Artikel/Kunde, Gründe und Kosten im Zeitraum (Quote = retournierte / gelieferte Menge).
    Auswertung statt Liste – daher wie die übrigen Auswertungs-Endpunkte ohne Seitenaufteilung."""
    permission_classes = [ModulRecht]
    modul_code = "rma"

    @extend_schema(parameters=[OpenApiParameter(n, OpenApiTypes.DATE, description=f.beschreibung)
                               for n, f in STATISTIK_PARAMETER.items()], responses=RMAStatistikSerializer)
    def get(self, request):
        fehler, werte = {}, {}
        for name, f in STATISTIK_PARAMETER.items():
            roh = request.query_params.get(name)
            if roh and roh.strip():
                try:
                    werte[name] = f.umwandeln(name, roh, None)
                except ValueError as exc:
                    fehler[name] = [str(exc)]
        std_von, std_bis = services.standard_zeitraum()
        von, bis = werte.get("von", std_von), werte.get("bis", std_bis)
        if not fehler and bis < von:
            fehler["bis"] = ["„Bis“ darf nicht vor „Von“ liegen."]
        if fehler:
            raise ValidationError(fehler)
        daten = {"von": von, "bis": bis, "kennzahlen": services.kennzahlen(von, bis),
                 "artikel": services.quote_je_artikel(von, bis), "kunden": services.quote_je_kunde(von, bis),
                 "gruende": services.gruende(von, bis)}
        return Response(RMAStatistikSerializer(daten).data)
