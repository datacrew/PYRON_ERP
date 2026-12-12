from decimal import Decimal

from django import forms

from apps.core.forms import ErpForm, ErpModelForm
from apps.stammdaten.models import Artikel, Geschaeftspartner

from .models import (Artikelgruppe, ArtikelgruppeZuordnung, Kundengruppe, KundengruppeZuordnung, Preisliste,
                     Preislistenposition, Rabattregel)


def _kunden():
    return Geschaeftspartner.objects.filter(ist_kunde=True).order_by("name")


def _artikel():
    return Artikel.objects.filter(aktiv=True).order_by("artikelnummer")


class PreislisteForm(ErpModelForm):
    class Meta:
        model = Preisliste
        fields = ["code", "name", "partner", "kundengruppe", "gueltig_ab", "gueltig_bis", "prioritaet",
                  "rabatt_erlaubt", "aktiv", "bemerkung"]
        help_texts = {"partner": "Leer und ohne Kundengruppe = Preisliste für alle Kunden.",
                      "kundengruppe": "Alternativ zum Kunden."}


class PositionForm(ErpModelForm):
    class Meta:
        model = Preislistenposition
        fields = ["artikel", "ab_menge", "preis"]
        help_texts = {"ab_menge": "Staffel: gilt ab dieser Menge (1 = Grundpreis)."}

    def __init__(self, *args, preisliste=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.preisliste = preisliste or getattr(self.instance, "preisliste", None)
        self.fields["artikel"].queryset = _artikel()

    def clean(self):
        daten = super().clean()
        if self.preisliste and daten.get("artikel") and daten.get("ab_menge") is not None:
            qs = Preislistenposition.objects.filter(preisliste=self.preisliste, artikel=daten["artikel"],
                                                    ab_menge=daten["ab_menge"])
            if self.instance.pk:
                qs = qs.exclude(pk=self.instance.pk)
            if qs.exists():
                self.add_error("ab_menge", "Für diesen Artikel gibt es diese Staffel in der Liste schon.")
        return daten


class RabattregelForm(ErpModelForm):
    class Meta:
        model = Rabattregel
        fields = ["partner", "kundengruppe", "artikel", "artikelgruppe", "ab_menge", "rabatt_prozent",
                  "gueltig_ab", "gueltig_bis", "aktiv", "bemerkung"]
        help_texts = {"partner": "Kunde ODER Kundengruppe – beides leer = alle Kunden.",
                      "artikel": "Artikel ODER Artikelgruppe – beides leer = alle Artikel.",
                      "ab_menge": "0 = ab der ersten Einheit."}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["partner"].queryset = _kunden()
        self.fields["artikel"].queryset = _artikel()


class KundengruppeForm(ErpModelForm):
    class Meta:
        model = Kundengruppe
        fields = ["code", "name", "bemerkung"]


class ArtikelgruppeForm(ErpModelForm):
    class Meta:
        model = Artikelgruppe
        fields = ["code", "name", "bemerkung"]


class KundenzuordnungForm(ErpModelForm):
    class Meta:
        model = KundengruppeZuordnung
        fields = ["partner", "gruppe"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["partner"].queryset = _kunden()

    def validate_unique(self):
        """Ein Kunde wechselt die Gruppe durch erneutes Zuordnen (statt Fehlermeldung)."""


class ArtikelzuordnungForm(ErpModelForm):
    class Meta:
        model = ArtikelgruppeZuordnung
        fields = ["artikel", "gruppe"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["artikel"].queryset = _artikel()

    def validate_unique(self):
        """Ein Artikel wechselt die Gruppe durch erneutes Zuordnen (statt Fehlermeldung)."""


class AuskunftForm(ErpForm):
    partner = forms.ModelChoiceField(_kunden(), label="Kunde", required=False,
                                     help_text="Leer = Preis für einen Kunden ohne Sonderkonditionen.")
    artikel = forms.ModelChoiceField(_artikel(), label="Artikel")
    menge = forms.DecimalField(label="Menge", max_digits=12, decimal_places=3, min_value=Decimal("0.001"),
                               initial=1)
    datum = forms.DateField(label="Stichtag", required=False, help_text="Leer = heute.")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["partner"].queryset = _kunden()
        self.fields["artikel"].queryset = _artikel()
