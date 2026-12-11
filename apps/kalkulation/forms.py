from django import forms

from apps.core.forms import ErpForm, ErpModelForm
from apps.produktion.models import Fertigungsauftrag
from apps.stammdaten.models import Arbeitsplatz, Artikel, Geschaeftspartner

from .models import (BABKostenzeile, BABPeriode, Bereich, Kalkulation, Kostenart, Kostenstelle, Leistungsbeziehung,
                     Satzart, Verteilungsschluessel)

MONATE = [(i, f"{i:02d}") for i in range(1, 13)]
DATUM = forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")


class KostenstelleForm(ErpModelForm):
    class Meta:
        model = Kostenstelle
        fields = ["nummer", "bezeichnung", "bereich", "reihenfolge", "aktiv"]


class KostenartForm(ErpModelForm):
    class Meta:
        model = Kostenart
        fields = ["nummer", "bezeichnung", "art", "konto_von", "konto_bis", "aktiv"]


class SchluesselForm(ErpModelForm):
    class Meta:
        model = Verteilungsschluessel
        fields = ["kostenart", "kostenstelle", "anteil"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["kostenart"].queryset = Kostenart.objects.filter(art=Kostenart.Art.GEMEINKOSTEN)


class LeistungForm(ErpModelForm):
    class Meta:
        model = Leistungsbeziehung
        fields = ["von", "an", "menge", "einheit"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["von"].queryset = Kostenstelle.objects.filter(bereich=Bereich.VORKOSTENSTELLE)

    def clean(self):
        d = super().clean()
        if d.get("von") and d.get("von") == d.get("an"):
            raise forms.ValidationError("Eine Kostenstelle kann nicht an sich selbst leisten.")
        return d


class PeriodeNeuForm(ErpForm):
    jahr = forms.IntegerField(label="Jahr", min_value=2000, max_value=2100)
    monat = forms.TypedChoiceField(label="Monat", choices=MONATE, coerce=int)
    verfahren = forms.ChoiceField(label="Umlageverfahren", choices=BABPeriode.Verfahren.choices)


class PeriodeForm(ErpModelForm):
    class Meta:
        model = BABPeriode
        fields = ["verfahren", "bestandsveraenderung", "basis_material", "basis_lohn", "bemerkung"]


class KostenzeileForm(ErpModelForm):
    class Meta:
        model = BABKostenzeile
        fields = ["kostenart", "kostenstelle", "betrag", "text"]

    def clean(self):
        d = super().clean()
        ka = d.get("kostenart")
        if ka and d.get("kostenstelle") and ka.art != Kostenart.Art.GEMEINKOSTEN:
            raise forms.ValidationError("Einzelkosten (Material/Lohn) werden keiner Kostenstelle zugeordnet.")
        return d


class ZuschlagssatzForm(ErpForm):
    art = forms.ChoiceField(label="Zuschlag", choices=Satzart.choices)
    satz = forms.DecimalField(label="Satz (%)", min_value=0, max_digits=8, decimal_places=4)
    gueltig_ab = forms.DateField(label="Gültig ab", widget=DATUM)
    gueltig_bis = forms.DateField(label="Gültig bis", required=False, widget=DATUM,
                                  help_text="Leer = unbefristet; ein unbefristeter Vorgänger endet automatisch.")
    bemerkung = forms.CharField(label="Bemerkung", max_length=200, required=False)


class StundensatzForm(ErpForm):
    arbeitsplatz = forms.ModelChoiceField(label="Arbeitsplatz", queryset=Arbeitsplatz.objects.order_by("code"))
    maschinensatz = forms.DecimalField(label="Maschinen-/Platzkostensatz (€/h)", min_value=0, max_digits=10,
                                       decimal_places=2)
    lohnsatz = forms.DecimalField(label="Lohnsatz (€/h)", min_value=0, max_digits=10, decimal_places=2, required=False,
                                  help_text="Leer = Durchschnittslohn der Lohngruppe des Arbeitsgangs.")
    gueltig_ab = forms.DateField(label="Gültig ab", widget=DATUM)
    gueltig_bis = forms.DateField(label="Gültig bis", required=False, widget=DATUM)
    bemerkung = forms.CharField(label="Bemerkung", max_length=200, required=False)


class SatzAendernForm(ErpForm):
    wert = forms.DecimalField(label="Satz", min_value=0, max_digits=10, decimal_places=4)
    gueltig_bis = forms.DateField(label="Gültig bis", required=False, widget=DATUM)
    bemerkung = forms.CharField(label="Bemerkung", max_length=200, required=False)


class UebernahmeForm(ErpForm):
    gueltig_ab = forms.DateField(label="Sätze gültig ab", widget=DATUM)


class KalkulationForm(ErpModelForm):
    class Meta:
        model = Kalkulation
        fields = ["art", "artikel", "fertigungsauftrag", "kunde", "bezeichnung", "menge", "stichtag", "sek_fertigung",
                  "sek_vertrieb", "gewinn_prozent", "skonto_prozent", "rabatt_prozent", "bemerkung"]
        widgets = {"stichtag": DATUM, "bemerkung": forms.Textarea(attrs={"rows": 2})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["artikel"].queryset = Artikel.objects.filter(aktiv=True).order_by("artikelnummer")
        self.fields["artikel"].required = False
        self.fields["fertigungsauftrag"].queryset = Fertigungsauftrag.objects.select_related("artikel").exclude(
            status="STORNIERT").order_by("-pk")
        self.fields["kunde"].queryset = Geschaeftspartner.objects.order_by("name")
        self.fields["stichtag"].required = False
        self.fields["stichtag"].help_text = "Leer = heute. Es gelten die Sätze, die an diesem Tag gültig sind."

    def clean(self):
        d = super().clean()
        if not d.get("artikel") and not d.get("fertigungsauftrag"):
            raise forms.ValidationError("Bitte einen Artikel oder einen Fertigungsauftrag wählen.")
        if d.get("art") == Kalkulation.Art.FA and not d.get("fertigungsauftrag"):
            self.add_error("fertigungsauftrag", "Für eine FA-Vorkalkulation bitte einen Fertigungsauftrag wählen.")
        return d
