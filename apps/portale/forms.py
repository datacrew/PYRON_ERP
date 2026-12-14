"""Formulare des Portals (Anmeldung, Passwort, Lieferantenbestätigung) und der internen Verwaltung."""
from django import forms

from apps.stammdaten.models import Geschaeftspartner

from .models import Lieferantenbestaetigung, PortalBenutzer


class AnmeldeForm(forms.Form):
    email = forms.EmailField(label="E-Mail", max_length=200,
                             widget=forms.EmailInput(attrs={"autocomplete": "username", "autofocus": True}))
    passwort = forms.CharField(label="Passwort", max_length=200, strip=False,
                               widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}))


class VergessenForm(forms.Form):
    email = forms.EmailField(label="E-Mail", max_length=200, widget=forms.EmailInput(attrs={"autocomplete": "username"}))


class PasswortForm(forms.Form):
    passwort = forms.CharField(label="Neues Passwort", max_length=200, strip=False,
                               widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
                               help_text="Mindestens 10 Zeichen; nicht nur Ziffern, kein häufig verwendetes Passwort.")
    wiederholung = forms.CharField(label="Passwort wiederholen", max_length=200, strip=False,
                                   widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}))

    def clean(self):
        daten = super().clean()
        if daten.get("passwort") and daten.get("passwort") != daten.get("wiederholung"):
            raise forms.ValidationError("Die beiden Passwörter stimmen nicht überein.")
        return daten


class BestaetigungForm(forms.Form):
    """Rückmeldung des Lieferanten; je offener Position ein optionales Datumsfeld ``termin_<id>``."""
    art = forms.ChoiceField(label="Rückmeldung", choices=Lieferantenbestaetigung.Art.choices,
                            widget=forms.RadioSelect)
    liefertermin = forms.DateField(label="Liefertermin (gesamt)", required=False,
                                   widget=forms.DateInput(attrs={"type": "date"}))
    auftragsnummer = forms.CharField(label="Ihre Auftragsnummer", max_length=60, required=False)
    bemerkung = forms.CharField(label="Bemerkung", max_length=1000, required=False,
                                widget=forms.Textarea(attrs={"rows": 3}))

    def __init__(self, *args, positionen=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.positionsfelder = []
        for p in positionen:
            name = f"termin_{p.pk}"
            self.fields[name] = forms.DateField(label=f"Pos. {p.position}", required=False,
                                                widget=forms.DateInput(attrs={"type": "date"}))
            self.positionsfelder.append((p, name))

    def positionstermine(self):
        return {p.pk: self.cleaned_data.get(name) for p, name in self.positionsfelder if self.cleaned_data.get(name)}

    def positionszeilen(self):
        return [(p, self[name]) for p, name in self.positionsfelder]


class _BootstrapMixin:
    def _klassen(self):
        for feld in self.fields.values():
            w = feld.widget
            if isinstance(w, forms.CheckboxInput):
                w.attrs.setdefault("class", "form-check-input")
            elif isinstance(w, forms.Select):
                w.attrs.setdefault("class", "form-select")
            else:
                w.attrs.setdefault("class", "form-control")


class PortalBenutzerForm(_BootstrapMixin, forms.Form):
    partner = forms.ModelChoiceField(label="Geschäftspartner", queryset=Geschaeftspartner.objects.none())
    rolle = forms.ChoiceField(label="Portalrolle", choices=PortalBenutzer.Rolle.choices)
    name = forms.CharField(label="Name", max_length=200)
    email = forms.EmailField(label="E-Mail (Anmeldename)", max_length=200)
    einladen = forms.BooleanField(label="Einladung sofort erzeugen und per E-Mail senden", required=False,
                                  initial=True)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["partner"].queryset = (Geschaeftspartner.objects.filter(aktiv=True)
                                           .exclude(ist_kunde=False, ist_lieferant=False).order_by("name"))
        self._klassen()


class PortalBenutzerAendernForm(_BootstrapMixin, forms.Form):
    rolle = forms.ChoiceField(label="Portalrolle", choices=PortalBenutzer.Rolle.choices)
    name = forms.CharField(label="Name", max_length=200)
    email = forms.EmailField(label="E-Mail (Anmeldename)", max_length=200)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._klassen()


class GrundForm(forms.Form):
    grund = forms.CharField(label="Grund / Vermerk", max_length=300, required=False)
