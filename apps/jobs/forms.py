from django import forms

from . import registry
from .models import Zeitplan


class ZeitplanForm(forms.ModelForm):
    typ = forms.ChoiceField(label="Auftragsart", help_text="Welcher Ablauf soll regelmäßig laufen?")

    class Meta:
        model = Zeitplan
        fields = ["name", "typ", "intervall_minuten", "aktiv", "naechster_lauf", "parameter", "beschreibung"]
        widgets = {
            "naechster_lauf": forms.DateTimeInput(attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M"),
            "parameter": forms.Textarea(attrs={"rows": 2, "placeholder": "{}"}),
        }
        help_texts = {
            "naechster_lauf": "Ab diesem Zeitpunkt wird der Zeitplan zum ersten Mal ausgeführt.",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        auswahl = registry.zeitplanbare()
        if self.instance.pk and self.instance.typ not in dict(auswahl):
            auswahl.append((self.instance.typ, f"{self.instance.typ} (unbekannt)"))
        self.fields["typ"].choices = auswahl
        self.fields["naechster_lauf"].input_formats = ["%Y-%m-%dT%H:%M", "%d.%m.%Y %H:%M"]
        self.fields["parameter"].required = False
        for name, f in self.fields.items():
            css = "form-check-input" if isinstance(f.widget, forms.CheckboxInput) else (
                "form-select form-select-sm" if isinstance(f.widget, forms.Select) else "form-control form-control-sm")
            f.widget.attrs.setdefault("class", css)

    def clean_intervall_minuten(self):
        wert = self.cleaned_data["intervall_minuten"]
        if wert < 1:
            raise forms.ValidationError("Das Intervall muss mindestens 1 Minute betragen.")
        if wert > 60 * 24 * 31:
            raise forms.ValidationError("Das Intervall darf höchstens 31 Tage betragen.")
        return wert

    def clean_parameter(self):
        wert = self.cleaned_data.get("parameter")
        if wert in (None, ""):
            return {}
        if not isinstance(wert, dict):
            raise forms.ValidationError("Bitte ein JSON-Objekt angeben, z. B. {\"limit\": 100}.")
        return wert
