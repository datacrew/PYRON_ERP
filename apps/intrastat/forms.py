from django import forms

from apps.core.forms import ErpForm, ErpModelForm
from apps.stammdaten.models import zolltarifnummer_normalisieren

from .models import PARTNERLAENDER, IntrastatEinstellung, Intrastatmeldung, Intrastatposition

MONATE = [(i, f"{i:02d}") for i in range(1, 13)]


class MeldungNeuForm(ErpForm):
    richtung = forms.ChoiceField(label="Verkehrsrichtung", choices=Intrastatmeldung.Richtung.choices)
    jahr = forms.IntegerField(label="Jahr", min_value=2000, max_value=2100)
    monat = forms.TypedChoiceField(label="Monat", choices=MONATE, coerce=int)


class BerichtigungForm(ErpForm):
    grund = forms.CharField(label="Grund der Berichtigung", max_length=300)


class PositionForm(ErpModelForm):
    class Meta:
        model = Intrastatposition
        fields = ["warennummer", "warenbezeichnung", "partnerland", "ursprungsland", "art_des_geschaefts",
                  "verkehrszweig", "region", "partner_ust_id", "masse_kg", "besondere_einheit",
                  "menge_besondere_einheit", "rechnungsbetrag", "statistischer_wert"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["warennummer"].max_length = 13
        self.fields["warennummer"].widget.attrs["maxlength"] = 13

    def clean_warennummer(self):
        wert = zolltarifnummer_normalisieren(self.cleaned_data.get("warennummer"))[:8]
        if len(wert) != 8 or not wert.isdigit():
            raise forms.ValidationError("Warennummer 8-stellig (KN) angeben.")
        return wert

    def clean_partnerland(self):
        wert = (self.cleaned_data.get("partnerland") or "").strip().upper()
        if wert not in PARTNERLAENDER:
            raise forms.ValidationError("Partnerland muss ein anderer EU-Mitgliedstaat sein (ISO-Code, XI für Nordirland).")
        return wert

    def clean_ursprungsland(self):
        return (self.cleaned_data.get("ursprungsland") or "").strip().upper()


class EinstellungForm(ErpModelForm):
    class Meta:
        model = IntrastatEinstellung
        fields = ["bundesland_finanzamt", "steuernummer", "unterscheidungsnummer", "region", "art_des_geschaefts",
                  "verkehrszweig", "ansprechpartner", "telefon", "email", "testmeldung", "schwelle_eingang",
                  "schwelle_versendung", "pflicht_eingang", "pflicht_versendung"]
