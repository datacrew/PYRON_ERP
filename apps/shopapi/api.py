"""REST-API der Marktplatz-Anbindung (Standardkonventionen aus apps.core.api_standard).

Geheimnisse (Token, Client-Secret, Webhook-Geheimnis) sind nur schreibbar; gelesen wird lediglich, ob sie gesetzt
sind (``*_gesetzt``). Die bestehende Shop-API (``shop/…``) bleibt davon unberührt.
"""
import copy

from django.db.models import ProtectedError
from drf_spectacular.utils import extend_schema, extend_schema_serializer
from rest_framework import mixins, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.core.api_standard import Filter
from apps.core.permissions import ModulRecht

from . import abgleich, bestellimport, sync
from .models import Klaerfall, KanalArtikel, KanalBestellung, SyncLauf, Verkaufskanal, Versandmeldung

M = "shopapi"


class KanalSerializer(serializers.ModelSerializer):
    zugangstoken = serializers.CharField(write_only=True, required=False, allow_blank=True,
                                         help_text="Nur schreibbar; leer/fehlend = unverändert.")
    client_secret = serializers.CharField(write_only=True, required=False, allow_blank=True)
    webhook_geheimnis = serializers.CharField(write_only=True, required=False, allow_blank=True)
    zugangstoken_gesetzt = serializers.SerializerMethodField()
    client_secret_gesetzt = serializers.SerializerMethodField()
    webhook_geheimnis_gesetzt = serializers.SerializerMethodField()

    GEHEIM = ("zugangstoken", "client_secret", "webhook_geheimnis")

    class Meta:
        model = Verkaufskanal
        fields = ["id", "name", "typ", "aktiv", "basis_url", "konto_kennung", "client_id", "marktplatz_id",
                  "standort_id", "api_version", "env_praefix", "zugangstoken", "client_secret", "webhook_geheimnis",
                  "zugangstoken_gesetzt", "client_secret_gesetzt", "webhook_geheimnis_gesetzt", "standard_kunde",
                  "zahlungsbedingung", "lagerort", "versandartikel", "preise_brutto", "auto_bestaetigen",
                  "bestand_sync_aktiv", "bestand_puffer", "versand_melden", "versand_ohne_tracking",
                  "versanddienstleister", "intervall_bestellungen", "intervall_bestand", "bestellungen_seit",
                  "letzter_bestellabruf", "letzter_bestandsabgleich", "letzter_test_am", "letzter_test_ok",
                  "letzter_test_meldung", "erstellt_am", "geaendert_am"]

    def get_zugangstoken_gesetzt(self, k) -> bool:
        return bool(k.token())

    def get_client_secret_gesetzt(self, k) -> bool:
        return bool(k.secret())

    def get_webhook_geheimnis_gesetzt(self, k) -> bool:
        return bool(k.webhook_secret())

    def validate(self, daten):
        # Modellprüfung (Pflichtfelder je Kanaltyp) mit deutschen Meldungen
        from django.core.exceptions import ValidationError as DjangoFehler

        instanz = copy.copy(self.instance) if self.instance else Verkaufskanal()
        for k, v in daten.items():
            if k not in self.GEHEIM:
                setattr(instanz, k, v)
        try:
            instanz.clean()
        except DjangoFehler as exc:
            raise serializers.ValidationError(exc.message_dict)
        if "env_praefix" in daten:
            daten["env_praefix"] = instanz.env_praefix
        return daten

    def _geheimnisse(self, daten):
        werte = {k: daten.pop(k) for k in self.GEHEIM if k in daten}
        return {k: v for k, v in werte.items() if v}

    def create(self, daten):
        geheim = self._geheimnisse(daten)
        return Verkaufskanal.objects.create(**daten, **geheim)

    def update(self, kanal, daten):
        geheim = self._geheimnisse(daten)
        for k, v in {**daten, **geheim}.items():
            setattr(kanal, k, v)
        kanal.save()
        return kanal


class KanalArtikelSerializer(serializers.ModelSerializer):
    artikelnummer = serializers.CharField(source="artikel.artikelnummer", read_only=True)

    class Meta:
        model = KanalArtikel
        fields = ["id", "kanal", "sku", "listing_id", "artikel", "artikelnummer", "aktiv", "bestand_melden",
                  "letzter_bestand", "bestand_gemeldet_am", "bestand_fehler"]
        validators = []  # Eindeutigkeit (Kanal, SKU) mit deutscher Meldung in validate()

    def validate(self, daten):
        kanal = daten.get("kanal", getattr(self.instance, "kanal", None))
        sku = daten.get("sku", getattr(self.instance, "sku", None))
        if self.instance and "kanal" in daten and daten["kanal"] != self.instance.kanal:
            raise serializers.ValidationError({"kanal": "Der Kanal einer Zuordnung kann nicht geändert werden."})
        qs = KanalArtikel.objects.filter(kanal=kanal, sku=sku)
        if self.instance:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise serializers.ValidationError({"sku": "Diese SKU ist im Kanal bereits zugeordnet."})
        return daten


@extend_schema_serializer(component_name="MarktplatzBestellung")
class KanalBestellungSerializer(serializers.ModelSerializer):
    auftrag_nummer = serializers.CharField(source="auftrag.nummer", read_only=True, default=None)

    class Meta:
        model = KanalBestellung
        fields = ["id", "kanal", "externe_id", "externe_nummer", "status", "auftrag", "auftrag_nummer",
                  "bestellt_am", "kunde_name", "waehrung", "summe_brutto", "versandkosten", "rabatt", "gebuehren",
                  "meldung", "importiert_am", "aktualisiert_am", "daten"]
        read_only_fields = fields


class SyncLaufSerializer(serializers.ModelSerializer):
    class Meta:
        model = SyncLauf
        fields = ["id", "kanal", "art", "status", "gestartet_am", "beendet_am", "anzahl_ok", "anzahl_fehler",
                  "anzahl_klaerfaelle", "meldungen", "fehler", "job", "ausgeloest_von"]
        read_only_fields = fields


class KlaerfallSerializer(serializers.ModelSerializer):
    class Meta:
        model = Klaerfall
        fields = ["id", "kanal", "art", "status", "referenz", "sku", "text", "kanal_bestellung", "erstellt_am",
                  "erledigt_am", "erledigt_von"]
        read_only_fields = fields


class VersandmeldungSerializer(serializers.ModelSerializer):
    kanal = serializers.IntegerField(source="kanal_bestellung.kanal_id", read_only=True)

    class Meta:
        model = Versandmeldung
        fields = ["id", "kanal", "kanal_bestellung", "lieferung", "versanddienstleister", "trackingnummer",
                  "status", "versuche", "fehler", "gemeldet_am", "erstellt_am"]
        read_only_fields = fields


class TrackingSerializer(serializers.Serializer):
    trackingnummer = serializers.CharField(max_length=100, required=False, allow_blank=True)
    versanddienstleister = serializers.CharField(max_length=50, required=False, allow_blank=True)


class SyncAnstossSerializer(serializers.Serializer):
    art = serializers.ChoiceField(choices=["bestellungen", "bestand", "versand"])
    voll = serializers.BooleanField(required=False, default=False,
                                    help_text="Nur Bestand: alle Zuordnungen melden (nicht nur Änderungen).")


class _Basis:
    permission_classes = [ModulRecht]
    modul_code = M


class KanalViewSet(_Basis, viewsets.ModelViewSet):
    """Verkaufskanäle (Shopify, Amazon, eBay, generisch REST)."""
    recht_aktionen = {"testen": "aendern", "synchronisieren": "aendern"}
    serializer_class = KanalSerializer
    queryset = Verkaufskanal.objects.order_by("name")
    filter_felder = {"typ": Filter("typ", "auswahl"), "aktiv": Filter("aktiv", "bool")}
    suche_felder = ("name",)
    sortier_felder = ("name", "typ", "letzter_bestellabruf")

    def destroy(self, request, *args, **kwargs):
        try:
            return super().destroy(request, *args, **kwargs)
        except ProtectedError:
            return Response({"fehler": "Der Kanal hat bereits übernommene Bestellungen und kann nur deaktiviert "
                                       "werden."}, status=status.HTTP_409_CONFLICT)

    @extend_schema(request=None, responses={200: dict})
    @action(detail=True, methods=["post"])
    def testen(self, request, pk=None):
        ok, text = sync.verbindung_testen(self.get_object(), request.user)
        return Response({"ok": ok, "meldung": text})

    @extend_schema(request=SyncAnstossSerializer, responses={202: dict})
    @action(detail=True, methods=["post"])
    def synchronisieren(self, request, pk=None):
        kanal = self.get_object()
        s = SyncAnstossSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        if not kanal.aktiv:
            return Response({"fehler": "Der Kanal ist inaktiv."}, status=status.HTTP_409_CONFLICT)
        art = {"bestellungen": SyncLauf.Art.BESTELLUNGEN, "bestand": SyncLauf.Art.BESTAND,
               "versand": SyncLauf.Art.VERSAND}[s.validated_data["art"]]
        job, neu = sync.einreihen(kanal, art, request.user, voll=s.validated_data["voll"], prioritaet=40)
        return Response({"job": job.pk, "neu": neu, "status": job.status}, status=status.HTTP_202_ACCEPTED)


class KanalArtikelViewSet(_Basis, viewsets.ModelViewSet):
    """Artikel-Zuordnungen (SKU/Listing ↔ Artikel) je Kanal."""
    serializer_class = KanalArtikelSerializer
    queryset = KanalArtikel.objects.select_related("artikel").order_by("kanal_id", "sku")
    filter_felder = {"kanal": Filter("kanal", "ganzzahl"), "artikel": Filter("artikel", "ganzzahl"),
                     "sku": Filter("sku"), "aktiv": Filter("aktiv", "bool")}
    suche_felder = ("sku", "listing_id", "artikel__artikelnummer", "artikel__bezeichnung")
    sortier_felder = ("sku", "bestand_gemeldet_am")


class KanalBestellungViewSet(_Basis, viewsets.ReadOnlyModelViewSet):
    """Abgerufene Marktplatz-Bestellungen; ``wiederholen`` verarbeitet eine Bestellung in Klärung erneut."""
    recht_aktionen = {"wiederholen": "aendern"}
    serializer_class = KanalBestellungSerializer
    queryset = KanalBestellung.objects.select_related("auftrag").order_by("-importiert_am", "-pk")
    filter_felder = {"kanal": Filter("kanal", "ganzzahl"), "status": Filter("status", "auswahl"),
                     "externe_id": Filter("externe_id"), "auftrag": Filter("auftrag", "ganzzahl"),
                     "importiert_von": Filter("importiert_am", "datum", "date__gte"),
                     "importiert_bis": Filter("importiert_am", "datum", "date__lte")}
    suche_felder = ("externe_nummer", "externe_id", "kunde_name", "auftrag__nummer")
    sortier_felder = ("importiert_am", "bestellt_am", "summe_brutto")

    @extend_schema(request=None, responses={200: KanalBestellungSerializer})
    @action(detail=True, methods=["post"])
    def wiederholen(self, request, pk=None):
        kb = self.get_object()
        if kb.status != KanalBestellung.Status.KLAERUNG or kb.auftrag_id:
            return Response({"fehler": "Die Bestellung wartet nicht auf Klärung."}, status=status.HTTP_409_CONFLICT)
        bestellimport.klaerungen_wiederholen(kb.kanal, nur=[kb.pk])
        kb.refresh_from_db()
        return Response(self.get_serializer(kb).data)


class SyncLaufViewSet(_Basis, viewsets.ReadOnlyModelViewSet):
    """Protokoll der Synchronisationsläufe."""
    serializer_class = SyncLaufSerializer
    queryset = SyncLauf.objects.order_by("-gestartet_am", "-pk")
    filter_felder = {"kanal": Filter("kanal", "ganzzahl"), "art": Filter("art", "auswahl"),
                     "status": Filter("status", "auswahl"),
                     "von": Filter("gestartet_am", "datum", "date__gte"),
                     "bis": Filter("gestartet_am", "datum", "date__lte")}
    sortier_felder = ("gestartet_am",)


class KlaerfallViewSet(_Basis, viewsets.ReadOnlyModelViewSet):
    """Klärfälle (unbekannte SKU, abgelehnte Meldungen, Stornos …); ``erledigen`` schließt einen Klärfall."""
    recht_aktionen = {"erledigen": "aendern"}
    serializer_class = KlaerfallSerializer
    queryset = Klaerfall.objects.order_by("-erstellt_am", "-pk")
    filter_felder = {"kanal": Filter("kanal", "ganzzahl"), "art": Filter("art", "auswahl"),
                     "status": Filter("status", "auswahl"), "sku": Filter("sku")}
    suche_felder = ("referenz", "sku", "text")
    sortier_felder = ("erstellt_am",)

    @extend_schema(request=None, responses={200: KlaerfallSerializer})
    @action(detail=True, methods=["post"])
    def erledigen(self, request, pk=None):
        kf = self.get_object()
        bestellimport.klaerfaelle_erledigen(Klaerfall.objects.filter(pk=kf.pk), request.user)
        kf.refresh_from_db()
        return Response(self.get_serializer(kf).data)


class VersandmeldungViewSet(_Basis, mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    """Versandmeldungen an die Kanäle; ``tracking`` erfasst die Trackingnummer und reiht die Meldung ein."""
    recht_aktionen = {"tracking": "aendern"}
    serializer_class = VersandmeldungSerializer
    queryset = Versandmeldung.objects.select_related("kanal_bestellung").order_by("-erstellt_am", "-pk")
    filter_felder = {"kanal": Filter("kanal_bestellung__kanal", "ganzzahl"), "status": Filter("status", "auswahl"),
                     "lieferung": Filter("lieferung", "ganzzahl")}
    suche_felder = ("trackingnummer", "kanal_bestellung__externe_nummer")
    sortier_felder = ("erstellt_am", "gemeldet_am")

    @extend_schema(request=TrackingSerializer, responses={200: VersandmeldungSerializer})
    @action(detail=True, methods=["post"])
    def tracking(self, request, pk=None):
        vm = self.get_object()
        s = TrackingSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        try:
            abgleich.tracking_erfassen(vm, s.validated_data.get("trackingnummer", ""),
                                       s.validated_data.get("versanddienstleister", ""), request.user)
        except ValueError as exc:
            return Response({"fehler": str(exc)}, status=status.HTTP_409_CONFLICT)
        return Response(self.get_serializer(vm).data)
