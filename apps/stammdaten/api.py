from rest_framework import serializers, viewsets

from apps.core.api_standard import Filter
from apps.core.permissions import ModulRecht

from .models import Adresse, Artikel, Geschaeftspartner, Konto, Steuersatz, Stueckliste, StuecklistenPosition


class ArtikelSerializer(serializers.ModelSerializer):
    einheit_code = serializers.CharField(source="einheit.code", read_only=True)

    class Meta:
        model = Artikel
        fields = ["id", "artikelnummer", "bezeichnung", "beschreibung", "art", "einheit", "einheit_code",
                  "chargenpflicht", "seriennummernpflicht", "mhd_pflicht", "mindestrestlaufzeit_tage", "steuersatz", "einkaufspreis", "verkaufspreis", "gewicht_kg", "nettogewicht_kg", "ean",
                  "zolltarifnummer", "ursprungsland", "praeferenzberechtigt", "aktiv"]


class AdresseSerializer(serializers.ModelSerializer):
    class Meta:
        model = Adresse
        fields = ["id", "typ", "zusatz", "strasse", "plz", "ort", "land"]


class GeschaeftspartnerSerializer(serializers.ModelSerializer):
    adressen = AdresseSerializer(many=True, read_only=True)

    class Meta:
        model = Geschaeftspartner
        fields = ["id", "nummer", "name", "name2", "ist_kunde", "ist_lieferant", "ust_id", "steuernummer",
                  "email", "telefon", "zahlungsbedingung", "gln", "aktiv", "adressen"]
        extra_kwargs = {"nummer": {"required": False}}

    def validate(self, daten):
        kunde = daten.get("ist_kunde", getattr(self.instance, "ist_kunde", False))
        lieferant = daten.get("ist_lieferant", getattr(self.instance, "ist_lieferant", False))
        if not (kunde or lieferant):
            raise serializers.ValidationError("Ein Geschäftspartner muss Kunde und/oder Lieferant sein.")
        return daten


class StuecklistenPositionSerializer(serializers.ModelSerializer):
    komponente_nummer = serializers.CharField(source="komponente.artikelnummer", read_only=True)

    class Meta:
        model = StuecklistenPosition
        fields = ["position", "komponente", "komponente_nummer", "menge", "bemerkung"]


class StuecklisteSerializer(serializers.ModelSerializer):
    positionen = StuecklistenPositionSerializer(many=True, read_only=True)

    class Meta:
        model = Stueckliste
        fields = ["id", "artikel", "version", "bezeichnung", "basismenge", "aktiv", "status", "gueltig_ab",
                  "gueltig_ab_charge", "freigegeben_am", "positionen"]
        # Revisionsfelder (P5 E7) setzt ausschließlich das Änderungswesen
        read_only_fields = ["status", "gueltig_ab", "gueltig_ab_charge", "freigegeben_am"]

    def validate(self, daten):
        """Revisionsschutz (P5 E7): freigegebene Revisionen unveränderbar, neue Revisionen für Erzeugnisse unter
        Änderungswesen nur über einen Änderungsantrag."""
        from django.core.exceptions import ValidationError as DjangoValidationError

        obj = self.instance or Stueckliste(artikel=daten.get("artikel"))
        try:
            obj._revisionsschutz_pruefen()
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.messages) from None
        return daten


class _Basis(viewsets.ModelViewSet):
    permission_classes = [ModulRecht]
    modul_code = "stammdaten"


class ArtikelViewSet(_Basis):
    queryset = Artikel.objects.select_related("einheit")
    serializer_class = ArtikelSerializer
    filter_felder = {"art": Filter("art", "auswahl"), "aktiv": Filter("aktiv", "bool"),
                     "chargenpflicht": Filter("chargenpflicht", "bool"),
                     "seriennummernpflicht": Filter("seriennummernpflicht", "bool"), "ean": Filter("ean"),
                     "artikelnummer": Filter("artikelnummer", lookup="startswith")}
    suche_felder = ("artikelnummer", "bezeichnung", "ean")
    sortier_felder = ("artikelnummer", "bezeichnung", "art", "verkaufspreis", "einkaufspreis")


class GeschaeftspartnerViewSet(_Basis):
    queryset = Geschaeftspartner.objects.prefetch_related("adressen")
    serializer_class = GeschaeftspartnerSerializer
    filter_felder = {"ist_kunde": Filter("ist_kunde", "bool"), "ist_lieferant": Filter("ist_lieferant", "bool"),
                     "aktiv": Filter("aktiv", "bool"), "nummer": Filter("nummer", lookup="startswith"),
                     "ust_id": Filter("ust_id"), "gln": Filter("gln")}
    suche_felder = ("nummer", "name", "name2", "email")
    sortier_felder = ("nummer", "name")


class StuecklisteViewSet(_Basis):
    queryset = Stueckliste.objects.prefetch_related("positionen__komponente")
    serializer_class = StuecklisteSerializer
    filter_felder = {"artikel": Filter("artikel", "ganzzahl"), "aktiv": Filter("aktiv", "bool"),
                     "status": Filter("status", "auswahl")}
    sortier_felder = {"artikel": "artikel__artikelnummer", "version": "version"}

    def perform_destroy(self, instance):
        if instance.geschuetzt:
            raise serializers.ValidationError("Freigegebene bzw. verworfene Revisionen sind nicht löschbar (GoBD).")
        if instance.status != "FREI":
            raise serializers.ValidationError("Entwürfe eines Änderungsantrags werden über den Antrag verworfen.")
        instance.delete()


class KontoViewSet(viewsets.ReadOnlyModelViewSet):
    permission_classes = [ModulRecht]
    modul_code = "stammdaten"
    queryset = Konto.objects.all()
    filter_felder = {"nummer": Filter("nummer", lookup="startswith"),
                     "kontenrahmen": Filter("kontenrahmen", "auswahl"), "kontoart": Filter("kontoart", "auswahl"),
                     "aktiv": Filter("aktiv", "bool")}
    suche_felder = ("nummer", "bezeichnung")
    sortier_felder = ("nummer",)
    serializer_class = type("KontoSerializer", (serializers.ModelSerializer,),
                            {"Meta": type("Meta", (), {"model": Konto, "fields": "__all__"})})


class SteuersatzViewSet(viewsets.ReadOnlyModelViewSet):
    permission_classes = [ModulRecht]
    modul_code = "stammdaten"
    queryset = Steuersatz.objects.all()
    filter_felder = {"aktiv": Filter("aktiv", "bool")}
    sortier_felder = ("satz", "code")
    serializer_class = type("SteuersatzSerializer", (serializers.ModelSerializer,),
                            {"Meta": type("Meta", (), {"model": Steuersatz, "fields": "__all__"})})
