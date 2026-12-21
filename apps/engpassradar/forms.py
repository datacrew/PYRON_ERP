from datetime import timedelta

from django import forms

from apps.core.forms import ErpForm
from apps.hallenmonitor.models import Produktionslinie

from . import services


class FilterForm(ErpForm):
    """Filter der Radar-Übersicht (GET). Zeitraum standardmäßig heute bis heute + ``HORIZONT_TAGE``."""

    von = forms.DateField(label="Von", required=False, widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))
    bis = forms.DateField(label="Bis", required=False, widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))
    linie = forms.ModelChoiceField(Produktionslinie.objects.filter(aktiv=True).order_by("code"), required=False,
                                   label="Linie", empty_label="Alle")
    auftrag = forms.CharField(label="Auftrag / Erzeugnis", required=False, max_length=60)
    ursache = forms.ChoiceField(label="Ursache", required=False, choices=[("", "Alle"), *services.URSACHEN.items()])
    schwere = forms.ChoiceField(label="Schwere", required=False, choices=[("", "Alle"), *services.SCHWEREN.items()])
    meine = forms.BooleanField(label="Nur meine Aufträge", required=False,
                               help_text="Von mir angelegte oder freigegebene Fertigungsaufträge sowie Aufträge zu "
                                         "Kundenaufträgen, für die ich zuständig bin.")
    alle = forms.BooleanField(label="Auch Aufträge ohne Befund", required=False)

    def clean(self):
        daten = super().clean()
        von, bis = daten.get("von"), daten.get("bis")
        if von and bis and bis < von:
            self.add_error("bis", "„Bis“ darf nicht vor „Von“ liegen.")
        elif von and bis and (bis - von).days > services.einstellung("MAX_ZEITRAUM_TAGE"):
            self.add_error("bis", f"Der Zeitraum darf höchstens {services.einstellung('MAX_ZEITRAUM_TAGE')} Tage "
                                  "umfassen.")
        return daten

    def radar_filter(self, heute):
        """→ ``RadarFilter`` aus den gültigen Eingaben (ungültige Eingaben: Standardzeitraum)."""
        d = self.cleaned_data if self.is_valid() else {}
        von = d.get("von") or heute
        bis = d.get("bis") or von + timedelta(days=services.einstellung("HORIZONT_TAGE"))
        linie = d.get("linie")
        return services.RadarFilter(von=von, bis=bis, linie_id=linie.pk if linie else None,
                                    auftrag=d.get("auftrag") or "").begrenzt()
