"""REST-API Intercompany (P4 Feature 13). Konventionen aus Feature 19: Filter/Suche/Sortierung, Seitenaufteilung,
ungültige Parameter → 400, Fachfehler → 409 ``{"fehler": ...}``, nur PATCH (PUT → 405).

* ``intercompany/gesellschaften`` – Konzerngesellschaften (IC-Konten werden beim Anlegen eröffnet)
* ``intercompany/verrechnungen`` – IC-Verrechnungen; Entwürfe änderbar, ``buchen``/``stornieren`` (Recht
  „freigeben“), ``export`` (IC-Belegdatei), ``import`` (Datei des Partners → Entwürfe)
* ``intercompany/abstimmungen`` – Saldenabstimmungen; ``partnersaldo``, ``aktualisieren``, ``differenzen``,
  ``abschliessen`` (Recht „freigeben“), ``saldenbestaetigung`` (Export) und ``import``
* ``intercompany/salden`` – Saldenübersicht je Partnergesellschaft zum Stichtag
* ``intercompany/eliminierung`` – Eliminierungsliste für die Konsolidierung
* ``intercompany/protokoll`` – unveränderliches Protokoll
"""
import json
from datetime import date

from django.core.exceptions import ValidationError as DjangoValidationError
from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema, inline_serializer
from rest_framework import mixins, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.api_standard import Filter
from apps.core.permissions import ModulRecht

from . import services
from .models import Gesellschaft, ICAbstimmung, ICFehler, ICProtokoll, ICVerrechnung

M = "intercompany"


class _FachfehlerMixin:
    permission_classes = [ModulRecht]
    modul_code = M

    def handle_exception(self, exc):
        if isinstance(exc, ICFehler):
            return Response({"fehler": str(exc)}, status=status.HTTP_409_CONFLICT)
        if isinstance(exc, DjangoValidationError):
            exc = ValidationError(exc.message_dict if hasattr(exc, "message_dict") else {"fehler": exc.messages})
        return super().handle_exception(exc)

    def update(self, request, *args, **kwargs):
        if not kwargs.get("partial"):
            return Response({"fehler": "Bitte PATCH verwenden."}, status=status.HTTP_405_METHOD_NOT_ALLOWED)
        return super().update(request, *args, **kwargs)


def _datei(request):
    """Austauschdatei aus Multipart-Upload (Feld ``datei``) oder JSON-Body (``inhalt`` als Objekt/Text)."""
    if "datei" in request.FILES:
        return request.FILES["datei"]
    inhalt = request.data.get("inhalt")
    if isinstance(inhalt, dict):
        return json.dumps(inhalt, ensure_ascii=False).encode("utf-8")
    if isinstance(inhalt, str) and inhalt.strip():
        return inhalt.encode("utf-8")
    raise ValidationError({"datei": "Bitte eine Datei (Multipart, Feld „datei“) oder „inhalt“ (JSON) übergeben."})


def _datei_antwort(name, inhalt):
    """Exporte als JSON: Dateiname und Dateiinhalt (bereits als Objekt, unverändert prüfsummengeschützt)."""
    return Response({"dateiname": name, "inhalt": json.loads(inhalt.decode("utf-8"))})


DateiAntwort = inline_serializer("ICDateiAntwort", {"dateiname": serializers.CharField(),
                                                    "inhalt": serializers.JSONField()})
DateiAnfrage = inline_serializer("ICDateiAnfrage", {"datei": serializers.FileField(required=False),
                                                    "inhalt": serializers.JSONField(required=False)})


# ---------------------------------------------------------------- Gesellschaften

class GesellschaftSerializer(serializers.ModelSerializer):
    forderungskonto_nummer = serializers.CharField(source="forderungskonto.nummer", read_only=True, default=None)
    verbindlichkeitskonto_nummer = serializers.CharField(source="verbindlichkeitskonto.nummer", read_only=True,
                                                         default=None)

    class Meta:
        model = Gesellschaft
        fields = ["id", "kuerzel", "name", "ist_eigene", "partner", "land", "ust_id", "konsolidierung",
                  "beteiligung_prozent", "organschaft", "forderungskonto", "forderungskonto_nummer",
                  "verbindlichkeitskonto", "verbindlichkeitskonto_nummer", "erloeskonto", "aufwandskonto", "aktiv",
                  "bemerkung", "angelegt_am"]
        read_only_fields = ["id", "angelegt_am"]


class GesellschaftViewSet(_FachfehlerMixin, viewsets.ModelViewSet):
    """Konzerngesellschaften. Fehlende IC-Konten werden beim Speichern automatisch eröffnet."""
    serializer_class = GesellschaftSerializer
    http_method_names = ["get", "post", "patch", "delete", "head", "options"]
    filter_felder = {"aktiv": Filter("aktiv", "bool"), "ist_eigene": Filter("ist_eigene", "bool"),
                     "konsolidierung": Filter("konsolidierung", "auswahl"), "land": Filter("land", "text")}
    suche_felder = ("kuerzel", "name", "ust_id")
    sortier_felder = ("kuerzel", "name", "land")

    def get_queryset(self):
        return Gesellschaft.objects.select_related("forderungskonto", "verbindlichkeitskonto").order_by(
            "-ist_eigene", "kuerzel")

    def perform_create(self, serializer):
        serializer.instance = services.gesellschaft_speichern(Gesellschaft(**serializer.validated_data),
                                                              self.request.user)

    def perform_update(self, serializer):
        ges = serializer.instance
        for feld, wert in serializer.validated_data.items():
            setattr(ges, feld, wert)
        serializer.instance = services.gesellschaft_speichern(ges, self.request.user)

    def perform_destroy(self, ges):
        if ges.verrechnungen.exists() or ges.abstimmungen.exists():
            raise ICFehler("Die Gesellschaft hat Verrechnungen bzw. Abstimmungen – bitte deaktivieren statt löschen.")
        services.protokollieren(ICProtokoll.Aktion.GELOESCHT, ges.kuerzel, f"Gesellschaft {ges.name} gelöscht",
                                self.request.user)
        ges.delete()


# ---------------------------------------------------------------- Verrechnungen

class VerrechnungSerializer(serializers.ModelSerializer):
    gesellschaft_kuerzel = serializers.CharField(source="gesellschaft.kuerzel", read_only=True)
    gegenkonto_nummer = serializers.CharField(source="gegenkonto.nummer", read_only=True)
    buchung_nummer = serializers.CharField(source="buchung.nummer", read_only=True, default=None)
    storno_buchung_nummer = serializers.CharField(source="storno_buchung.nummer", read_only=True, default=None)
    steuerschluessel = serializers.CharField(required=False, allow_blank=True, max_length=10,
                                             help_text="„*“ oder weglassen = Vorschlag; leer = ohne Umsatzsteuer.")

    class Meta:
        model = ICVerrechnung
        fields = ["id", "nummer", "gesellschaft", "gesellschaft_kuerzel", "richtung", "art", "datum", "text",
                  "gegenkonto", "gegenkonto_nummer", "steuerschluessel", "betrag_netto", "betrag_steuer",
                  "betrag_brutto", "kostenstelle", "status", "herkunft", "fremdreferenz", "hinweis", "buchung",
                  "buchung_nummer", "storno_buchung", "storno_buchung_nummer", "storno_grund", "erstellt_von",
                  "erstellt_am", "gebucht_von", "gebucht_am", "storniert_von", "storniert_am"]
        read_only_fields = ["id", "nummer", "betrag_steuer", "betrag_brutto", "status", "herkunft", "hinweis",
                            "buchung", "storno_buchung", "storno_grund", "erstellt_von", "erstellt_am",
                            "gebucht_von", "gebucht_am", "storniert_von", "storniert_am"]
        extra_kwargs = {"gegenkonto": {"required": False}}

    def validate_gesellschaft(self, ges):
        if ges.ist_eigene:
            raise ValidationError("Verrechnungen mit der eigenen Gesellschaft sind nicht möglich.")
        return ges

    def validate_betrag_netto(self, wert):
        if wert <= 0:
            raise ValidationError("Der Nettobetrag muss größer als 0 sein.")
        return wert

    def validate(self, daten):
        inst = self.instance
        ges = daten.get("gesellschaft") or (inst.gesellschaft if inst else None)
        richtung = daten.get("richtung") or (inst.richtung if inst else ICVerrechnung.Richtung.FORDERUNG)
        art = daten.get("art") or (inst.art if inst else ICVerrechnung.Art.LEISTUNG)
        if ges and not daten.get("gegenkonto") and not (inst and inst.gegenkonto_id and "gegenkonto" not in daten):
            daten["gegenkonto"] = services.vorschlag_konto(ges, richtung, art)
            if not daten["gegenkonto"]:
                raise ValidationError({"gegenkonto": "Kein Vorschlag möglich – bitte ein Konto angeben."})
        if ges and ((inst is None and "steuerschluessel" not in daten) or daten.get("steuerschluessel") == "*"):
            daten["steuerschluessel"] = services.vorschlag_steuer(ges, richtung, art)
        return daten


class StornoSerializer(serializers.Serializer):
    grund = serializers.CharField(max_length=300)


class VerrechnungViewSet(_FachfehlerMixin, viewsets.ModelViewSet):
    """IC-Verrechnungen. Gebuchte/stornierte Verrechnungen sind unveränderbar (GoBD); Löschen nur für Entwürfe."""
    serializer_class = VerrechnungSerializer
    http_method_names = ["get", "post", "patch", "delete", "head", "options"]
    recht_aktionen = {"buchen": "freigeben", "stornieren": "freigeben", "export": "lesen", "importieren": "anlegen"}
    filter_felder = {"status": Filter("status", "auswahl"), "richtung": Filter("richtung", "auswahl"),
                     "art": Filter("art", "auswahl"), "herkunft": Filter("herkunft", "auswahl"),
                     "gesellschaft": Filter("gesellschaft", "ganzzahl"),
                     "datum_von": Filter("datum", "datum", "gte"), "datum_bis": Filter("datum", "datum", "lte")}
    suche_felder = ("nummer", "text", "fremdreferenz", "gesellschaft__kuerzel")
    sortier_felder = ("datum", "nummer", "betrag_brutto", "status")

    def get_queryset(self):
        return ICVerrechnung.objects.select_related("gesellschaft", "gegenkonto", "buchung", "storno_buchung") \
            .order_by("-datum", "-pk")

    def _antwort(self, v, code=status.HTTP_200_OK):
        return Response(VerrechnungSerializer(self.get_queryset().get(pk=v.pk)).data, status=code)

    def perform_create(self, serializer):
        serializer.instance = services.verrechnung_speichern(ICVerrechnung(**serializer.validated_data),
                                                             self.request.user)

    def perform_update(self, serializer):
        v = serializer.instance
        for feld, wert in serializer.validated_data.items():
            setattr(v, feld, wert)
        serializer.instance = services.verrechnung_speichern(v, self.request.user)

    def perform_destroy(self, v):
        services.entwurf_loeschen(v, self.request.user)

    @extend_schema(request=None, responses=VerrechnungSerializer)
    @action(detail=True, methods=["post"])
    def buchen(self, request, pk=None):
        """Entwurf in die Fibu buchen (vergibt die Nummer IC-JJJJ-nnnnn)."""
        return self._antwort(services.buchen(self.get_object(), request.user))

    @extend_schema(request=StornoSerializer, responses=VerrechnungSerializer)
    @action(detail=True, methods=["post"])
    def stornieren(self, request, pk=None):
        ser = StornoSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        return self._antwort(services.stornieren(self.get_object(), request.user, ser.validated_data["grund"]))

    @extend_schema(request=None, responses=DateiAntwort)
    @action(detail=True, methods=["post"])
    def export(self, request, pk=None):
        """IC-Belegdatei (JSON mit SHA-256-Prüfsumme) für die Partnergesellschaft."""
        return _datei_antwort(*services.beleg_export([self.get_object()], request.user))

    @extend_schema(request=DateiAnfrage, responses={201: inline_serializer("ICImportErgebnis", {
        "gesellschaft": serializers.CharField(), "angelegt": VerrechnungSerializer(many=True),
        "dubletten": serializers.ListField(child=serializers.CharField())})})
    @action(detail=False, methods=["post"], url_path="import",
            parser_classes=[MultiPartParser, FormParser, JSONParser])
    def importieren(self, request):
        """IC-Belegdatei des Partners einlesen → gespiegelte Entwürfe (Dubletten werden übersprungen)."""
        erg = services.beleg_import(_datei(request), request.user)
        return Response({"gesellschaft": erg["gesellschaft"].kuerzel,
                         "angelegt": VerrechnungSerializer(erg["angelegt"], many=True).data,
                         "dubletten": erg["dubletten"]}, status=status.HTTP_201_CREATED)


# ---------------------------------------------------------------- Abstimmungen

class AbstimmungSerializer(serializers.ModelSerializer):
    gesellschaft_kuerzel = serializers.CharField(source="gesellschaft.kuerzel", read_only=True)
    differenz = serializers.DecimalField(max_digits=14, decimal_places=2, read_only=True, allow_null=True)
    siegel_gueltig = serializers.SerializerMethodField()

    class Meta:
        model = ICAbstimmung
        fields = ["id", "nummer", "gesellschaft", "gesellschaft_kuerzel", "stichtag", "status", "ergebnis",
                  "saldo_eigen", "saldo_partner", "differenz", "partner_quelle", "begruendung", "erstellt_von",
                  "erstellt_am", "abgeschlossen_von", "abgeschlossen_am", "pruefsumme", "siegel_gueltig"]
        read_only_fields = [f for f in fields if f not in ("gesellschaft", "stichtag")]

    def get_siegel_gueltig(self, a) -> bool | None:
        return None if a.status == ICAbstimmung.Status.OFFEN else services.siegel_pruefen(a)


class PartnersaldoSerializer(serializers.Serializer):
    saldo_partner = serializers.DecimalField(max_digits=14, decimal_places=2,
                                             help_text="Saldo aus Sicht des Partners (Soll − Haben).")
    belege = serializers.ListField(child=serializers.DictField(), required=False,
                                   help_text="Optional: Belegliste des Partners [{nummer, fremdreferenz, datum, "
                                             "betrag}].")


class AbschlussSerializer(serializers.Serializer):
    begruendung = serializers.CharField(required=False, allow_blank=True, default="", max_length=4000)


class AbstimmungViewSet(_FachfehlerMixin, mixins.CreateModelMixin, mixins.DestroyModelMixin,
                        viewsets.ReadOnlyModelViewSet):
    """Saldenabstimmungen je Partner und Stichtag. Abgeschlossene Abstimmungen sind versiegelt (GoBD)."""
    serializer_class = AbstimmungSerializer
    recht_aktionen = {"partnersaldo": "aendern", "aktualisieren": "aendern", "abschliessen": "freigeben",
                      "differenzen": "lesen", "saldenbestaetigung": "lesen", "importieren": "anlegen"}
    filter_felder = {"status": Filter("status", "auswahl"), "ergebnis": Filter("ergebnis", "auswahl"),
                     "gesellschaft": Filter("gesellschaft", "ganzzahl"),
                     "stichtag_von": Filter("stichtag", "datum", "gte"),
                     "stichtag_bis": Filter("stichtag", "datum", "lte")}
    suche_felder = ("nummer", "gesellschaft__kuerzel")
    sortier_felder = ("stichtag", "nummer")

    def get_queryset(self):
        return ICAbstimmung.objects.select_related("gesellschaft").order_by("-stichtag", "gesellschaft__kuerzel")

    def _antwort(self, a, code=status.HTTP_200_OK):
        return Response(AbstimmungSerializer(self.get_queryset().get(pk=a.pk)).data, status=code)

    def create(self, request, *args, **kwargs):
        ser = self.get_serializer(data=request.data)
        ser.is_valid(raise_exception=True)
        a = services.abstimmung_anlegen(ser.validated_data["gesellschaft"], ser.validated_data["stichtag"],
                                        request.user)
        return self._antwort(a, status.HTTP_201_CREATED)

    def perform_destroy(self, a):
        if a.status != ICAbstimmung.Status.OFFEN:
            raise ICFehler("Abgeschlossene Abstimmungen können nicht gelöscht werden (GoBD).")
        services.protokollieren(ICProtokoll.Aktion.GELOESCHT, a.nummer, "Offene Abstimmung gelöscht",
                                self.request.user, gesellschaft=a.gesellschaft)
        a.delete()

    @extend_schema(request=PartnersaldoSerializer, responses=AbstimmungSerializer)
    @action(detail=True, methods=["post"])
    def partnersaldo(self, request, pk=None):
        ser = PartnersaldoSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        a = services.partnersaldo_erfassen(self.get_object(), ser.validated_data["saldo_partner"], request.user,
                                           belege=ser.validated_data.get("belege"))
        return self._antwort(a)

    @extend_schema(request=None, responses=AbstimmungSerializer)
    @action(detail=True, methods=["post"])
    def aktualisieren(self, request, pk=None):
        """Eigenen Saldo neu aus der Fibu ermitteln (nur offene Abstimmungen)."""
        return self._antwort(services.saldo_aktualisieren(self.get_object()))

    @extend_schema(responses=OpenApiTypes.OBJECT)
    @action(detail=True, methods=["get"])
    def differenzen(self, request, pk=None):
        """Differenzanalyse (offen: aktuell berechnet; abgeschlossen: eingefrorene Aufstellung)."""
        a = self.get_object()
        return Response(services.differenzanalyse(a) if a.status == ICAbstimmung.Status.OFFEN else a.aufstellung)

    @extend_schema(request=AbschlussSerializer, responses=AbstimmungSerializer)
    @action(detail=True, methods=["post"])
    def abschliessen(self, request, pk=None):
        """Abschließen und versiegeln (SHA-256); bei Differenz ist eine Begründung Pflicht."""
        ser = AbschlussSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        return self._antwort(services.abschliessen(self.get_object(), request.user, ser.validated_data["begruendung"]))

    @extend_schema(request=None, responses=DateiAntwort)
    @action(detail=True, methods=["post"])
    def saldenbestaetigung(self, request, pk=None):
        """Eigene Saldenbestätigung (Saldo und Belegliste) als Austauschdatei für den Partner."""
        return _datei_antwort(*services.saldenbestaetigung_export(self.get_object(), request.user))

    @extend_schema(request=DateiAnfrage, responses={201: AbstimmungSerializer})
    @action(detail=False, methods=["post"], url_path="import",
            parser_classes=[MultiPartParser, FormParser, JSONParser])
    def importieren(self, request):
        """Saldenbestätigung des Partners einlesen (legt die Abstimmung zum Stichtag bei Bedarf an)."""
        return self._antwort(services.saldenbestaetigung_import(_datei(request), request.user),
                             status.HTTP_201_CREATED)


# ---------------------------------------------------------------- Protokoll

class ProtokollSerializer(serializers.ModelSerializer):
    benutzer_name = serializers.CharField(source="benutzer.username", read_only=True, default=None)

    class Meta:
        model = ICProtokoll
        fields = ["id", "zeitpunkt", "aktion", "objekt", "text", "benutzer", "benutzer_name", "gesellschaft",
                  "verrechnung", "abstimmung"]
        read_only_fields = fields


class ProtokollViewSet(_FachfehlerMixin, viewsets.ReadOnlyModelViewSet):
    """Unveränderliches IC-Protokoll (nur Anfügen)."""
    serializer_class = ProtokollSerializer
    filter_felder = {"aktion": Filter("aktion", "auswahl"), "gesellschaft": Filter("gesellschaft", "ganzzahl"),
                     "verrechnung": Filter("verrechnung", "ganzzahl"), "abstimmung": Filter("abstimmung", "ganzzahl"),
                     "von": Filter("zeitpunkt", "datum", "date__gte"), "bis": Filter("zeitpunkt", "datum", "date__lte")}
    suche_felder = ("objekt", "text")
    sortier_felder = ("zeitpunkt",)

    def get_queryset(self):
        return ICProtokoll.objects.select_related("benutzer").order_by("-zeitpunkt", "-pk")


# ---------------------------------------------------------------- Salden / Eliminierung

def _datum_param(request, name, standard):
    wert = request.query_params.get(name)
    if not wert:
        return standard
    try:
        return date.fromisoformat(wert)
    except ValueError as exc:
        raise ValidationError({name: "Datum im Format JJJJ-MM-TT erwartet."}) from exc


class _Betrag(serializers.DecimalField):
    def __init__(self, **kwargs):
        super().__init__(max_digits=16, decimal_places=2, **kwargs)


SaldoZeilen = inline_serializer("ICSaldoZeile", many=True, fields={
    "gesellschaft": serializers.IntegerField(), "kuerzel": serializers.CharField(),
    "ic_forderung": _Betrag(), "ic_verbindlichkeit": _Betrag(), "personenkonten": _Betrag(), "saldo": _Betrag()})  # Liste


class SaldenView(_FachfehlerMixin, APIView):
    """Salden je Partnergesellschaft zum Stichtag (Soll − Haben; positiv = Forderung gegen den Partner)."""

    @extend_schema(parameters=[OpenApiParameter("stichtag", OpenApiTypes.DATE, description="Standard: heute")],
                   responses=SaldoZeilen)
    def get(self, request):
        stichtag = _datum_param(request, "stichtag", timezone.localdate())
        zeilen = services.salden(list(Gesellschaft.objects.filter(ist_eigene=False).order_by("kuerzel")), stichtag)
        return Response([{"gesellschaft": z["gesellschaft"].pk, "kuerzel": z["gesellschaft"].kuerzel,
                          **{k: str(z[k]) for k in ("ic_forderung", "ic_verbindlichkeit", "personenkonten", "saldo")}}
                         for z in zeilen])


class EliminierungView(_FachfehlerMixin, APIView):
    """Eliminierungsliste (Schulden- sowie Aufwands-/Ertragskonsolidierung) für einen Zeitraum."""

    @extend_schema(parameters=[OpenApiParameter("von", OpenApiTypes.DATE, description="Standard: 1.1. des Jahres"),
                               OpenApiParameter("bis", OpenApiTypes.DATE, description="Standard: heute")],
                   responses=OpenApiTypes.OBJECT)
    def get(self, request):
        heute = timezone.localdate()
        von = _datum_param(request, "von", heute.replace(month=1, day=1))
        bis = _datum_param(request, "bis", heute)
        if bis < von:
            raise ValidationError({"bis": "Das Ende liegt vor dem Beginn."})
        erg = services.eliminierungsliste(von, bis)
        return Response({"von": von, "bis": bis,
                         "zeilen": [{"gesellschaft": z["gesellschaft"].pk, "kuerzel": z["gesellschaft"].kuerzel,
                                     **{k: str(v) for k, v in z.items() if k != "gesellschaft"}}
                                    for z in erg["zeilen"]],
                         "summe": {k: str(v) for k, v in erg["summe"].items()}})
