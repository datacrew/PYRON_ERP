"""REST-API Kennzahlen (P6 A1) unter ``/api/v1/kennzahlen/`` – nur lesend.

* ``GET /api/v1/kennzahlen/`` – alle Kennzahlen mit Definition und Ergebnis für die Filter, paginiert
  (``?seite``, ``?seitengroesse``) nach den Konventionen aus ``apps/core/api_standard.py``.
* ``GET /api/v1/kennzahlen/<schluessel>/`` – eine Kennzahl.

Filter (beide Endpunkte): ``von``, ``bis``, ``stichtag`` (JJJJ-MM-TT), ``arbeitsplatz``, ``artikel``, ``auftrag`` (IDs);
in der Liste zusätzlich ``schluessel`` (Komma-getrennt). Ungültige Parameter → HTTP 400 mit deutscher Meldung.
Recht: Modul ``kennzahlen`` „lesen“.
"""
from django.http import Http404
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import serializers, viewsets
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from apps.core.api_standard import StandardPagination
from apps.core.permissions import ModulRecht

from .ergebnis import Status
from .filter import FILTERARTEN, FilterFehler, KennzahlFilter
from .registry import berechnen, sichtbar


class ErgebnisSerializer(serializers.Serializer):
    wert = serializers.DecimalField(max_digits=20, decimal_places=4, allow_null=True,
                                    help_text="Gerundeter Wert; null bei „zu wenig Daten“ oder „Fehler“ (nie 0)")
    status = serializers.ChoiceField(choices=Status.choices)
    status_text = serializers.CharField()
    datenstand = serializers.DateTimeField(allow_null=True, help_text="Zeitpunkt des jüngsten Datensatzes")
    basis = serializers.IntegerField(help_text="Anzahl einbezogener Datensätze")
    mindestdatenbasis = serializers.IntegerField()
    filter = serializers.DictField()
    hinweise = serializers.ListField(child=serializers.CharField())
    details = serializers.DictField()
    berechnet_am = serializers.DateTimeField()


class KennzahlSerializer(serializers.Serializer):
    schluessel = serializers.CharField()
    name = serializers.CharField()
    bereich = serializers.CharField()
    beschreibung = serializers.CharField()
    formel = serializers.CharField()
    datenquelle = serializers.CharField()
    einheit = serializers.CharField()
    filter = serializers.ListField(child=serializers.ChoiceField(choices=list(FILTERARTEN)))
    mindestdatenbasis = serializers.IntegerField()
    basis_einheit = serializers.CharField()
    aktualitaet = serializers.CharField()
    veraltet_nach_tagen = serializers.IntegerField(allow_null=True)
    nachkommastellen = serializers.IntegerField()
    ergebnis = ErgebnisSerializer()


FILTER_PARAMETER = [
    OpenApiParameter("von", str, description="Zeitraum ab (JJJJ-MM-TT), Standard: 29 Tage vor „bis“"),
    OpenApiParameter("bis", str, description="Zeitraum bis einschließlich (JJJJ-MM-TT), Standard: Stichtag"),
    OpenApiParameter("stichtag", str, description="Bezugstag (JJJJ-MM-TT), Standard: heute"),
    OpenApiParameter("arbeitsplatz", int, description="ID des Arbeitsplatzes (Produktionslinie/Arbeitsplatz)"),
    OpenApiParameter("artikel", int, description="ID des Erzeugnisses"),
    OpenApiParameter("auftrag", int, description="ID des Fertigungsauftrags"),
]


def _zeile(k, f):
    daten = k.definition()
    e = berechnen(k.schluessel, f).als_dict()
    for feld in ("schluessel", "name", "einheit"):
        e.pop(feld)
    daten["ergebnis"] = e
    return daten


class KennzahlViewSet(viewsets.ViewSet):
    """Kennzahlen mit Definition und Live-Ergebnis (gleiche Filter + gleicher Datenstand ⇒ gleiches Ergebnis)."""

    permission_classes = [ModulRecht]
    modul_code = "kennzahlen"
    lookup_field = "schluessel"
    lookup_value_regex = "[a-z0-9_]+"
    pagination_class = StandardPagination
    serializer_class = KennzahlSerializer

    def _filter(self, request):
        try:
            return KennzahlFilter.aus_parametern(request.query_params)
        except FilterFehler as exc:
            raise ValidationError(exc.fehler) from None

    @extend_schema(summary="Kennzahlen mit Ergebnis", parameters=FILTER_PARAMETER + [
        OpenApiParameter("schluessel", str, description="Nur diese Kennzahlen (Komma-getrennt)")],
        responses=KennzahlSerializer(many=True))
    def list(self, request):
        f = self._filter(request)
        kennzahlen = sichtbar(request.user)
        auswahl = [s.strip() for s in (request.query_params.get("schluessel") or "").split(",") if s.strip()]
        if auswahl:
            bekannt = {k.schluessel for k in kennzahlen}
            unbekannt = [s for s in auswahl if s not in bekannt]
            if unbekannt:
                raise ValidationError({"schluessel": [f"Unbekannte Kennzahl „{', '.join(unbekannt)}“ – zulässig: "
                                                      f"{', '.join(sorted(bekannt))}."]})
            kennzahlen = [k for k in kennzahlen if k.schluessel in auswahl]
        paginator = self.pagination_class()
        seite = paginator.paginate_queryset(kennzahlen, request, view=self)
        return paginator.get_paginated_response([_zeile(k, f) for k in seite])

    @extend_schema(summary="Eine Kennzahl mit Ergebnis", parameters=FILTER_PARAMETER,
                   responses=KennzahlSerializer)
    def retrieve(self, request, schluessel=None):
        k = next((k for k in sichtbar(request.user) if k.schluessel == schluessel), None)
        if k is None:  # unbekannt oder ohne Leserecht auf das Modul der Kennzahl
            raise Http404(f"Kennzahl „{schluessel}“ gibt es nicht.")
        return Response(_zeile(k, self._filter(request)))
