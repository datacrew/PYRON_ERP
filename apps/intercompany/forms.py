from django import forms

from apps.core.forms import BootstrapMixin
from apps.fibu import services as fibu
from apps.fibu.models import Steuerschluessel
from apps.stammdaten.models import Geschaeftspartner, Konto

from .models import Gesellschaft, ICVerrechnung

AUTO = "*"


def _sachkonten():
    return (Konto.objects.filter(kontenrahmen=fibu.rahmen(), aktiv=True)
            .exclude(kontoart__in=["debitor", "kreditor"]).order_by("nummer"))


class GesellschaftForm(BootstrapMixin, forms.ModelForm):
    class Meta:
        model = Gesellschaft
        fields = ["kuerzel", "name", "ist_eigene", "partner", "land", "ust_id", "konsolidierung",
                  "beteiligung_prozent", "organschaft", "forderungskonto", "verbindlichkeitskonto", "erloeskonto",
                  "aufwandskonto", "aktiv", "bemerkung"]
        widgets = {"bemerkung": forms.Textarea(attrs={"rows": 2})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        belegt = Gesellschaft.objects.exclude(pk=self.instance.pk).exclude(partner=None).values("partner_id")
        self.fields["partner"].queryset = (Geschaeftspartner.objects.filter(aktiv=True).exclude(pk__in=belegt)
                                           .order_by("name"))
        konten = _sachkonten()
        for name in ("forderungskonto", "verbindlichkeitskonto", "erloeskonto", "aufwandskonto"):
            self.fields[name].queryset = konten
        self.fields["ist_eigene"].help_text = ("Genau eine Gesellschaft – die, deren Bücher in dieser Installation "
                                              "geführt werden (Mandant).")
        self.fields["land"].help_text = "Zweistelliger ISO-Code, z. B. DE, AT, PL, US – steuert den Steuervorschlag."
        self._bootstrap()  # Bootstrap-Klassen, deutsches Zahlenformat, Datumsfelder


class VerrechnungForm(BootstrapMixin, forms.ModelForm):
    steuerschluessel = forms.ChoiceField(label="Steuerschlüssel", required=False)

    class Meta:
        model = ICVerrechnung
        fields = ["gesellschaft", "richtung", "art", "datum", "text", "betrag_netto", "steuerschluessel",
                  "gegenkonto", "kostenstelle", "fremdreferenz"]
        widgets = {"datum": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["gesellschaft"].queryset = (Gesellschaft.objects.filter(ist_eigene=False, aktiv=True)
                                                .order_by("kuerzel"))
        self.fields["gegenkonto"].queryset = _sachkonten()
        self.fields["gegenkonto"].required = False
        self.fields["gegenkonto"].help_text = ("Leer lassen: Vorschlag aus der Gesellschaft bzw. Standardkonto je Art "
                                               "(Erlöse 8400/4400, Aufwand 4900/6300, Zinsen, Bank bei Darlehen).")
        codes = (Steuerschluessel.objects.filter(kontenrahmen=fibu.rahmen()).order_by("code")
                 .values_list("code", "bezeichnung"))
        self.fields["steuerschluessel"].choices = [(AUTO, "Automatisch vorschlagen"), ("", "Ohne Umsatzsteuer"),
                                                   *[(c, f"{c} – {b}") for c, b in codes]]
        self.fields["steuerschluessel"].help_text = ("Vorschlag: Organschaft, Darlehen und Zinsen ohne USt; Inland "
                                                     "19 %; EU-Ausland igL/Reverse Charge – im Einzelfall prüfen.")
        if not self.instance.pk:
            self.initial.setdefault("steuerschluessel", AUTO)
        self.fields["betrag_netto"].help_text = "Steuer und Brutto werden beim Speichern berechnet."
        self._bootstrap()  # Bootstrap-Klassen, deutsches Zahlenformat, Datumsfelder

    def clean_betrag_netto(self):
        wert = self.cleaned_data["betrag_netto"]
        if wert is None or wert <= 0:
            raise forms.ValidationError("Der Nettobetrag muss größer als 0 sein.")
        return wert

    def clean(self):
        from . import services

        daten = super().clean()
        ges, richtung, art = daten.get("gesellschaft"), daten.get("richtung"), daten.get("art")
        if ges and richtung and art:
            if not daten.get("gegenkonto"):
                daten["gegenkonto"] = services.vorschlag_konto(ges, richtung, art)
                if not daten["gegenkonto"]:
                    self.add_error("gegenkonto", "Kein Vorschlag möglich – bitte ein Konto wählen.")
            if daten.get("steuerschluessel") == AUTO:
                daten["steuerschluessel"] = services.vorschlag_steuer(ges, richtung, art)
        elif daten.get("steuerschluessel") == AUTO:
            daten["steuerschluessel"] = ""
        return daten

class DateiForm(forms.Form):
    datei = forms.FileField(label="Austauschdatei (JSON)",
                            help_text="Vom Partner exportierte PYRON-Datei, max. 2 MB. Die Prüfsumme wird geprüft.")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["datei"].widget.attrs.update({"class": "form-control", "accept": ".json,application/json"})


class ExportForm(BootstrapMixin, forms.Form):
    gesellschaft = forms.ModelChoiceField(label="Partnergesellschaft", queryset=Gesellschaft.objects.none())
    von = forms.DateField(label="Belegdatum von", widget=forms.DateInput(attrs={"type": "date"}))
    bis = forms.DateField(label="bis", widget=forms.DateInput(attrs={"type": "date"}))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["gesellschaft"].queryset = Gesellschaft.objects.filter(ist_eigene=False).order_by("kuerzel")
        self._bootstrap()  # Bootstrap-Klassen, deutsches Zahlenformat, Datumsfelder


class AbstimmungForm(BootstrapMixin, forms.Form):
    gesellschaft = forms.ModelChoiceField(label="Partnergesellschaft", queryset=Gesellschaft.objects.none())
    stichtag = forms.DateField(label="Stichtag", widget=forms.DateInput(attrs={"type": "date"}),
                               help_text="Üblich: Monats-, Quartals- oder Jahresende.")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["gesellschaft"].queryset = (Gesellschaft.objects.filter(ist_eigene=False, aktiv=True)
                                                .order_by("kuerzel"))
        self._bootstrap()  # Bootstrap-Klassen, deutsches Zahlenformat, Datumsfelder
