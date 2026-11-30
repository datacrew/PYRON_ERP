from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password

from .models import GruppenProfil, Rolle


class BootstrapMixin:
    """Setzt Bootstrap-Klassen, deutsches Zahlenformat und HTML5-Datumsfelder."""

    def _bootstrap(self):
        for feld in self.fields.values():
            # Django-Standard-Leerauswahl „---------“ durch deutschen Text ersetzen
            if isinstance(feld, forms.ModelChoiceField) and feld.empty_label == "---------":
                feld.empty_label = "– bitte wählen –"
            elif isinstance(feld, forms.ChoiceField) and not isinstance(feld, forms.ModelChoiceField):
                auswahl = list(feld.choices)
                if any(wert == "" and text == "---------" for wert, text in auswahl):
                    feld.choices = [(wert, "– bitte wählen –" if wert == "" and text == "---------" else text)
                                    for wert, text in auswahl]
            w = feld.widget
            if isinstance(feld, (forms.DecimalField, forms.FloatField)):
                feld.localize = True
                w.is_localized = True
                if isinstance(w, forms.NumberInput):
                    feld.widget = w = forms.TextInput(attrs=w.attrs)
                    w.is_localized = True
                w.attrs.setdefault("inputmode", "decimal")
            if isinstance(feld, forms.DateField) and not isinstance(feld, forms.DateTimeField):
                feld.widget = w = forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")
            if isinstance(w, (forms.CheckboxInput,)):
                w.attrs["class"] = "form-check-input"
            elif isinstance(w, (forms.Select, forms.SelectMultiple)):
                w.attrs["class"] = "form-select form-select-sm"
            else:
                w.attrs["class"] = "form-control form-control-sm"


class ErpModelForm(BootstrapMixin, forms.ModelForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._bootstrap()


class ErpForm(BootstrapMixin, forms.Form):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._bootstrap()


User = get_user_model()


class BenutzerForm(ErpModelForm):
    passwort = forms.CharField(
        label="Neues Passwort", required=False, widget=forms.PasswordInput(render_value=False),
        help_text="Leer lassen, um das Passwort nicht zu ändern.",
    )
    gruppen = forms.ModelMultipleChoiceField(
        label="Gruppen (Berechtigungsprofile)", queryset=Rolle.objects.all(), required=False,
        widget=forms.CheckboxSelectMultiple,
        help_text="Mehrfachauswahl möglich – die Rechte aller gewählten Gruppen addieren sich.",
    )

    class Meta:
        model = User
        fields = ["username", "first_name", "last_name", "email", "is_active", "is_superuser"]
        labels = {"is_superuser": "Systemadministrator (alle Rechte)"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["gruppen"].widget.attrs["class"] = "list-unstyled"
        if self.instance.pk:
            self.fields["gruppen"].initial = self.instance.groups.all()
        else:
            self.fields["passwort"].required = True

    def clean_passwort(self):
        pw = self.cleaned_data.get("passwort")
        if pw:
            validate_password(pw, self.instance)
        return pw

    def save(self, commit=True):
        user = super().save(commit=False)
        if self.cleaned_data.get("passwort"):
            user.set_password(self.cleaned_data["passwort"])
        user.save()
        user.groups.set(self.cleaned_data["gruppen"])
        return user


class RolleForm(ErpModelForm):
    """Gruppe (Berechtigungsprofil): Name aus ``auth.Group``, Beschreibung aus ``GruppenProfil``."""

    beschreibung = forms.CharField(label="Beschreibung", required=False, widget=forms.Textarea(attrs={"rows": 2}),
                                   help_text="Wofür ist das Profil gedacht? Erscheint in der Gruppenliste.")

    class Meta:
        model = Rolle
        fields = ["name"]
        labels = {"name": "Name der Gruppe"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            self.fields["beschreibung"].initial = self.instance.beschreibung

    def save(self, commit=True):
        gruppe = super().save(commit=True)
        profil, _ = GruppenProfil.objects.get_or_create(gruppe=gruppe)
        profil.beschreibung = self.cleaned_data.get("beschreibung", "")
        profil.save()
        return gruppe
