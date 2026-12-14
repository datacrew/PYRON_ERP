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
