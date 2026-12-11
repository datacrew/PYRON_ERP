from django import forms
from django.utils import timezone

from apps.core.forms import ErpForm
from apps.stammdaten.models import Artikel

from .models import Bestandsart, Inventur, Lagerort, Lagerplatz


def _artikel():
    return Artikel.objects.filter(aktiv=True).select_related("einheit")


def _platz_pruefen(form, ort_feld, platz_feld):
    ort, platz = form.cleaned_data.get(ort_feld), form.cleaned_data.get(platz_feld)
    if ort and platz and platz.lagerort_id != ort.pk:
        form.add_error(platz_feld, f"Der Platz gehört nicht zu Lagerort {ort.code}.")


class BuchungForm(ErpForm):
    """Manueller Zugang bzw. Abgang (z. B. Anfangsbestand, Materialentnahme, Verschrottung)."""

    feldhilfen = {
        'bestandsart': 'Frei verfügbar, gesperrt oder in Qualitätsprüfung.',
        'menge': 'Immer positiv eingeben; Zugang oder Abgang ergibt sich aus der gewählten Buchung.',
    }

    artikel = forms.ModelChoiceField(label="Artikel", queryset=Artikel.objects.none())
    lagerort = forms.ModelChoiceField(label="Lagerort", queryset=Lagerort.objects.filter(aktiv=True))
    lagerplatz = forms.ModelChoiceField(label="Lagerplatz", required=False,
                                        queryset=Lagerplatz.objects.filter(aktiv=True).select_related("lagerort"))
    bestandsart = forms.ChoiceField(label="Bestandsart", choices=Bestandsart.choices, initial=Bestandsart.FREI)
    chargennummer = forms.CharField(label="Charge / Seriennummer", required=False, max_length=50,
                                    help_text="Pflicht bei chargen- und seriennummernpflichtigen Artikeln.")
    menge = forms.DecimalField(label="Menge", max_digits=14, decimal_places=3, min_value=0.001)
    preis = forms.DecimalField(label="Einstandspreis je Einheit", max_digits=14, decimal_places=4, required=False,
                               min_value=0, help_text="Leer = aktueller Durchschnitts- bzw. Einkaufspreis.")
    buchungsdatum = forms.DateField(label="Buchungsdatum", initial=timezone.localdate)
    grund = forms.CharField(label="Grund / Bemerkung", max_length=300)

    def __init__(self, *args, zugang=True, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["artikel"].queryset = _artikel()
        if not zugang:
            del self.fields["preis"]

    def clean(self):
        daten = super().clean()
        _platz_pruefen(self, "lagerort", "lagerplatz")
        artikel = daten.get("artikel")
        if artikel and artikel.chargenpflicht and not daten.get("chargennummer"):
            self.add_error("chargennummer", "Artikel ist chargenpflichtig.")
        _seriennummer_pruefen(self, artikel, daten.get("menge"))
        return daten


def _seriennummer_pruefen(form, artikel, menge):
    if artikel and artikel.seriennummernpflicht and menge is not None and menge != 1:
        form.add_error("menge", "Seriennummernpflichtiger Artikel – je Seriennummer genau 1 Einheit buchen.")


class UmbuchungForm(ErpForm):
    feldhilfen = {
        'von_lagerort': 'Lagerort, aus dem die Ware entnommen wird.',
        'nach_lagerort': 'Ziel-Lagerort; Quelle und Ziel müssen sich unterscheiden.',
    }

    artikel = forms.ModelChoiceField(label="Artikel", queryset=Artikel.objects.none())
    chargennummer = forms.CharField(label="Charge / Seriennummer", required=False, max_length=50)
    bestandsart = forms.ChoiceField(label="Bestandsart", choices=Bestandsart.choices, initial=Bestandsart.FREI,
                                    help_text="Statuswechsel gesperrt → frei nur über die Qualitätsprüfung.")
    von_lagerort = forms.ModelChoiceField(label="Von Lagerort", queryset=Lagerort.objects.filter(aktiv=True))
    von_lagerplatz = forms.ModelChoiceField(label="Von Platz", required=False,
                                            queryset=Lagerplatz.objects.select_related("lagerort"))
    nach_lagerort = forms.ModelChoiceField(label="Nach Lagerort", queryset=Lagerort.objects.filter(aktiv=True))
    nach_lagerplatz = forms.ModelChoiceField(label="Nach Platz", required=False,
                                             queryset=Lagerplatz.objects.filter(aktiv=True).select_related("lagerort"))
    menge = forms.DecimalField(label="Menge", max_digits=14, decimal_places=3, min_value=0.001)
    grund = forms.CharField(label="Grund / Bemerkung", max_length=300, required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["artikel"].queryset = _artikel()

    def clean(self):
        daten = super().clean()
        _platz_pruefen(self, "von_lagerort", "von_lagerplatz")
        _platz_pruefen(self, "nach_lagerort", "nach_lagerplatz")
        if (daten.get("von_lagerort"), daten.get("von_lagerplatz")) == (daten.get("nach_lagerort"),
                                                                          daten.get("nach_lagerplatz")):
            raise forms.ValidationError("Quelle und Ziel sind identisch.")
        _seriennummer_pruefen(self, daten.get("artikel"), daten.get("menge"))
        return daten


class InventurNeuForm(ErpForm):
    """Neue Inventur (Feature B2). Defaults: Stichtag, Fortschreibung, Blindzählung, Zweitzählung bei jeder
    Abweichung, Zählaufträge je Zone."""

    feldhilfen = {
        "art": "Stichtag: Buchung zum Stichtag (Jahresabschluss). Permanent: laufende Zählung, Buchung zum Freigabedatum.",
        "verfahren": "Sperre: keine Lagerbewegungen im Umfang bis zur Freigabe. Fortschreibung: Bewegungen während "
                     "der Zählung werden verrechnet.",
    }

    lagerort = forms.ModelChoiceField(label="Lagerort", queryset=Lagerort.objects.filter(aktiv=True))
    art = forms.ChoiceField(label="Inventurart", choices=Inventur.Art.choices, initial=Inventur.Art.STICHTAG)
    stichtag = forms.DateField(label="Stichtag / Zähldatum", initial=timezone.localdate)
    bezeichnung = forms.CharField(label="Bezeichnung", max_length=100, required=False)
    zone = forms.CharField(label="Nur Zone", max_length=20, required=False,
                           help_text="Leer = ganzer Lagerort. Zonen werden je Lagerplatz gepflegt.")
    artikel_praefix = forms.CharField(label="Artikelnummer beginnt mit", max_length=40, required=False)
    verfahren = forms.ChoiceField(label="Bestandsbuchungen während der Zählung", choices=Inventur.Verfahren.choices,
                                  initial=Inventur.Verfahren.FORTSCHREIBUNG)
    blindzaehlung = forms.BooleanField(label="Blindzählung (Buchbestand für Zähler ausblenden)", required=False,
                                       initial=True)
    zweitzaehlung = forms.BooleanField(label="Zweitzählung bei Abweichung", required=False, initial=True)
    toleranz_prozent = forms.DecimalField(label="Toleranz für Zweitzählung (%)", max_digits=5, decimal_places=2,
                                          min_value=0, initial=0, required=False,
                                          help_text="0 = jede Abweichung löst eine Zweitzählung aus.")
    zweitzaehlung_anderer_zaehler = forms.BooleanField(label="Zweitzählung durch andere Person", required=False)
    auftraege_je_zone = forms.BooleanField(label="Zählaufträge je Zone bilden", required=False, initial=True)


class GrundForm(ErpForm):
    grund = forms.CharField(label="Grund", max_length=300)
