from django import forms

from apps.core.forms import ErpModelForm

from .models import Monitor, Produktionslinie, Vorlage


class MonitorNeuForm(ErpModelForm):
    vorlage = forms.ModelChoiceField(Vorlage.objects.select_related("linie"), required=False, label="Vorlage",
                                     empty_label="– Standardkonfiguration –",
                                     help_text="Vorlagen einer anderen Linie sind nicht zulässig.")

    class Meta:
        model = Monitor
        fields = ["code", "bezeichnung", "linie"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["linie"].queryset = Produktionslinie.objects.filter(aktiv=True)

    def clean(self):
        daten = super().clean()
        vorlage, linie = daten.get("vorlage"), daten.get("linie")
        if vorlage and linie and vorlage.linie_id not in (None, linie.pk):
            self.add_error("vorlage", "Die Vorlage gehört zu einer anderen Produktionslinie.")
        return daten


class MonitorStammForm(ErpModelForm):
    class Meta:
        model = Monitor
        fields = ["bezeichnung", "aktiv"]
