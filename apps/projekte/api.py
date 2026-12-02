"""REST-API Projektplanung (P3 Feature 3). Konventionen aus Feature 19: Filter/Suche/Sortierung,
Seitenaufteilung, ungültige Parameter → 400, Fachfehler → 409 ``{"fehler": ...}``.

Buchungen und das Protokoll sind unveränderlich (Korrektur per Storno); Phasen und Meilensteine offener
Projekte dürfen mit Löschrecht entfernt werden (protokolliert)."""
from django.core.exceptions import ValidationError as DjangoValidationError
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema, extend_schema_field, inline_serializer
from rest_framework import mixins, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response

from apps.core.api_standard import Filter
from apps.core.permissions import ModulRecht, hat_recht

from . import auswertung, services
from .models import (Meilenstein, Projekt, ProjektFehler, Projektbuchung, Projektphase, Projektprotokoll,
                     Projektzuordnung)

M = services.M


class _FachfehlerMixin:
    permission_classes = [ModulRecht]
    modul_code = M

    def handle_exception(self, exc):
        if isinstance(exc, ProjektFehler):
            return Response({"fehler": str(exc)}, status=status.HTTP_409_CONFLICT)
        if isinstance(exc, DjangoValidationError):
            exc = ValidationError(exc.message_dict if hasattr(exc, "message_dict") else {"fehler": exc.messages})
        return super().handle_exception(exc)

    def update(self, request, *args, **kwargs):
        if not kwargs.get("partial"):
            return Response({"fehler": "Bitte PATCH verwenden."}, status=status.HTTP_405_METHOD_NOT_ALLOWED)
        return super().update(request, *args, **kwargs)


class ProjektGrundSerializer(serializers.Serializer):
    grund = serializers.CharField(max_length=250)


# ---------------------------------------------------------------- Projekte

KENNZAHLEN_SCHEMA = inline_serializer("ProjektKennzahlen", {
    "budget": serializers.DecimalField(max_digits=14, decimal_places=2),
    "ist": serializers.DecimalField(max_digits=14, decimal_places=2),
    "obligo": serializers.DecimalField(max_digits=14, decimal_places=2),
    "rest": serializers.DecimalField(max_digits=14, decimal_places=2),
    "verbrauch": serializers.IntegerField(allow_null=True),
    "stunden": serializers.DecimalField(max_digits=10, decimal_places=2),
    "auftragswert": serializers.DecimalField(max_digits=14, decimal_places=2, allow_null=True),
    "je_kostenart": serializers.DictField()})


class ProjektSerializer(serializers.ModelSerializer):
    kunde_name = serializers.CharField(source="kunde.name", read_only=True, default=None)
    auftrag_nummer = serializers.CharField(source="auftrag.nummer", read_only=True, default=None)
    fortschritt = serializers.IntegerField(source="fortschritt_ist", read_only=True, default=0)
    meilensteine_offen = serializers.IntegerField(source="ms_offen", read_only=True, default=0)
    meilensteine_ueberfaellig = serializers.IntegerField(source="ms_ueberfaellig", read_only=True, default=0)
    naechster_meilenstein = serializers.DateField(source="ms_naechster", read_only=True, default=None)
    kennzahlen = serializers.SerializerMethodField()

    class Meta:
        model = Projekt
        fields = ["id", "nummer", "titel", "status", "kunde", "kunde_name", "auftrag", "auftrag_nummer",
                  "kostenstelle", "verantwortlich", "start", "ende", "budget_material", "budget_fremdleistung",
                  "budget_personal", "budget_sonstiges", "stundensatz", "beschreibung", "fortschritt",
                  "meilensteine_offen", "meilensteine_ueberfaellig", "naechster_meilenstein", "kennzahlen",
                  "abgeschlossen_am", "erstellt_am", "geaendert_am"]
        read_only_fields = fields

    @extend_schema_field(KENNZAHLEN_SCHEMA)
    def get_kennzahlen(self, p):
        kz = self.context.get("kennzahlen", {}).get(p.pk)
        return kz.als_dict() if kz else None


class ProjektSchreibenSerializer(serializers.ModelSerializer):
    class Meta:
        model = Projekt
        fields = list(services.PROJEKT_FELDER)
        extra_kwargs = {name: {"required": False} for name in services.PROJEKT_FELDER
                        if name.startswith("budget_")}


class ProjektStatusSerializer(serializers.Serializer):
    aktion = serializers.ChoiceField(choices=sorted(services.AKTIONEN))
    grund = serializers.CharField(max_length=250, required=False, allow_blank=True, default="")


class ProjektVerschiebenSerializer(serializers.Serializer):
    tage = serializers.IntegerField(min_value=-3650, max_value=3650)


class ProjektprotokollSerializer(serializers.ModelSerializer):
    benutzer_name = serializers.CharField(source="benutzer.username", read_only=True, default=None)

    class Meta:
        model = Projektprotokoll
        fields = ["id", "zeitpunkt", "aktion", "benutzer", "benutzer_name", "text", "daten"]
        read_only_fields = fields


class ProjektViewSet(_FachfehlerMixin, mixins.CreateModelMixin, mixins.UpdateModelMixin,
                     viewsets.ReadOnlyModelViewSet):
    """Projekte mit Termin- und Budgetkennzahlen (Budget, Ist, Obligo, Rest, Verbrauch in %)."""
    recht_aktionen = {"status_aendern": "aendern", "verschieben": "aendern", "kosten": "lesen",
                      "protokoll": "lesen"}
    http_method_names = ["get", "post", "patch", "head", "options"]
    filter_felder = {"status": Filter("status", "auswahl"), "kunde": Filter("kunde", "ganzzahl"),
                     "auftrag": Filter("auftrag", "ganzzahl"), "verantwortlich": Filter("verantwortlich", "ganzzahl"),
                     "kostenstelle": Filter("kostenstelle", "text"),
                     "start_von": Filter("start", "datum", "gte"), "start_bis": Filter("start", "datum", "lte"),
                     "ende_von": Filter("ende", "datum", "gte"), "ende_bis": Filter("ende", "datum", "lte")}
    suche_felder = ("nummer", "titel", "kostenstelle")
    sortier_felder = ("nummer", "titel", "start", "ende", "status")

    def get_queryset(self):
        return auswertung.mit_terminen(Projekt.objects.select_related("kunde", "auftrag")).order_by("-start", "-pk")

    def get_serializer_class(self):
        return ProjektSchreibenSerializer if self.action in ("create", "partial_update") else ProjektSerializer

    def _daten(self, projekte, many=False):
        projekte = list(projekte) if many else [projekte]
        ctx = {**self.get_serializer_context(), "kennzahlen": auswertung.kennzahlen(projekte)}
        return ProjektSerializer(projekte if many else projekte[0], many=many, context=ctx).data

    def _antwort(self, p, code=status.HTTP_200_OK):
        return Response(self._daten(self.get_queryset().get(pk=p.pk)), status=code)

    def list(self, request, *args, **kwargs):
        qs = self.filter_queryset(self.get_queryset())
        seite = self.paginate_queryset(qs)
        if seite is not None:
            return self.get_paginated_response(self._daten(seite, many=True))
        return Response(self._daten(qs, many=True))

    def retrieve(self, request, *args, **kwargs):
        return Response(self._daten(self.get_object()))

    @extend_schema(responses={201: ProjektSerializer})
    def create(self, request, *args, **kwargs):
        s = ProjektSchreibenSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        return self._antwort(services.projekt_anlegen(request.user, **s.validated_data), status.HTTP_201_CREATED)

    @extend_schema(responses={200: ProjektSerializer})
    def partial_update(self, request, *args, **kwargs):
        p = self.get_object()
        s = ProjektSchreibenSerializer(p, data=request.data, partial=True)
        s.is_valid(raise_exception=True)
        return self._antwort(services.projekt_bearbeiten(p, s.validated_data, request.user))

    @extend_schema(request=ProjektStatusSerializer, responses={200: ProjektSerializer})
    @action(detail=True, methods=["post"], url_path="status")
    def status_aendern(self, request, pk=None):
        """Statuswechsel: starten, pausieren, fortsetzen (Änderungsrecht); abschliessen, abbrechen,
        wiederaufnehmen (Freigaberecht). Pausieren, Abbrechen und Wiederaufnehmen verlangen einen Grund."""
        s = ProjektStatusSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        aktion = s.validated_data["aktion"]
        if not hat_recht(request.user, M, services.AKTIONEN[aktion][2]):
            raise PermissionDenied("Für diese Aktion fehlt Ihnen das Recht.")
        return self._antwort(services.projekt_status(self.get_object(), aktion, request.user,
                                                     grund=s.validated_data["grund"]))

    @extend_schema(request=ProjektVerschiebenSerializer, responses={200: ProjektSerializer})
    @action(detail=True, methods=["post"])
    def verschieben(self, request, pk=None):
        """Verschiebt Projekt, Phasen und offene Meilensteine um ``tage`` Kalendertage."""
        s = ProjektVerschiebenSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        return self._antwort(services.projekt_verschieben(self.get_object(), s.validated_data["tage"],
                                                          request.user))

    @extend_schema(responses={200: OpenApiTypes.OBJECT})
    @action(detail=True, methods=["get"])
    def kosten(self, request, pk=None):
        """Budget vs. Ist je Kostenart und die Kostenquellen der Belegzuordnungen (Bestellungen, Rechnungen,
        Fertigungsaufträge); manuelle Buchungen liefert ``/projekte/buchungen/?projekt=``."""
        p = self.get_object()
        kz, quellen = auswertung.kennzahlen([p], details=True)
        zeilen = [{"art": q["art"], "text": q["text"], "kostenart": q["kostenart"], "ist": str(q["ist"]),
                   "obligo": str(q["obligo"])} for q in quellen.get(p.pk, [])]
        return Response({"kennzahlen": kz[p.pk].als_dict(), "quellen": zeilen})

    @extend_schema(responses={200: ProjektprotokollSerializer(many=True)})
    @action(detail=True, methods=["get"])
    def protokoll(self, request, pk=None):
        """Unveränderliches Änderungsprotokoll (GoBD), neueste Einträge zuerst (max. 500)."""
        p = self.get_object()
        eintraege = p.protokoll.select_related("benutzer").order_by("-zeitpunkt", "-pk")[:500]
        return Response(ProjektprotokollSerializer(eintraege, many=True).data)


# ---------------------------------------------------------------- Phasen und Meilensteine

class ProjektphaseSerializer(serializers.ModelSerializer):
    class Meta:
        model = Projektphase
        fields = ["id", "projekt", "reihenfolge", "name", "beschreibung", "start", "ende", "fortschritt", "budget",
                  "vorgaenger", "verantwortlich"]
        read_only_fields = ["id"]
        extra_kwargs = {"reihenfolge": {"required": False}, "budget": {"required": False},
                        "fortschritt": {"required": False}}


class _UnterViewSet(_FachfehlerMixin, mixins.CreateModelMixin, mixins.UpdateModelMixin, viewsets.ReadOnlyModelViewSet):
    """Gemeinsame Logik für Objekte eines Projekts – das Projekt ist nach dem Anlegen fest."""

    def _speichern(self, request, speichern, instanz=None):
        s = self.get_serializer(instanz, data=request.data, partial=instanz is not None)
        s.is_valid(raise_exception=True)
        daten = dict(s.validated_data)
        projekt = daten.pop("projekt", None)
        if instanz is not None:
            if projekt is not None and projekt.pk != instanz.projekt_id:
                raise ValidationError({"projekt": ["Das Projekt kann nicht geändert werden."]})
            projekt = instanz.projekt
        obj = speichern(projekt, daten, request.user, instanz)
        return Response(self.get_serializer(self.get_queryset().get(pk=obj.pk)).data,
                        status=status.HTTP_200_OK if instanz else status.HTTP_201_CREATED)


class ProjektphaseViewSet(_UnterViewSet):
    """Projektphasen (Arbeitspakete). Löschen nur in offenen Projekten mit Löschrecht."""
    serializer_class = ProjektphaseSerializer
    http_method_names = ["get", "post", "patch", "delete", "head", "options"]
    filter_felder = {"projekt": Filter("projekt", "ganzzahl"), "verantwortlich": Filter("verantwortlich", "ganzzahl")}
    suche_felder = ("name",)
    sortier_felder = ("reihenfolge", "start", "ende", "name")

    def get_queryset(self):
        return Projektphase.objects.order_by("projekt", "reihenfolge", "start", "pk")

    def create(self, request, *args, **kwargs):
        return self._speichern(request, lambda p, d, u, _i: services.phase_speichern(p, d, u))

    def partial_update(self, request, *args, **kwargs):
        return self._speichern(request, lambda p, d, u, i: services.phase_speichern(p, d, u, phase=i),
                               self.get_object())

    def destroy(self, request, *args, **kwargs):
        services.phase_entfernen(self.get_object(), request.user)
        return Response(status=status.HTTP_204_NO_CONTENT)


class MeilensteinSerializer(serializers.ModelSerializer):
    zustand = serializers.CharField(read_only=True)

    class Meta:
        model = Meilenstein
        fields = ["id", "projekt", "phase", "name", "termin", "erreicht_am", "zustand", "beschreibung"]
        read_only_fields = ["id", "erreicht_am", "zustand"]


class MeilensteinErreichtSerializer(serializers.Serializer):
    datum = serializers.DateField(required=False, allow_null=True, default=None)


class MeilensteinViewSet(_UnterViewSet):
    """Meilensteine. ``erreicht`` / ``zuruecksetzen`` (mit Grund) über Aktionen."""
    serializer_class = MeilensteinSerializer
    recht_aktionen = {"erreicht": "aendern", "zuruecksetzen": "aendern"}
    http_method_names = ["get", "post", "patch", "delete", "head", "options"]
    filter_felder = {"projekt": Filter("projekt", "ganzzahl"), "phase": Filter("phase", "ganzzahl"),
                     "offen": Filter("erreicht_am", "bool", "isnull", beschreibung="true = noch nicht erreicht"),
                     "termin_von": Filter("termin", "datum", "gte"), "termin_bis": Filter("termin", "datum", "lte")}
    suche_felder = ("name",)
    sortier_felder = ("termin", "name")

    def get_queryset(self):
        return Meilenstein.objects.order_by("termin", "pk")

    def create(self, request, *args, **kwargs):
        return self._speichern(request, lambda p, d, u, _i: services.meilenstein_speichern(p, d, u))

    def partial_update(self, request, *args, **kwargs):
        return self._speichern(request, lambda p, d, u, i: services.meilenstein_speichern(p, d, u, meilenstein=i),
                               self.get_object())

    def destroy(self, request, *args, **kwargs):
        services.meilenstein_entfernen(self.get_object(), request.user)
        return Response(status=status.HTTP_204_NO_CONTENT)

    @extend_schema(request=MeilensteinErreichtSerializer, responses={200: MeilensteinSerializer})
    @action(detail=True, methods=["post"])
    def erreicht(self, request, pk=None):
        s = MeilensteinErreichtSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        ms = services.meilenstein_erreicht(self.get_object(), request.user, s.validated_data["datum"])
        return Response(MeilensteinSerializer(ms).data)

    @extend_schema(request=ProjektGrundSerializer, responses={200: MeilensteinSerializer})
    @action(detail=True, methods=["post"])
    def zuruecksetzen(self, request, pk=None):
        s = ProjektGrundSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        ms = services.meilenstein_zuruecksetzen(self.get_object(), request.user, s.validated_data["grund"])
        return Response(MeilensteinSerializer(ms).data)


# ---------------------------------------------------------------- Zuordnungen und Buchungen

class ProjektzuordnungSerializer(serializers.ModelSerializer):
    beleg_nummer = serializers.SerializerMethodField()

    class Meta:
        model = Projektzuordnung
        fields = ["id", "projekt", "phase", "art", "kostenart", "bestellung", "eingangsrechnung",
                  "fertigungsauftrag", "beleg_nummer", "erstellt_am"]
        read_only_fields = fields

    def get_beleg_nummer(self, z) -> str:
        return getattr(z.beleg, "nummer", "")


class ProjektzuordnungAnlegenSerializer(serializers.Serializer):
    projekt = serializers.PrimaryKeyRelatedField(queryset=Projekt.objects.all())
    art = serializers.ChoiceField(choices=Projektzuordnung.Art.choices)
    beleg = serializers.IntegerField(help_text="ID der Bestellung, Eingangsrechnung bzw. des Fertigungsauftrags.")
    kostenart = serializers.ChoiceField(choices=Projektzuordnung._meta.get_field("kostenart").choices,
                                        required=False, allow_blank=True, default="")
    phase = serializers.PrimaryKeyRelatedField(queryset=Projektphase.objects.all(), required=False, allow_null=True,
                                               default=None)

    def validate(self, daten):
        from apps.einkauf.models import Bestellung
        from apps.fibu.models import Eingangsrechnung
        from apps.produktion.models import Fertigungsauftrag

        modell = {"BESTELLUNG": Bestellung, "EINGANGSRECHNUNG": Eingangsrechnung,
                  "FERTIGUNGSAUFTRAG": Fertigungsauftrag}[daten["art"]]
        beleg = modell.objects.filter(pk=daten["beleg"]).first()
        if beleg is None:
            raise ValidationError({"beleg": [f"{Projektzuordnung.Art(daten['art']).label} {daten['beleg']} "
                                             "existiert nicht."]})
        daten["beleg"] = beleg
        return daten


class ProjektzuordnungViewSet(_FachfehlerMixin, mixins.CreateModelMixin, viewsets.ReadOnlyModelViewSet):
    """Zuordnung von Bestellungen, Eingangsrechnungen und Fertigungsaufträgen. Lösen mit Grund (Löschrecht)."""
    serializer_class = ProjektzuordnungSerializer
    recht_aktionen = {"loesen": "loeschen"}
    http_method_names = ["get", "post", "head", "options"]
    filter_felder = {"projekt": Filter("projekt", "ganzzahl"), "art": Filter("art", "auswahl"),
                     "kostenart": Filter("kostenart", "auswahl")}
    sortier_felder = ("erstellt_am",)

    def get_queryset(self):
        return Projektzuordnung.objects.select_related("bestellung", "eingangsrechnung",
                                                       "fertigungsauftrag").order_by("-erstellt_am", "-pk")

    @extend_schema(request=ProjektzuordnungAnlegenSerializer, responses={201: ProjektzuordnungSerializer})
    def create(self, request, *args, **kwargs):
        s = ProjektzuordnungAnlegenSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        z = services.zuordnen(d["projekt"], d["art"], d["beleg"], request.user, kostenart=d["kostenart"],
                              phase=d["phase"])
        return Response(ProjektzuordnungSerializer(self.get_queryset().get(pk=z.pk)).data,
                        status=status.HTTP_201_CREATED)

    @extend_schema(request=ProjektGrundSerializer, responses={204: None})
    @action(detail=True, methods=["post"])
    def loesen(self, request, pk=None):
        s = ProjektGrundSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        services.zuordnung_loesen(self.get_object(), request.user, s.validated_data["grund"])
        return Response(status=status.HTTP_204_NO_CONTENT)


class ProjektbuchungSerializer(serializers.ModelSerializer):
    class Meta:
        model = Projektbuchung
        fields = ["id", "projekt", "phase", "datum", "kostenart", "text", "stunden", "betrag", "storno_zu",
                  "erstellt_am"]
        read_only_fields = ["id", "storno_zu", "erstellt_am"]
        extra_kwargs = {"datum": {"required": False}, "kostenart": {"required": False, "allow_blank": True},
                        "betrag": {"required": False, "allow_null": True}}


class ProjektbuchungViewSet(_FachfehlerMixin, mixins.CreateModelMixin, viewsets.ReadOnlyModelViewSet):
    """Manuelle Projektkosten/-stunden. Unveränderlich – Korrektur per ``stornieren`` (Gegenbuchung)."""
    serializer_class = ProjektbuchungSerializer
    recht_aktionen = {"stornieren": "loeschen"}
    http_method_names = ["get", "post", "head", "options"]
    filter_felder = {"projekt": Filter("projekt", "ganzzahl"), "kostenart": Filter("kostenart", "auswahl"),
                     "datum_von": Filter("datum", "datum", "gte"), "datum_bis": Filter("datum", "datum", "lte")}
    suche_felder = ("text",)
    sortier_felder = ("datum", "betrag")

    def get_queryset(self):
        return Projektbuchung.objects.order_by("-datum", "-pk")

    @extend_schema(responses={201: ProjektbuchungSerializer})
    def create(self, request, *args, **kwargs):
        s = ProjektbuchungSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        d = dict(s.validated_data)
        b = services.buchen(d.pop("projekt"), request.user, **d)
        return Response(ProjektbuchungSerializer(b).data, status=status.HTTP_201_CREATED)

    @extend_schema(request=ProjektGrundSerializer, responses={201: ProjektbuchungSerializer})
    @action(detail=True, methods=["post"])
    def stornieren(self, request, pk=None):
        s = ProjektGrundSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        g = services.buchung_stornieren(self.get_object(), request.user, s.validated_data["grund"])
        return Response(ProjektbuchungSerializer(g).data, status=status.HTTP_201_CREATED)
