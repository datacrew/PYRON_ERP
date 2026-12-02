"""REST-API Lieferantenqualität (Feature 9): Abweichungen mit Workflow, festgeschriebene Bewertungen, live berechnete
Kennzahlen und Lieferantenstatus. Konventionen aus Feature 19: Filter/Suche/Sortierung, Seitenaufteilung,
ungültige Parameter → 400, Fachfehler → 409 ``{"fehler": …}``."""
from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_serializer, inline_serializer
from rest_framework import mixins, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from apps.core.api_standard import Filter
from apps.core.permissions import ModulRecht
from apps.einkauf.models import Bestellung
from apps.stammdaten.models import Geschaeftspartner
from apps.wareneingang.models import Wareneingang, WEPosition

from . import bewertung, services
from .models import Abweichung, Lieferantenbewertung, Lieferantenstatus, QualitaetFehler


class _FachfehlerMixin:
    def handle_exception(self, exc):
        if isinstance(exc, QualitaetFehler):
            return Response({"fehler": str(exc)}, status=status.HTTP_409_CONFLICT)
        return super().handle_exception(exc)


# ---------------------------------------------------------------- Abweichungen

class AbweichungSerializer(serializers.ModelSerializer):
    lieferant_name = serializers.CharField(source="lieferant.name", read_only=True)
    artikelnummer = serializers.CharField(source="artikel.artikelnummer", read_only=True, default=None)
    abschluss_fehlend = serializers.SerializerMethodField()

    class Meta:
        model = Abweichung
        fields = ["id", "nummer", "status", "lieferant", "lieferant_name", "art", "schwere", "titel", "beschreibung",
                  "wareneingang", "we_position", "bestellung", "artikel", "artikelnummer", "charge", "menge_betroffen",
                  "einheit", "forderung", "lieferant_referenz", "erkannt_am", "frist_antwort", "sofortmassnahme",
                  "ursache", "korrekturmassnahme", "vorbeugemassnahme", "wirksamkeit", "kosten", "gutschrift",
                  "automatisch", "gemeldet_am", "abgeschlossen_am", "erstellt_am", "geaendert_am", "abschluss_fehlend"]
        read_only_fields = ["id", "nummer", "status", "automatisch", "gemeldet_am", "abgeschlossen_am", "erstellt_am",
                            "geaendert_am"]

    def get_abschluss_fehlend(self, obj) -> list[str]:
        return services.abschluss_fehlend(obj) if obj.ist_offen else []


@extend_schema_serializer(component_name="AbweichungAnlegen")
class AbweichungAnlegenSerializer(serializers.ModelSerializer):
    """Lieferant, Bestellung, Artikel und Charge werden – falls angegeben – aus WE-Position/Wareneingang abgeleitet."""
    lieferant = serializers.PrimaryKeyRelatedField(queryset=Geschaeftspartner.objects, required=False,
                                                   allow_null=True)
    wareneingang = serializers.PrimaryKeyRelatedField(queryset=Wareneingang.objects, required=False, allow_null=True)
    we_position = serializers.PrimaryKeyRelatedField(queryset=WEPosition.objects.select_related("wareneingang"),
                                                     required=False, allow_null=True)
    bestellung = serializers.PrimaryKeyRelatedField(queryset=Bestellung.objects, required=False, allow_null=True)

    class Meta:
        model = Abweichung
        fields = ["lieferant", "wareneingang", "we_position", "bestellung"] + list(services.BEARBEITBAR)


class AbweichungBearbeitenSerializer(serializers.ModelSerializer):
    class Meta:
        model = Abweichung
        fields = list(services.BEARBEITBAR)


class GrundSerializer(serializers.Serializer):
    grund = serializers.CharField(max_length=300)


class MeldenSerializer(serializers.Serializer):
    frist_antwort = serializers.DateField(required=False, allow_null=True)


class AbweichungViewSet(_FachfehlerMixin, mixins.CreateModelMixin, mixins.UpdateModelMixin,
                        viewsets.ReadOnlyModelViewSet):
    """Abweichungen / Lieferantenreklamationen. Es wird nie gelöscht – Storno über ``stornieren``."""
    permission_classes = [ModulRecht]
    modul_code = "qualitaet"
    recht_aktionen = {"melden": "aendern", "massnahmen": "aendern", "abschliessen": "freigeben",
                      "wiedereroeffnen": "freigeben", "stornieren": "loeschen"}
    http_method_names = ["get", "post", "patch", "head", "options"]
    queryset = Abweichung.objects.select_related("lieferant", "artikel")
    filter_felder = {"status": Filter("status", "auswahl"), "art": Filter("art", "auswahl"),
                     "schwere": Filter("schwere", "auswahl"), "lieferant": Filter("lieferant", "ganzzahl"),
                     "wareneingang": Filter("wareneingang", "ganzzahl"), "bestellung": Filter("bestellung", "ganzzahl"),
                     "artikel": Filter("artikel", "ganzzahl"),
                     "erkannt_von": Filter("erkannt_am", "datum", "gte"), "erkannt_bis": Filter("erkannt_am", "datum", "lte"),
                     "offen": Filter(typ="bool", methode="filter_offen", beschreibung="Nur offene (ja) bzw. "
                                     "erledigte/stornierte (nein) Abweichungen."),
                     "ueberfaellig": Filter(typ="bool", methode="filter_ueberfaellig",
                                            beschreibung="Offen und Antwortfrist überschritten.")}
    suche_felder = ("nummer", "titel", "lieferant_referenz", "lieferant__name")
    sortier_felder = ("erkannt_am", "nummer", "frist_antwort", "schwere", "status")

    def filter_offen(self, qs, wert):
        return qs.filter(status__in=Abweichung.OFFENE_STATI) if wert else qs.exclude(status__in=Abweichung.OFFENE_STATI)

    def filter_ueberfaellig(self, qs, wert):
        bedingung = {"status__in": Abweichung.OFFENE_STATI, "frist_antwort__lt": timezone.localdate()}
        return qs.filter(**bedingung) if wert else qs.exclude(**bedingung)

    def get_serializer_class(self):
        return {"create": AbweichungAnlegenSerializer,
                "partial_update": AbweichungBearbeitenSerializer}.get(self.action, AbweichungSerializer)

    @extend_schema(responses={201: AbweichungSerializer})
    def create(self, request, *args, **kwargs):
        s = AbweichungAnlegenSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        a = services.abweichung_anlegen(benutzer=request.user, **s.validated_data)
        return Response(AbweichungSerializer(a).data, status=status.HTTP_201_CREATED)

    @extend_schema(responses={200: AbweichungSerializer})
    def partial_update(self, request, *args, **kwargs):
        a = self.get_object()
        s = AbweichungBearbeitenSerializer(a, data=request.data, partial=True)
        s.is_valid(raise_exception=True)
        a = services.abweichung_bearbeiten(a, s.validated_data, benutzer=request.user)
        return Response(AbweichungSerializer(a).data)

    def update(self, request, *args, **kwargs):
        if not kwargs.get("partial"):
            return Response({"fehler": "Bitte PATCH verwenden."}, status=status.HTTP_405_METHOD_NOT_ALLOWED)
        return super().update(request, *args, **kwargs)

    def _antwort(self, a):
        return Response(AbweichungSerializer(a).data)

    @extend_schema(request=MeldenSerializer, responses={200: AbweichungSerializer})
    @action(detail=True, methods=["post"])
    def melden(self, request, pk=None):
        """An den Lieferanten melden (Antwortfrist: Angabe, vorhandene Frist oder ERP_LQ_ANTWORTFRIST_TAGE)."""
        s = MeldenSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        return self._antwort(services.melden(self.get_object(), request.user, s.validated_data.get("frist_antwort")))

    @extend_schema(request=None, responses={200: AbweichungSerializer})
    @action(detail=True, methods=["post"])
    def massnahmen(self, request, pk=None):
        """Status „Maßnahmen in Umsetzung“ – setzt eine erfasste Ursache (D4) voraus."""
        return self._antwort(services.massnahmen(self.get_object(), request.user))

    @extend_schema(request=None, responses={200: AbweichungSerializer})
    @action(detail=True, methods=["post"])
    def abschliessen(self, request, pk=None):
        """Abschließen (Pflichtfelder je Schwere siehe ``abschluss_fehlend``)."""
        return self._antwort(services.abschliessen(self.get_object(), request.user))

    @extend_schema(request=GrundSerializer, responses={200: AbweichungSerializer})
    @action(detail=True, methods=["post"])
    def wiedereroeffnen(self, request, pk=None):
        s = GrundSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        return self._antwort(services.wiedereroeffnen(self.get_object(), request.user, s.validated_data["grund"]))

    @extend_schema(request=GrundSerializer, responses={200: AbweichungSerializer})
    @action(detail=True, methods=["post"])
    def stornieren(self, request, pk=None):
        s = GrundSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        return self._antwort(services.stornieren(self.get_object(), request.user, s.validated_data["grund"]))


# ---------------------------------------------------------------- Festgeschriebene Bewertungen

class LieferantenbewertungSerializer(serializers.ModelSerializer):
    lieferant_name = serializers.CharField(source="lieferant.name", read_only=True)

    class Meta:
        model = Lieferantenbewertung
        fields = ["id", "lieferant", "lieferant_name", "von", "bis", "lieferungen", "termintreue", "mengentreue",
                  "qualitaet", "preistreue", "ppm", "abweichungen", "abzug", "punkte", "klasse", "details",
                  "bemerkung", "erstellt_am"]
        read_only_fields = fields


class FestschreibenSerializer(serializers.Serializer):
    von = serializers.DateField()
    bis = serializers.DateField()
    lieferanten = serializers.ListField(child=serializers.IntegerField(), required=False, allow_empty=True,
                                        help_text="Optional: nur diese Lieferanten-IDs.")
    bemerkung = serializers.CharField(required=False, allow_blank=True, default="", max_length=300)

    def validate(self, d):
        if d["bis"] < d["von"]:
            raise serializers.ValidationError({"bis": ["„Bis“ darf nicht vor „Von“ liegen."]})
        return d


class LieferantenbewertungViewSet(_FachfehlerMixin, viewsets.ReadOnlyModelViewSet):
    """Unveränderliche Snapshots (GoBD); neue Bewertungen über ``festschreiben``."""
    permission_classes = [ModulRecht]
    modul_code = "qualitaet"
    recht_aktionen = {"festschreiben": "freigeben"}
    serializer_class = LieferantenbewertungSerializer
    queryset = Lieferantenbewertung.objects.select_related("lieferant")
    filter_felder = {"lieferant": Filter("lieferant", "ganzzahl"), "klasse": Filter("klasse", "auswahl"),
                     "bis_von": Filter("bis", "datum", "gte", beschreibung="Zeitraumende ab (JJJJ-MM-TT)."),
                     "bis_bis": Filter("bis", "datum", "lte", beschreibung="Zeitraumende bis (JJJJ-MM-TT).")}
    suche_felder = ("lieferant__name", "bemerkung")
    sortier_felder = {"bis": "bis", "punkte": "punkte", "klasse": "klasse", "lieferant": "lieferant__name"}

    @extend_schema(request=FestschreibenSerializer, responses={201: inline_serializer(
        "FestschreibenErgebnis", {"angelegt": LieferantenbewertungSerializer(many=True),
                                  "uebersprungen": serializers.ListField(child=serializers.IntegerField())})})
    @action(detail=False, methods=["post"])
    def festschreiben(self, request):
        """Schreibt die Bewertung aller Lieferanten mit Lieferungen im Zeitraum fest; vorhandene werden übersprungen."""
        s = FestschreibenSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        angelegt, uebersprungen = bewertung.festschreiben(d["von"], d["bis"], benutzer=request.user,
                                                          lieferant_ids=d.get("lieferanten") or None,
                                                          bemerkung=d["bemerkung"])
        neu = Lieferantenbewertung.objects.select_related("lieferant").filter(pk__in=[b.pk for b in angelegt])
        return Response({"angelegt": LieferantenbewertungSerializer(neu, many=True).data,
                         "uebersprungen": [z.lieferant_id for z in uebersprungen]}, status=status.HTTP_201_CREATED)


# ---------------------------------------------------------------- Live-Kennzahlen (Scorecard)

class KennzahlenSerializer(serializers.Serializer):
    lieferant_id = serializers.IntegerField()
    lieferant = serializers.CharField()
    lieferant_nummer = serializers.CharField()
    status = serializers.ChoiceField(choices=Lieferantenstatus.Status.choices)
    verschaerfte_pruefung = serializers.BooleanField()
    lieferungen = serializers.IntegerField()
    termintreue = serializers.DecimalField(max_digits=5, decimal_places=1, allow_null=True)
    mengentreue = serializers.DecimalField(max_digits=5, decimal_places=1, allow_null=True)
    qualitaet = serializers.DecimalField(max_digits=5, decimal_places=1, allow_null=True)
    preistreue = serializers.DecimalField(max_digits=5, decimal_places=1, allow_null=True)
    ppm = serializers.IntegerField(allow_null=True)
    abweichungen = serializers.IntegerField()
    abweichungen_offen = serializers.IntegerField()
    abzug = serializers.DecimalField(max_digits=5, decimal_places=1)
    punkte = serializers.DecimalField(max_digits=5, decimal_places=1, allow_null=True)
    klasse = serializers.CharField()


KENNZAHL_PARAMETER = {
    "von": Filter(typ="datum", beschreibung="Zeitraum von (JJJJ-MM-TT), Standard: heute vor 12 Monaten."),
    "bis": Filter(typ="datum", beschreibung="Zeitraum bis (JJJJ-MM-TT), Standard: heute."),
    "klasse": Filter(typ="auswahl", werte=["A", "B", "C", "-"], beschreibung="Nur Lieferanten dieser Klasse."),
    "lieferant": Filter(typ="ganzzahl", beschreibung="Nur dieser Lieferant (ID)."),
}
KENNZAHL_SORTIERUNG = ("punkte", "lieferant", "lieferungen", "termintreue", "qualitaet", "ppm")


class LieferantenkennzahlenViewSet(viewsets.GenericViewSet):
    """Live berechnete Lieferantenkennzahlen je Zeitraum – Standard: schlechteste Punkte zuerst."""
    permission_classes = [ModulRecht]
    modul_code = "qualitaet"
    serializer_class = KennzahlenSerializer
    filter_backends = []

    def _parameter(self):
        p, fehler, werte = self.request.query_params, {}, {}
        for name, f in KENNZAHL_PARAMETER.items():
            roh = p.get(name)
            if roh is None or not roh.strip():
                continue
            try:
                werte[name] = f.umwandeln(name, roh, None)
            except ValueError as exc:
                fehler[name] = [str(exc)]
        sortierung = (p.get("sortierung") or p.get("ordering") or "").strip()
        if sortierung and sortierung.lstrip("-") not in KENNZAHL_SORTIERUNG:
            fehler["sortierung"] = [f"Sortierung nach „{sortierung.lstrip('-')}“ ist nicht möglich – zulässig: "
                                    + ", ".join(KENNZAHL_SORTIERUNG) + "."]
        std_von, std_bis = bewertung.standard_zeitraum()
        von, bis = werte.get("von", std_von), werte.get("bis", std_bis)
        if not fehler and bis < von:
            fehler["bis"] = ["„Bis“ darf nicht vor „Von“ liegen."]
        if fehler:
            raise ValidationError(fehler)
        return von, bis, werte, sortierung

    @extend_schema(parameters=[OpenApiParameter(name, OpenApiTypes.DATE if f.typ == "datum" else
                                                OpenApiTypes.INT if f.typ == "ganzzahl" else OpenApiTypes.STR,
                                                description=f.beschreibung,
                                                enum=f.werte if f.typ == "auswahl" else None)
                               for name, f in KENNZAHL_PARAMETER.items()] + [
        OpenApiParameter("sortierung", OpenApiTypes.STR, description="Sortierung, „-“ für absteigend (Alias: "
                         "ordering). Zulässig: " + ", ".join(KENNZAHL_SORTIERUNG) + ".")])
    def list(self, request):
        von, bis, werte, sortierung = self._parameter()
        ids = [werte["lieferant"]] if "lieferant" in werte else None
        zeilen = bewertung.scorecard(von, bis, klasse=werte.get("klasse"), lieferant_ids=ids)
        if sortierung:
            feld = sortierung.lstrip("-")
            gesetzt = [z for z in zeilen if getattr(z, feld) is not None]
            leer = [z for z in zeilen if getattr(z, feld) is None]
            gesetzt.sort(key=lambda z: (getattr(z, feld), z.lieferant_id), reverse=sortierung.startswith("-"))
            zeilen = gesetzt + leer
        seite = self.paginate_queryset([z.als_dict() for z in zeilen])
        return self.get_paginated_response(KennzahlenSerializer(seite, many=True).data)


# ---------------------------------------------------------------- Lieferantenstatus

class LieferantenstatusSerializer(serializers.ModelSerializer):
    lieferant_name = serializers.CharField(source="lieferant.name", read_only=True)

    class Meta:
        model = Lieferantenstatus
        fields = ["id", "lieferant", "lieferant_name", "status", "verschaerfte_pruefung", "grund", "naechste_pruefung",
                  "geaendert_am"]
        read_only_fields = ["id", "lieferant_name", "geaendert_am"]
        extra_kwargs = {"lieferant": {"validators": []}}


class LieferantenstatusViewSet(_FachfehlerMixin, mixins.CreateModelMixin, viewsets.ReadOnlyModelViewSet):
    """Qualitätsstatus der Lieferanten (ohne Eintrag gilt „freigegeben“). POST setzt bzw. ändert den Status."""
    permission_classes = [ModulRecht]
    modul_code = "qualitaet"
    recht_aktionen = {"create": "freigeben"}
    serializer_class = LieferantenstatusSerializer
    queryset = Lieferantenstatus.objects.select_related("lieferant")
    filter_felder = {"status": Filter("status", "auswahl"), "lieferant": Filter("lieferant", "ganzzahl"),
                     "verschaerfte_pruefung": Filter("verschaerfte_pruefung", "bool")}
    suche_felder = ("lieferant__name", "grund")
    sortier_felder = {"lieferant": "lieferant__name", "status": "status", "naechste_pruefung": "naechste_pruefung"}

    def create(self, request, *args, **kwargs):
        s = LieferantenstatusSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        if not d["lieferant"].ist_lieferant:
            raise ValidationError({"lieferant": [f"{d['lieferant'].name} ist nicht als Lieferant gekennzeichnet."]})
        ls = services.lieferantenstatus_setzen(d["lieferant"], d["status"],
                                               verschaerfte_pruefung=d.get("verschaerfte_pruefung"),
                                               grund=d.get("grund", ""), naechste_pruefung=d.get("naechste_pruefung"),
                                               benutzer=request.user)
        ls = Lieferantenstatus.objects.select_related("lieferant").get(pk=ls.pk)
        return Response(LieferantenstatusSerializer(ls).data, status=status.HTTP_201_CREATED)
