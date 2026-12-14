"""REST-API-Anbindung der Zwei-Faktor-Anmeldung & Passwortrichtlinie (P5 E10).

Regeln für die API (Standard, siehe hilfe/sicherheit.md):

* Basic-Auth: abgelehnt für Benutzer mit eingerichteter 2FA sowie nach Ablauf der Übergangsfrist ohne 2FA –
  ein Passwort allein ersetzt den zweiten Faktor nicht. Gesperrte Konten lehnt bereits das Sperr-Backend ab.
* Token-Abruf ``POST /api/v1/token/``: Benutzer mit 2FA senden zusätzlich ``code`` (Authenticator- oder
  Wiederherstellungscode). Jeder Abruf wird im Sicherheitsprotokoll vermerkt.
* Token- und Sitzungs-Authentifizierung bleiben unverändert (das Token ist ein eigenes, widerrufbares Geheimnis).
"""
from rest_framework import serializers
from rest_framework.authtoken.models import Token
from rest_framework.authtoken.serializers import AuthTokenSerializer
from rest_framework.authtoken.views import ObtainAuthToken
from rest_framework.response import Response

from . import sicherheit


class TokenAbrufSerializer(AuthTokenSerializer):
    code = serializers.CharField(label="Zwei-Faktor-Code", required=False, allow_blank=True, write_only=True,
                                 help_text="Authenticator- oder Wiederherstellungscode (nur bei aktiver 2FA).")

    def validate(self, attrs):
        attrs = super().validate(attrs)
        user, request = attrs["user"], self.context.get("request")
        if sicherheit.hat_zwei_faktor(user):
            code = attrs.get("code") or ""
            if not code:
                raise serializers.ValidationError({"code": "Zwei-Faktor-Anmeldung aktiv: Code erforderlich."},
                                                  code="authorization")
            art = sicherheit.zweiter_faktor_pruefen(user, code, request=request)
            if not art:
                sicherheit.fehlversuch(user, request=request, ereignis=sicherheit.E.ZF_FEHLER, text="Token-Abruf")
                raise serializers.ValidationError({"code": "Code ungültig."}, code="authorization")
            attrs["zweiter_faktor"] = art
        elif sicherheit.frist_status(user).abgelaufen:
            sicherheit.protokollieren(sicherheit.E.API_ABGELEHNT, benutzer=user, request=request, weg="Token-Abruf",
                                      text="Übergangsfrist für die Zwei-Faktor-Anmeldung abgelaufen")
            raise serializers.ValidationError("Bitte zuerst im Browser die Zwei-Faktor-Anmeldung einrichten.",
                                              code="authorization")
        return attrs


class TokenAbrufView(ObtainAuthToken):
    """API-Token abrufen (Benutzername, Passwort und – bei aktiver 2FA – Code)."""
    serializer_class = TokenAbrufSerializer

    def post(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        user = serializer.validated_data["user"]
        token, neu = Token.objects.get_or_create(user=user)
        sicherheit.erfolg(user, request)
        sicherheit.protokollieren(sicherheit.E.TOKEN, benutzer=user, request=request, weg=sicherheit.anmeldeweg(user),
                                  text=("neu erzeugt" if neu else "vorhandenes Token") +
                                  (" – mit zweitem Faktor" if serializer.validated_data.get("zweiter_faktor") else ""))
        return Response({"token": token.key})


# ================================================================== Verwaltung & eigener Status (P5 E10)
from django.contrib.auth import get_user_model  # noqa: E402
from django.db.models import Count, Prefetch, Q  # noqa: E402
from django.utils import timezone  # noqa: E402
from drf_spectacular.utils import extend_schema, inline_serializer  # noqa: E402
from rest_framework import viewsets  # noqa: E402
from rest_framework.decorators import action  # noqa: E402
from rest_framework.permissions import IsAuthenticated  # noqa: E402
from rest_framework.views import APIView  # noqa: E402

from .api_standard import Filter  # noqa: E402
from .models_sicherheit import Sicherheitsprotokoll, Sicherheitsrichtlinie  # noqa: E402
from .permissions import ModulRecht  # noqa: E402

User = get_user_model()
MODUL = "verwaltung"


class SicherheitsprotokollSerializer(serializers.ModelSerializer):
    ereignis_text = serializers.CharField(source="get_ereignis_display", read_only=True)

    class Meta:
        model = Sicherheitsprotokoll
        fields = ["id", "zeitpunkt", "ereignis", "ereignis_text", "benutzer", "benutzername", "ausgefuehrt_von",
                  "ausgefuehrt_von_name", "anmeldeweg", "ip", "user_agent", "text", "vorgaenger_hash", "hash"]
        read_only_fields = fields


class SicherheitsprotokollViewSet(viewsets.ReadOnlyModelViewSet):
    """Unveränderliches Sicherheitsprotokoll (Anmeldungen, Fehlversuche, Sperren, 2FA, Passwörter, Richtlinie)."""
    permission_classes = [ModulRecht]
    modul_code = MODUL
    serializer_class = SicherheitsprotokollSerializer
    queryset = Sicherheitsprotokoll.objects.all()
    filter_felder = {
        "ereignis": Filter("ereignis", "auswahl"),
        "benutzer": Filter("benutzer", "ganzzahl"),
        "benutzername": Filter("benutzername", "text", "iexact"),
        "datum_von": Filter("zeitpunkt__date", "datum", "gte"),
        "datum_bis": Filter("zeitpunkt__date", "datum", "lte"),
    }
    suche_felder = ("benutzername", "ausgefuehrt_von_name", "text", "ip")
    sortier_felder = ("zeitpunkt",)


class SicherheitsstatusSerializer(serializers.ModelSerializer):
    """Sicherheitsstatus eines Benutzers – ohne Geheimnisse, Hashes oder Codes."""
    zwei_faktor_aktiv = serializers.SerializerMethodField()
    zwei_faktor_pflicht = serializers.SerializerMethodField()
    gesperrt = serializers.SerializerMethodField()
    gesperrt_bis = serializers.SerializerMethodField()
    fehlversuche = serializers.SerializerMethodField()
    muss_passwort_aendern = serializers.SerializerMethodField()
    passwort_geaendert_am = serializers.SerializerMethodField()
    ldap = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = ["id", "username", "first_name", "last_name", "is_active", "is_superuser", "last_login",
                  "zwei_faktor_aktiv", "zwei_faktor_pflicht", "gesperrt", "gesperrt_bis", "fehlversuche",
                  "muss_passwort_aendern", "passwort_geaendert_am", "ldap"]
        read_only_fields = fields

    @staticmethod
    def _zustand(u):
        try:
            return u.erp_sicherheit
        except Exception:  # noch kein Zustand angelegt
            return None

    def get_zwei_faktor_aktiv(self, u) -> bool:
        return bool(getattr(u, "anzahl_geraete", 0))

    def get_zwei_faktor_pflicht(self, u) -> bool:
        r = self.context["richtlinie"]
        return (u.is_superuser and r.zwei_faktor_superuser) or any(g.pk in r.gruppen_ids for g in u.gruppen_liste)

    def get_gesperrt(self, u) -> bool:
        z = self._zustand(u)
        return bool(z and z.gesperrt)

    def get_gesperrt_bis(self, u) -> str | None:
        z = self._zustand(u)
        return z.gesperrt_bis.isoformat() if z and z.gesperrt else None

    def get_fehlversuche(self, u) -> int:
        z = self._zustand(u)
        return z.fehlversuche if z else 0

    def get_muss_passwort_aendern(self, u) -> bool:
        z = self._zustand(u)
        return bool(z and z.muss_passwort_aendern)

    def get_passwort_geaendert_am(self, u) -> str | None:
        z = self._zustand(u)
        return z.passwort_geaendert_am.isoformat() if z and z.passwort_geaendert_am else None

    def get_ldap(self, u) -> bool:
        try:
            return u.ldap_konto is not None
        except Exception:
            return False


class AktionGrundSerializer(serializers.Serializer):
    grund = serializers.CharField(required=False, allow_blank=True, max_length=200,
                                  help_text="Begründung für das Sicherheitsprotokoll (z. B. „Handy verloren“).")


class SicherheitBenutzerViewSet(viewsets.ReadOnlyModelViewSet):
    """Sicherheitsstatus aller Benutzer; Verwaltungsaktionen nur mit Recht „Verwaltung – ändern“."""
    permission_classes = [ModulRecht]
    modul_code = MODUL
    recht_aktionen = {"zuruecksetzen": "aendern", "entsperren": "aendern", "passwort_erzwingen": "aendern"}
    serializer_class = SicherheitsstatusSerializer
    filter_felder = {
        "zwei_faktor": Filter(typ="bool", methode="filter_zwei_faktor", beschreibung="Zwei-Faktor eingerichtet."),
        "gesperrt": Filter(typ="bool", methode="filter_gesperrt", beschreibung="Derzeit gesperrt."),
        "aktiv": Filter("is_active", "bool"),
    }
    suche_felder = ("username", "first_name", "last_name", "email")
    sortier_felder = ("username", "last_login")

    def get_queryset(self):
        return (User.objects.select_related("erp_sicherheit", "ldap_konto")
                .prefetch_related(Prefetch("groups", to_attr="gruppen_liste"))
                .annotate(anzahl_geraete=Count("erp_zwei_faktor_geraete", filter=Q(
                    erp_zwei_faktor_geraete__bestaetigt_am__isnull=False), distinct=True))
                .order_by("username"))

    def get_serializer_context(self):
        return {**super().get_serializer_context(), "richtlinie": sicherheit.richtlinie()}

    def filter_zwei_faktor(self, qs, wert):
        return qs.filter(anzahl_geraete__gt=0) if wert else qs.filter(anzahl_geraete=0)

    def filter_gesperrt(self, qs, wert):
        q = Q(erp_sicherheit__gesperrt_bis__gt=timezone.now())
        return qs.filter(q) if wert else qs.exclude(q)

    def _antwort(self, pk):
        return Response(self.get_serializer(self.get_queryset().get(pk=pk)).data)

    @extend_schema(request=AktionGrundSerializer, responses={200: SicherheitsstatusSerializer})
    @action(detail=True, methods=["post"])
    def zuruecksetzen(self, request, pk=None):
        """Zwei-Faktor-Anmeldung zurücksetzen (alle Geräte und Wiederherstellungscodes löschen)."""
        user = self.get_object()
        ser = AktionGrundSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        sicherheit.zwei_faktor_zuruecksetzen(user, durch=request.user, request=request,
                                             grund=ser.validated_data.get("grund", ""))
        return self._antwort(user.pk)

    @extend_schema(request=None, responses={200: SicherheitsstatusSerializer})
    @action(detail=True, methods=["post"])
    def entsperren(self, request, pk=None):
        """Sperre nach Fehlversuchen aufheben."""
        user = self.get_object()
        sicherheit.entsperren(user, durch=request.user, request=request)
        return self._antwort(user.pk)

    @extend_schema(request=None, responses={200: SicherheitsstatusSerializer})
    @action(detail=True, methods=["post"], url_path="passwort-erzwingen")
    def passwort_erzwingen(self, request, pk=None):
        """Passwortwechsel bei der nächsten Anmeldung erzwingen (nur lokale Konten, nicht LDAP)."""
        user = self.get_object()
        if not sicherheit.lokales_passwort(user):
            raise serializers.ValidationError(
                {"detail": "Das Konto meldet sich über LDAP an – das Passwort wird im Verzeichnis verwaltet."})
        sicherheit.passwortwechsel_erzwingen(user, durch=request.user, request=request)
        return self._antwort(user.pk)


class RichtlinieSerializer(serializers.ModelSerializer):
    class Meta:
        model = Sicherheitsrichtlinie
        fields = ["passwort_min_laenge", "passwort_zeichenklassen", "passwort_historie", "passwort_max_alter_tage",
                  "sperre_fehlversuche", "sperre_minuten", "zwei_faktor_superuser", "zwei_faktor_gruppen",
                  "zwei_faktor_frist_tage", "geaendert_am", "geaendert_von"]
        read_only_fields = ["geaendert_am", "geaendert_von"]


class RichtlinieView(APIView):
    """Sicherheitsrichtlinie lesen (Verwaltung – lesen) und ändern (Verwaltung – ändern); Änderungen werden
    im Sicherheitsprotokoll vermerkt."""
    permission_classes = [ModulRecht]
    modul_code = MODUL

    @extend_schema(responses={200: RichtlinieSerializer})
    def get(self, request):
        return Response(RichtlinieSerializer(sicherheit.richtlinie_objekt()).data)

    @extend_schema(request=RichtlinieSerializer, responses={200: RichtlinieSerializer})
    def patch(self, request):
        obj = sicherheit.richtlinie_objekt()
        ser = RichtlinieSerializer(obj, data=request.data, partial=True)
        ser.is_valid(raise_exception=True)
        geaendert = [RichtlinieSerializer().fields[f].label for f in ser.validated_data]
        obj = ser.save(geaendert_von=request.user)
        sicherheit.richtlinie_cache_leeren()
        if geaendert:
            sicherheit.protokollieren(sicherheit.E.RICHTLINIE, durch=request.user, request=request, weg="API",
                                      text="Geändert: " + ", ".join(str(g) for g in geaendert))
        return Response(RichtlinieSerializer(obj).data)


class MeinStatusView(APIView):
    """Eigener Sicherheitsstatus (2FA, offene Wiederherstellungscodes, Frist, Passwortwechsel)."""
    permission_classes = [IsAuthenticated]

    @extend_schema(responses={200: inline_serializer("MeinSicherheitsstatus", {
        "username": serializers.CharField(), "zwei_faktor_aktiv": serializers.BooleanField(),
        "zwei_faktor_pflicht": serializers.BooleanField(), "geraete": serializers.IntegerField(),
        "codes_offen": serializers.IntegerField(), "frist_ende": serializers.DateTimeField(allow_null=True),
        "frist_abgelaufen": serializers.BooleanField(), "passwortwechsel": serializers.CharField(),
        "ldap": serializers.BooleanField()})})
    def get(self, request):
        from .ldap_sync import ist_ldap_benutzer

        u = request.user
        f = sicherheit.frist_status(u)
        return Response({
            "username": u.username, "zwei_faktor_aktiv": f.eingerichtet, "zwei_faktor_pflicht": f.pflicht,
            "geraete": u.erp_zwei_faktor_geraete.filter(bestaetigt_am__isnull=False).count(),
            "codes_offen": sicherheit.codes_offen(u), "frist_ende": f.frist_ende, "frist_abgelaufen": f.abgelaufen,
            "passwortwechsel": sicherheit.passwortwechsel_noetig(u),
            "ldap": ist_ldap_benutzer(u),
        })
