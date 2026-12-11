from django import forms
from django.utils import timezone

from apps.lager.models import Lagerort
from apps.stammdaten.models import Geschaeftspartner

from .models import Rueckgabe


class KopfForm(forms.Form):
    kunde = forms.ModelChoiceField(Geschaeftspartner.objects.none(), label="Kunde", required=False,
                                   help_text="Bei Retouren zu einem Lieferschein wird der Kunde übernommen.")
    datum = forms.DateField(label="Datum", initial=timezone.localdate,
                            widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))
    kunde_referenz = forms.CharField(label="Zeichen des Kunden", max_length=50, required=False)
    beschreibung = forms.CharField(label="Reklamation (Beschreibung des Kunden)", required=False,
                                   widget=forms.Textarea(attrs={"rows": 3}))

    def __init__(self, *args, mit_lieferung=False, **kwargs):
        super().__init__(*args, **kwargs)
        if mit_lieferung:
            del self.fields["kunde"]
        else:
            self.fields["kunde"].queryset = Geschaeftspartner.objects.filter(ist_kunde=True).order_by("name")
            self.fields["kunde"].required = True


class WareneingangForm(forms.Form):
    lagerort = forms.ModelChoiceField(Lagerort.objects.filter(aktiv=True).order_by("code"), label="Retourenlager",
                                      required=False, empty_label="Standard (Retourenlager)",
                                      widget=forms.Select(attrs={"class": "form-select form-select-sm"}))
    datum = forms.DateField(label="Eingangsdatum", initial=timezone.localdate, widget=forms.DateInput(
        attrs={"type": "date", "class": "form-control form-control-sm"}, format="%Y-%m-%d"))


class ErledigenForm(forms.Form):
    art = forms.ChoiceField(label="Erledigung", choices=Rueckgabe.Erledigungsart.choices,
                            widget=forms.Select(attrs={"class": "form-select form-select-sm"}))
    kosten = forms.DecimalField(label="Kosten (Bearbeitung, Fracht, Reparatur) €", required=False, min_value=0,
                                max_digits=12, decimal_places=2,
                                widget=forms.NumberInput(attrs={"class": "form-control form-control-sm", "step": "0.01"}))
    bemerkung = forms.CharField(label="Bemerkung (bei Ablehnung Pflicht)", required=False, max_length=300,
                                widget=forms.TextInput(attrs={"class": "form-control form-control-sm"}))


class ZeitraumForm(forms.Form):
    von = forms.DateField(label="Von", required=False, widget=forms.DateInput(attrs={"type": "date"}))
    bis = forms.DateField(label="Bis", required=False, widget=forms.DateInput(attrs={"type": "date"}))
    kunde = forms.ModelChoiceField(Geschaeftspartner.objects.filter(ist_kunde=True).order_by("name"),
                                   label="Kunde", required=False, empty_label="alle")
