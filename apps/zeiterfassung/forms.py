from django import forms
from django.utils import timezone

from .models import Betriebsvereinbarung


def _stil(form):
    for f in form.fields.values():
        if not isinstance(f.widget, forms.CheckboxInput):
            f.widget.attrs.setdefault("class", "form-select" if isinstance(f.widget, forms.Select) else "form-control")


class BetriebsvereinbarungForm(forms.ModelForm):
    class Meta:
        model = Betriebsvereinbarung
        fields = ["bezeichnung", "aktenzeichen", "gueltig_ab", "gueltig_bis", "mindestgruppe", "frist_anwesenheit",
                  "frist_verstoesse", "frist_zugriffe", "frist_korrekturen", "terminal_warnungen", "pausen_pauschal",
                  "leistungsprofile", "bemerkung"]
        widgets = {"gueltig_ab": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
                   "gueltig_bis": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
                   "bemerkung": forms.Textarea(attrs={"rows": 3})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _stil(self)
        self.fields["mindestgruppe"].min_value = 2
        self.fields["mindestgruppe"].widget.attrs["min"] = 2


class _ZeitFeld(forms.DateTimeField):
    widget = forms.DateTimeInput(attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M")

    def __init__(self, *args, **kwargs):
        kwargs.setdefault("input_formats", ["%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M", "%d.%m.%Y %H:%M"])
        super().__init__(*args, **kwargs)


class AnwesenheitForm(forms.Form):
    kommen = _ZeitFeld(label="Kommen")
    gehen = _ZeitFeld(label="Gehen", required=False, help_text="Leer = noch anwesend (nur bei Korrektur)")
    grund = forms.CharField(label="Korrekturgrund", max_length=300,
                            help_text="Pflichtangabe – wird unveränderlich im Korrekturprotokoll gespeichert")

    def __init__(self, *args, anwesenheit=None, **kwargs):
        if anwesenheit is not None and not kwargs.get("data"):
            kwargs.setdefault("initial", {"kommen": timezone.localtime(anwesenheit.kommen),
                                          "gehen": timezone.localtime(anwesenheit.gehen) if anwesenheit.gehen
                                          else None})
        super().__init__(*args, **kwargs)
        _stil(self)
