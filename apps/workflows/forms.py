from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group

from .models import Definitionsschritt, Genehmigerart, Vertretung, Workflowdefinition
from .prozesse import auswahl


def _benutzer():
    return get_user_model().objects.filter(is_active=True).order_by("username")


class DefinitionForm(forms.ModelForm):
    class Meta:
        model = Workflowdefinition
        fields = ["name", "prozess", "betrag_ab", "kostenstelle", "aktiv", "selbstfreigabe_verboten",
                  "automatisch_ausfuehren", "beschreibung"]
        widgets = {"beschreibung": forms.Textarea(attrs={"rows": 2})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["prozess"] = forms.ChoiceField(label="Prozess", choices=[("", "– bitte wählen –"), *auswahl()],
                                                   help_text=self.fields["prozess"].help_text)
        for f in self.fields.values():
            if not isinstance(f.widget, forms.CheckboxInput):
                f.widget.attrs.setdefault("class", "form-select" if isinstance(f.widget, forms.Select)
                                          else "form-control")


class SchrittForm(forms.ModelForm):
    class Meta:
        model = Definitionsschritt
        fields = ["reihenfolge", "name", "art", "benutzer", "gruppe", "betrag_ab", "frist_stunden",
                  "eskalation_benutzer", "eskalation_gruppe"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name in ("benutzer", "eskalation_benutzer"):
            self.fields[name].queryset = _benutzer()
        for name in ("gruppe", "eskalation_gruppe"):
            self.fields[name].queryset = Group.objects.order_by("name")
        self.fields["reihenfolge"].widget.attrs["style"] = "width:5rem"
        self.fields["frist_stunden"].widget.attrs["style"] = "width:6rem"
        for f in self.fields.values():
            f.widget.attrs.setdefault("class", "form-select form-select-sm" if isinstance(f.widget, forms.Select)
                                      else "form-control form-control-sm")

    def clean(self):
        daten = super().clean()
        art = daten.get("art")
        if art == Genehmigerart.BENUTZER and not daten.get("benutzer"):
            self.add_error("benutzer", "Bitte einen Benutzer wählen.")
        if art == Genehmigerart.GRUPPE and not daten.get("gruppe"):
            self.add_error("gruppe", "Bitte ein Profil bzw. eine Gruppe wählen.")
        return daten


class _SchrittFormset(forms.BaseInlineFormSet):
    def clean(self):
        super().clean()
        if any(f.errors for f in self.forms):
            return
        aktiv = [f for f in self.forms if f.cleaned_data and not f.cleaned_data.get("DELETE")]
        if not aktiv:
            raise forms.ValidationError("Bitte mindestens eine Freigabestufe anlegen.")


SchrittFormset = forms.inlineformset_factory(Workflowdefinition, Definitionsschritt, form=SchrittForm,
                                             formset=_SchrittFormset, extra=2, can_delete=True)


class VertretungForm(forms.ModelForm):
    class Meta:
        model = Vertretung
        fields = ["benutzer", "vertreter", "von", "bis", "grund"]
        widgets = {"von": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
                   "bis": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")}

    def __init__(self, *args, benutzer=None, fuer_andere=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["benutzer"].queryset = _benutzer()
        self.fields["vertreter"].queryset = _benutzer()
        self.fields["benutzer"].help_text = "Wer abwesend ist und vertreten wird."
        self.fields["vertreter"].help_text = "Darf im Zeitraum an Stelle des Vertretenen entscheiden."
        if not fuer_andere:
            self.fields["benutzer"].disabled = True
            self.fields["benutzer"].initial = benutzer
        for f in self.fields.values():
            f.widget.attrs.setdefault("class", "form-select" if isinstance(f.widget, forms.Select) else "form-control")

    def clean(self):
        daten = super().clean()
        if daten.get("benutzer") and daten.get("benutzer") == daten.get("vertreter"):
            self.add_error("vertreter", "Man kann sich nicht selbst vertreten.")
        if daten.get("von") and daten.get("bis") and daten["bis"] < daten["von"]:
            self.add_error("bis", "Das Ende liegt vor dem Beginn.")
        return daten
