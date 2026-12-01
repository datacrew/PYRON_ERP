"""Standardisierte Paginierung, Filter, Suche und Sortierung für alle Listen der REST-API.

Konventionen (für alle List-Endpunkte unter ``/api/v1/``):

* **Paginierung:** ``?seite=2&seitengroesse=100`` (Aliase ``page``/``page_size``), Standard 50, höchstens 500.
  Antwort: ``count``, ``next``, ``previous``, ``seite``, ``seiten``, ``seitengroesse``, ``results``.
* **Filter:** je Endpunkt deklariert (``filter_felder``); Werte werden geprüft. Auswahlfelder und IDs
  erlauben mehrere Werte mit Komma (``?status=OFFEN,TEIL``). Datumswerte im Format JJJJ-MM-TT.
* **Suche:** ``?q=…`` über die Felder in ``suche_felder`` (enthält, Groß-/Kleinschreibung egal).
* **Sortierung:** ``?sortierung=feld,-feld`` (Alias ``ordering``) nur über ``sortier_felder``;
  die Primärschlüssel-Reihenfolge wird immer als eindeutiger Abschluss angehängt (stabile Seiten).
* **Fehler:** ungültige Parameter → HTTP 400 mit deutscher Meldung je Parameter,
  z. B. ``{"datum_von": ["Ungültiges Datum „31.12.2026“ – erwartet JJJJ-MM-TT."]}``.

Unbekannte Parameter werden ignoriert (rückwärtskompatibel, z. B. ``format``).
"""
from datetime import date

from django.core.exceptions import FieldDoesNotExist
from django.db.models import Q
from rest_framework.exceptions import ValidationError
from rest_framework.filters import BaseFilterBackend
from rest_framework.pagination import PageNumberPagination
from rest_framework.response import Response
from rest_framework.utils.urls import remove_query_param, replace_query_param

from apps.core.performance import SEITENGROESSE

MAX_SEITENGROESSE = 500
WAHR = ("1", "true", "ja", "yes", "on")
FALSCH = ("0", "false", "nein", "no", "off")
TYPEN = ("text", "ganzzahl", "datum", "bool", "auswahl")


# ================================================================== Paginierung

class StandardPagination(PageNumberPagination):
    """Seitenweise Ausgabe mit deutschen Parametern; ``count/next/previous/results`` bleiben unverändert."""

    page_size = SEITENGROESSE
    page_query_param = "seite"
    page_query_alias = "page"
    page_size_query_param = "seitengroesse"
    page_size_query_alias = "page_size"
    max_page_size = MAX_SEITENGROESSE
    invalid_page_message = "Seite „{page_number}“ gibt es nicht."

    def get_page_number(self, request, paginator):
        wert = request.query_params.get(self.page_query_param) or request.query_params.get(self.page_query_alias)
        wert = (wert or "1").strip()
        if wert in self.last_page_strings or wert == "letzte":
            return paginator.num_pages
        return wert

    def get_page_size(self, request):
        p = request.query_params
        roh = p.get(self.page_size_query_param) or p.get(self.page_size_query_alias)
        if roh in (None, ""):
            return self.page_size
        try:
            groesse = int(roh)
        except ValueError:
            groesse = 0
        if groesse < 1:
            raise ValidationError({self.page_size_query_param: [
                f"Ungültige Seitengröße „{roh}“ – erwartet eine ganze Zahl von 1 bis {self.max_page_size}."]})
        return min(groesse, self.max_page_size)

    def _url(self):
        return remove_query_param(self.request.build_absolute_uri(), self.page_query_alias)

    def get_next_link(self):
        if not self.page.has_next():
            return None
        return replace_query_param(self._url(), self.page_query_param, self.page.next_page_number())

    def get_previous_link(self):
        if not self.page.has_previous():
            return None
        nummer = self.page.previous_page_number()
        if nummer == 1:
            return remove_query_param(self._url(), self.page_query_param)
        return replace_query_param(self._url(), self.page_query_param, nummer)

    def get_paginated_response(self, data):
        return Response({
            "count": self.page.paginator.count,
            "next": self.get_next_link(),
            "previous": self.get_previous_link(),
            "seite": self.page.number,
            "seiten": self.page.paginator.num_pages,
            "seitengroesse": self.page.paginator.per_page,
            "results": data,
        })

    def get_paginated_response_schema(self, schema):
        basis = super().get_paginated_response_schema(schema)
        props = basis["properties"]
        ergebnis = props.pop("results")
        props["seite"] = {"type": "integer", "example": 1, "description": "Aktuelle Seite (ab 1)"}
        props["seiten"] = {"type": "integer", "example": 3, "description": "Anzahl Seiten"}
        props["seitengroesse"] = {"type": "integer", "example": SEITENGROESSE,
                                  "description": "Einträge je Seite"}
        props["results"] = ergebnis
        return basis

    def get_schema_operation_parameters(self, view):
        return [
            {"name": self.page_query_param, "required": False, "in": "query",
             "description": "Seitennummer ab 1 (Alias: page; „letzte“ für die letzte Seite).",
             "schema": {"type": "integer"}},
            {"name": self.page_size_query_param, "required": False, "in": "query",
             "description": f"Einträge je Seite, Standard {SEITENGROESSE}, höchstens {self.max_page_size} "
                            "(Alias: page_size).",
             "schema": {"type": "integer", "minimum": 1, "maximum": self.max_page_size}},
        ]


# ================================================================== Filter-Deklaration

class Filter:
    """Ein Query-Parameter einer Liste.

    ``feld``: ORM-Pfad (z. B. ``partner`` oder ``arbeitsgang__auftrag``), ``typ``: text | ganzzahl | datum |
    bool | auswahl, ``lookup``: ORM-Lookup (exact, gte, lte, startswith, icontains …), ``methode``: optional
    Name einer ViewSet-Methode ``(qs, wert) -> qs`` für Sonderlogik, ``werte``: zulässige Werte (bei
    ``auswahl`` sonst automatisch aus den ``choices`` des Modellfelds).
    """

    def __init__(self, feld=None, typ="text", lookup="exact", methode=None, werte=None, beschreibung=""):
        assert typ in TYPEN, typ
        self.feld, self.typ, self.lookup, self.methode = feld, typ, lookup, methode
        self.werte, self.beschreibung = werte, beschreibung

    @property
    def mehrfach(self):
        return self.typ in ("ganzzahl", "auswahl") and self.lookup == "exact" and not self.methode

    def zulaessige_werte(self, modell):
        if self.werte is not None:
            return list(self.werte)
        if self.typ != "auswahl" or not modell or not self.feld:
            return None
        f = _modellfeld(modell, self.feld)
        return [str(k) for k, _ in f.flatchoices] if f is not None and f.choices else None

    def umwandeln(self, name, roh, modell):
        """Prüft einen Einzelwert; wirft ``ValueError`` mit deutscher Meldung."""
        roh = roh.strip()
        if self.typ == "ganzzahl":
            if not roh.lstrip("-").isdigit():
                raise ValueError(f"Ungültiger Wert „{roh}“ – erwartet eine ganze Zahl (ID).")
            return int(roh)
        if self.typ == "datum":
            try:
                return date.fromisoformat(roh)
            except ValueError:
                raise ValueError(f"Ungültiges Datum „{roh}“ – erwartet JJJJ-MM-TT.") from None
        if self.typ == "bool":
            if roh.lower() in WAHR:
                return True
            if roh.lower() in FALSCH:
                return False
            raise ValueError(f"Ungültiger Wert „{roh}“ – erwartet ja/nein (1/0, true/false).")
        erlaubt = self.zulaessige_werte(modell)
        if erlaubt is not None and roh not in erlaubt:
            raise ValueError(f"Ungültiger Wert „{roh}“ – zulässig: {', '.join(erlaubt)}.")
        return roh

    def openapi(self, name, modell):
        typ = {"ganzzahl": "integer", "bool": "boolean"}.get(self.typ, "string")
        schema = {"type": typ}
        if self.typ == "datum":
            schema["format"] = "date"
        werte = self.zulaessige_werte(modell)
        text = self.beschreibung or _standardtext(self)
        if werte is not None:
            if self.mehrfach:
                text += f" Zulässig: {', '.join(werte)}."
            else:
                schema["enum"] = werte
        if self.mehrfach:
            text += " Mehrere Werte mit Komma."
            schema = {"type": "string"}
        return {"name": name, "required": False, "in": "query", "description": text.strip(), "schema": schema}


def _standardtext(f):
    if f.typ == "datum":
        return {"gte": "Datum ab (JJJJ-MM-TT).", "lte": "Datum bis (JJJJ-MM-TT)."}.get(f.lookup,
                                                                                      "Datum (JJJJ-MM-TT).")
    if f.typ == "ganzzahl":
        return "ID."
    if f.typ == "bool":
        return "ja/nein."
    if f.lookup == "startswith":
        return "Beginnt mit."
    if f.lookup == "icontains":
        return "Enthält."
    return ""


def _modellfeld(modell, pfad):
    feld = None
    for teil in pfad.split("__"):
        try:
            feld = modell._meta.get_field(teil)
        except FieldDoesNotExist:
            return None
        modell = feld.related_model or modell
    return feld


def _modell(view, queryset=None):
    if queryset is not None:
        return queryset.model
    qs = getattr(view, "queryset", None)
    if qs is not None:
        return qs.model
    try:
        return view.get_serializer_class().Meta.model
    except Exception:  # noqa: BLE001 – nur für die Schema-Erzeugung
        return None


def _ist_liste(view):
    return getattr(view, "action", "list") == "list"


# ================================================================== Filter-Backend

class StandardFilterBackend(BaseFilterBackend):
    """Wendet ``filter_felder``, ``suche_felder`` und ``sortier_felder`` des ViewSets an (nur in Listen)."""

    such_param = "q"
    sortier_param = "sortierung"
    sortier_alias = "ordering"

    def filter_queryset(self, request, queryset, view):
        if not _ist_liste(view):
            return queryset
        p, fehler = request.query_params, {}
        felder = getattr(view, "filter_felder", None) or {}
        modell = queryset.model
        for name, f in felder.items():
            roh = p.get(name)
            if roh is None or roh.strip() == "":
                continue
            teile = [t for t in roh.split(",") if t.strip()] if f.mehrfach else [roh]
            try:
                werte = [f.umwandeln(name, t, modell) for t in teile]
            except ValueError as exc:
                fehler[name] = [str(exc)]
                continue
            if f.methode:
                queryset = getattr(view, f.methode)(queryset, werte[0])
            elif len(werte) > 1:
                queryset = queryset.filter(**{f"{f.feld}__in": werte})
            else:
                queryset = queryset.filter(**{f"{f.feld}__{f.lookup}": werte[0]})

        suche = getattr(view, "suche_felder", None)
        q = (p.get(self.such_param) or "").strip()
        if suche and q and self.such_param not in felder:
            bedingung = Q()
            for feld in suche:
                bedingung |= Q(**{f"{feld}__icontains": q})
            queryset = queryset.filter(bedingung)
            if any("__" in feld for feld in suche):
                queryset = queryset.distinct()

        queryset = self._sortieren(p, queryset, view, fehler)
        if fehler:
            raise ValidationError(fehler)
        return queryset

    def _sortieren(self, p, queryset, view, fehler):
        roh = p.get(self.sortier_param) or p.get(self.sortier_alias)
        erlaubt = getattr(view, "sortier_felder", None) or ()
        if isinstance(erlaubt, (list, tuple)):
            erlaubt = {f: f for f in erlaubt}
        reihenfolge = []
        if roh and roh.strip():
            for teil in (t.strip() for t in roh.split(",") if t.strip()):
                name = teil.lstrip("-")
                if name not in erlaubt:
                    zul = ", ".join(erlaubt) or "keine"
                    fehler[self.sortier_param] = [f"Sortierung nach „{name}“ ist nicht möglich – zulässig: {zul}."]
                    return queryset
                reihenfolge.append(("-" if teil.startswith("-") else "") + erlaubt[name])
        if not reihenfolge:
            reihenfolge = list(queryset.query.order_by) or (
                list(queryset.model._meta.ordering) if queryset.query.default_ordering else [])
        if not any(str(r).lstrip("-") in ("pk", "id") for r in reihenfolge):
            reihenfolge.append("-pk" if reihenfolge and str(reihenfolge[0]).startswith("-") else "pk")
        return queryset.order_by(*reihenfolge)

    def get_schema_operation_parameters(self, view):
        if not _ist_liste(view):
            return []
        modell = _modell(view)
        felder = getattr(view, "filter_felder", None) or {}
        params = [f.openapi(name, modell) for name, f in felder.items()]
        suche = getattr(view, "suche_felder", None)
        if suche and self.such_param not in felder:
            params.append({"name": self.such_param, "required": False, "in": "query",
                           "description": "Suche (enthält) in: " + ", ".join(suche) + ".",
                           "schema": {"type": "string"}})
        erlaubt = getattr(view, "sortier_felder", None)
        if erlaubt:
            params.append({"name": self.sortier_param, "required": False, "in": "query",
                           "description": "Sortierung, Komma-getrennt, „-“ für absteigend (Alias: ordering). "
                                          "Zulässig: " + ", ".join(erlaubt) + ".",
                           "schema": {"type": "string"}})
        return params
