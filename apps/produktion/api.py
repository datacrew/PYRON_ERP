"""REST-API Produktion: Fertigungsaufträge, Stempelungen (inkl. POST für externe Terminals), Rückmeldungen
sowie Kapazitätsplanung (Schichtmodelle, Betriebskalender, Ausfallzeiten, Auslastung, Terminierung, Umplanung)."""
from datetime import timedelta

from django.db.models import ProtectedError
from django.http import HttpResponse
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from drf_spectacular.utils import OpenApiParameter, extend_schema, inline_serializer
from rest_framework import mixins, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.api_standard import Filter
from apps.core.permissions import ModulRecht, hat_recht
from apps.stammdaten.models import Arbeitsplatz, Artikel, Schichtmodell

from . import planung, services
from .models import (Ausfallzeit, Betriebskalender, FAArbeitsgang, FAMaterial, Fertigungsauftrag, ProduktionFehler,
                     Rueckmeldung, Stempelung, Umplanung)
from .pdf import laufkarte_pdf


class _ProduktionFehlerMixin:
    def handle_exception(self, exc):
        if isinstance(exc, ProduktionFehler):
            return Response({"fehler": str(exc)}, status=status.HTTP_409_CONFLICT)
        return super().handle_exception(exc)


class MaterialSerializer(serializers.ModelSerializer):
    artikelnummer = serializers.CharField(source="artikel.artikelnummer", read_only=True)

    class Meta:
        model = FAMaterial
        fields = ["id", "position", "artikel", "artikelnummer", "soll_menge", "entnommen_menge", "unterauftrag"]


class ArbeitsgangSerializer(serializers.ModelSerializer):
    code = serializers.CharField(read_only=True)

    class Meta:
        model = FAArbeitsgang
        fields = ["id", "code", "position", "bezeichnung", "arbeitsplatz", "ruestzeit_min", "stueckzeit_min",
                  "lohngruppe", "lohnart", "status", "gut_menge", "ausschuss_menge", "nacharbeit_menge",
                  "plan_start", "plan_ende", "plan_minuten", "plan_fixiert"]
        read_only_fields = ["plan_start", "plan_ende", "plan_minuten", "plan_fixiert"]


class FertigungsauftragSerializer(serializers.ModelSerializer):
    materialien = MaterialSerializer(many=True, read_only=True)
    arbeitsgaenge = ArbeitsgangSerializer(many=True, read_only=True)
    artikel = serializers.PrimaryKeyRelatedField(queryset=Artikel.objects.filter(art__in=services.FERTIGBARE_ARTEN))

    class Meta:
        model = Fertigungsauftrag
        fields = ["id", "nummer", "artikel", "stueckliste", "arbeitsplan", "menge", "starttermin", "termin", "status",
                  "charge", "uebergeordnet", "ziel_lagerort", "bemerkung", "gut_menge", "ausschuss_menge", "freigegeben_am",
                  "abgeschlossen_am", "plan_start", "plan_ende", "terminiert_am", "terminierung",
                  "termin_gefaehrdet", "materialien", "arbeitsgaenge"]
        read_only_fields = ["nummer", "stueckliste", "arbeitsplan", "status", "uebergeordnet", "gut_menge",
                            "ausschuss_menge", "freigegeben_am", "abgeschlossen_am", "plan_start", "plan_ende",
                            "terminiert_am", "terminierung"]

    termin_gefaehrdet = serializers.BooleanField(read_only=True,
                                                 help_text="Geplantes Ende liegt nach dem Endtermin")

    def create(self, d):
        return services.fa_anlegen(d["artikel"], d["menge"], termin=d.get("termin"),
                                   starttermin=d.get("starttermin"), ziel_lagerort=d.get("ziel_lagerort"),
                                   bemerkung=d.get("bemerkung", ""), charge=d.get("charge", ""),
                                   benutzer=self.context["request"].user)

    def update(self, fa, d):
        if fa.status != Fertigungsauftrag.Status.ENTWURF:
            raise ProduktionFehler("Nur Entwürfe können geändert werden.")
        if "artikel" in d and d["artikel"] != fa.artikel:
            raise ProduktionFehler("Der Artikel eines Auftrags kann nicht geändert werden.")
        for feld in ("menge", "starttermin", "termin", "ziel_lagerort", "bemerkung", "charge"):
            if feld in d:
                setattr(fa, feld, d[feld])
        fa.save()
        return fa


_RICHTUNG = serializers.ChoiceField(choices=list(planung.RICHTUNGEN.items()), default=planung.VORWAERTS)


class TerminierenSerializer(serializers.Serializer):
    richtung = _RICHTUNG
    begrenzt = serializers.BooleanField(default=True, help_text="gegen begrenzte Kapazität planen (Standard)")
    start = serializers.DateTimeField(required=False, help_text="frühester Start (nur vorwärts), sonst jetzt bzw. "
                                                                "Starttermin des Auftrags")


class TerminierungErgebnisSerializer(serializers.Serializer):
    auftrag = serializers.CharField()
    richtung = serializers.CharField()
    begrenzt = serializers.BooleanField()
    plan_start = serializers.DateTimeField(allow_null=True)
    plan_ende = serializers.DateTimeField(allow_null=True)
    gefaehrdet = serializers.BooleanField()
    ausweich = serializers.BooleanField(help_text="rückwärts nicht haltbar – stattdessen vorwärts geplant")
    hinweis = serializers.CharField(allow_blank=True)


class NeuplanungSerializer(serializers.Serializer):
    richtung = _RICHTUNG
    begrenzt = serializers.BooleanField(default=True)
    hintergrund = serializers.BooleanField(default=False, help_text="immer als Hintergrundauftrag ausführen")


class NeuplanungErgebnisSerializer(serializers.Serializer):
    auftraege = serializers.IntegerField()
    geplant = serializers.IntegerField()
    ausweich = serializers.IntegerField()
    gefaehrdet = serializers.IntegerField()
    fehler = serializers.ListField(child=serializers.CharField())


class _PlanIstZeileSerializer(serializers.Serializer):
    arbeitsgang = serializers.IntegerField(source="arbeitsgang.pk")
    code = serializers.CharField(source="arbeitsgang.code")
    bezeichnung = serializers.CharField(source="arbeitsgang.bezeichnung")
    arbeitsplatz = serializers.CharField(source="arbeitsgang.arbeitsplatz.code", default=None)
    status = serializers.CharField(source="arbeitsgang.status")
    soll = serializers.DecimalField(max_digits=12, decimal_places=1, help_text="Vorgabezeit (min)")
    ist = serializers.DecimalField(max_digits=12, decimal_places=1, help_text="gestempelte Zeit (min)")
    abweichung = serializers.DecimalField(max_digits=12, decimal_places=1)
    prozent = serializers.DecimalField(max_digits=8, decimal_places=1, allow_null=True)
    plan_start = serializers.DateTimeField(allow_null=True)
    plan_ende = serializers.DateTimeField(allow_null=True)
    ist_beginn = serializers.DateTimeField(allow_null=True)
    ist_ende = serializers.DateTimeField(allow_null=True)
    laeuft = serializers.BooleanField()
    verzug_tage = serializers.IntegerField(allow_null=True)


class PlanIstSerializer(serializers.Serializer):
    zeilen = _PlanIstZeileSerializer(many=True)
    soll = serializers.DecimalField(max_digits=12, decimal_places=1)
    ist = serializers.DecimalField(max_digits=12, decimal_places=1)
    abweichung = serializers.DecimalField(max_digits=12, decimal_places=1)
    prozent = serializers.DecimalField(max_digits=8, decimal_places=1, allow_null=True)


class FertigungsauftragViewSet(_ProduktionFehlerMixin, viewsets.ModelViewSet):
    permission_classes = [ModulRecht]
    modul_code = "produktion"
    recht_aktionen = {"freigeben": "freigeben", "stornieren": "freigeben", "fehlteile": "lesen",
                      "laufkarte": "lesen", "nachkalkulation": "lesen", "terminieren": "aendern",
                      "plan_ist": "lesen", "neuplanung": "aendern"}
    serializer_class = FertigungsauftragSerializer

    queryset = Fertigungsauftrag.objects.select_related("artikel").prefetch_related("materialien", "arbeitsgaenge")
    filter_felder = {"status": Filter("status", "auswahl"), "artikel": Filter("artikel", "ganzzahl"),
                     "termin_von": Filter("termin", "datum", "gte"), "termin_bis": Filter("termin", "datum", "lte")}
    suche_felder = ("nummer", "artikel__artikelnummer", "artikel__bezeichnung")
    sortier_felder = ("erstellt_am", "nummer", "starttermin", "termin", "status")

    def perform_destroy(self, fa):
        if fa.status != Fertigungsauftrag.Status.ENTWURF:
            raise ProduktionFehler("Nur Entwürfe können gelöscht werden.")
        fa.delete()

    @action(detail=True, methods=["post"])
    def freigeben(self, request, pk=None):
        fa, unter = services.freigeben(self.get_object(), request.user,
                                       unterauftraege=bool(request.data.get("unterauftraege")))
        daten = self.get_serializer(fa).data
        daten["unterauftraege_angelegt"] = [u.nummer for u in unter]
        return Response(daten)

    @action(detail=True, methods=["post"])
    def stornieren(self, request, pk=None):
        return Response(self.get_serializer(services.stornieren(self.get_object(), request.user,
                                                                request.data.get("grund", ""))).data)

    @action(detail=True, methods=["get"])
    def fehlteile(self, request, pk=None):
        return Response([{"artikel": z["artikel"].artikelnummer, "bedarf": z["bedarf"], "offen": z["offen"],
                          "frei": z["frei"], "fehlmenge": z["fehlmenge"], "eigenfertigung": z["eigenfertigung"]}
                         for z in services.fehlteile(self.get_object())])

    @action(detail=True, methods=["get"])
    def laufkarte(self, request, pk=None):
        return HttpResponse(laufkarte_pdf(self.get_object()), content_type="application/pdf")

    @action(detail=True, methods=["get"])
    def nachkalkulation(self, request, pk=None):
        k = services.nachkalkulation(self.get_object())
        return Response({"kostenarten": k["zeilen"], "hk_soll": k["hk_soll"], "hk_ist": k["hk_ist"],
                         "aktiviert": k["aktiviert"]})

    @extend_schema(request=TerminierenSerializer, responses=TerminierungErgebnisSerializer)
    @action(detail=True, methods=["post"])
    def terminieren(self, request, pk=None):
        """Offene, nicht fixierte Arbeitsgänge vorwärts/rückwärts gegen begrenzte bzw. unbegrenzte Kapazität planen."""
        s = TerminierenSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        r = planung.terminieren(self.get_object(), d["richtung"], d["begrenzt"], start=d.get("start"),
                                benutzer=request.user)
        return Response(TerminierungErgebnisSerializer({**r, "auftrag": r["auftrag"].nummer}).data)

    @extend_schema(responses=PlanIstSerializer)
    @action(detail=True, methods=["get"], url_path="plan-ist")
    def plan_ist(self, request, pk=None):
        """Plan/Ist je Arbeitsgang: Vorgabezeit und Planspanne gegen gestempelte Zeit (Minuten)."""
        return Response(PlanIstSerializer(planung.plan_ist(self.get_object())).data)

    @extend_schema(request=NeuplanungSerializer, responses={200: NeuplanungErgebnisSerializer,
                                                            202: inline_serializer("NeuplanungJob", {
                                                                "job": serializers.IntegerField(),
                                                                "neu": serializers.BooleanField(),
                                                                "auftraege": serializers.IntegerField()})})
    @action(detail=False, methods=["post"])
    def neuplanung(self, request):
        """Alle offenen Aufträge neu terminieren; ab ``ERP_KAPAZITAET_JOB_AB`` Aufträgen bzw. mit ``hintergrund``
        als Hintergrundauftrag (Antwort 202 mit Job-ID)."""
        from apps.jobs.queue import einreihen

        s = NeuplanungSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        n = Fertigungsauftrag.objects.filter(status__in=Fertigungsauftrag.OFFENE_STATI).count()
        if d["hintergrund"] or n >= planung.job_ab():
            job, neu = einreihen("produktion.neuplanung", {"richtung": d["richtung"], "begrenzt": d["begrenzt"]},
                                 titel=f"Kapazitäts-Neuplanung ({n} Aufträge)", benutzer=request.user,
                                 eindeutig="produktion.neuplanung")
            return Response({"job": job.pk, "neu": neu, "auftraege": n}, status=status.HTTP_202_ACCEPTED)
        return Response(NeuplanungErgebnisSerializer(
            planung.neuplanung(richtung=d["richtung"], begrenzt=d["begrenzt"], benutzer=request.user)).data)


class StempelungSerializer(serializers.ModelSerializer):
    personalnummer = serializers.CharField(source="mitarbeiter.personalnummer", read_only=True)
    code = serializers.CharField(source="arbeitsgang.code", read_only=True)
    dauer_min = serializers.DecimalField(max_digits=10, decimal_places=2, read_only=True)

    class Meta:
        model = Stempelung
        fields = ["id", "mitarbeiter", "personalnummer", "arbeitsgang", "code", "taetigkeit", "beginn", "ende",
                  "ende_art", "quelle", "korrigiert", "korrektur_grund", "dauer_min"]
        read_only_fields = fields


class TerminalBuchungSerializer(serializers.Serializer):
    personalnummer = serializers.CharField(help_text="Personal- oder Ausweisnummer")
    code = serializers.CharField(required=False, allow_blank=True, default="",
                                 help_text="Arbeitsgang-Code FA-JJJJ-NNNNN-AG (oder KOMMEN/GEHEN)")
    aktion = serializers.ChoiceField(choices=sorted(services.AKTIONEN), default="auto")
    gut = serializers.DecimalField(max_digits=12, decimal_places=3, default=0)
    ausschuss = serializers.DecimalField(max_digits=12, decimal_places=3, default=0)
    grund = serializers.CharField(required=False, allow_blank=True, default="")
    nacharbeit = serializers.DecimalField(max_digits=12, decimal_places=3, default=0)
    zeitpunkt = serializers.DateTimeField(required=False, help_text="optional (Offline-Terminals), sonst jetzt")


class StempelungViewSet(_ProduktionFehlerMixin, mixins.ListModelMixin, mixins.RetrieveModelMixin,
                        viewsets.GenericViewSet):
    """GET: Stempelungen; POST: Buchung wie am Terminal; PATCH …/korrektur/: Korrektur (Recht bde/ändern)."""
    permission_classes = [ModulRecht]
    modul_code = "bde"
    recht_aktionen = {"create": "anlegen", "korrektur": "aendern", "laufend": "lesen"}
    serializer_class = StempelungSerializer

    queryset = Stempelung.objects.select_related("mitarbeiter", "arbeitsgang__auftrag").order_by("-beginn")
    filter_felder = {"mitarbeiter": Filter("mitarbeiter", "ganzzahl"),
                     "auftrag": Filter("arbeitsgang__auftrag", "ganzzahl"),
                     "taetigkeit": Filter("taetigkeit", "auswahl"), "korrigiert": Filter("korrigiert", "bool"),
                     "datum_von": Filter("beginn__date", "datum", "gte"),
                     "datum_bis": Filter("beginn__date", "datum", "lte")}
    sortier_felder = ("beginn", "ende")

    def get_serializer_class(self):
        return TerminalBuchungSerializer if self.action == "create" else StempelungSerializer

    def create(self, request):
        s = TerminalBuchungSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        ma, text = services.terminal_buchen(d["personalnummer"], d["code"], d["aktion"], gut=d["gut"],
                                            ausschuss=d["ausschuss"], grund=d["grund"], nacharbeit=d["nacharbeit"],
                                            quelle=Stempelung.Quelle.API, benutzer=request.user,
                                            zeit=d.get("zeitpunkt"))
        st = Stempelung.objects.filter(mitarbeiter=ma).order_by("-beginn").first()
        return Response({"meldung": text, "mitarbeiter": ma.personalnummer,
                         "stempelung": StempelungSerializer(st).data if st else None,
                         "angestempelt": services.offene_stempelung(ma) is not None,
                         "anwesend": services.offene_anwesenheit(ma) is not None,
                         "hinweise": services.arbzg_hinweise(ma)},
                        status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["patch"])
    def korrektur(self, request, pk=None):
        st = self.get_object()
        beginn = parse_datetime(request.data["beginn"]) if request.data.get("beginn") else st.beginn
        if "ende" in request.data:
            ende = parse_datetime(request.data["ende"]) if request.data["ende"] else None
        else:
            ende = st.ende
        if beginn is None or ("ende" in request.data and request.data["ende"] and ende is None):
            raise ProduktionFehler("Ungültiges Datumsformat (ISO 8601 erwartet).")
        st = services.stempelung_korrigieren(st, beginn=beginn, ende=ende, grund=request.data.get("grund", ""),
                                             benutzer=request.user, taetigkeit=request.data.get("taetigkeit"))
        return Response(StempelungSerializer(st).data)

    @action(detail=False, methods=["get"])
    def laufend(self, request):
        return Response(StempelungSerializer(services.laufende_stempelungen(), many=True).data)


class RueckmeldungSerializer(serializers.ModelSerializer):
    code = serializers.CharField(source="arbeitsgang.code", read_only=True)

    class Meta:
        model = Rueckmeldung
        fields = ["id", "arbeitsgang", "code", "mitarbeiter", "zeitpunkt", "gut_menge", "ausschuss_menge",
                  "ausschuss_grund", "nacharbeit_menge", "bemerkung"]
        read_only_fields = ["zeitpunkt"]

    def create(self, d):
        return services.rueckmelden(d["arbeitsgang"], d.get("gut_menge", 0), d.get("ausschuss_menge", 0),
                                    d.get("ausschuss_grund", ""), d.get("nacharbeit_menge", 0),
                                    mitarbeiter=d.get("mitarbeiter"), benutzer=self.context["request"].user,
                                    bemerkung=d.get("bemerkung", ""))


class RueckmeldungViewSet(_ProduktionFehlerMixin, mixins.ListModelMixin, mixins.RetrieveModelMixin,
                          mixins.CreateModelMixin, viewsets.GenericViewSet):
    permission_classes = [ModulRecht]
    modul_code = "produktion"
    serializer_class = RueckmeldungSerializer

    queryset = Rueckmeldung.objects.select_related("arbeitsgang__auftrag")
    filter_felder = {"auftrag": Filter("arbeitsgang__auftrag", "ganzzahl"),
                     "mitarbeiter": Filter("mitarbeiter", "ganzzahl")}
    sortier_felder = ("zeitpunkt",)


# ====================================================================== Kapazitätsplanung (Feature 8)

class _GeschuetztLoeschenMixin:
    def perform_destroy(self, obj):
        try:
            obj.delete()
        except ProtectedError:
            raise ProduktionFehler(f"„{obj}“ wird noch verwendet und kann nicht gelöscht werden.") from None


class SchichtmodellSerializer(serializers.ModelSerializer):
    wochenstunden = serializers.DecimalField(max_digits=6, decimal_places=2, read_only=True)

    class Meta:
        model = Schichtmodell
        fields = ["id", "code", "bezeichnung", "beginn", "mo", "di", "mi", "do", "fr", "sa", "so", "standard",
                  "wochenstunden"]
        validators = []  # bedingte Eindeutigkeit „standard“ wird unten mit deutscher Meldung geprüft

    def validate(self, d):
        for t in ("mo", "di", "mi", "do", "fr", "sa", "so"):
            if t in d and not 0 <= d[t] <= 24:
                raise ValidationError({t: ["Stunden je Tag müssen zwischen 0 und 24 liegen."]})
        if d.get("standard"):
            andere = Schichtmodell.objects.filter(standard=True)
            if self.instance is not None:
                andere = andere.exclude(pk=self.instance.pk)
            if andere.exists():
                raise ValidationError({"standard": ["Es gibt bereits ein Standardmodell."]})
        return d


class SchichtmodellViewSet(_ProduktionFehlerMixin, _GeschuetztLoeschenMixin, viewsets.ModelViewSet):
    """Schichtmodelle (Stunden je Wochentag) – Grundlage der Arbeitsplatzkapazität."""
    permission_classes = [ModulRecht]
    modul_code = "produktion"
    serializer_class = SchichtmodellSerializer
    queryset = Schichtmodell.objects.all()
    filter_felder = {"standard": Filter("standard", "bool")}
    suche_felder = ("code", "bezeichnung")
    sortier_felder = ("code", "bezeichnung")

    def perform_destroy(self, obj):
        if obj.standard:
            raise ProduktionFehler("Das Standardmodell kann nicht gelöscht werden.")
        super().perform_destroy(obj)


class BetriebskalenderSerializer(serializers.ModelSerializer):
    class Meta:
        model = Betriebskalender
        fields = ["id", "datum", "art", "bezeichnung", "stunden"]

    def validate(self, d):
        art = d.get("art", getattr(self.instance, "art", Betriebskalender.Art.FEIERTAG))
        stunden = d.get("stunden", getattr(self.instance, "stunden", None))
        if stunden is not None and not 0 <= stunden <= 24:
            raise ValidationError({"stunden": ["Stunden müssen zwischen 0 und 24 liegen."]})
        if art == Betriebskalender.Art.ARBEITSTAG and not stunden:
            raise ValidationError({"stunden": ["Für einen zusätzlichen Arbeitstag bitte die Stunden angeben."]})
        return d


class BetriebskalenderViewSet(_ProduktionFehlerMixin, viewsets.ModelViewSet):
    """Betriebskalender: Feiertage, Betriebsruhe und zusätzliche Arbeitstage (Sonderschichten)."""
    permission_classes = [ModulRecht]
    modul_code = "produktion"
    serializer_class = BetriebskalenderSerializer
    queryset = Betriebskalender.objects.all()
    filter_felder = {"art": Filter("art", "auswahl"), "jahr": Filter("datum__year", "ganzzahl", methode="nach_jahr"),
                     "datum_von": Filter("datum", "datum", "gte"), "datum_bis": Filter("datum", "datum", "lte")}
    suche_felder = ("bezeichnung",)
    sortier_felder = ("datum",)

    def nach_jahr(self, qs, jahr):
        return qs.filter(datum__year=jahr)


class AusfallzeitSerializer(serializers.ModelSerializer):
    arbeitsplatz_code = serializers.CharField(source="arbeitsplatz.code", read_only=True)

    class Meta:
        model = Ausfallzeit
        fields = ["id", "arbeitsplatz", "arbeitsplatz_code", "von", "bis", "stunden_je_tag", "grund", "bemerkung"]

    def validate(self, d):
        von = d.get("von", getattr(self.instance, "von", None))
        bis = d.get("bis", getattr(self.instance, "bis", None))
        if von and bis and bis < von:
            raise ValidationError({"bis": ["„Bis“ darf nicht vor „Von“ liegen."]})
        h = d.get("stunden_je_tag")
        if h is not None and not 0 < h <= 24:
            raise ValidationError({"stunden_je_tag": ["Leer (ganztägig) oder zwischen 0 und 24 Stunden."]})
        return d


class AusfallzeitViewSet(_ProduktionFehlerMixin, viewsets.ModelViewSet):
    """Ausfallzeiten je Arbeitsplatz (Wartung, Störung, Urlaub …) – mindern die Kapazität."""
    permission_classes = [ModulRecht]
    modul_code = "produktion"
    serializer_class = AusfallzeitSerializer
    queryset = Ausfallzeit.objects.select_related("arbeitsplatz")
    filter_felder = {"arbeitsplatz": Filter("arbeitsplatz", "ganzzahl"), "grund": Filter("grund", "auswahl"),
                     "datum_von": Filter("bis", "datum", "gte", beschreibung="Ausfälle, die an/nach diesem Tag enden."),
                     "datum_bis": Filter("von", "datum", "lte", beschreibung="Ausfälle, die an/vor diesem Tag "
                                                                            "beginnen.")}
    sortier_felder = ("von", "bis")


class UmplanenSerializer(serializers.Serializer):
    neu_start = serializers.DateTimeField(help_text="neuer Start des Arbeitsgangs (nicht in der Vergangenheit)")
    arbeitsplatz = serializers.PrimaryKeyRelatedField(queryset=Arbeitsplatz.objects.all(), required=False,
                                                      allow_null=True, help_text="optional: umsetzen")
    fixieren = serializers.BooleanField(default=True, help_text="bei späteren Neuplanungen stehen lassen")
    grund = serializers.CharField(max_length=300, help_text="Pflicht – wird unveränderbar protokolliert")


class UmplanungSerializer(serializers.ModelSerializer):
    class Meta:
        model = Umplanung
        fields = ["id", "arbeitsgang", "zeitpunkt", "benutzer", "alt_start", "neu_start", "alt_arbeitsplatz",
                  "neu_arbeitsplatz", "grund"]
        read_only_fields = fields


class PlanArbeitsgangSerializer(ArbeitsgangSerializer):
    auftrag = serializers.IntegerField(source="auftrag_id", read_only=True)
    auftrag_nummer = serializers.CharField(source="auftrag.nummer", read_only=True)

    class Meta(ArbeitsgangSerializer.Meta):
        fields = ["auftrag", "auftrag_nummer", *ArbeitsgangSerializer.Meta.fields]
        read_only_fields = fields


class ArbeitsgangViewSet(_ProduktionFehlerMixin, mixins.ListModelMixin, mixins.RetrieveModelMixin,
                         viewsets.GenericViewSet):
    """Arbeitsgänge offener Aufträge mit Planterminen (Plantafel); ``POST …/umplanen/`` verschiebt bzw. setzt um."""
    permission_classes = [ModulRecht]
    modul_code = "produktion"
    recht_aktionen = {"umplanen": "aendern", "umplanungen": "lesen"}
    serializer_class = PlanArbeitsgangSerializer
    queryset = FAArbeitsgang.objects.select_related("auftrag").filter(
        auftrag__status__in=Fertigungsauftrag.OFFENE_STATI)
    filter_felder = {"auftrag": Filter("auftrag", "ganzzahl"), "arbeitsplatz": Filter("arbeitsplatz", "ganzzahl"),
                     "status": Filter("status", "auswahl"), "fixiert": Filter("plan_fixiert", "bool"),
                     "geplant": Filter("plan_start", "bool", methode="nach_geplant",
                                       beschreibung="nur geplante (ja) bzw. ungeplante (nein) Arbeitsgänge."),
                     "plan_von": Filter("plan_ende__date", "datum", "gte"),
                     "plan_bis": Filter("plan_start__date", "datum", "lte")}
    suche_felder = ("auftrag__nummer", "bezeichnung")
    sortier_felder = ("plan_start", "plan_ende", "position")

    def get_serializer_class(self):
        if self.action == "umplanen":
            return UmplanenSerializer
        if self.action == "umplanungen":
            return UmplanungSerializer
        return PlanArbeitsgangSerializer

    def nach_geplant(self, qs, wert):
        return qs.filter(plan_start__isnull=not wert)

    @extend_schema(request=UmplanenSerializer, responses=PlanArbeitsgangSerializer)
    @action(detail=True, methods=["post"])
    def umplanen(self, request, pk=None):
        s = UmplanenSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        ag = planung.umplanen(self.get_object(), d["neu_start"], d.get("arbeitsplatz"), d["grund"],
                              benutzer=request.user, fixieren=d["fixieren"])
        ag = FAArbeitsgang.objects.select_related("auftrag").get(pk=ag.pk)
        return Response(PlanArbeitsgangSerializer(ag).data)

    @extend_schema(responses=UmplanungSerializer(many=True))
    @action(detail=True, methods=["get"])
    def umplanungen(self, request, pk=None):
        """Umplanungsprotokoll des Arbeitsgangs (unveränderbar)."""
        return Response(UmplanungSerializer(self.get_object().umplanungen.order_by("-zeitpunkt"), many=True).data)


class _ZelleSerializer(serializers.Serializer):
    von = serializers.DateField()
    bis = serializers.DateField()
    kapazitaet = serializers.DecimalField(max_digits=12, decimal_places=1, help_text="Minuten")
    belastung = serializers.DecimalField(max_digits=12, decimal_places=1, help_text="Minuten")
    prozent = serializers.DecimalField(max_digits=8, decimal_places=1, allow_null=True)
    stufe = serializers.CharField(allow_blank=True, help_text="leer, „hoch“ (> 85 %) oder „ueber“ (> 100 %)")


class _AuslastungZeileSerializer(serializers.Serializer):
    arbeitsplatz = serializers.IntegerField(source="arbeitsplatz.pk")
    code = serializers.CharField(source="arbeitsplatz.code")
    bezeichnung = serializers.CharField(source="arbeitsplatz.bezeichnung")
    kapazitaet = serializers.DecimalField(max_digits=14, decimal_places=1)
    belastung = serializers.DecimalField(max_digits=14, decimal_places=1)
    prozent = serializers.DecimalField(max_digits=8, decimal_places=1, allow_null=True)
    stufe = serializers.CharField(allow_blank=True)
    ueberlast_tage = serializers.IntegerField(help_text="Anzahl überlasteter Spalten (Tage bzw. KW)")
    zellen = _ZelleSerializer(many=True)


class AuslastungSerializer(serializers.Serializer):
    von = serializers.DateField()
    bis = serializers.DateField()
    raster = serializers.CharField()
    spalten = serializers.ListField(child=serializers.CharField())
    zeilen = _AuslastungZeileSerializer(many=True)
    gesamt = inline_serializer("AuslastungGesamt", {
        "kapazitaet": serializers.DecimalField(max_digits=14, decimal_places=1),
        "belastung": serializers.DecimalField(max_digits=14, decimal_places=1),
        "prozent": serializers.DecimalField(max_digits=8, decimal_places=1, allow_null=True),
        "stufe": serializers.CharField(allow_blank=True)})


class KapazitaetAuslastungView(APIView):
    """GET /api/v1/kapazitaet/auslastung/?von=JJJJ-MM-TT&bis=JJJJ-MM-TT&raster=tag|kw&arbeitsplatz=<id>&art=<art>

    Kapazität und geplante Belastung je Arbeitsplatz (Minuten). Standard: 14 Tage ab heute; max. 366 Tage."""
    MAX_TAGE = 366

    @extend_schema(parameters=[
        OpenApiParameter("von", str, description="Datum ab (JJJJ-MM-TT), Standard heute"),
        OpenApiParameter("bis", str, description="Datum bis (JJJJ-MM-TT), Standard von + 13 Tage"),
        OpenApiParameter("raster", str, enum=["tag", "kw"], description="Tag (Standard) oder Kalenderwoche"),
        OpenApiParameter("arbeitsplatz", int, description="nur dieser Arbeitsplatz (ID)"),
        OpenApiParameter("art", str, enum=list(Arbeitsplatz.Art.values), description="nur diese Arbeitsplatzart"),
    ], responses=AuslastungSerializer)
    def get(self, request):
        if not hat_recht(request.user, "produktion", "lesen"):
            raise PermissionDenied("Kein Leserecht im Modul „produktion“.")
        p, fehler = request.query_params, {}

        def datum(name, standard):
            roh = (p.get(name) or "").strip()
            if not roh:
                return standard
            try:
                from datetime import date
                return date.fromisoformat(roh)
            except ValueError:
                fehler[name] = [f"Ungültiges Datum „{roh}“ – erwartet JJJJ-MM-TT."]
                return standard

        von = datum("von", timezone.localdate())
        bis = datum("bis", von + timedelta(days=13))
        raster = p.get("raster") or "tag"
        if raster not in ("tag", "kw"):
            fehler["raster"] = ["Zulässig: tag, kw."]
        if not fehler and bis < von:
            fehler["bis"] = ["„bis“ darf nicht vor „von“ liegen."]
        if not fehler and (bis - von).days >= self.MAX_TAGE:
            fehler["bis"] = [f"Höchstens {self.MAX_TAGE} Tage je Abfrage."]
        aps = Arbeitsplatz.objects.filter(aktiv=True).select_related("schichtmodell").order_by("code")
        if p.get("arbeitsplatz"):
            if not p["arbeitsplatz"].isdigit():
                fehler["arbeitsplatz"] = ["Erwartet eine ganze Zahl (ID)."]
            else:
                aps = aps.filter(pk=int(p["arbeitsplatz"]))
        if p.get("art"):
            if p["art"] not in Arbeitsplatz.Art.values:
                fehler["art"] = [f"Zulässig: {', '.join(Arbeitsplatz.Art.values)}."]
            else:
                aps = aps.filter(art=p["art"])
        if fehler:
            raise ValidationError(fehler)
        a = planung.auslastung(von, bis, raster, aps)
        a["spalten"] = [s["label"] for s in a["spalten"]]
        return Response(AuslastungSerializer(a).data)
