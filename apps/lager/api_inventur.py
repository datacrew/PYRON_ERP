"""REST-API der Inventur (Feature B2): Inventuren mit Zählaufträgen, Zählpositionen und unveränderlichem Protokoll.

Rechte (Modul lager): lesen; anlegen = Inventur anlegen; aendern = zählen, Zählauftrag/Zählung abschließen;
freigeben = Freigabe mit Buchung bzw. Zurückweisen; loeschen = Storno (nur ohne Buchung). Während einer
Blindzählung wird der Buchbestand nur Benutzern mit Recht „freigeben“ ausgegeben.
"""
from django.db.models import Count, Q
from drf_spectacular.utils import extend_schema, extend_schema_field, extend_schema_serializer
from rest_framework import mixins, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.core.api_standard import Filter
from apps.core.permissions import ModulRecht, hat_recht
from apps.stammdaten.models import Artikel

from . import inventur as I
from .models import Inventur, InventurPosition, InventurProtokoll, Lagerort, LagerFehler, Lagerplatz, Zaehlauftrag

M = "lager"


def _soll_sichtbar(inv, benutzer):
    return not (inv.blindzaehlung and inv.status == Inventur.Status.OFFEN) or hat_recht(benutzer, M, "freigeben")


class ZaehlauftragSerializer(serializers.ModelSerializer):
    anzahl = serializers.IntegerField(read_only=True)
    offen = serializers.IntegerField(read_only=True)

    class Meta:
        model = Zaehlauftrag
        fields = ["id", "nummer", "bezeichnung", "zone", "zugewiesen_an", "status", "anzahl", "offen",
                  "abgeschlossen_von", "abgeschlossen_am"]
        read_only_fields = fields


class InventurSerializer(serializers.ModelSerializer):
    lagerort_code = serializers.CharField(source="lagerort.code", read_only=True)
    anzahl = serializers.IntegerField(read_only=True)
    gezaehlt = serializers.IntegerField(read_only=True)
    zweit_offen = serializers.IntegerField(read_only=True)

    class Meta:
        model = Inventur
        fields = ["id", "nummer", "art", "lagerort", "lagerort_code", "zone", "artikel_praefix", "stichtag",
                  "bezeichnung", "verfahren", "blindzaehlung", "zweitzaehlung", "toleranz_prozent",
                  "zweitzaehlung_anderer_zaehler", "status", "anzahl", "gezaehlt", "zweit_offen", "erstellt_von",
                  "erstellt_am", "abgeschlossen_von", "abgeschlossen_am", "gebucht_von", "gebucht_am",
                  "storniert_von", "storniert_am", "storno_grund"]
        read_only_fields = fields


class InventurDetailSerializer(InventurSerializer):
    auftraege = serializers.SerializerMethodField()

    class Meta(InventurSerializer.Meta):
        fields = InventurSerializer.Meta.fields + ["auftraege"]
        read_only_fields = fields

    @extend_schema_field(ZaehlauftragSerializer(many=True))
    def get_auftraege(self, obj):
        qs = obj.auftraege.annotate(anzahl=Count("positionen"),
                                    offen=Count("positionen", filter=I.offene_zaehlung_q("positionen__")))
        return ZaehlauftragSerializer(qs, many=True).data


@extend_schema_serializer(component_name="InventurAnlage")
class InventurAnlageSerializer(serializers.Serializer):
    """Eingabe für eine neue Inventur (Zählliste aus den Beständen > 0 im Umfang)."""

    lagerort = serializers.PrimaryKeyRelatedField(queryset=Lagerort.objects.filter(aktiv=True))
    art = serializers.ChoiceField(choices=Inventur.Art.choices, default=Inventur.Art.STICHTAG)
    stichtag = serializers.DateField(required=False)
    bezeichnung = serializers.CharField(max_length=100, required=False, allow_blank=True, default="")
    zone = serializers.CharField(max_length=20, required=False, allow_blank=True, default="")
    artikel_praefix = serializers.CharField(max_length=40, required=False, allow_blank=True, default="")
    verfahren = serializers.ChoiceField(choices=Inventur.Verfahren.choices, default=Inventur.Verfahren.FORTSCHREIBUNG)
    blindzaehlung = serializers.BooleanField(default=True)
    zweitzaehlung = serializers.BooleanField(default=True)
    toleranz_prozent = serializers.DecimalField(max_digits=5, decimal_places=2, min_value=0, max_value=100,
                                                default=0)
    zweitzaehlung_anderer_zaehler = serializers.BooleanField(default=False)
    auftraege_je_zone = serializers.BooleanField(default=True, help_text="Je Zone einen Zählauftrag bilden.")


class InventurGrundSerializer(serializers.Serializer):
    grund = serializers.CharField(max_length=300, help_text="Pflicht: Grund der Zurückweisung bzw. des Stornos.")


class InventurZaehlSerializer(serializers.Serializer):
    """Zählung erfassen – entweder `position` oder `code` (Barcode: INVP-…, Charge/SN, Artikel/EAN)."""

    position = serializers.IntegerField(required=False)
    code = serializers.CharField(required=False, allow_blank=True)
    lagerplatz = serializers.PrimaryKeyRelatedField(queryset=Lagerplatz.objects, required=False, allow_null=True)
    menge = serializers.DecimalField(max_digits=14, decimal_places=3, min_value=0)
    addieren = serializers.BooleanField(default=False, help_text="Menge zur bisherigen Zählung addieren.")

    def validate(self, attrs):
        if not attrs.get("position") and not attrs.get("code"):
            raise serializers.ValidationError("Bitte „position“ oder „code“ angeben.")
        return attrs


@extend_schema_serializer(component_name="InventurNachtrag")
class InventurNachtragSerializer(serializers.Serializer):
    artikel = serializers.PrimaryKeyRelatedField(queryset=Artikel.objects)
    lagerplatz = serializers.PrimaryKeyRelatedField(queryset=Lagerplatz.objects, required=False, allow_null=True)
    chargennummer = serializers.CharField(required=False, allow_blank=True, default="")


@extend_schema_serializer(component_name="InventurZaehlauftragWahl")
class AuftragSerializer(serializers.Serializer):
    auftrag = serializers.IntegerField(help_text="ID des Zählauftrags.")


class InventurPositionSerializer(serializers.ModelSerializer):
    """Buchbestand/Abweichung/Werte sind während einer Blindzählung für Nicht-Freigeber `null`."""

    artikelnummer = serializers.CharField(source="artikel.artikelnummer", read_only=True)
    lagerplatz_code = serializers.CharField(source="lagerplatz.code", read_only=True, default=None)
    chargennummer = serializers.CharField(source="charge.chargennummer", read_only=True, default=None)
    code = serializers.CharField(read_only=True, help_text="Barcode-Inhalt des Zähletiketts.")
    offene_zaehlung = serializers.IntegerField(read_only=True, allow_null=True)
    abweichung = serializers.DecimalField(max_digits=14, decimal_places=3, read_only=True, allow_null=True)

    VERDECKT = ("sollmenge", "soll_bei_zaehlung", "abweichung", "differenz", "bewertungspreis", "wert_ist",
                "wert_differenz")

    class Meta:
        model = InventurPosition
        fields = ["id", "inventur", "zaehlauftrag", "code", "artikel", "artikelnummer", "lagerplatz",
                  "lagerplatz_code", "charge", "chargennummer", "bestandsart", "nachtrag", "sollmenge",
                  "zaehlung1", "zaehlung1_von", "zaehlung1_am", "zweitzaehlung_noetig", "zaehlung2", "zaehlung2_von",
                  "zaehlung2_am", "istmenge", "soll_bei_zaehlung", "offene_zaehlung", "abweichung", "differenz",
                  "bewertungspreis", "wert_ist", "wert_differenz", "bewegung"]
        read_only_fields = fields

    def to_representation(self, instance):
        daten = super().to_representation(instance)
        if not _soll_sichtbar(instance.inventur, self.context["request"].user):
            for feld in self.VERDECKT:
                daten[feld] = None
        return daten


class InventurProtokollSerializer(serializers.ModelSerializer):
    class Meta:
        model = InventurProtokoll
        fields = ["id", "inventur", "position", "aktion", "zaehlung", "menge", "sollmenge", "wert", "text",
                  "benutzer", "zeitpunkt"]
        read_only_fields = fields

    def to_representation(self, instance):
        daten = super().to_representation(instance)
        if not _soll_sichtbar(instance.inventur, self.context["request"].user):
            daten["sollmenge"] = daten["wert"] = None
        return daten


def _konflikt(exc):
    return Response({"fehler": str(exc)}, status=status.HTTP_409_CONFLICT)


class InventurViewSet(mixins.CreateModelMixin, viewsets.ReadOnlyModelViewSet):
    """Inventuren. POST legt eine Inventur samt Zählliste an; Statuswechsel über die Aktionen."""

    permission_classes = [ModulRecht]
    modul_code = M
    recht_aktionen = {"zaehlen": "aendern", "nachtragen": "aendern", "auftrag_abschliessen": "aendern",
                      "abschliessen": "aendern", "freigeben": "freigeben", "zurueckweisen": "freigeben",
                      "stornieren": "loeschen"}
    queryset = Inventur.objects.select_related("lagerort").annotate(
        anzahl=Count("positionen"), gezaehlt=Count("positionen", filter=Q(positionen__istmenge__isnull=False)),
        zweit_offen=Count("positionen", filter=Q(positionen__zweitzaehlung_noetig=True,
                                                 positionen__zaehlung2__isnull=True))).order_by("-stichtag", "-pk")
    filter_felder = {"status": Filter("status", "auswahl"), "art": Filter("art", "auswahl"),
                     "verfahren": Filter("verfahren", "auswahl"), "lagerort": Filter("lagerort", "ganzzahl"),
                     "zone": Filter("zone"),
                     "stichtag_von": Filter("stichtag", "datum", "gte", beschreibung="Stichtag ab (JJJJ-MM-TT)."),
                     "stichtag_bis": Filter("stichtag", "datum", "lte", beschreibung="Stichtag bis (JJJJ-MM-TT).")}
    suche_felder = ("nummer", "bezeichnung")
    sortier_felder = ("stichtag", "nummer", "status", "erstellt_am")

    def get_serializer_class(self):
        if self.action == "create":
            return InventurAnlageSerializer
        return InventurDetailSerializer if self.action == "retrieve" else InventurSerializer

    def _antwort(self, inv, code=status.HTTP_200_OK):
        inv = self.get_queryset().get(pk=inv.pk)
        return Response(InventurDetailSerializer(inv, context={"request": self.request}).data, status=code)

    @extend_schema(request=InventurAnlageSerializer, responses={201: InventurDetailSerializer})
    def create(self, request, *args, **kwargs):
        s = InventurAnlageSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        d = dict(s.validated_data)
        lagerort = d.pop("lagerort")
        try:
            inv = I.anlegen(lagerort, d.pop("stichtag", None), d.pop("bezeichnung", ""), request.user, **d)
        except LagerFehler as exc:
            return _konflikt(exc)
        return self._antwort(inv, status.HTTP_201_CREATED)

    @extend_schema(request=InventurZaehlSerializer, responses=InventurPositionSerializer,
                   description="Zählung erfassen (Recht „aendern“). Löst bei Abweichung über der Toleranz die "
                               "Zweitzählung aus; jede Erfassung wird unveränderlich protokolliert.")
    @action(detail=True, methods=["post"])
    def zaehlen(self, request, pk=None):
        inv = self.get_object()
        s = InventurZaehlSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        try:
            if d.get("position"):
                pos = inv.positionen.filter(pk=d["position"]).first()
                if pos is None:
                    raise LagerFehler("Position gehört nicht zu dieser Inventur.")
            else:
                treffer = I.scan_aufloesen(inv, d["code"], d.get("lagerplatz"))["positionen"]
                if len(treffer) != 1:
                    raise LagerFehler("Code nicht eindeutig – bitte Position angeben." if treffer
                                      else "Keine passende Position gefunden.")
                pos = treffer[0]
            pos = I.zaehlen(pos, d["menge"], request.user, addieren=d["addieren"])
        except LagerFehler as exc:
            return _konflikt(exc)
        return Response(InventurPositionSerializer(pos, context={"request": request}).data)

    @extend_schema(request=InventurNachtragSerializer, responses={201: InventurPositionSerializer},
                   description="Beim Zählen gefundene, nicht in der Zählliste enthaltene Ware nachtragen.")
    @action(detail=True, methods=["post"])
    def nachtragen(self, request, pk=None):
        inv = self.get_object()
        s = InventurNachtragSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        try:
            pos = I.nachtragen(inv, d["artikel"], d.get("lagerplatz"), d["chargennummer"], request.user)
        except LagerFehler as exc:
            return _konflikt(exc)
        return Response(InventurPositionSerializer(pos, context={"request": request}).data,
                        status=status.HTTP_201_CREATED)

    @extend_schema(request=AuftragSerializer, responses=InventurDetailSerializer,
                   description="Zählauftrag abschließen (alle Positionen des Auftrags gezählt).")
    @action(detail=True, methods=["post"])
    def auftrag_abschliessen(self, request, pk=None):
        inv = self.get_object()
        s = AuftragSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        auftrag = inv.auftraege.filter(pk=s.validated_data["auftrag"]).first()
        if auftrag is None:
            return _konflikt(LagerFehler("Zählauftrag gehört nicht zu dieser Inventur."))
        try:
            I.auftrag_abschliessen(auftrag, request.user)
        except LagerFehler as exc:
            return _konflikt(exc)
        return self._antwort(inv)

    @extend_schema(request=None, responses=InventurDetailSerializer,
                   description="Zählung abschließen → „Zur Freigabe“ (alle Positionen gezählt, keine offene "
                               "Zweitzählung).")
    @action(detail=True, methods=["post"])
    def abschliessen(self, request, pk=None):
        inv = self.get_object()
        try:
            I.zaehlung_abschliessen(inv, request.user)
        except LagerFehler as exc:
            return _konflikt(exc)
        return self._antwort(inv)

    @extend_schema(request=None, responses=InventurDetailSerializer,
                   description="Freigabe (Recht „freigeben“): Bewertung zum Bestandspreis und unveränderliche "
                               "Buchung der Differenzen als Inventurkorrektur.")
    @action(detail=True, methods=["post"])
    def freigeben(self, request, pk=None):
        inv = self.get_object()
        try:
            I.freigeben(inv, request.user)
        except LagerFehler as exc:
            return _konflikt(exc)
        return self._antwort(inv)

    @extend_schema(request=InventurGrundSerializer, responses=InventurDetailSerializer,
                   description="Zur Nachzählung zurückgeben (Recht „freigeben“).")
    @action(detail=True, methods=["post"])
    def zurueckweisen(self, request, pk=None):
        return self._mit_grund(I.zurueckweisen)

    @extend_schema(request=InventurGrundSerializer, responses=InventurDetailSerializer,
                   description="Inventur ohne Buchung stornieren (Recht „loeschen“).")
    @action(detail=True, methods=["post"])
    def stornieren(self, request, pk=None):
        return self._mit_grund(I.stornieren)

    def _mit_grund(self, funktion):
        inv = self.get_object()
        s = InventurGrundSerializer(data=self.request.data)
        s.is_valid(raise_exception=True)
        try:
            funktion(inv, self.request.user, s.validated_data["grund"])
        except LagerFehler as exc:
            return _konflikt(exc)
        return self._antwort(inv)


class InventurPositionViewSet(viewsets.ReadOnlyModelViewSet):
    """Zählpositionen (lesend); Zählen über `POST /api/v1/inventuren/{id}/zaehlen/`."""

    permission_classes = [ModulRecht]
    modul_code = M
    serializer_class = InventurPositionSerializer
    queryset = InventurPosition.objects.select_related("inventur", "artikel", "lagerplatz", "charge")
    filter_felder = {"inventur": Filter("inventur", "ganzzahl"), "zaehlauftrag": Filter("zaehlauftrag", "ganzzahl"),
                     "artikel": Filter("artikel", "ganzzahl"), "lagerplatz": Filter("lagerplatz", "ganzzahl"),
                     "zweitzaehlung_noetig": Filter("zweitzaehlung_noetig", "bool"),
                     "offen": Filter(typ="bool", methode="filter_offen",
                                     beschreibung="ja: noch zu zählen (inkl. offener Zweitzählung).")}
    suche_felder = ("artikel__artikelnummer", "artikel__bezeichnung", "lagerplatz__code", "charge__chargennummer")
    sortier_felder = {"lagerplatz": "lagerplatz__code", "artikel": "artikel__artikelnummer", "id": "pk"}

    def filter_offen(self, qs, wert):
        return qs.filter(I.OFFENE_ZAEHLUNG) if wert else qs.exclude(I.OFFENE_ZAEHLUNG)


class InventurProtokollViewSet(viewsets.ReadOnlyModelViewSet):
    """Unveränderliches Inventurprotokoll (GoBD)."""

    permission_classes = [ModulRecht]
    modul_code = M
    serializer_class = InventurProtokollSerializer
    queryset = InventurProtokoll.objects.select_related("inventur")
    filter_felder = {"inventur": Filter("inventur", "ganzzahl"), "position": Filter("position", "ganzzahl"),
                     "aktion": Filter("aktion", "auswahl"), "benutzer": Filter("benutzer", "ganzzahl")}
    sortier_felder = ("zeitpunkt",)
