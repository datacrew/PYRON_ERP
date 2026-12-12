from django import forms

from apps.core.forms import ErpForm
from apps.stammdaten.models import Arbeitsplatz, Artikel, Lohnart

from .models import Aenderungsantrag

ERZEUGNIS_ARTEN = (Artikel.Art.FERTIGARTIKEL, Artikel.Art.HALBZEUG, Artikel.Art.WERKZEUG)
DATUM = forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")


class _KopfFelder(ErpForm):
    feldhilfen = {
        "gueltig_ab": "Ab diesem Datum verwenden neue Fertigungsaufträge die neue Revision; leer = ab Freigabe.",
        "gueltig_ab_charge": "Optional: neue Revision nur für Aufträge ab dieser Charge des Erzeugnisses "
                             "(Fertigungsaufträge ohne Charge verwenden dann weiter die bisherige Revision).",
        "referenz": "Zeichnungsindex, Kundenanfrage, Reklamations- oder 8D-Nummer.",
    }

    titel = forms.CharField(label="Titel", max_length=200)
    grund = forms.ChoiceField(label="Änderungsgrund", choices=Aenderungsantrag.Grund.choices)
    prioritaet = forms.ChoiceField(label="Priorität", choices=Aenderungsantrag.Prioritaet.choices,
                                   initial=Aenderungsantrag.Prioritaet.NORMAL)
    referenz = forms.CharField(label="Referenz", max_length=100, required=False)
    gueltig_ab = forms.DateField(label="Gültig ab", required=False, widget=DATUM)
    gueltig_ab_charge = forms.CharField(label="Gültig ab Charge", max_length=60, required=False)
    entwuerfe_umstellen = forms.BooleanField(
        label="FA-Entwürfe bei Freigabe umstellen", required=False, initial=True,
        help_text="Fertigungsaufträge im Status „Entwurf“ erhalten die neue Revision, wenn sie zum Starttermin gilt. "
                  "Freigegebene und laufende Aufträge bleiben immer unverändert.")
    beschreibung = forms.CharField(label="Beschreibung der Änderung", required=False,
                                   widget=forms.Textarea(attrs={"rows": 3}))


class AntragNeuForm(_KopfFelder):
    artikel = forms.ModelChoiceField(label="Erzeugnis", queryset=Artikel.objects.none())
    stueckliste = forms.BooleanField(label="Stückliste ändern", required=False, initial=True)
    arbeitsplan = forms.BooleanField(label="Arbeitsplan ändern", required=False)

    field_order = ["artikel", "titel", "grund", "prioritaet", "stueckliste", "arbeitsplan", "referenz",
                   "gueltig_ab", "gueltig_ab_charge", "entwuerfe_umstellen", "beschreibung"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["artikel"].queryset = Artikel.objects.filter(aktiv=True, art__in=ERZEUGNIS_ARTEN).order_by(
            "artikelnummer")

    def clean(self):
        d = super().clean()
        if not (d.get("stueckliste") or d.get("arbeitsplan")):
            raise forms.ValidationError("Bitte mindestens Stückliste oder Arbeitsplan zur Änderung auswählen.")
        return d


class AntragKopfForm(_KopfFelder):
    basismenge = forms.DecimalField(label="Basismenge der neuen Stückliste", max_digits=12, decimal_places=3,
                                    min_value=0.001, required=False)

    def __init__(self, *args, antrag=None, **kwargs):
        if antrag is not None and "initial" not in kwargs:
            kwargs["initial"] = {f: getattr(antrag, f) for f in (
                "titel", "grund", "prioritaet", "referenz", "gueltig_ab", "gueltig_ab_charge",
                "entwuerfe_umstellen", "beschreibung")}
            if antrag.stueckliste_neu_id:
                kwargs["initial"]["basismenge"] = antrag.stueckliste_neu.basismenge
        super().__init__(*args, **kwargs)
        if antrag is not None and not antrag.stueckliste_neu_id:
            del self.fields["basismenge"]


class PositionForm(ErpForm):
    pos_id = forms.IntegerField(required=False, widget=forms.HiddenInput)
    position = forms.IntegerField(label="Pos.", min_value=1, required=False)
    komponente = forms.ModelChoiceField(label="Komponente", queryset=Artikel.objects.none())
    menge = forms.DecimalField(label="Menge", max_digits=12, decimal_places=3, min_value=0.001)
    bemerkung = forms.CharField(label="Bemerkung", max_length=200, required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["komponente"].queryset = Artikel.objects.filter(aktiv=True).order_by("artikelnummer")


class ArbeitsgangForm(ErpForm):
    ag_id = forms.IntegerField(required=False, widget=forms.HiddenInput)
    position = forms.IntegerField(label="AG-Nr.", min_value=1, required=False)
    bezeichnung = forms.CharField(label="Arbeitsgang", max_length=200)
    arbeitsplatz = forms.ModelChoiceField(label="Arbeitsplatz", queryset=Arbeitsplatz.objects.none(), required=False)
    ruestzeit_min = forms.DecimalField(label="Rüstzeit (min)", max_digits=8, decimal_places=2, min_value=0,
                                       initial=0)
    stueckzeit_min = forms.DecimalField(label="Vorgabezeit te je Stück (min)", max_digits=8, decimal_places=3,
                                        min_value=0, initial=0)
    lohngruppe = forms.CharField(label="Lohngruppe", max_length=20, required=False)
    lohnart = forms.ChoiceField(label="Lohnart", choices=Lohnart.choices, initial=Lohnart.AKKORD)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["arbeitsplatz"].queryset = Arbeitsplatz.objects.filter(aktiv=True).order_by("code")


class GrundForm(ErpForm):
    grund = forms.CharField(label="Begründung", max_length=500, required=False,
                            widget=forms.Textarea(attrs={"rows": 2}))
