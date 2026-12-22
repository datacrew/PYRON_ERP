"""REST-API Instandhaltung (P5 E3) unter ``/api/v1/instandhaltung/``. Konventionen aus Feature 19: Filter/Suche/
Sortierung, Seitenaufteilung, ungültige Parameter → 400, Fachfehler → 409 ``{"fehler": ...}``.

Rechte (Modul ``instandhaltung``): lesen = alles ansehen; anlegen = Störung melden, Zählerstand erfassen
(Werker/Mobil); aendern = Pläne, Zähler und Aufträge anlegen/ändern, einplanen (Ausfallzeit), beginnen,
Ersatzteile buchen, Störmeldung übernehmen/ablehnen; freigeben = erledigen (Wartungsnachweis mit SHA-256);
loeschen = Auftrag stornieren. Erledigte Aufträge, Zählerstände, Entnahmen und das Protokoll sind unveränderbar."""
from django.db import transaction
from django.http import HttpResponse
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema, extend_schema_field, extend_schema_serializer
from rest_framework import mixins, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.core.api_standard import Filter
from apps.core.permissions import ModulRecht

from . import services
from .models import (IHFehler, IHProtokoll, Prioritaet, Ersatzteilentnahme, Stoermeldung, Wartungsauftrag,
                     Wartungsplan, WartungsplanTeil, Zaehler, Zaehlerstand)

MODUL = "instandhaltung"
OBJEKT = ("arbeitsplatz", "anlage", "werkzeug")


class _FachfehlerMixin:
    def handle_exception(self, exc):
        if isinstance(exc, IHFehler):
            return Response({"fehler": str(exc)}, status=status.HTTP_409_CONFLICT)
        return super().handle_exception(exc)


class _ObjektSerializer(serializers.ModelSerializer):
    objekt_text = serializers.CharField(read_only=True)

    def validate(self, attrs):
        attrs = super().validate(attrs)
        ap = attrs.get("arbeitsplatz", getattr(self.instance, "arbeitsplatz", None))
        an = attrs.get("anlage", getattr(self.instance, "anlage", None))
        wz = attrs.get("werkzeug", getattr(self.instance, "werkzeug", None))
        if not (ap or an or wz):
            raise serializers.ValidationError("Bitte einen Arbeitsplatz, eine Anlage oder ein Werkzeug angeben.")
        return attrs


# ------------------------------------------------------------------ Serializer

class ZaehlerSerializer(_ObjektSerializer):
    class Meta:
        model = Zaehler
        fields = ["id", "bezeichnung", "arbeitsplatz", "anlage", "werkzeug", "objekt_text", "einheit", "stand", "stand_am",
                  "aktiv"]
        read_only_fields = ["stand", "stand_am"]


class ZaehlerstandSerializer(serializers.ModelSerializer):
    class Meta:
        model = Zaehlerstand
        fields = ["id", "zaehler", "stand", "zeitpunkt", "quelle", "bemerkung", "benutzer"]
        read_only_fields = fields


@extend_schema_serializer(component_name="IHZaehlerAblesung")
class AblesungSerializer(serializers.Serializer):
    zaehler = serializers.PrimaryKeyRelatedField(queryset=Zaehler.objects.filter(aktiv=True))
    stand = serializers.DecimalField(max_digits=14, decimal_places=2, min_value=0)
    bemerkung = serializers.CharField(max_length=200, required=False, allow_blank=True, default="")


class WartungsplanTeilSerializer(serializers.ModelSerializer):
    class Meta:
        model = WartungsplanTeil
        fields = ["id", "artikel", "menge"]


@extend_schema_serializer(component_name="IHFaelligkeit")
class FaelligkeitSerializer(serializers.Serializer):
    faellig = serializers.BooleanField()
    datum = serializers.DateField(allow_null=True)
    zaehlerstand = serializers.DecimalField(max_digits=14, decimal_places=2, allow_null=True, source="stand")
    zaehler_aktuell = serializers.DecimalField(max_digits=14, decimal_places=2, allow_null=True)
    grund = serializers.CharField()


class WartungsplanSerializer(_ObjektSerializer):
    teile = WartungsplanTeilSerializer(many=True, read_only=True)
    naechste_faelligkeit = serializers.SerializerMethodField()

    class Meta:
        model = Wartungsplan
        fields = ["id", "code", "bezeichnung", "beschreibung", "arbeitsplatz", "anlage", "werkzeug", "objekt_text",
                  "taetigkeiten", "intervall_wert", "intervall_einheit", "zaehler", "intervall_zaehler", "beginn",
                  "letzte_ausfuehrung", "letzter_zaehlerstand", "vorlauf_tage", "vorlauf_zaehler", "dauer_stunden",
                  "dauer_tage", "automatisch_einplanen", "verantwortlich", "aktiv", "teile", "naechste_faelligkeit",
                  "erstellt_am", "geaendert_am"]
        read_only_fields = ["letzte_ausfuehrung", "letzter_zaehlerstand", "erstellt_am", "geaendert_am"]

    @extend_schema_field(FaelligkeitSerializer)
    def get_naechste_faelligkeit(self, obj):
        return FaelligkeitSerializer(services.faelligkeit(obj)).data

    def validate(self, attrs):
        attrs = super().validate(attrs)
        wert = attrs.get("intervall_wert", getattr(self.instance, "intervall_wert", None))
        zaehler = attrs.get("zaehler", getattr(self.instance, "zaehler", None))
        iz = attrs.get("intervall_zaehler", getattr(self.instance, "intervall_zaehler", None))
        if not (wert and wert > 0) and not (zaehler and iz and iz > 0):
            raise serializers.ValidationError("Bitte ein Zeitintervall und/oder Zähler mit Zählerintervall angeben.")
        if (attrs.get("dauer_tage", getattr(self.instance, "dauer_tage", 1)) or 0) < 1:
            raise serializers.ValidationError({"dauer_tage": "Mindestens 1 Tag."})
        return attrs


class StoermeldungSerializer(_ObjektSerializer):
    class Meta:
        model = Stoermeldung
        fields = ["id", "nummer", "arbeitsplatz", "anlage", "werkzeug", "objekt_text", "beschreibung", "prioritaet",
                  "stillstand", "status", "gemeldet_von", "gemeldet_am", "ablehnungsgrund"]
        read_only_fields = ["nummer", "status", "gemeldet_von", "gemeldet_am", "ablehnungsgrund"]


class ErsatzteilentnahmeSerializer(serializers.ModelSerializer):
    artikelnummer = serializers.CharField(source="artikel.artikelnummer", read_only=True)

    class Meta:
        model = Ersatzteilentnahme
        fields = ["id", "auftrag", "art", "artikel", "artikelnummer", "charge", "lagerort", "lagerplatz", "menge",
                  "wert", "bewegung", "benutzer", "zeitpunkt"]
        read_only_fields = fields


class WartungsauftragSerializer(serializers.ModelSerializer):
    objekt_text = serializers.CharField(read_only=True)
    plan_code = serializers.CharField(source="plan.code", read_only=True, default=None)
    stoermeldung_nummer = serializers.CharField(source="stoermeldung.nummer", read_only=True, default=None)
    nachweis_ok = serializers.BooleanField(read_only=True, allow_null=True)

    class Meta:
        model = Wartungsauftrag
        fields = ["id", "nummer", "art", "titel", "beschreibung", "arbeitsplatz", "anlage", "werkzeug", "objekt_text", "plan",
                  "plan_code", "stoermeldung", "stoermeldung_nummer", "prioritaet", "status", "faellig_am",
                  "faellig_zaehlerstand", "checkliste", "geplant_von", "geplant_bis", "stunden_je_tag",
                  "ausfallzeit", "zustaendig", "begonnen_am", "erledigt_am", "erledigt_von", "ausgefuehrt_von",
                  "arbeitszeit_stunden", "zaehlerstand_erledigung", "ergebnis", "nachweis_pruefsumme",
                  "nachweis_ok", "stornogrund", "erstellt_von", "erstellt_am"]
        read_only_fields = fields


@extend_schema_serializer(component_name="IHAuftragAnlegen")
class AuftragAnlegenSerializer(serializers.ModelSerializer):
    checkliste = serializers.ListField(child=serializers.CharField(max_length=300), required=False, default=list,
                                       help_text="Tätigkeiten (eine je Eintrag).")

    class Meta:
        model = Wartungsauftrag
        fields = ["titel", "beschreibung", "art", "arbeitsplatz", "anlage", "werkzeug", "prioritaet",
                  "faellig_am",
                  "zustaendig", "checkliste"]
        extra_kwargs = {"art": {"default": Wartungsauftrag.Art.SONSTIG}}


@extend_schema_serializer(component_name="IHEinplanen")
class EinplanenSerializer(serializers.Serializer):
    von = serializers.DateField()
    bis = serializers.DateField(required=False, allow_null=True, default=None)
    stunden_je_tag = serializers.DecimalField(max_digits=4, decimal_places=2, required=False, allow_null=True,
                                              default=None, help_text="Leer = ganztägiger Stillstand.")


@extend_schema_serializer(component_name="IHErsatzteil")
class ErsatzteilSerializer(serializers.Serializer):
    artikel = serializers.IntegerField()
    menge = serializers.DecimalField(max_digits=12, decimal_places=3)
    lagerort = serializers.IntegerField()
    lagerplatz = serializers.IntegerField(required=False, allow_null=True, default=None)
    chargennummer = serializers.CharField(max_length=60, required=False, allow_blank=True, default="")
    rueckgabe = serializers.BooleanField(required=False, default=False)


@extend_schema_serializer(component_name="IHErledigen")
class ErledigenSerializer(serializers.Serializer):
    erledigt_am = serializers.DateField(required=False, allow_null=True, default=None)
    ergebnis = serializers.CharField()
    ausgefuehrt_von = serializers.CharField(max_length=120, required=False, allow_blank=True, default="")
    arbeitszeit_stunden = serializers.DecimalField(max_digits=8, decimal_places=2, required=False, allow_null=True,
                                                   default=None)
    zaehlerstand = serializers.DecimalField(max_digits=14, decimal_places=2, required=False, allow_null=True,
                                            default=None)
    erledigte_punkte = serializers.ListField(child=serializers.IntegerField(min_value=0), required=False,
                                             default=list, help_text="Indizes der erledigten Checklistenpunkte.")


@extend_schema_serializer(component_name="IHGrund")
class GrundSerializer(serializers.Serializer):
    grund = serializers.CharField(max_length=300)


class IHProtokollSerializer(serializers.ModelSerializer):
    class Meta:
        model = IHProtokoll
        fields = ["id", "aktion", "auftrag", "plan", "stoermeldung", "bezug", "text", "benutzer", "zeitpunkt"]
        read_only_fields = fields


# ------------------------------------------------------------------ ViewSets

class ZaehlerViewSet(mixins.CreateModelMixin, mixins.UpdateModelMixin, viewsets.ReadOnlyModelViewSet):
    """Betriebsstunden-/Stückzähler je Arbeitsplatz/Anlage/Werkzeug (Grundlage zählerbasierter Wartung)."""
    permission_classes = [ModulRecht]
    modul_code = MODUL
    recht_aktionen = {"create": "aendern"}
    serializer_class = ZaehlerSerializer
    queryset = Zaehler.objects.select_related(*OBJEKT)
    filter_felder = {"arbeitsplatz": Filter("arbeitsplatz", "ganzzahl"), "anlage": Filter("anlage", "ganzzahl"),
                     "werkzeug": Filter("werkzeug", "ganzzahl"),
                     "einheit": Filter("einheit", "auswahl"), "aktiv": Filter("aktiv", "bool")}
    suche_felder = ("bezeichnung",)
    sortier_felder = ("bezeichnung", "stand")


class ZaehlerstandViewSet(_FachfehlerMixin, mixins.CreateModelMixin, viewsets.ReadOnlyModelViewSet):
    """Zählerablesungen (unveränderbar; der Stand darf nicht kleiner werden)."""
    permission_classes = [ModulRecht]
    modul_code = MODUL
    queryset = Zaehlerstand.objects.all()
    filter_felder = {"zaehler": Filter("zaehler", "ganzzahl"), "quelle": Filter("quelle", "auswahl")}
    sortier_felder = ("zeitpunkt", "stand")

    def get_serializer_class(self):
        return AblesungSerializer if self.action == "create" else ZaehlerstandSerializer

    @extend_schema(request=AblesungSerializer, responses={201: ZaehlerstandSerializer})
    def create(self, request, *args, **kwargs):
        ser = AblesungSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        d = ser.validated_data
        zs = services.zaehler_ablesen(d["zaehler"], d["stand"], benutzer=request.user, bemerkung=d["bemerkung"])
        return Response(ZaehlerstandSerializer(zs).data, status=status.HTTP_201_CREATED)


class WartungsplanViewSet(_FachfehlerMixin, mixins.CreateModelMixin, mixins.UpdateModelMixin,
                          viewsets.ReadOnlyModelViewSet):
    """Wartungspläne (zeit- und/oder zählerbasiert, „was zuerst eintritt“) mit Fälligkeit und Ersatzteilen."""
    permission_classes = [ModulRecht]
    modul_code = MODUL
    recht_aktionen = {"create": "aendern", "ausloesen": "aendern"}
    serializer_class = WartungsplanSerializer
    queryset = Wartungsplan.objects.select_related(*OBJEKT, "zaehler").prefetch_related("teile")
    filter_felder = {"arbeitsplatz": Filter("arbeitsplatz", "ganzzahl"), "anlage": Filter("anlage", "ganzzahl"),
                     "werkzeug": Filter("werkzeug", "ganzzahl"),
                     "aktiv": Filter("aktiv", "bool"), "zaehler": Filter("zaehler", "ganzzahl")}
    suche_felder = ("code", "bezeichnung")
    sortier_felder = ("code", "letzte_ausfuehrung")

    def perform_create(self, serializer):
        with transaction.atomic():
            plan = serializer.save()
            services.protokollieren(IHProtokoll.Aktion.PLAN, "angelegt (API)", plan=plan, benutzer=self.request.user)

    def perform_update(self, serializer):
        with transaction.atomic():
            geaendert = ", ".join(sorted(serializer.validated_data)) or "–"
            plan = serializer.save()
            services.protokollieren(IHProtokoll.Aktion.PLAN, f"geändert (API): {geaendert}"[:500], plan=plan,
                                    benutzer=self.request.user)

    @extend_schema(request=None, responses={201: WartungsauftragSerializer})
    @action(detail=True, methods=["post"])
    def ausloesen(self, request, pk=None):
        """Wartungsauftrag aus dem Plan sofort erzeugen (unabhängig von der Fälligkeit)."""
        a = services.auftrag_aus_plan(self.get_object(), benutzer=request.user)
        return Response(WartungsauftragSerializer(a).data, status=status.HTTP_201_CREATED)


class StoermeldungViewSet(_FachfehlerMixin, mixins.CreateModelMixin, viewsets.ReadOnlyModelViewSet):
    """Störmeldungen (Werker/Mobil melden; Planung übernimmt als Störungsauftrag oder lehnt ab)."""
    permission_classes = [ModulRecht]
    modul_code = MODUL
    recht_aktionen = {"create": "anlegen", "uebernehmen": "aendern", "ablehnen": "aendern"}
    serializer_class = StoermeldungSerializer
    queryset = Stoermeldung.objects.select_related(*OBJEKT)
    filter_felder = {"status": Filter("status", "auswahl"), "prioritaet": Filter("prioritaet", "auswahl"),
                     "arbeitsplatz": Filter("arbeitsplatz", "ganzzahl"), "anlage": Filter("anlage", "ganzzahl"),
                     "werkzeug": Filter("werkzeug", "ganzzahl"),
                     "stillstand": Filter("stillstand", "bool")}
    suche_felder = ("nummer", "beschreibung")
    sortier_felder = ("gemeldet_am", "nummer", "prioritaet")

    def create(self, request, *args, **kwargs):
        ser = StoermeldungSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        d = ser.validated_data
        m = services.stoerung_melden(beschreibung=d["beschreibung"], arbeitsplatz=d.get("arbeitsplatz"),
                                     anlage=d.get("anlage"), werkzeug=d.get("werkzeug"),
                                     prioritaet=d.get("prioritaet", Prioritaet.MITTEL),
                                     stillstand=d.get("stillstand", False), benutzer=request.user)
        return Response(StoermeldungSerializer(m).data, status=status.HTTP_201_CREATED)

    @extend_schema(request=None, responses={201: WartungsauftragSerializer})
    @action(detail=True, methods=["post"])
    def uebernehmen(self, request, pk=None):
        """Als Störungsauftrag übernehmen (bei Stillstand sofort Ausfallzeit für heute)."""
        a = services.stoerung_uebernehmen(self.get_object(), benutzer=request.user)
        return Response(WartungsauftragSerializer(a).data, status=status.HTTP_201_CREATED)

    @extend_schema(request=GrundSerializer, responses={200: StoermeldungSerializer})
    @action(detail=True, methods=["post"])
    def ablehnen(self, request, pk=None):
        ser = GrundSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        m = services.stoerung_ablehnen(self.get_object(), ser.validated_data["grund"], benutzer=request.user)
        return Response(StoermeldungSerializer(m).data)


class WartungsauftragViewSet(_FachfehlerMixin, mixins.CreateModelMixin, viewsets.ReadOnlyModelViewSet):
    """Wartungsaufträge: einplanen (Ausfallzeit), beginnen, Ersatzteile, erledigen (Nachweis), stornieren."""
    permission_classes = [ModulRecht]
    modul_code = MODUL
    recht_aktionen = {"create": "aendern", "einplanen": "aendern", "beginnen": "aendern", "ersatzteil": "aendern",
                      "erledigen": "freigeben", "stornieren": "loeschen", "nachweis": "lesen",
                      "entnahmen": "lesen"}
    queryset = Wartungsauftrag.objects.select_related("plan", "stoermeldung", *OBJEKT)
    filter_felder = {"status": Filter("status", "auswahl"), "art": Filter("art", "auswahl"),
                     "prioritaet": Filter("prioritaet", "auswahl"), "plan": Filter("plan", "ganzzahl"),
                     "arbeitsplatz": Filter("arbeitsplatz", "ganzzahl"), "anlage": Filter("anlage", "ganzzahl"),
                     "werkzeug": Filter("werkzeug", "ganzzahl"),
                     "faellig_bis": Filter("faellig_am", "datum", "lte"),
                     "erledigt_ab": Filter("erledigt_am", "datum", "gte")}
    suche_felder = ("nummer", "titel")
    sortier_felder = ("nummer", "faellig_am", "geplant_von", "erledigt_am", "prioritaet")

    def get_serializer_class(self):
        return AuftragAnlegenSerializer if self.action == "create" else WartungsauftragSerializer

    @extend_schema(request=AuftragAnlegenSerializer, responses={201: WartungsauftragSerializer})
    def create(self, request, *args, **kwargs):
        ser = AuftragAnlegenSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        d = dict(ser.validated_data)
        d["checkliste"] = [{"text": t.strip(), "erledigt": False} for t in d.get("checkliste", []) if t.strip()]
        a = services.auftrag_anlegen(benutzer=request.user, **d)
        return Response(WartungsauftragSerializer(a).data, status=status.HTTP_201_CREATED)

    @extend_schema(request=EinplanenSerializer, responses={200: WartungsauftragSerializer})
    @action(detail=True, methods=["post"])
    def einplanen(self, request, pk=None):
        """Einplanen; mit Arbeitsplatz wird eine Ausfallzeit in der Kapazitätsplanung angelegt/angepasst."""
        ser = EinplanenSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        d = ser.validated_data
        a = services.einplanen(self.get_object(), d["von"], d["bis"], d["stunden_je_tag"], benutzer=request.user)
        return Response(WartungsauftragSerializer(a).data)

    @extend_schema(request=None, responses={200: WartungsauftragSerializer})
    @action(detail=True, methods=["post"])
    def beginnen(self, request, pk=None):
        return Response(WartungsauftragSerializer(services.beginnen(self.get_object(), request.user)).data)

    @extend_schema(request=ErsatzteilSerializer, responses={201: ErsatzteilentnahmeSerializer})
    @action(detail=True, methods=["post"])
    def ersatzteil(self, request, pk=None):
        """Ersatzteil aus dem Lager entnehmen bzw. zurückgeben (Lagerbewegung mit Quelle „instandhaltung“)."""
        from apps.lager.models import Lagerort, Lagerplatz, LagerFehler
        from apps.lager.services import charge_holen
        from apps.stammdaten.models import Artikel

        ser = ErsatzteilSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        d = ser.validated_data
        fehler = {}
        artikel = Artikel.objects.filter(pk=d["artikel"]).first() or fehler.setdefault("artikel", "Unbekannt.")
        ort = Lagerort.objects.filter(pk=d["lagerort"]).first() or fehler.setdefault("lagerort", "Unbekannt.")
        platz = None
        if d["lagerplatz"]:
            platz = Lagerplatz.objects.filter(pk=d["lagerplatz"]).first() or fehler.setdefault("lagerplatz",
                                                                                               "Unbekannt.")
        if fehler:
            raise serializers.ValidationError(fehler)
        charge = None
        if d["chargennummer"]:
            try:
                charge = charge_holen(artikel, d["chargennummer"])
            except LagerFehler as exc:
                raise IHFehler(str(exc)) from None
        e = services.ersatzteil_buchen(self.get_object(), artikel, d["menge"], ort, lagerplatz=platz, charge=charge,
                                       rueckgabe=d["rueckgabe"], benutzer=request.user)
        return Response(ErsatzteilentnahmeSerializer(e).data, status=status.HTTP_201_CREATED)

    @extend_schema(responses={200: ErsatzteilentnahmeSerializer(many=True)})
    @action(detail=True, methods=["get"])
    def entnahmen(self, request, pk=None):
        qs = self.get_object().entnahmen.select_related("artikel").order_by("pk")
        return Response(ErsatzteilentnahmeSerializer(qs, many=True).data)

    @extend_schema(request=ErledigenSerializer, responses={200: WartungsauftragSerializer})
    @action(detail=True, methods=["post"])
    def erledigen(self, request, pk=None):
        """Erledigen: Wartungsnachweis erzeugen und per SHA-256 festschreiben (danach unveränderbar)."""
        ser = ErledigenSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        a = services.erledigen(self.get_object(), benutzer=request.user, **ser.validated_data)
        return Response(WartungsauftragSerializer(a).data)

    @extend_schema(request=GrundSerializer, responses={200: WartungsauftragSerializer})
    @action(detail=True, methods=["post"])
    def stornieren(self, request, pk=None):
        ser = GrundSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        a = services.stornieren(self.get_object(), ser.validated_data["grund"], benutzer=request.user)
        return Response(WartungsauftragSerializer(a).data)

    @extend_schema(responses={(200, "text/plain"): OpenApiTypes.BINARY})
    @action(detail=True, methods=["get"])
    def nachweis(self, request, pk=None):
        """Wartungsnachweis als Textdatei (nur erledigte Aufträge)."""
        a = self.get_object()
        if a.status != Wartungsauftrag.Status.ERLEDIGT:
            raise IHFehler("Ein Wartungsnachweis liegt erst nach der Erledigung vor.")
        antwort = HttpResponse(f"{a.nachweis}\n\nSHA-256: {a.nachweis_pruefsumme}\n".encode("utf-8"),
                               content_type="text/plain; charset=utf-8")
        antwort["Content-Disposition"] = f'attachment; filename="Wartungsnachweis_{a.nummer}.txt"'
        return antwort


class IHProtokollViewSet(viewsets.ReadOnlyModelViewSet):
    """Unveränderliches Instandhaltungsprotokoll."""
    permission_classes = [ModulRecht]
    modul_code = MODUL
    serializer_class = IHProtokollSerializer
    queryset = IHProtokoll.objects.all()
    filter_felder = {"aktion": Filter("aktion", "auswahl"), "auftrag": Filter("auftrag", "ganzzahl"),
                     "plan": Filter("plan", "ganzzahl"), "stoermeldung": Filter("stoermeldung", "ganzzahl")}
    suche_felder = ("bezug", "text")
    sortier_felder = ("zeitpunkt",)
