"""REST-API Einkauf: Bestellungen/Anfragen mit Positionen und Workflow-Aktionen, Lieferantenkatalog."""
from datetime import date
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.http import HttpResponse
from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_serializer
from rest_framework import serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.core.api_standard import Filter
from apps.core.permissions import ModulRecht

from . import katalog, services
from .models import (Bestellung, BestellPosition, EinkaufFehler, Lieferantenartikel,
                     Lieferantenpreisstaffel)
from .pdf import bestellung_pdf


@extend_schema_serializer(component_name="EinkaufBestellPosition")
class PositionSerializer(serializers.ModelSerializer):
    offen_menge = serializers.DecimalField(max_digits=14, decimal_places=3, read_only=True)
    betrag_netto = serializers.DecimalField(max_digits=14, decimal_places=2, read_only=True)

    class Meta:
        model = BestellPosition
        fields = ["id", "position", "artikel", "bezeichnung", "lieferanten_artikelnummer", "menge", "einheit",
                  "einzelpreis", "rabatt_prozent", "steuersatz", "liefertermin", "geliefert_menge", "offen_menge",
                  "erledigt", "betrag_netto"]
        read_only_fields = ["position", "geliefert_menge", "erledigt"]
        extra_kwargs = {"einzelpreis": {"required": False}, "steuersatz": {"required": False},
                        "bezeichnung": {"required": False}, "einheit": {"required": False}}


class BestellungSerializer(serializers.ModelSerializer):
    positionen = PositionSerializer(many=True)

    class Meta:
        model = Bestellung
        fields = ["id", "typ", "nummer", "status", "lieferant", "datum", "liefertermin", "lieferort",
                  "zahlungsbedingung", "lieferbedingung", "ihre_referenz", "kopftext", "fusstext", "summe_netto",
                  "summe_steuer", "summe_brutto", "freigegeben_am", "positionen"]
        read_only_fields = ["nummer", "status", "summe_netto", "summe_steuer", "summe_brutto", "freigegeben_am"]

    def validate_lieferant(self, wert):
        if not wert.ist_lieferant:
            raise serializers.ValidationError("Partner ist kein Lieferant.")
        return wert

    def _positionen(self, b, daten):
        b.positionen.all().delete()
        for i, p in enumerate(daten, start=1):
            pos = BestellPosition(bestellung=b, position=i * 10, **p)
            if "einzelpreis" not in p:
                pos.einzelpreis = None
            if "steuersatz" not in p:
                pos.steuersatz = None
            services.position_vorbelegen(pos).save()
        b.berechne_summen()
        b.save()

    @transaction.atomic
    def create(self, validated):
        positionen = validated.pop("positionen")
        if not validated.get("zahlungsbedingung"):
            validated["zahlungsbedingung"] = validated["lieferant"].zahlungsbedingung
        b = Bestellung.objects.create(erstellt_von=self.context["request"].user, **validated)
        self._positionen(b, positionen)
        return b

    @transaction.atomic
    def update(self, b, validated):
        if not b.ist_bearbeitbar:
            raise EinkaufFehler(f"{b} ist nicht mehr bearbeitbar.")
        positionen = validated.pop("positionen", None)
        for k, v in validated.items():
            setattr(b, k, v)
        b.save()
        if positionen is not None:
            self._positionen(b, positionen)
        return b


class BestellungViewSet(viewsets.ModelViewSet):
    permission_classes = [ModulRecht]
    modul_code = "einkauf"
    recht_aktionen = {"freigeben": "freigeben", "stornieren": "freigeben", "pdf": "lesen", "offen": "lesen"}
    serializer_class = BestellungSerializer

    queryset = Bestellung.objects.select_related("lieferant").prefetch_related("positionen")
    filter_felder = {"typ": Filter("typ", "auswahl"), "status": Filter("status", "auswahl"),
                     "lieferant": Filter("lieferant", "ganzzahl"), "nummer": Filter("nummer"),
                     "datum_von": Filter("datum", "datum", "gte"), "datum_bis": Filter("datum", "datum", "lte")}
    suche_felder = ("nummer", "ihre_referenz", "lieferant__name")
    sortier_felder = ("datum", "nummer", "liefertermin", "summe_brutto", "status")

    def handle_exception(self, exc):
        if isinstance(exc, EinkaufFehler):
            return Response({"fehler": str(exc)}, status=status.HTTP_409_CONFLICT)
        return super().handle_exception(exc)

    def perform_destroy(self, instance):
        if not instance.ist_bearbeitbar:
            raise EinkaufFehler("Nur Entwürfe können gelöscht werden.")
        instance.delete()

    @action(detail=True, methods=["post"])
    def freigeben(self, request, pk=None):
        return Response(self.get_serializer(services.freigeben(self.get_object(), request.user)).data)

    @action(detail=True, methods=["post"])
    def stornieren(self, request, pk=None):
        b = services.stornieren(self.get_object(), request.user, request.data.get("grund", ""))
        return Response(self.get_serializer(b).data)

    @action(detail=True, methods=["get"])
    def pdf(self, request, pk=None):
        return HttpResponse(bestellung_pdf(self.get_object()), content_type="application/pdf")

    @action(detail=False, methods=["get"])
    def offen(self, request):
        """Offene Bestellpositionen mit Liefertermin."""
        daten = [{"bestellung": p.bestellung.nummer, "bestellung_id": p.bestellung_id, "position": p.position,
                  "position_id": p.pk, "artikel": p.artikel.artikelnummer, "lieferant": p.bestellung.lieferant.name,
                  "offen_menge": p.offen_menge, "liefertermin": p.termin, "ueberfaellig": p.ueberfaellig}
                 for p in services.offene_positionen()]
        return Response(daten)


# ------------------------------------------------------------------ Lieferantenkatalog (Feature 6)

class StaffelSerializer(serializers.ModelSerializer):
    class Meta:
        model = Lieferantenpreisstaffel
        fields = ["ab_menge", "preis"]

    def validate_ab_menge(self, wert):
        if wert <= 0:
            raise serializers.ValidationError("„Ab Menge“ muss größer 0 sein.")
        return wert

    def validate_preis(self, wert):
        if wert < 0:
            raise serializers.ValidationError("Negative Preise sind nicht zulässig.")
        return wert


class LieferantenartikelSerializer(serializers.ModelSerializer):
    """Katalogeintrag mit Preisstaffeln; ``staffeln`` ersetzt beim Schreiben alle vorhandenen Staffeln."""
    staffeln = StaffelSerializer(many=True, required=False)
    artikelnummer = serializers.CharField(source="artikel.artikelnummer", read_only=True)
    lieferant_name = serializers.CharField(source="lieferant.name", read_only=True)
    gueltigkeit = serializers.CharField(source="gueltigkeit_text", read_only=True)

    class Meta:
        model = Lieferantenartikel
        fields = ["id", "lieferant", "lieferant_name", "artikel", "artikelnummer", "lieferanten_artikelnummer",
                  "lieferanten_bezeichnung", "einkaufspreis", "waehrung", "preiseinheit", "bestelleinheit",
                  "umrechnungsfaktor", "mindestmenge", "verpackungseinheit", "lieferzeit_tage", "gueltig_ab",
                  "gueltig_bis", "hauptlieferant", "aktiv", "bemerkung", "gueltigkeit", "geaendert_am", "staffeln"]
        read_only_fields = ["geaendert_am"]
        validators = []          # Eindeutigkeit/Überschneidung prüft ``validate`` mit deutscher Meldung

    def validate_lieferant(self, wert):
        if not wert.ist_lieferant:
            raise serializers.ValidationError("Partner ist kein Lieferant.")
        return wert

    def validate_waehrung(self, wert):
        w = (wert or "").strip().upper()
        if len(w) != 3 or not w.isalpha():
            raise serializers.ValidationError("Bitte einen dreistelligen Währungscode angeben, z. B. EUR.")
        return w

    def validate(self, daten):
        inst = self.instance
        wert = lambda k: daten[k] if k in daten else getattr(inst, k, None)  # noqa: E731
        fehler = {}
        for k in ("preiseinheit", "umrechnungsfaktor"):
            if k in daten and daten[k] <= 0:
                fehler[k] = ["Wert größer 0 angeben."]
        for k in ("einkaufspreis", "mindestmenge", "verpackungseinheit"):
            if k in daten and daten[k] < 0:
                fehler[k] = ["Negative Werte sind nicht zulässig."]
        ab, bis = wert("gueltig_ab"), wert("gueltig_bis")
        if ab and bis and bis < ab:
            fehler["gueltig_bis"] = ["„Gültig bis“ liegt vor „Gültig ab“."]
        ab_mengen = [s["ab_menge"] for s in daten.get("staffeln") or []]
        if len(ab_mengen) != len(set(ab_mengen)):
            fehler["staffeln"] = ["Jede Staffelmenge darf nur einmal vorkommen."]
        if fehler:
            raise serializers.ValidationError(fehler)
        probe = Lieferantenartikel(pk=getattr(inst, "pk", None), lieferant=wert("lieferant"),
                                   artikel=wert("artikel"), gueltig_ab=ab, gueltig_bis=bis)
        if katalog.ueberschneidung(probe):
            raise serializers.ValidationError({"gueltig_ab": [
                "Für diesen Lieferanten und Artikel gibt es bereits einen Eintrag mit überschneidendem "
                "Gültigkeitszeitraum."]})
        return daten

    @transaction.atomic
    def _speichern(self, eintrag, staffeln):
        katalog.hauptlieferant_setzen(eintrag)
        if staffeln is not None:
            katalog.staffeln_setzen(eintrag, [(s["ab_menge"], s["preis"]) for s in staffeln])
        return eintrag

    def create(self, validated):
        staffeln = validated.pop("staffeln", None)
        with transaction.atomic():
            return self._speichern(super().create(validated), staffeln)

    def update(self, eintrag, validated):
        staffeln = validated.pop("staffeln", None)
        with transaction.atomic():
            return self._speichern(super().update(eintrag, validated), staffeln)


class LieferantenartikelViewSet(viewsets.ModelViewSet):
    """Lieferanten-Artikelstamm (Katalog) mit Preisstaffeln; ``preis`` ermittelt den Staffelpreis zur Menge."""
    permission_classes = [ModulRecht]
    modul_code = "einkauf"
    recht_aktionen = {"preis": "lesen"}
    serializer_class = LieferantenartikelSerializer
    queryset = (Lieferantenartikel.objects.select_related("lieferant", "artikel", "artikel__einheit",
                                                          "artikel__steuersatz")
                .prefetch_related("staffeln").order_by("artikel__artikelnummer", "lieferant__name"))
    filter_felder = {
        "lieferant": Filter("lieferant", "ganzzahl"), "artikel": Filter("artikel", "ganzzahl"),
        "artikelnummer": Filter("artikel__artikelnummer"),
        "lieferanten_artikelnummer": Filter("lieferanten_artikelnummer"),
        "hauptlieferant": Filter("hauptlieferant", "bool"), "aktiv": Filter("aktiv", "bool"),
        "waehrung": Filter("waehrung"),
        "gueltig_am": Filter(typ="datum", methode="filter_gueltig_am",
                             beschreibung="Nur am Stichtag gültige, aktive Einträge (JJJJ-MM-TT)."),
    }
    suche_felder = ("artikel__artikelnummer", "artikel__bezeichnung", "lieferanten_artikelnummer",
                    "lieferanten_bezeichnung", "lieferant__name")
    sortier_felder = {"artikelnummer": "artikel__artikelnummer", "lieferant": "lieferant__name",
                      "einkaufspreis": "einkaufspreis", "gueltig_ab": "gueltig_ab", "lieferzeit_tage": "lieferzeit_tage",
                      "geaendert_am": "geaendert_am"}

    def filter_gueltig_am(self, qs, datum):
        return qs.filter(katalog.gueltig_filter(datum))

    @extend_schema(parameters=[
        OpenApiParameter("menge", str, description="Menge in Lagereinheit (Standard: Vorschlagsmenge)."),
        OpenApiParameter("datum", str, description="Stichtag JJJJ-MM-TT für den Liefertermin-Vorschlag.")])
    @action(detail=True, methods=["get"])
    def preis(self, request, pk=None):
        """Staffelpreis je Lagereinheit zur Menge mit Liefertermin-Vorschlag und Hinweisen (Mindestmenge, VE)."""
        eintrag = self.get_object()
        fehler = {}
        menge = None
        if request.query_params.get("menge"):
            try:
                menge = Decimal(request.query_params["menge"].replace(",", "."))
                if not menge.is_finite() or menge <= 0:
                    raise InvalidOperation
            except InvalidOperation:
                fehler["menge"] = [f"Ungültige Menge „{request.query_params['menge']}“ – erwartet eine Zahl > 0."]
        datum = None
        if request.query_params.get("datum"):
            try:
                datum = date.fromisoformat(request.query_params["datum"])
            except ValueError:
                fehler["datum"] = [f"Ungültiges Datum „{request.query_params['datum']}“ – erwartet JJJJ-MM-TT."]
        if fehler:
            return Response(fehler, status=status.HTTP_400_BAD_REQUEST)
        v = katalog.vorschlag(eintrag, menge, datum)
        return Response({**{k: v[k] for k in ("eintrag", "artikel", "artikelnummer", "lieferanten_artikelnummer",
                                              "bezeichnung", "einheit", "menge", "vorschlagsmenge", "einzelpreis",
                                              "waehrung", "steuersatz", "mindestmenge", "verpackungseinheit",
                                              "lieferzeit_tage", "liefertermin", "hinweise")},
                         "gueltig": eintrag.gueltig_am(datum),
                         "katalogpreis_uebernommen": eintrag.waehrung == katalog.BESTELLWAEHRUNG})
