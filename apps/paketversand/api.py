"""REST-API Paketversand (P5 Feature E1) unter ``/api/v1/paketversand/``. Konventionen aus Feature 19:
Filter/Suche/Sortierung, Seitenaufteilung, ungültige Parameter → 400, Fachfehler (z. B. „Adresse ungültig“,
„Zeitüberschreitung“) → 409 ``{"fehler": …}``. Rechte (Modul ``paketversand``): lesen = ansehen/Etikett,
anlegen = Sendung/Druck/Verfolgung, aendern = Dienstleister, loeschen = Storno. Es wird nie gelöscht; Zugangsdaten
sind nur schreibbar und werden nie ausgegeben."""
from django.db.models import Count
from django.http import HttpResponse
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiResponse, extend_schema, extend_schema_serializer
from rest_framework import mixins, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.core.api_standard import Filter
from apps.core.permissions import ModulRecht
from apps.vertrieb.models import Lieferung

from . import services
from .forms import GEHEIM
from .models import (Etikettformat, Packstueck, PaketversandFehler, Sendung, Trackingereignis, Versanddienstleister,
                     Versandprotokoll)

M = services.M


class _FachfehlerMixin:
    def handle_exception(self, exc):
        if isinstance(exc, PaketversandFehler):
            return Response({"fehler": str(exc)}, status=status.HTTP_409_CONFLICT)
        return super().handle_exception(exc)


# ---------------------------------------------------------------- Dienstleister

class VersanddienstleisterSerializer(serializers.ModelSerializer):
    passwort = serializers.CharField(write_only=True, required=False, allow_blank=True,
                                     help_text="Nur schreibbar; leer = unverändert.")
    api_schluessel = serializers.CharField(write_only=True, required=False, allow_blank=True,
                                           help_text="Nur schreibbar; leer = unverändert.")
    api_geheimnis = serializers.CharField(write_only=True, required=False, allow_blank=True,
                                          help_text="Nur schreibbar; leer = unverändert.")
    zugang_vollstaendig = serializers.BooleanField(read_only=True)
    zugang = serializers.SerializerMethodField(help_text="Herkunft je Zugangsfeld: Umgebung, gespeichert oder –.")

    class Meta:
        model = Versanddienstleister
        fields = ["id", "code", "name", "adapter", "sandbox", "api_url", "benutzername", "passwort",
                  "api_schluessel", "api_geheimnis", "kundennummer", "abrechnungsnummer", "produkt",
                  "etikett_format", "etikettenvorlage", "tracking_url", "max_gewicht_kg", "aktiv", "reihenfolge",
                  "zugang_vollstaendig", "zugang", "geaendert_am"]
        read_only_fields = ["id", "code", "geaendert_am"]

    def get_zugang(self, obj) -> dict:
        return {f: obj.zugang_quelle(f) for f in obj.ZUGANGSFELDER}

    def validate_tracking_url(self, wert):
        if wert and "{nummer}" not in wert:
            raise serializers.ValidationError("Der Link muss den Platzhalter {nummer} enthalten.")
        return wert

    def validate_etikettenvorlage(self, wert):
        if wert is not None and wert.kontext != "VERSAND":
            raise serializers.ValidationError("Nur Vorlagen mit Kontext „Versandetikett“.")
        return wert


class VersanddienstleisterViewSet(_FachfehlerMixin, mixins.UpdateModelMixin, viewsets.ReadOnlyModelViewSet):
    """Versanddienstleister mit Adapter, Etikettformat und verschlüsselten Zugangsdaten (Änderung = aendern)."""
    permission_classes = [ModulRecht]
    modul_code = M
    http_method_names = ["get", "patch", "head", "options"]
    serializer_class = VersanddienstleisterSerializer
    queryset = Versanddienstleister.objects.all()
    filter_felder = {"aktiv": Filter("aktiv", "bool"), "adapter": Filter("adapter", "auswahl")}
    suche_felder = ("code", "name")
    sortier_felder = ("reihenfolge", "code", "name")

    def perform_update(self, serializer):
        dl = serializer.instance
        werte = dict(serializer.validated_data)
        geaendert = []
        for feld, wert in werte.items():
            if feld in GEHEIM:
                if wert:
                    setattr(dl, feld, wert)
                    geaendert.append(feld)
            elif getattr(dl, feld) != wert:
                setattr(dl, feld, wert)
                geaendert.append(feld)
        services.dienstleister_speichern(dl, self.request.user, geaendert)


# ---------------------------------------------------------------- Sendungen

@extend_schema_serializer(component_name="PaketPackstueck")
class PackstueckSerializer(serializers.ModelSerializer):
    class Meta:
        model = Packstueck
        fields = ["id", "lfd_nr", "gewicht_kg", "laenge_cm", "breite_cm", "hoehe_cm", "inhalt", "paketnummer"]
        read_only_fields = fields


class TrackingereignisSerializer(serializers.ModelSerializer):
    class Meta:
        model = Trackingereignis
        fields = ["id", "zeitpunkt", "status", "code", "text", "ort", "erfasst_am"]
        read_only_fields = fields


class SendungListeSerializer(serializers.ModelSerializer):
    dienstleister_code = serializers.CharField(source="dienstleister.code", read_only=True)
    lieferschein = serializers.CharField(source="lieferung.beleg.nummer", read_only=True, default=None)
    packstuecke_anzahl = serializers.IntegerField(source="anzahl", read_only=True)
    tracking_link = serializers.CharField(read_only=True)

    class Meta:
        model = Sendung
        fields = ["id", "nummer", "status", "lieferung", "lieferschein", "dienstleister", "dienstleister_code",
                  "adapter", "sandbox", "produkt", "referenz", "empfaenger_name", "empfaenger_plz", "empfaenger_ort",
                  "empfaenger_land", "gewicht_kg", "packstuecke_anzahl", "sendungsnummer", "tracking_link",
                  "etikett_format", "tracking_status", "tracking_aktualisiert", "zugestellt_am", "storniert_am",
                  "erstellt_am", "geaendert_am"]
        read_only_fields = fields


class SendungSerializer(SendungListeSerializer):
    packstuecke = PackstueckSerializer(many=True, read_only=True)
    ereignisse = TrackingereignisSerializer(many=True, read_only=True)

    class Meta(SendungListeSerializer.Meta):
        fields = SendungListeSerializer.Meta.fields + [
            "empfaenger_zusatz", "empfaenger_strasse", "empfaenger_email", "empfaenger_telefon", "etikett_sha256",
            "etikett_quelle", "storno_grund", "erstellt_von", "packstuecke", "ereignisse"]
        read_only_fields = fields


class PaketAnlegenSerializer(serializers.Serializer):
    gewicht_kg = serializers.DecimalField(max_digits=8, decimal_places=3)
    laenge_cm = serializers.IntegerField(required=False, allow_null=True, min_value=1, max_value=400)
    breite_cm = serializers.IntegerField(required=False, allow_null=True, min_value=1, max_value=400)
    hoehe_cm = serializers.IntegerField(required=False, allow_null=True, min_value=1, max_value=400)
    inhalt = serializers.CharField(required=False, allow_blank=True, max_length=100, default="")


@extend_schema_serializer(component_name="PaketEmpfaenger")
class EmpfaengerSerializer(serializers.Serializer):
    name = serializers.CharField(required=False, max_length=200)
    zusatz = serializers.CharField(required=False, allow_blank=True, max_length=100)
    strasse = serializers.CharField(required=False, max_length=200)
    plz = serializers.CharField(required=False, max_length=10)
    ort = serializers.CharField(required=False, max_length=100)
    land = serializers.CharField(required=False, min_length=2, max_length=2)
    email = serializers.EmailField(required=False, allow_blank=True)
    telefon = serializers.CharField(required=False, allow_blank=True, max_length=40)


@extend_schema_serializer(component_name="SendungAnlegen")
class SendungAnlegenSerializer(serializers.Serializer):
    """Ohne ``pakete`` gilt der Vorschlag (Gewicht des Lieferscheins, verteilt nach Höchstgewicht); ohne
    ``empfaenger`` die Lieferanschrift."""
    lieferung = serializers.PrimaryKeyRelatedField(queryset=Lieferung.objects.select_related("beleg"))
    dienstleister = serializers.PrimaryKeyRelatedField(queryset=Versanddienstleister.objects.all())
    produkt = serializers.CharField(required=False, allow_blank=True, max_length=30, default="")
    etikett_format = serializers.ChoiceField(choices=Etikettformat.choices, required=False, allow_null=True)
    pakete = PaketAnlegenSerializer(many=True, required=False)
    empfaenger = EmpfaengerSerializer(required=False)


class SendungDruckenSerializer(serializers.Serializer):
    drucker = serializers.IntegerField(required=False, allow_null=True,
                                       help_text="Drucker-ID; leer = Druckregel „Etikett“.")
    kopien = serializers.IntegerField(required=False, default=1, min_value=1, max_value=10)


class SendungGrundSerializer(serializers.Serializer):
    grund = serializers.CharField(max_length=300)


class SendungViewSet(_FachfehlerMixin, mixins.CreateModelMixin, viewsets.ReadOnlyModelViewSet):
    """Paketsendungen zu Lieferscheinen. Löschen gibt es nicht – Storno über ``stornieren``."""
    permission_classes = [ModulRecht]
    modul_code = M
    recht_aktionen = {"etikett": "lesen", "drucken": "anlegen", "verfolgen": "anlegen", "stornieren": "loeschen"}
    http_method_names = ["get", "post", "head", "options"]
    queryset = Sendung.objects.select_related("dienstleister", "lieferung__beleg").annotate(
        anzahl=Count("packstuecke"))
    filter_felder = {"status": Filter("status", "auswahl"), "dienstleister": Filter("dienstleister", "ganzzahl"),
                     "lieferung": Filter("lieferung", "ganzzahl"), "sandbox": Filter("sandbox", "bool"),
                     "sendungsnummer": Filter("sendungsnummer", "text"),
                     "von": Filter("erstellt_am", "datum", "date__gte"),
                     "bis": Filter("erstellt_am", "datum", "date__lte"),
                     "aktiv": Filter(typ="bool", methode="filter_aktiv",
                                     beschreibung="Nur aktive (ja) bzw. zugestellte/stornierte (nein) Sendungen.")}
    suche_felder = ("nummer", "sendungsnummer", "referenz", "empfaenger_name", "lieferung__beleg__nummer")
    sortier_felder = ("erstellt_am", "nummer", "status", "gewicht_kg")

    def filter_aktiv(self, qs, wert):
        return qs.filter(status__in=Sendung.AKTIVE_STATI) if wert else qs.exclude(status__in=Sendung.AKTIVE_STATI)

    def get_queryset(self):
        qs = super().get_queryset()
        if self.action != "list":
            qs = qs.prefetch_related("packstuecke", "ereignisse")
        return qs

    def get_serializer_class(self):
        if self.action == "list":
            return SendungListeSerializer
        if self.action == "create":
            return SendungAnlegenSerializer
        return SendungSerializer

    def _antwort(self, s, code=status.HTTP_200_OK):
        return Response(SendungSerializer(self.get_queryset().get(pk=s.pk)).data, status=code)

    def _daten(self, klasse):
        s = klasse(data=self.request.data)
        s.is_valid(raise_exception=True)
        return s.validated_data

    @extend_schema(responses={201: SendungSerializer})
    def create(self, request, *args, **kwargs):
        d = self._daten(SendungAnlegenSerializer)
        pakete = d.get("pakete") or services.vorschlag(d["lieferung"], d["dienstleister"])["pakete"]
        s = services.sendung_anlegen(d["lieferung"], d["dienstleister"], pakete, request.user,
                                     produkt=d.get("produkt", ""), empfaenger=d.get("empfaenger") or None,
                                     etikett_format=d.get("etikett_format"))
        return self._antwort(s, status.HTTP_201_CREATED)

    @extend_schema(responses={(200, "application/pdf"): OpenApiResponse(OpenApiTypes.BINARY,
                                                                        description="Versandetikett (PDF oder ZPL)")})
    @action(detail=True, methods=["get"])
    def etikett(self, request, pk=None):
        """Gespeichertes Versandetikett unverändert (Prüfsumme wird kontrolliert, Abruf wird protokolliert)."""
        daten, name, typ = services.etikett_abrufen(self.get_object(), request.user)
        antwort = HttpResponse(daten, content_type=typ)
        antwort["Content-Disposition"] = f'attachment; filename="{name}"'
        return antwort

    @extend_schema(request=SendungDruckenSerializer, responses={200: SendungSerializer})
    @action(detail=True, methods=["post"])
    def drucken(self, request, pk=None):
        """Etikett über das Druckmodul (A1) drucken; ohne Drucker gilt die Druckregel „Etikett“."""
        from apps.druck.models import Drucker

        d = self._daten(SendungDruckenSerializer)
        drucker = None
        if d.get("drucker"):
            drucker = Drucker.objects.filter(pk=d["drucker"], aktiv=True).first()
            if drucker is None:
                raise PaketversandFehler(f"Drucker {d['drucker']} nicht gefunden oder inaktiv.")
        s = self.get_object()
        services.etikett_drucken(s, request.user, drucker=drucker, kopien=d.get("kopien", 1))
        return self._antwort(s)

    @extend_schema(request=None, responses={200: SendungSerializer})
    @action(detail=True, methods=["post"])
    def verfolgen(self, request, pk=None):
        """Sendungsverfolgung beim Dienstleister abfragen und Status ableiten."""
        s, _neue = services.verfolgen(self.get_object(), request.user)
        return self._antwort(s)

    @extend_schema(request=SendungGrundSerializer, responses={200: SendungSerializer})
    @action(detail=True, methods=["post"])
    def stornieren(self, request, pk=None):
        """Storno beim Dienstleister (nur vor der Übergabe); der Lieferschein bleibt unverändert."""
        return self._antwort(services.stornieren(self.get_object(), request.user,
                                                 self._daten(SendungGrundSerializer)["grund"]))


# ---------------------------------------------------------------- Protokoll

class VersandprotokollSerializer(serializers.ModelSerializer):
    sendung_nummer = serializers.CharField(source="sendung.nummer", read_only=True, default=None)
    benutzer_name = serializers.CharField(source="benutzer.username", read_only=True, default=None)

    class Meta:
        model = Versandprotokoll
        fields = ["id", "zeitpunkt", "aktion", "lieferung", "sendung", "sendung_nummer", "dienstleister",
                  "sendungsnummer", "pruefsumme", "benutzer", "benutzer_name", "text", "daten"]
        read_only_fields = fields


class VersandprotokollViewSet(viewsets.ReadOnlyModelViewSet):
    """Unveränderliches Protokoll: Sendungsanlage, Etiketten (SHA-256), Drucke, Verfolgung, Storno, Fehler,
    Änderungen an Zugangsdaten (nur Feldnamen) – GoBD-Trigger."""
    permission_classes = [ModulRecht]
    modul_code = M
    serializer_class = VersandprotokollSerializer
    queryset = Versandprotokoll.objects.select_related("sendung", "benutzer")
    filter_felder = {"sendung": Filter("sendung", "ganzzahl"), "lieferung": Filter("lieferung", "ganzzahl"),
                     "dienstleister": Filter("dienstleister", "ganzzahl"), "aktion": Filter("aktion", "auswahl"),
                     "von": Filter("zeitpunkt", "datum", "date__gte"), "bis": Filter("zeitpunkt", "datum", "date__lte")}
    suche_felder = ("text", "sendungsnummer", "sendung__nummer")
    sortier_felder = ("zeitpunkt",)
