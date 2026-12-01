"""REST-API Hintergrundaufträge (nur lesend): Status und Fortschritt abfragen.

Jeder angemeldete Benutzer sieht seine eigenen Aufträge; mit Recht „lesen“ im Modul „jobs“ alle.
Filter: ``?status=FEHLER``, ``?typ=reporting.export``.
"""
from django.urls import reverse
from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_view
from rest_framework import permissions, serializers, viewsets

from apps.core.permissions import hat_recht

from . import registry
from .models import Job


class JobSerializer(serializers.ModelSerializer):
    status_text = serializers.CharField(source="get_status_display", read_only=True)
    typ_name = serializers.SerializerMethodField()
    aktiv = serializers.BooleanField(read_only=True)
    erstellt_von = serializers.CharField(source="erstellt_von.username", default=None, read_only=True)
    datei_url = serializers.SerializerMethodField()

    class Meta:
        model = Job
        fields = ["id", "typ", "typ_name", "titel", "status", "status_text", "aktiv", "fortschritt",
                  "fortschritt_text", "versuche", "max_versuche", "ergebnis", "fehler", "dateiname", "datei_url",
                  "erstellt_von", "erstellt_am", "gestartet_am", "beendet_am", "geplant_fuer"]
        read_only_fields = fields

    def get_typ_name(self, obj) -> str:
        return registry.name(obj.typ)

    def get_datei_url(self, obj) -> str | None:
        request = self.context.get("request")
        if obj.datei and obj.status == Job.Status.ERLEDIGT and request and obj.darf_datei(request.user):
            return request.build_absolute_uri(reverse("jobs:datei", args=[obj.pk]))
        return None


@extend_schema(tags=["Hintergrundaufträge"])
@extend_schema_view(list=extend_schema(parameters=[
    OpenApiParameter("status", str, description="WARTEND, LAEUFT, ERLEDIGT, FEHLER oder ABGEBROCHEN"),
    OpenApiParameter("typ", str, description="Auftragsart, z. B. reporting.export")]))
class JobViewSet(viewsets.ReadOnlyModelViewSet):
    """Eigene Hintergrundaufträge (bzw. alle mit Leserecht im Modul „jobs“)."""

    permission_classes = [permissions.IsAuthenticated]
    serializer_class = JobSerializer

    def get_queryset(self):
        qs = Job.objects.select_related("erstellt_von")
        user = self.request.user
        if not hat_recht(user, "jobs", "lesen"):
            qs = qs.filter(erstellt_von=user)
        status = self.request.query_params.get("status")
        if status:
            qs = qs.filter(status=status)
        typ = self.request.query_params.get("typ")
        if typ:
            qs = qs.filter(typ=typ)
        return qs
