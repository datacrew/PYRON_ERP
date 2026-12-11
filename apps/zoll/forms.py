from django import forms

from apps.core.forms import ErpForm, ErpModelForm
from apps.stammdaten.models import zolltarifnummer_normalisieren

from .models import Einfuhrkalkulation, Zollsatz


class ZollsatzForm(ErpModelForm):
    class Meta:
        model = Zollsatz
        fields = ["warennummer", "ursprungsland", "drittlandszollsatz", "praeferenzzollsatz", "eust_satz",
                  "gueltig_ab", "gueltig_bis", "quelle", "bemerkung"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Eingabe mit Leerzeichen/Punkten erlaubt („8481 80 81 90“); Länge prüft das Modell nach der Normalisierung
        self.fields["warennummer"].max_length = 13
        self.fields["warennummer"].validators = []
        self.fields["warennummer"].widget.attrs["maxlength"] = 13

    def clean_warennummer(self):
        return zolltarifnummer_normalisieren(self.cleaned_data.get("warennummer"))

    def clean_ursprungsland(self):
        return (self.cleaned_data.get("ursprungsland") or "").strip().upper()


class BeendenForm(ErpForm):
    gueltig_bis = forms.DateField(label="Gültig bis")


class ImportForm(ErpForm):
    datei = forms.FileField(label="CSV-Datei", help_text="Semikolon-getrennt, Kopfzeile wie in der Vorlage.")
    nur_pruefen = forms.BooleanField(label="Nur prüfen (nichts speichern)", required=False)


class KalkulationKopfForm(ErpForm):
    bezeichnung = forms.CharField(label="Bezeichnung", max_length=200, required=False)
    stichtag = forms.DateField(label="Stichtag der Zollsätze")
    waehrung = forms.CharField(label="Rechnungswährung", max_length=3, initial="EUR")
    kurs = forms.DecimalField(label="Kurs (Fremdwährung je 1 EUR)", max_digits=12, decimal_places=6, initial=1,
                              min_value=0.000001)
    aufteilung = forms.ChoiceField(label="Kopfkosten verteilen", choices=Einfuhrkalkulation.Aufteilung.choices)
    fracht_grenze = forms.DecimalField(label="Fracht bis EU-Grenze (EUR)", max_digits=14, decimal_places=2,
                                       initial=0, min_value=0)
    versicherung = forms.DecimalField(label="Versicherung (EUR)", max_digits=14, decimal_places=2, initial=0,
                                      min_value=0)
    fracht_inland = forms.DecimalField(label="Fracht ab EU-Grenze (EUR)", max_digits=14, decimal_places=2, initial=0,
                                       min_value=0, help_text="Bis zum ersten Bestimmungsort – Teil der EUSt-Bemessung.")
    nebenkosten = forms.DecimalField(label="Sonstige Nebenkosten (EUR)", max_digits=14, decimal_places=2, initial=0,
                                     min_value=0, help_text="z. B. Abfertigungsgebühr; nur im Einstandspreis.")
    bemerkung = forms.CharField(label="Bemerkung", required=False, widget=forms.Textarea(attrs={"rows": 2}))


class KalkulationPositionForm(ErpForm):
    artikel = forms.IntegerField(widget=forms.HiddenInput, required=False)
    bestellposition = forms.IntegerField(widget=forms.HiddenInput, required=False)
    bezeichnung = forms.CharField(label="Bezeichnung", max_length=200, required=False)
    menge = forms.DecimalField(label="Menge", max_digits=14, decimal_places=3, required=False, min_value=0)
    warenwert = forms.DecimalField(label="Warenwert", max_digits=14, decimal_places=2, required=False, min_value=0)
    warennummer = forms.CharField(label="Warennummer", max_length=13, required=False)
    ursprungsland = forms.CharField(label="Ursprung", max_length=2, required=False)
    praeferenzberechtigt = forms.BooleanField(label="Präferenz", required=False)
    bruttogewicht_kg = forms.DecimalField(label="Brutto kg", max_digits=14, decimal_places=3, required=False,
                                          min_value=0)
    zollsatz_manuell = forms.DecimalField(label="Satz % manuell", max_digits=6, decimal_places=3, required=False,
                                          min_value=0)


PositionFormSet = forms.formset_factory(KalkulationPositionForm, extra=0)
