"""REST-API Kalkulation (P5 D1) unter ``/api/v1/kalkulation/``. Konventionen aus Feature 19: Filter/Suche/Sortierung,
Seitenaufteilung, ungültige Parameter → 400, Fachfehler → 409 ``{"fehler": ...}``.

Rechte (Modul ``kalkulation``): lesen = alles ansehen; anlegen = Kalkulation erstellen/ändern/neu berechnen,
BAB-Periode anlegen/berechnen; aendern = Grundlagen und Sätze pflegen; freigeben = BAB abschließen, Sätze übernehmen,
Kalkulation festschreiben; loeschen = Entwürfe löschen. Abgeschlossene Perioden und festgeschriebene Kalkulationen
sind unveränderbar (GoBD)."""
from django.db.models import ProtectedError, Q
from drf_spectacular.utils import OpenApiResponse, extend_schema, extend_schema_field, extend_schema_serializer
from rest_framework import mixins, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.core.api_standard import Filter
from apps.core.permissions import ModulRecht

from . import services
from .models import (BABPeriode, Kalkulation, KalkulationFehler, Kostenart, Kostenstelle, Leistungsbeziehung,
                     Stundensatz, Verteilungsschluessel, Zuschlagssatz)

PFLEGE = {"create": "aendern", "update": "aendern", "partial_update": "aendern", "destroy": "aendern"}


class _FachfehlerMixin:
    def handle_exception(self, exc):
        if isinstance(exc, KalkulationFehler):
            return Response({"fehler": str(exc)}, status=status.HTTP_409_CONFLICT)
        if isinstance(exc, ProtectedError):
            return Response({"fehler": "Datensatz wird noch verwendet – bitte deaktivieren."},
                            status=status.HTTP_409_CONFLICT)
        return super().handle_exception(exc)


class _JsonFeld(serializers.Field):
    """Gespeichertes Ergebnis-JSON als Objekt (Beträge als Zeichenketten, exakt)."""

    def __init__(self, **kwargs):
        kwargs.setdefault("read_only", True)
        super().__init__(**kwargs)

    def to_representation(self, wert):
        return wert


_JsonFeld = extend_schema_field({"type": "object", "nullable": True, "additionalProperties": True})(_JsonFeld)


# ---------------------------------------------------------------- Grundlagen

class KostenstelleSerializer(serializers.ModelSerializer):
    class Meta:
        model = Kostenstelle
        fields = ["id", "nummer", "bezeichnung", "bereich", "reihenfolge", "aktiv"]


class KostenartSerializer(serializers.ModelSerializer):
    class Meta:
        model = Kostenart
        fields = ["id", "nummer", "bezeichnung", "art", "konto_von", "konto_bis", "aktiv"]

    def validate(self, daten):
        von = daten.get("konto_von", getattr(self.instance, "konto_von", ""))
        bis = daten.get("konto_bis", getattr(self.instance, "konto_bis", ""))
        if bool(von) != bool(bis):
            raise serializers.ValidationError("Kontenbereich vollständig (von und bis) oder gar nicht angeben.")
        if von and (len(von) != len(bis) or von > bis):
            raise serializers.ValidationError("„Konto von“ muss kleiner/gleich „Konto bis“ sein (gleiche Stellenzahl).")
        return daten


class SchluesselSerializer(serializers.ModelSerializer):
    class Meta:
        model = Verteilungsschluessel
        fields = ["id", "kostenart", "kostenstelle", "anteil"]

    def validate_kostenart(self, ka):
        if ka.art != Kostenart.Art.GEMEINKOSTEN:
            raise serializers.ValidationError("Verteilungsschlüssel nur für Gemeinkostenarten.")
        return ka


class LeistungSerializer(serializers.ModelSerializer):
    class Meta:
        model = Leistungsbeziehung
        fields = ["id", "von", "an", "menge", "einheit"]

    def validate(self, daten):
        von = daten.get("von", getattr(self.instance, "von", None))
        an = daten.get("an", getattr(self.instance, "an", None))
        if von and not von.ist_vorkostenstelle:
            raise serializers.ValidationError({"von": "Nur Vorkostenstellen geben Leistungen ab."})
        if von and von == an:
            raise serializers.ValidationError("Eine Kostenstelle kann nicht an sich selbst leisten.")
        return daten


class _Pflege(_FachfehlerMixin, viewsets.ModelViewSet):
    permission_classes = [ModulRecht]
    modul_code = "kalkulation"
    recht_aktionen = PFLEGE


class KostenstelleViewSet(_Pflege):
    """Kostenstellen (Vorkostenstellen und Hauptkostenstellen Material/Fertigung/Verwaltung/Vertrieb)."""
    serializer_class = KostenstelleSerializer
    queryset = Kostenstelle.objects.all()
    filter_felder = {"bereich": Filter("bereich", "auswahl"), "aktiv": Filter("aktiv", "bool")}
    suche_felder = ("nummer", "bezeichnung")
    sortier_felder = ("nummer", "reihenfolge", "bezeichnung")


class KostenartViewSet(_Pflege):
    """Kostenarten mit Fibu-Kontenbereich (Quelle der Ist-Kosten)."""
    serializer_class = KostenartSerializer
    queryset = Kostenart.objects.all()
    filter_felder = {"art": Filter("art", "auswahl"), "aktiv": Filter("aktiv", "bool")}
    suche_felder = ("nummer", "bezeichnung")
    sortier_felder = ("nummer", "bezeichnung")


class SchluesselViewSet(_Pflege):
    """Verteilungsschlüssel der Gemeinkostenarten auf Kostenstellen (Gewichte)."""
    serializer_class = SchluesselSerializer
    queryset = Verteilungsschluessel.objects.all()
    filter_felder = {"kostenart": Filter("kostenart", "ganzzahl"), "kostenstelle": Filter("kostenstelle", "ganzzahl")}
    sortier_felder = ("kostenart", "kostenstelle")

    def get_queryset(self):
        return super().get_queryset().order_by("kostenart", "kostenstelle")


class LeistungViewSet(_Pflege):
    """Leistungsbeziehungen der Vorkostenstellen (Mengen je Monat) für die Umlage."""
    serializer_class = LeistungSerializer
    queryset = Leistungsbeziehung.objects.all()
    filter_felder = {"von": Filter("von", "ganzzahl"), "an": Filter("an", "ganzzahl")}
    sortier_felder = ("von", "an")

    def get_queryset(self):
        return super().get_queryset().order_by("von", "an")


# ---------------------------------------------------------------- Sätze

class ZuschlagssatzSerializer(serializers.ModelSerializer):
    verwendet = serializers.SerializerMethodField()

    class Meta:
        model = Zuschlagssatz
        fields = ["id", "art", "satz", "gueltig_ab", "gueltig_bis", "quelle", "bemerkung", "geaendert_am",
                  "verwendet"]
        read_only_fields = ["id", "quelle", "geaendert_am", "verwendet"]

    def get_verwendet(self, obj) -> bool:
        return services.satz_verwendet(obj)


class StundensatzSerializer(serializers.ModelSerializer):
    verwendet = serializers.SerializerMethodField()

    class Meta:
        model = Stundensatz
        fields = ["id", "arbeitsplatz", "maschinensatz", "lohnsatz", "gueltig_ab", "gueltig_bis", "bemerkung",
                  "geaendert_am", "verwendet"]
        read_only_fields = ["id", "geaendert_am", "verwendet"]

    def get_verwendet(self, obj) -> bool:
        return services.satz_verwendet(obj)


class _SatzViewSet(_Pflege):
    """Gemeinsam: Anlegen beendet den unbefristeten Vorgänger; Ändern/Löschen nur ohne festgeschriebene
    Verwendung (sonst 409)."""
    filter_gueltig = Filter(typ="datum", methode="filter_gueltig_am", beschreibung="Am Datum gültige Sätze.")

    def filter_gueltig_am(self, qs, wert):
        return qs.filter(gueltig_ab__lte=wert).filter(Q(gueltig_bis__isnull=True) | Q(gueltig_bis__gte=wert))

    def perform_update(self, serializer):
        d = dict(serializer.validated_data)
        for fest in ("art", "arbeitsplatz", "gueltig_ab"):
            if fest in d and d[fest] != getattr(serializer.instance, fest):
                raise KalkulationFehler("Art, Arbeitsplatz und Gültigkeitsbeginn sind nicht änderbar – bitte einen "
                                        "neuen Satz anlegen.")
            d.pop(fest, None)
        serializer.instance = services.satz_aendern(serializer.instance, d, self.request.user)

    def perform_destroy(self, instance):
        services.satz_loeschen(instance)


class ZuschlagssatzViewSet(_SatzViewSet):
    """Zuschlagssätze MGK/FGK/VwGK/VtGK mit Gültigkeitszeitraum."""
    serializer_class = ZuschlagssatzSerializer
    queryset = Zuschlagssatz.objects.all()
    filter_felder = {"art": Filter("art", "auswahl"), "gueltig_am": _SatzViewSet.filter_gueltig}
    sortier_felder = ("art", "gueltig_ab")

    def perform_create(self, serializer):
        d = serializer.validated_data
        serializer.instance = services.zuschlagssatz_anlegen(d["art"], d["satz"], d["gueltig_ab"], d.get("gueltig_bis"),
                                                             d.get("bemerkung", ""), benutzer=self.request.user)


class StundensatzViewSet(_SatzViewSet):
    """Maschinen-/Platzkosten- und Lohnsätze je Arbeitsplatz mit Gültigkeitszeitraum."""
    serializer_class = StundensatzSerializer
    queryset = Stundensatz.objects.select_related("arbeitsplatz")
    filter_felder = {"arbeitsplatz": Filter("arbeitsplatz", "ganzzahl"), "gueltig_am": _SatzViewSet.filter_gueltig}
    sortier_felder = ("arbeitsplatz", "gueltig_ab")

    def perform_create(self, serializer):
        d = serializer.validated_data
        serializer.instance = services.stundensatz_anlegen(d["arbeitsplatz"], d["maschinensatz"], d["gueltig_ab"],
                                                           d.get("lohnsatz"), d.get("gueltig_bis"),
                                                           d.get("bemerkung", ""), self.request.user)


# ---------------------------------------------------------------- BAB

class BABPeriodeSerializer(serializers.ModelSerializer):
    bezeichnung = serializers.CharField(read_only=True)
    pruefsumme_ok = serializers.BooleanField(read_only=True, allow_null=True)
    ergebnis = _JsonFeld()

    class Meta:
        model = BABPeriode
        fields = ["id", "jahr", "monat", "bezeichnung", "verfahren", "status", "bestandsveraenderung",
                  "basis_material", "basis_lohn", "bemerkung", "berechnet_am", "pruefsumme", "pruefsumme_ok",
                  "erstellt_von", "abgeschlossen_von", "abgeschlossen_am", "ergebnis"]
        read_only_fields = ["id", "status", "berechnet_am", "pruefsumme", "erstellt_von", "abgeschlossen_von",
                            "abgeschlossen_am"]


class BABPeriodeListeSerializer(BABPeriodeSerializer):
    class Meta(BABPeriodeSerializer.Meta):
        fields = [f for f in BABPeriodeSerializer.Meta.fields if f != "ergebnis"]


@extend_schema_serializer(component_name="SaetzeUebernehmen")
class UebernahmeSerializer(serializers.Serializer):
    gueltig_ab = serializers.DateField(required=False, help_text="Standard: 1. des Folgemonats.")


class BABPeriodeViewSet(_FachfehlerMixin, mixins.CreateModelMixin, mixins.UpdateModelMixin, mixins.DestroyModelMixin,
                        viewsets.ReadOnlyModelViewSet):
    """Monats-BAB: Anlegen berechnet sofort; Änderung der Einstellungen (PATCH) berechnet neu."""
    permission_classes = [ModulRecht]
    modul_code = "kalkulation"
    recht_aktionen = {"create": "anlegen", "partial_update": "anlegen", "berechnen": "anlegen",
                      "abschliessen": "freigeben", "saetze_uebernehmen": "freigeben", "destroy": "loeschen"}
    http_method_names = ["get", "post", "patch", "delete", "head", "options"]
    queryset = BABPeriode.objects.all()
    filter_felder = {"jahr": Filter("jahr", "ganzzahl"), "monat": Filter("monat", "ganzzahl"),
                     "status": Filter("status", "auswahl"), "verfahren": Filter("verfahren", "auswahl")}
    sortier_felder = ("jahr", "monat")

    def get_serializer_class(self):
        if self.action == "list":
            return BABPeriodeListeSerializer
        if self.action == "saetze_uebernehmen":
            return UebernahmeSerializer
        return BABPeriodeSerializer

    def perform_create(self, serializer):
        d = serializer.validated_data
        felder = {k: d[k] for k in ("bestandsveraenderung", "basis_material", "basis_lohn", "bemerkung") if k in d}
        serializer.instance = services.periode_anlegen(d["jahr"], d["monat"], d.get("verfahren", "STUFENLEITER"),
                                                       self.request.user, **felder)

    def perform_update(self, serializer):
        p = self.get_object()
        if not p.ist_entwurf:
            raise KalkulationFehler("Abgeschlossene BAB-Perioden sind gesperrt.")
        d = {k: v for k, v in serializer.validated_data.items() if k not in ("jahr", "monat")}
        for k, v in d.items():
            setattr(p, k, v)
        p.save()
        serializer.instance = services.bab_berechnen(p)

    @extend_schema(responses={204: None, 409: OpenApiResponse(description="Periode ist abgeschlossen.")})
    def destroy(self, request, *args, **kwargs):
        services.periode_loeschen(self.get_object())
        return Response(status=status.HTTP_204_NO_CONTENT)

    @extend_schema(request=None, responses={200: BABPeriodeSerializer})
    @action(detail=True, methods=["post"])
    def berechnen(self, request, pk=None):
        """Mit aktuellen Fibu-Daten, Schlüsseln und Leistungen neu berechnen (nur Entwurf)."""
        return Response(BABPeriodeSerializer(services.bab_berechnen(self.get_object())).data)

    @extend_schema(request=None, responses={200: BABPeriodeSerializer})
    @action(detail=True, methods=["post"])
    def abschliessen(self, request, pk=None):
        """Neu berechnen, Prüfsumme bilden und sperren."""
        return Response(BABPeriodeSerializer(services.bab_abschliessen(self.get_object(), request.user)).data)

    @extend_schema(request=UebernahmeSerializer, responses={201: ZuschlagssatzSerializer(many=True)})
    @action(detail=True, methods=["post"], url_path="saetze-uebernehmen")
    def saetze_uebernehmen(self, request, pk=None):
        """Ist-Zuschlagssätze eines abgeschlossenen BAB als neue Zuschlagssätze übernehmen."""
        ser = UebernahmeSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        neu = services.saetze_uebernehmen(self.get_object(), ser.validated_data.get("gueltig_ab"), request.user)
        return Response(ZuschlagssatzSerializer(neu, many=True).data, status=status.HTTP_201_CREATED)


# ---------------------------------------------------------------- Kalkulationen

KALK_EINGABE = ["art", "artikel", "fertigungsauftrag", "kunde", "bezeichnung", "menge", "stichtag", "sek_fertigung",
                "sek_vertrieb", "gewinn_prozent", "skonto_prozent", "rabatt_prozent", "bemerkung"]


class KalkulationSerializer(serializers.ModelSerializer):
    pruefsumme_ok = serializers.BooleanField(read_only=True, allow_null=True)
    ergebnis = _JsonFeld()

    class Meta:
        model = Kalkulation
        fields = ["id", "nummer", "status", *KALK_EINGABE, "selbstkosten", "angebotspreis", "pruefsumme",
                  "pruefsumme_ok", "erstellt_von", "erstellt_am", "festgeschrieben_von", "festgeschrieben_am",
                  "ergebnis"]
        read_only_fields = ["id", "nummer", "status", "selbstkosten", "angebotspreis", "pruefsumme", "erstellt_von",
                            "erstellt_am", "festgeschrieben_von", "festgeschrieben_am"]
        extra_kwargs = {"artikel": {"required": False}, "stichtag": {"required": False}}

    def validate(self, daten):
        if self.instance is None and not daten.get("artikel") and not daten.get("fertigungsauftrag"):
            raise serializers.ValidationError("Bitte einen Artikel oder einen Fertigungsauftrag angeben.")
        return daten


class KalkulationListeSerializer(KalkulationSerializer):
    class Meta(KalkulationSerializer.Meta):
        fields = [f for f in KalkulationSerializer.Meta.fields if f != "ergebnis"]


class SollIstZeileSerializer(serializers.Serializer):
    code = serializers.CharField()
    name = serializers.CharField()
    soll = serializers.DecimalField(max_digits=16, decimal_places=2)
    ist = serializers.DecimalField(max_digits=16, decimal_places=2)
    abweichung = serializers.DecimalField(max_digits=16, decimal_places=2)
    prozent = serializers.DecimalField(max_digits=10, decimal_places=1, allow_null=True)


class SollIstSerializer(serializers.Serializer):
    vergleichsmenge = serializers.DecimalField(max_digits=12, decimal_places=3)
    basis = serializers.CharField()
    zeilen = SollIstZeileSerializer(many=True)


class KalkulationViewSet(_FachfehlerMixin, mixins.CreateModelMixin, mixins.UpdateModelMixin, mixins.DestroyModelMixin,
                         viewsets.ReadOnlyModelViewSet):
    """Vorkalkulation (Artikel/Fertigungsauftrag) und Angebotskalkulation; PATCH nur im Entwurf (berechnet neu)."""
    permission_classes = [ModulRecht]
    modul_code = "kalkulation"
    recht_aktionen = {"create": "anlegen", "partial_update": "anlegen", "berechnen": "anlegen",
                      "kopieren": "anlegen", "festschreiben": "freigeben", "destroy": "loeschen", "soll_ist": "lesen"}
    http_method_names = ["get", "post", "patch", "delete", "head", "options"]
    queryset = Kalkulation.objects.select_related("artikel")
    filter_felder = {"art": Filter("art", "auswahl"), "status": Filter("status", "auswahl"),
                     "artikel": Filter("artikel", "ganzzahl"), "fertigungsauftrag": Filter("fertigungsauftrag", "ganzzahl"),
                     "kunde": Filter("kunde", "ganzzahl"), "stichtag_von": Filter("stichtag", "datum", "gte"),
                     "stichtag_bis": Filter("stichtag", "datum", "lte")}
    suche_felder = ("nummer", "bezeichnung", "artikel__artikelnummer")
    sortier_felder = ("nummer", "stichtag", "selbstkosten", "angebotspreis", "erstellt_am")

    def get_serializer_class(self):
        return KalkulationListeSerializer if self.action == "list" else KalkulationSerializer

    def perform_create(self, serializer):
        serializer.instance = services.kalkulation_anlegen(self.request.user, **serializer.validated_data)

    def perform_update(self, serializer):
        serializer.instance = services.kalkulation_aendern(self.get_object(), dict(serializer.validated_data))

    @extend_schema(responses={204: None, 409: OpenApiResponse(description="Kalkulation ist festgeschrieben.")})
    def destroy(self, request, *args, **kwargs):
        services.kalkulation_loeschen(self.get_object())
        return Response(status=status.HTTP_204_NO_CONTENT)

    @extend_schema(request=None, responses={200: KalkulationSerializer})
    @action(detail=True, methods=["post"])
    def berechnen(self, request, pk=None):
        """Mit aktuellen Sätzen (zum Stichtag) und Stammdaten neu berechnen (nur Entwurf)."""
        return Response(KalkulationSerializer(services.kalkulation_neu_berechnen(self.get_object())).data)

    @extend_schema(request=None, responses={200: KalkulationSerializer})
    @action(detail=True, methods=["post"])
    def festschreiben(self, request, pk=None):
        """Neu berechnen, Prüfsumme bilden, unveränderbar festschreiben."""
        return Response(KalkulationSerializer(services.kalkulation_festschreiben(self.get_object(), request.user)).data)

    @extend_schema(request=None, responses={201: KalkulationSerializer})
    @action(detail=True, methods=["post"])
    def kopieren(self, request, pk=None):
        """Neue Entwurfskalkulation mit gleichen Eingaben und Stichtag heute."""
        neu = services.kalkulation_kopieren(self.get_object(), request.user)
        return Response(KalkulationSerializer(neu).data, status=status.HTTP_201_CREATED)

    @extend_schema(responses={200: SollIstSerializer, 409: OpenApiResponse(description="Kein Fertigungsauftrag.")})
    @action(detail=True, methods=["get"], url_path="soll-ist")
    def soll_ist(self, request, pk=None):
        """Soll/Ist-Vergleich mit der Nachkalkulation des Fertigungsauftrags."""
        erg = services.soll_ist(self.get_object())
        if erg is None:
            raise KalkulationFehler("Soll/Ist-Vergleich nur für Kalkulationen mit Fertigungsauftrag.")
        return Response(SollIstSerializer(erg).data)
