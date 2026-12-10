from django import forms
from django.contrib.auth import get_user_model

from apps.core.forms import BootstrapMixin

from .models import Drucker, Druckregel


class DruckerForm(BootstrapMixin, forms.ModelForm):
    class Meta:
        model = Drucker
        fields = ["name", "warteschlange", "standort", "beschreibung", "papierformat", "schacht", "duplex", "raw",
                  "aktiv"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._bootstrap()


class DruckregelForm(BootstrapMixin, forms.ModelForm):
    class Meta:
        model = Druckregel
        fields = ["belegart", "benutzer", "drucker", "kopien", "schacht"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["drucker"].queryset = Drucker.objects.filter(aktiv=True).order_by("name")
        self.fields["benutzer"].queryset = get_user_model().objects.filter(is_active=True).order_by("username")
        self.fields["benutzer"].empty_label = "– alle Benutzer (Standard) –"
        self.fields["kopien"].widget.attrs.update({"min": 1, "max": 99})
        self._bootstrap()

    def clean_kopien(self):
        k = self.cleaned_data["kopien"]
        if not 1 <= k <= 99:
            raise forms.ValidationError("Kopienzahl muss zwischen 1 und 99 liegen.")
        return k

    def clean(self):
        daten = super().clean()
        belegart, benutzer = daten.get("belegart"), daten.get("benutzer")
        if belegart and benutzer is None:
            doppelt = Druckregel.objects.filter(belegart=belegart, benutzer=None).exclude(pk=self.instance.pk)
            if doppelt.exists():
                raise forms.ValidationError("Für diese Belegart gibt es bereits eine Standardregel.")
        return daten


class DruckForm(BootstrapMixin, forms.Form):
    drucker = forms.ModelChoiceField(Drucker.objects.none(), label="Drucker", required=False,
                                     empty_label="– Standarddrucker laut Druckregel –")
    kopien = forms.IntegerField(label="Kopien", min_value=1, max_value=99, required=False)
    schacht = forms.CharField(label="Schacht", max_length=40, required=False,
                              help_text="Leer = laut Druckregel bzw. Drucker.")

    def __init__(self, *args, regel=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["drucker"].queryset = Drucker.objects.filter(aktiv=True, raw=False).order_by("name")
        if regel is not None:
            self.fields["kopien"].initial = regel.kopien
            self.fields["drucker"].help_text = f"Standard: {regel.drucker}"
        else:
            self.fields["drucker"].required = True
            self.fields["drucker"].empty_label = "– bitte wählen –"
            self.fields["kopien"].initial = 1
        self._bootstrap()
